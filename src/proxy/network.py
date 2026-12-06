"""代理系统 + 猴子补丁：ProxyManager 青果短效代理生命周期管理 + install_patch requests→curl_cffi 猴子补丁 + install_fast_patch akshare 多线程补丁。"""

# ---------- 标准库 ----------
import importlib
import sys
import time
import random
import threading
import logging
from datetime import datetime
from typing import Optional, Dict, Tuple, List

# ---------- 第三方库 ----------
from curl_cffi import requests as curl_requests
from curl_cffi.requests import BrowserType
from curl_cffi.requests.errors import RequestsError as RequestException
import requests as std_requests

# ---------- 本地模块 ----------
from .akshare_src.func import fetch_paginated_data as _patched_fetch_paginated_data
from src.utils.secrets import secrets
from src.rules.trading_calendar import is_trading_time as _is_trading_time

logger = logging.getLogger(__name__)

target_browsers = [
    b for b in BrowserType.__dict__.values()
    if isinstance(b, str) and (b.startswith("chrome") or b.startswith("edge"))
]

origin_backup = {}


# ============================================================================
# _ProxySlot —— 一个代理的完整状态
# ============================================================================

class _ProxySlot:
    """单个代理槽位：独立维护计数器，换代理时对象自然死亡，计数不串"""
    __slots__ = ('proxies', 'server', 'consecutive_failures',
                 'total_success', 'total_requests', 'rate_limit_count',
                 'is_replacing', 'expire_at', 'born_at')

    def __init__(self, proxies: Dict[str, str], server: str, expire_at: float = 0.0):
        self.proxies = proxies
        self.server = server
        self.consecutive_failures = 0
        self.total_success: int = 0
        self.total_requests: int = 0
        self.rate_limit_count: int = 0
        self.is_replacing: bool = False
        self.expire_at = expire_at
        self.born_at: float = time.time()

    def is_alive(self) -> bool:
        return self.proxies is not None

    def is_expired(self) -> bool:
        return self.expire_at > 0 and time.time() >= self.expire_at


# ============================================================================
# ProxyManager —— 单代理 + 按需替换
# ============================================================================

class ProxyManager:
    """
    核心设计：
    - 始终只维护一个代理槽位（current_slot），够用且省 API 调用
    - get_valid_proxy() 检查槽位存活/过期，失效则后台异步 fetch 替换
    - mark 方法通过 thread-local 定位当前请求用的是哪个槽位
    - 每个槽位独立计数，触发失败阈值后异步 fetch 新代理替换
    - 所有 API 调用经过令牌桶限流（55次/分钟），真死错立即熔断 600s
    """

    # ---------- 类常量（运行时不变，统一 _ 前缀表示内部使用）----------

    _PROFILE_THRESHOLDS: Dict[str, int] = {
        "spot": 100,     # scheduler 盘中拉实时行情
        "hist": 50,      # updater 盘后拉日线
        "fund": 500,     # updater 盘后拉资金流
    }

    _FATAL_ERROR_CODES = frozenset({
        "BALANCE_INSUFFICIENT", "UNAVAILABLE_KEY",
        "ACCESS_DENY", "KEY_BLOCK",
    })
    _RATE_LIMIT_CODES = frozenset({
        "REQUEST_LIMIT_EXCEEDED", "EXTRACT_LIMIT_EXCEEDED",
    })

    # 服务商接口频率限制 60次/分钟，留余量取 55/60s
    _API_RATE_LIMIT = 55
    _API_RATE_WINDOW = 60

    # 熔断冷却：命中致命错后 10 分钟内不再打代理 API
    _CIRCUIT_COOLDOWN = 600

    # 失败阈值：反爬严时早换（50 次）、请求稀疏时晚换（300 次），省 API 调用
    _DEFAULT_TRADING_THRESHOLD = 50
    _DEFAULT_NON_TRADING_THRESHOLD = 300

    # ---------- 实例初始化 ----------

    def __init__(self):
        # 1. 配置
        self.proxy_api_url = secrets.proxy.proxy_api_url
        self.authKey = secrets.proxy.authKey
        self.password = secrets.proxy.password

        # 2. 槽位 + 槽位锁
        self.current_slot: Optional[_ProxySlot] = None
        self._fetching_new_slot: bool = False
        self.slot_lock = threading.Lock()

        # 3. API 调用防护层（令牌桶 + 熔断 + API 锁）
        self._api_timestamps: List[float] = []
        self._rate_lock = threading.Lock()
        self._circuit_open_until: float = 0
        self.api_lock = threading.Lock()

        # 4. 线程隔离 slot + 统计
        self._thread_local = threading.local()
        self.switch_count = 0

        # 5. profile（实例属性，全线程共享，ThreadPoolExecutor 子线程也能读到）
        self._current_profile: Optional[str] = None

        # 6. 策略
        self.current_threshold = 0
        self._last_mode = None

        self._apply_time_based_policy()

    # ==========================================================================
    # 策略：时间模式切换 + profile 覆盖
    # ==========================================================================

    def _apply_time_based_policy(self):
        is_trading = _is_trading_time()
        mode_name = "盘中快模式" if is_trading else "盘后省模式"
        if self._last_mode == mode_name:
            return

        if is_trading:
            self.current_threshold = self._DEFAULT_TRADING_THRESHOLD
        else:
            self.current_threshold = self._DEFAULT_NON_TRADING_THRESHOLD

        self._last_mode = mode_name
        logger.info(
            f"⚙️ 代理策略已切换为 {mode_name} (阈值={self.current_threshold})"
        )

    def set_profile(self, profile: str):
        if profile in self._PROFILE_THRESHOLDS:
            self._current_profile = profile

    def clear_profile(self):
        self._current_profile = None

    def _resolve_threshold(self) -> int:
        """两层阈值仲裁：当前 profile 覆盖 > 时间策略默认值"""
        if self._current_profile:
            return self._PROFILE_THRESHOLDS[self._current_profile]
        return self.current_threshold

    # ==========================================================================
    # API 调用防护层：令牌桶限流 + 死错熔断
    # ==========================================================================

    def _wait_api_token(self):
        """令牌桶：确保 API 调用频率不超过 _API_RATE_LIMIT / _API_RATE_WINDOW"""
        while True:
            now = time.time()
            with self._rate_lock:
                self._api_timestamps = [t for t in self._api_timestamps if now - t < self._API_RATE_WINDOW]
                if len(self._api_timestamps) < self._API_RATE_LIMIT:
                    self._api_timestamps.append(now)
                    return
                oldest = self._api_timestamps[0]
                wait_time = (oldest + self._API_RATE_WINDOW) - now + 0.1
            time.sleep(max(wait_time, 0.05))

    def _is_circuit_open(self) -> bool:
        """死错熔断是否生效（API 调用前跳过）"""
        return time.time() < self._circuit_open_until

    def _record_fatal_error(self, err_code: str, detail: str):
        """记录真死错 → 立即熔断（时间戳赋值天然原子，无需加锁）"""
        self._circuit_open_until = time.time() + self._CIRCUIT_COOLDOWN
        logger.error(
            f"💀 代理 API 死错 [{err_code}]: {detail} → 熔断 {self._CIRCUIT_COOLDOWN}s "
            f"(请检查 Key 余额/有效期/权限)"
        )

    def _fetch_proxy_from_api(self) -> Optional[Tuple[Dict[str, str], str, float]]:
        """从服务商 API 获取一个新代理（内部自行加锁 + 令牌桶限流）"""
        if self._is_circuit_open():
            return None

        self._wait_api_token()

        with self.api_lock:
            try:
                resp = std_requests.get(self.proxy_api_url, timeout=15)

                if resp.status_code == 429:
                    logger.info("⏳ 代理 API 返回 HTTP 429 (限流)")
                    time.sleep(2)
                    return None

                if resp.status_code != 200:
                    body = None
                    try:
                        body = resp.json()
                    except Exception:
                        pass
                    if body is not None:
                        msg = body.get('message') or body.get('msg') or resp.text[:200]
                        code = body.get('code', '')
                    else:
                        msg = resp.text[:200]
                        code = ""

                    if code in self._FATAL_ERROR_CODES:
                        self._record_fatal_error(code, msg)
                    elif code in self._RATE_LIMIT_CODES:
                        logger.info(f"⏳ 代理 API 限流 [{code}]: {msg}")
                        time.sleep(2)
                    else:
                        logger.warning(f"⚠️ 代理 API 临时失败 [{code or 'HTTP '+str(resp.status_code)}]: {msg}")
                        time.sleep(1)
                    return None

                data = resp.json()
                api_code = data.get('code', '')
                if api_code != 'SUCCESS':
                    msg = data.get('msg') or data.get('message') or api_code
                    if api_code in self._FATAL_ERROR_CODES:
                        self._record_fatal_error(api_code, msg)
                    elif api_code in self._RATE_LIMIT_CODES:
                        logger.info(f"⏳ 代理 API 限流 [{api_code}]: {msg}")
                        time.sleep(2)
                    else:
                        logger.warning(f"⚠️ 代理 API 临时失败 [{api_code}]: {msg}")
                        time.sleep(1)
                    return None

                server = data['data'][0]['server']
                proxy_url = f"http://{self.authKey}:{self.password}@{server}"

                expire_at = 0.0
                deadline_str = data['data'][0].get('deadline', '')
                if deadline_str:
                    try:
                        expire_at = datetime.strptime(deadline_str, "%Y-%m-%d %H:%M:%S").timestamp()
                    except ValueError:
                        pass

                return ({'http': proxy_url, 'https': proxy_url}, server, expire_at)

            except Exception as e:
                logger.warning(f"⚠️ 代理 API 请求异常: {e}")
                time.sleep(1)
        return None

    # ==========================================================================
    # 槽位管理：获取 / 结案 / 替换触发
    # ==========================================================================

    def _fetch_new_slot(self):
        """后台线程：fetch 一个新代理替换当前槽位"""
        try:
            if self._is_circuit_open():
                return

            with self.slot_lock:
                old_slot = self.current_slot

            result = self._fetch_proxy_from_api()

            if result is None:
                with self.slot_lock:
                    if old_slot is not None:
                        old_slot.proxies = None
                        old_slot.is_replacing = False
                if old_slot is not None:
                    self._log_slot_closed(old_slot, reason="API失败")
                return

            proxies, new_server, expire_at = result

            with self.slot_lock:
                old_total = old_slot.total_requests if old_slot else 0
                old_succ = old_slot.total_success if old_slot else 0
                old_rate_limited = old_slot.rate_limit_count if old_slot else 0
                old_born_at = old_slot.born_at if old_slot else 0

                new_slot = _ProxySlot(proxies, new_server, expire_at)
                self.current_slot = new_slot
                self.switch_count += 1
                switch_cnt = self.switch_count

                if old_slot is not None:
                    old_slot.proxies = None
                    old_slot.is_replacing = False

            old_net_fail = old_total - old_succ - old_rate_limited
            old_rate = f"{old_succ / old_total * 100:.1f}%" if old_total > 0 else "N/A"
            old_alive = int(time.time() - old_born_at) if old_born_at else 0

            if expire_at > 0:
                remain = max(0, int(expire_at - time.time()))
                life_str = f"剩余寿命{remain}s"
            else:
                life_str = "无过期"

            if old_slot is not None:
                logger.info(
                    f"🔄 {old_slot.server}(存活{old_alive}s) → {new_server}[{life_str}] "
                    f"(全局第 {switch_cnt} 次, 结案: 请求 {old_total} 次, 成功 {old_succ}, "
                    f"失败 {old_net_fail}, 限流 {old_rate_limited}, 成功率 {old_rate})"
                )
            else:
                logger.info(f"🎯 初始代理获取: {new_server}[{life_str}] (全局第 {switch_cnt} 次)")

        finally:
            with self.slot_lock:
                self._fetching_new_slot = False

    def _log_slot_closed(self, slot: _ProxySlot, reason: str):
        total = slot.total_requests
        succ = slot.total_success
        rate_limited = slot.rate_limit_count
        net_fail = total - succ - rate_limited
        rate = f"{succ / total * 100:.1f}%" if total > 0 else "N/A"
        alive = int(time.time() - slot.born_at)
        logger.warning(
            f"⚠️ {slot.server}(存活{alive}s, {reason}) "
            f"(结案: 请求 {total} 次, 成功 {succ}, 失败 {net_fail}, "
            f"限流 {rate_limited}, 成功率 {rate})"
        )

    def get_valid_proxy(self) -> Optional[Dict[str, str]]:
        if self._is_circuit_open():
            return None

        need_fetch = False
        with self.slot_lock:
            if self._is_circuit_open():
                return None
            self._apply_time_based_policy()

            slot = self.current_slot

            if slot is None or not slot.is_alive() or slot.is_expired():
                if not self._fetching_new_slot:
                    need_fetch = True
                    self._fetching_new_slot = True

                if slot is not None and slot.is_alive() and slot.is_expired():
                    self._log_slot_closed(slot, reason="到期退出")
                    self.current_slot = None
                    slot = None

            if slot is not None and slot.is_alive():
                self._thread_local.slot = slot
                return slot.proxies

        if need_fetch:
            threading.Thread(target=self._fetch_new_slot, daemon=True).start()

        return None

    def mark_proxy_success(self):
        with self.slot_lock:
            slot = getattr(self._thread_local, 'slot', None)
            if slot is None or not slot.is_alive():
                return
            if slot.is_replacing:
                return

            slot.total_requests += 1
            slot.total_success += 1
            slot.consecutive_failures = 0

    def mark_proxy_failed(self, error_type: str = "fail"):
        need_replace = False
        with self.slot_lock:
            self._apply_time_based_policy()

            slot = getattr(self._thread_local, 'slot', None)
            if slot is None or not slot.is_alive():
                return

            slot.total_requests += 1

            if error_type == 'rate_limit':
                slot.rate_limit_count += 1
                return

            slot.consecutive_failures += 1

            if slot.is_replacing:
                return

            if slot.consecutive_failures >= self._resolve_threshold():
                slot.is_replacing = True
                if not self._fetching_new_slot:
                    self._fetching_new_slot = True
                    need_replace = True

        if need_replace:
            threading.Thread(target=self._fetch_new_slot, daemon=True).start()


default_proxy_manager = ProxyManager()


# ============================================================================
# 补丁核心
# ============================================================================

default_hook_domains = [
    "fund.eastmoney.com",
    "push2.eastmoney.com",
    "push2his.eastmoney.com",
    "emweb.securities.eastmoney.com",
]


def install_patch(
    auth_ip: str = "",
    auth_token: str = "",
    retry: int = 999999999,
    hook_domains: list = default_hook_domains,
    timeout: int = 5,
    cookie: str = "",
    fast: bool = True,
):
    """
    安装 curl_cffi 伪装补丁（永不降级直连版）

    参数与 akshare-proxy-patch 完全对齐：
    - auth_ip: 授权服务器 IP（本实现中未使用，保留兼容）
    - auth_token: 授权令牌（本实现中未使用，保留兼容）
    - retry: 每个请求的最大重试次数（实际不希望失败退出，999999999 近乎无限）
    - hook_domains: 需要走代理的域名列表
    - timeout: 请求超时时间（秒）
    - fast: 是否启用多线程加速（默认 True）
    """
    if not hasattr(std_requests, "_OriginalSession"):
        std_requests._OriginalSession = std_requests.Session

    _CFFIBaseSession = curl_requests.Session

    class PatchedSession(std_requests._OriginalSession):
        def request(self, method, url, **kwargs):
            is_target = any(d in (url or "") for d in hook_domains)
            clean_url = (url or "").split("?")[0].lower()

            if (
                    not is_target
                    or clean_url.endswith(".js")
                    or clean_url.endswith(".html")
            ):
                kwargs.pop("impersonate", None)
                return std_requests._OriginalSession.request(
                    self, method, url, **kwargs
                )

            proxy_manager = default_proxy_manager

            with _CFFIBaseSession() as cffi_s:
                consecutive_circuit_waits = 0
                for i in range(retry):
                    proxies = proxy_manager.get_valid_proxy()
                    if proxies is None:
                        if proxy_manager._is_circuit_open():
                            consecutive_circuit_waits += 1
                            if consecutive_circuit_waits >= 20:
                                raise RuntimeError(
                                    "代理 API 死错熔断中（Key 余额/配额问题），"
                                    "行情获取已主动放弃。请充值后重启程序。"
                                )
                        time.sleep(3)
                        continue
                    consecutive_circuit_waits = 0

                    request_kwargs = {**kwargs}
                    request_kwargs["headers"] = request_kwargs.get("headers") or {}
                    request_kwargs["proxies"] = proxies
                    request_kwargs["timeout"] = timeout
                    request_kwargs["impersonate"] = random.choice(target_browsers)

                    try:
                        resp = cffi_s.request(method, url, **request_kwargs)

                        if resp.status_code == 429:
                            proxy_manager.mark_proxy_failed('rate_limit')
                            time.sleep(1)
                            continue

                        if resp.status_code != 200:
                            proxy_manager.mark_proxy_failed('fail')
                            continue

                        proxy_manager.mark_proxy_success()
                        return resp

                    except Exception:
                        proxy_manager.mark_proxy_failed('fail')
                        continue

            raise RuntimeError(
                f"retry={retry} 次请求全部失败，无法访问 {url}。"
                f"如果 retry < ProxyManager 换代理阈值，说明系统还没来得及换代理就提前放弃了。"
                f"当前代理状态: "
                f"slot={proxy_manager.current_slot.server if proxy_manager.current_slot else 'None'}, "
                f"failures={proxy_manager.current_slot.consecutive_failures if proxy_manager.current_slot else 0}, "
                f"threshold={proxy_manager._resolve_threshold()}"
            )

    def patched_get(url, params=None, **kwargs):
        with PatchedSession() as s:
            return s.get(url, params=params, **kwargs)

    def patched_post(url, data=None, json=None, **kwargs):
        with PatchedSession() as s:
            return s.post(url, data=data, json=json, **kwargs)

    def patched_request(method, url, **kwargs):
        with PatchedSession() as s:
            return s.request(method, url, **kwargs)

    std_requests.Session = PatchedSession
    std_requests.get = patched_get
    std_requests.post = patched_post
    std_requests.request = patched_request

    curl_requests.Session = PatchedSession
    curl_requests.get = patched_get
    curl_requests.post = patched_post

    try:
        import akshare.utils.http as _ak_http
        if hasattr(_ak_http, "_raise_if_push2_ban"):
            _ak_http._raise_if_push2_ban = lambda url, exc: None
        _ak_http.Session = PatchedSession
    except Exception:
        pass

    if fast:
        install_fast_patch()

def install_fast_patch():
    """patch 公共 fetch_paginated_data → akshare 内部所有分页函数自动加速"""
    try:
        for name, mod in list(sys.modules.items()):
            if mod and name.startswith("akshare"):
                if hasattr(mod, "fetch_paginated_data"):
                    origin_backup[(name, "fetch_paginated_data")] = getattr(
                        mod, "fetch_paginated_data"
                    )
                    setattr(mod, "fetch_paginated_data", _patched_fetch_paginated_data)
    except Exception as e:
        print("启动快速模式失败：", e)

def uninstall_patch():
    """卸载插件，恢复原始状态"""
    import requests

    importlib.reload(requests)
    try:
        for (mod_name, func_name), original_func in origin_backup.items():
            if mod_name in sys.modules:
                setattr(sys.modules[mod_name], func_name, original_func)
    except Exception as e:
        print("还原 akshare 模块失败：", e)
