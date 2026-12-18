"""猴子补丁：requests→curl_cffi TLS 指纹伪装 + akshare fetch_paginated_data 并发加速。"""

# ---------- 标准库 ----------
import importlib
import logging
import random
import sys
import time

# ---------- 第三方库 ----------
from curl_cffi import requests as curl_requests
from curl_cffi.requests import BrowserType
import requests as std_requests

# ---------- 本地模块 ----------
from .akshare_concurrent import (
    fetch_paginated_data as _patched_fetch_paginated_data,
    is_quote_fetch_active,
    QuoteFetchAbortError,
)
from .proxy_pool import default_proxy_manager
from src.rules.trading_calendar import is_trading_time

logger = logging.getLogger(__name__)

target_browsers = [
    b for b in BrowserType.__dict__.values()
    if isinstance(b, str) and (b.startswith("chrome") or b.startswith("edge"))
]

origin_backup = {}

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

            with _CFFIBaseSession() as cffi_s:
                consecutive_circuit_waits = 0
                for i in range(retry):
                    # 盘中分页行情：收盘后立即熔断进行中的请求，避免 15:00 后空转
                    if is_quote_fetch_active() and not is_trading_time():
                        raise QuoteFetchAbortError("已越过交易时段边界，放弃当前请求")
                    proxies = default_proxy_manager.get_valid_proxy()
                    if proxies is None:
                        if default_proxy_manager._is_circuit_open():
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
                            default_proxy_manager.mark_proxy_failed('rate_limit')
                            time.sleep(1)
                            continue

                        if resp.status_code != 200:
                            default_proxy_manager.mark_proxy_failed('fail')
                            continue

                        default_proxy_manager.mark_proxy_success()
                        return resp

                    except Exception:
                        default_proxy_manager.mark_proxy_failed('fail')
                        continue

            raise RuntimeError(
                f"retry={retry} 次请求全部失败，无法访问 {url}。"
                f"如果 retry < ProxyManager 换代理阈值，说明系统还没来得及换代理就提前放弃了。"
                f"当前代理状态: "
                f"slot={default_proxy_manager.current_slot.server if default_proxy_manager.current_slot else 'None'}, "
                f"failures={default_proxy_manager.current_slot.consecutive_failures if default_proxy_manager.current_slot else 0}, "
                f"threshold={default_proxy_manager._resolve_threshold()}"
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
