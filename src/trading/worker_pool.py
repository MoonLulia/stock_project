"""多进程 worker 池管理：常驻进程池初始化 + 上下文广播 + 分桶硬绑定。"""

# ---------- 标准库 ----------
import os
import time as _time
import logging
import traceback as _tb
from typing import Dict, List, Tuple, Any, Optional

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.indicators.indicator_core import get_indicator_namespace
from src.indicators.indicator_compute import compute_indicators_realtime
from src.core.registry import get_strategy_class, get_strategy_names
from src.rules.limit import (
    is_at_limit_up, is_at_limit_down, get_limit_pct_by_code,
)

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------------------
# 【子进程端 · 进程私有全局变量】ONLY 子进程读写，主进程从不直接访问
#   按语义分组：数据源 → 配置 → 轮次锚点 → 缓存层 → 统计 → 分桶绑定
# ------------------------------------------------------------------------------

# --- 行情数据源（每轮主进程广播覆盖） ---
_PROC_GLOBAL_SPOT_DF: Optional[pd.DataFrame] = None               # 全市场实时行情快照（每轮 spot_df）
_PROC_GLOBAL_FUND_RANK_DF: Optional[pd.DataFrame] = None         # 全市场资金流排名截面（今日实时）

# --- 策略/股票池配置（每轮主进程广播覆盖） ---
_PROC_GLOBAL_ENABLED_STRATEGIES: Optional[List[str]] = None       # scheduler 下发的本轮启用策略名
_PROC_GLOBAL_SHARED_STOCKS: Optional[List[str]] = None            # 股票池代码列表（分桶前全集）

# --- 日期/轮次锚点（幂等去重用） ---
_PROC_GLOBAL_TODAY_TS: Optional[Any] = None                      # 从 spot_df 取，防跨午夜漂移
_PROC_GLOBAL_LAST_ROUND_ID: Optional[Any] = None                 # 同轮去重赋值
_PROC_GLOBAL_LAST_BIND_ROUND_ID: Optional[Any] = None            # 同round_id重复抢到→空返回

# --- 缓存层（跨轮保留，省 IO/CPU） ---
_PROC_GLOBAL_IND_CACHE: Optional[Dict[str, Any]] = None          # {code: ind_df} 指标结果缓存（不含今日行）
_PROC_GLOBAL_NAME_VALUE_CACHE: Optional[Dict[str, Any]] = None   # {code: (name, value)} 省每轮重复 try/except 3s+
_PROC_GLOBAL_HIST_FAIL_SET: Optional[set] = None                 # {code} 读失败/长度不足，省重复IO

# --- 缓存统计（每轮清零） ---
_PROC_GLOBAL_CACHE_STAT: Optional[List[int]] = None              # [hit, miss]

# --- 分桶绑定 ---
_BIND_BUCKETS: Optional[List[List[str]]] = None                  # list[list[str]]，长度=N进程
_PROC_GLOBAL_WORKER_ID: int = -1                                 # ∈ [0, N)，永久不变


# ------------------------------------------------------------------------------
# 【主进程端 · 常驻进程池】lazy 初始化 → 一次 spawn → 跨 30s 循环复用
#   外部模块通过以下高层 API 操作，禁止直接读写 _RESIDENT_POOL 等私有变量
# ------------------------------------------------------------------------------
import multiprocessing.pool as _mp_pool
_RESIDENT_POOL: Optional[_mp_pool.Pool] = None
_RESIDENT_POOL_SIZE = 0
_ROUND_ID_COUNTER = 0


def get_or_create_pool(ctx, processes: int) -> tuple:
    """【主进程端】lazy 获取或重建常驻进程池。

    若当前池不存在或进程数不匹配：销毁旧池 → 新建池 → 记录 first_init。
    否则直接复用。

    返回 (pool, first_init):
        pool: 可用的 Pool 对象
        first_init: True 表示本次新建（首次 spawn 或进程数变更）
    """
    global _RESIDENT_POOL, _RESIDENT_POOL_SIZE
    first_init = False
    if _RESIDENT_POOL is None or _RESIDENT_POOL_SIZE != processes:
        if _RESIDENT_POOL is not None:
            try:
                _RESIDENT_POOL.close()
                _RESIDENT_POOL.terminate()
                _RESIDENT_POOL.join()
            except Exception:
                pass
        _RESIDENT_POOL = ctx.Pool(
            processes=processes,
            initializer=_proc_pool_init,
            initargs=(),
        )
        _RESIDENT_POOL_SIZE = processes
        first_init = True
    return _RESIDENT_POOL, first_init


def next_round_id() -> int:
    """【主进程端】全局自增计数器，避免 round_id ABA 碰撞。"""
    global _ROUND_ID_COUNTER
    _ROUND_ID_COUNTER += 1
    return _ROUND_ID_COUNTER


def get_resident_pool() -> Optional[_mp_pool.Pool]:
    """【主进程端】暴露当前常驻池句柄。"""
    return _RESIDENT_POOL


def get_resident_pool_size() -> int:
    """【主进程端】暴露当前常驻池进程数。"""
    return _RESIDENT_POOL_SIZE


# ==============================================================================
# 【子进程初始化】首次 spawn 时执行 1 次：空字典初始化 + 安全默认值
# ==============================================================================

def _proc_pool_init():
    """【子进程初始化】首次 spawn 时执行 1 次：空字典初始化 + 安全默认值。

    ⚠️ worker_id 不在此处分配
        Windows spawn 下 multiprocessing.Value 通过 initargs pickle 时，
        get_lock() 异常会被静默吞掉 → worker_id 全错 → 命中率 0% 的暗病。
        改为「pid→worker_id 两步映射」（见 engine.choose_stock_action Step2.5）。

    🛡 today_ts 安全默认值 = 2100-01-01
        极端场景：刚 spawn 就抢到 chunk 任务（理论不可能）。取未来值不会
        把 Parquet 中"正常的最后一天"错误截掉。
    """
    # global 声明顺序 = 变量定义顺序（语义分组）
    global _PROC_GLOBAL_SPOT_DF, _PROC_GLOBAL_FUND_RANK_DF
    global _PROC_GLOBAL_ENABLED_STRATEGIES, _PROC_GLOBAL_SHARED_STOCKS
    global _PROC_GLOBAL_TODAY_TS, _PROC_GLOBAL_LAST_ROUND_ID, _PROC_GLOBAL_LAST_BIND_ROUND_ID
    global _PROC_GLOBAL_IND_CACHE, _PROC_GLOBAL_NAME_VALUE_CACHE, _PROC_GLOBAL_HIST_FAIL_SET
    global _PROC_GLOBAL_CACHE_STAT
    global _BIND_BUCKETS, _PROC_GLOBAL_WORKER_ID

    # --- 行情数据源 ---
    _PROC_GLOBAL_SPOT_DF = None
    _PROC_GLOBAL_FUND_RANK_DF = None

    # --- 策略/股票池配置 ---
    _PROC_GLOBAL_ENABLED_STRATEGIES = None
    _PROC_GLOBAL_SHARED_STOCKS = None

    # --- 日期/轮次锚点 ---
    _PROC_GLOBAL_TODAY_TS = pd.Timestamp('2100-01-01')
    _PROC_GLOBAL_LAST_ROUND_ID = None
    _PROC_GLOBAL_LAST_BIND_ROUND_ID = None

    # --- 缓存层 ---
    _PROC_GLOBAL_IND_CACHE = {}
    _PROC_GLOBAL_NAME_VALUE_CACHE = {}
    _PROC_GLOBAL_HIST_FAIL_SET = set()

    # --- 缓存统计 ---
    _PROC_GLOBAL_CACHE_STAT = [0, 0]

    # --- 分桶绑定 ---
    _BIND_BUCKETS = None
    _PROC_GLOBAL_WORKER_ID = -1  # -1 = 尚未分配（Step2.5 前）


# ==============================================================================
# 【worker_id 分配 · 两步走】（两步 pid→worker_id 映射，Windows 兼容）
# ==============================================================================

def _proc_report_pid(task_idx_and_processes):
    """【Step2.5-1】子进程报告自己的 pid 给主进程。

    worker_id 分配原理：
        pool.map 按任务顺序返回 → 第 0 个返回的 pid → worker_id=0
        主进程建立 {pid: 0..N-1} 映射表。完全不依赖 initargs / lock。

    💡 为什么 sleep(task_idx × 1ms)？
        纯 getpid() 耗时仅 0.001ms，若不加阶梯休眠：第一个唤醒的 worker
        会连续抢到绝大多数任务 → 唯一 PID 不足 → 分配失败。
    """
    try:
        idx, processes = task_idx_and_processes
    except Exception:
        idx = 0
    _time.sleep(idx * 0.001)
    return os.getpid()


def _proc_assign_worker_id(pid_to_worker_id_map: Dict[int, int]):
    """【Step2.5-2】主进程广播 {pid: worker_id}，子进程写入永久 ID。"""
    global _PROC_GLOBAL_WORKER_ID
    my_pid = os.getpid()
    wid = pid_to_worker_id_map.get(my_pid, -1)
    if wid < 0:
        print(f"[worker_id FATAL pid={my_pid}] mapping={list(pid_to_worker_id_map.items())[:5]}...")
    _PROC_GLOBAL_WORKER_ID = wid
    return wid


def _proc_assign_worker_id_staggered(map_and_idx):
    """【Step2.5-2 · 阶梯版】同上，加 idx×1ms 阶梯休眠强制 OS 分派不同 worker。"""
    try:
        pid_map, idx = map_and_idx
    except Exception:
        pid_map, idx = map_and_idx, 0
    _time.sleep(idx * 0.001)
    return _proc_assign_worker_id(pid_map)


# ==============================================================================
# 【上下文广播 · 抢占式概率覆盖 + 幂等去重】
# ==============================================================================

def _proc_update_context(spot_df, fund_rank_df=None,
                         enabled_strategies=None, today_ts=None,
                         round_id=None, buckets=None):
    """【上下文广播 · 第1层防护】抢占式概率覆盖 + round_id 幂等去重。

    覆盖内容（每轮必变，缓存类跨轮保留）：
        spot_df / enabled_strategies / today_ts / fund_rank_df（实时数据）
        buckets（分桶结果，可选，传入则同时设置 _BIND_BUCKETS）
        CACHE_STAT 清零 / LAST_ROUND_ID 记录（本轮统计重置）
    """
    global _PROC_GLOBAL_SPOT_DF, _PROC_GLOBAL_FUND_RANK_DF
    global _PROC_GLOBAL_ENABLED_STRATEGIES
    global _PROC_GLOBAL_TODAY_TS, _PROC_GLOBAL_LAST_ROUND_ID
    global _PROC_GLOBAL_CACHE_STAT
    global _BIND_BUCKETS

    if round_id is not None and _PROC_GLOBAL_LAST_ROUND_ID == round_id:
        return   # 同轮已完整赋值过，幂等跳过

    # 兜底：None → 默认策略列表
    if enabled_strategies is None:
        enabled_strategies = get_strategy_names()

    _PROC_GLOBAL_SPOT_DF = spot_df
    _PROC_GLOBAL_ENABLED_STRATEGIES = enabled_strategies
    _PROC_GLOBAL_TODAY_TS = today_ts
    _PROC_GLOBAL_FUND_RANK_DF = fund_rank_df
    if buckets is not None:
        _BIND_BUCKETS = buckets
    _PROC_GLOBAL_CACHE_STAT = [0, 0]

    # ⚠️ LAST_ROUND_ID 必须放在所有字段赋值的最后，作为「全部就绪」的 commit 标记
    if round_id is not None:
        _PROC_GLOBAL_LAST_ROUND_ID = round_id


def _ctx_force_update_and_report(wide_args):
    """【上下文广播 · 真·强保证】幂等 update + 回报本 worker 状态三元组。

    主进程侧对返回结果按 worker_id 去重 → 得到已覆盖集合。若 size==N 则全部通过。
    wide_args: 兼容多种格式
        (spot_df, enabled_strategies, today_ts, round_id)                              旧版 4tuple
        (spot_df, enabled_strategies, today_ts, round_id, buckets)                    5tuple（合并分桶广播）
        (spot_df, enabled_strategies, today_ts, round_id, buckets, fund_rank_df)      6tuple（含资金流排名）
        bytes = pickle.dumps(tuple)：主进程预先序列化，apply_async 只传 bytes（零开销 passthrough）
    """
    global _PROC_GLOBAL_WORKER_ID, _PROC_GLOBAL_SPOT_DF, _PROC_GLOBAL_ENABLED_STRATEGIES

    buckets = None
    fund_rank_df = None
    if isinstance(wide_args, bytes):
        import pickle as _pickle
        wide_args = _pickle.loads(wide_args)

    # payload 顺序：数据源 → 配置 → 锚点 → 分桶（与 _proc_update_context 签名对齐）
    if len(wide_args) >= 6:
        (spot_df, fund_rank_df, enabled_strategies, today_ts, round_id, buckets, *_) = wide_args
    elif len(wide_args) >= 5:
        (spot_df, fund_rank_df, enabled_strategies, today_ts, round_id, *_) = wide_args
    elif len(wide_args) >= 3:
        (spot_df, enabled_strategies, today_ts, *_) = wide_args   # 旧版 fallback
    else:
        (spot_df, enabled_strategies, today_ts, round_id, *_) = wide_args   # 旧版 fallback

    try:
        _proc_update_context(
            spot_df, fund_rank_df=fund_rank_df,
            enabled_strategies=enabled_strategies, today_ts=today_ts,
            round_id=round_id, buckets=buckets,
        )
    except Exception:
        pass

    wid = globals().get('_PROC_GLOBAL_WORKER_ID', -1)
    spot_ok = _PROC_GLOBAL_SPOT_DF is not None
    strat_ok = _PROC_GLOBAL_ENABLED_STRATEGIES is not None
    strat_n = 0
    if strat_ok:
        try:
            strat_n = len(_PROC_GLOBAL_ENABLED_STRATEGIES)
        except Exception:
            strat_n = -1
    return (wid, 1 if spot_ok else 0, 1 if strat_ok else 0, strat_n)


def _broadcast_ctx_and_verify(pool, processes, spot_df,
                              fund_rank_df=None,
                              enabled_strategies=None, today_ts=None,
                              round_id=None, buckets=None,
                              multiplier=30, max_retries=5, logger=None):
    """【上下文广播 · 主进程侧封装】幂等冗余派分 + collect + 补派（100% 强保证）。

    返回:
        True = 全部 N 个 worker 的 SPOT_DF/ENABLED_STRATEGIES 均已就绪
        异常 = RuntimeError（补派 N 轮仍有 worker 未覆盖）
    """
    if enabled_strategies is None:
        enabled_strategies = get_strategy_names()

    import pickle as _pickle
    # payload 顺序：数据源 → 配置 → 锚点 → 分桶（与 _proc_update_context / _ctx_force_update_and_report 对齐）
    payload = (spot_df, fund_rank_df, enabled_strategies, today_ts, round_id, buckets)
    payload_bytes = _pickle.dumps(payload)
    covered = {}
    last_missing_count = None

    for attempt in range(1, max_retries + 1):
        if attempt == 1:
            n_tasks = processes * multiplier
            sleep_ms = 0
        else:
            n_tasks = processes * max(2, multiplier // 2)
            sleep_ms = 30 * attempt
        if sleep_ms > 0:
            _time.sleep(sleep_ms / 1000.0)

        futs = [pool.apply_async(_ctx_force_update_and_report, args=(payload_bytes,))
                for _ in range(n_tasks)]
        for f in futs:
            try:
                (wid, s_ok, e_ok, n_s) = f.get(timeout=60)
            except Exception:
                continue
            if wid < 0:
                continue
            old = covered.get(wid, None)
            if old is None or (s_ok and e_ok) > (old[0] and old[1]):
                covered[wid] = (s_ok, e_ok, n_s)

        good = {w for w, (s, e, _) in covered.items() if s and e}
        missing = [w for w in range(processes) if w not in good]
        n_good = len(good)
        n_missing = len(missing)

        if logger is not None:
            stage_label = "主力分发" if attempt == 1 else f"补漏（未覆盖{last_missing_count if last_missing_count is not None else n_missing}个）"
            per_process = n_tasks // processes
            covered_ok = (n_missing == 0)
            log_fn = logger.debug if covered_ok else logger.warning
            log_fn(
                f"  [上下文广播 第{attempt}/{max_retries}轮 · {stage_label}] "
                f"每进程派{per_process}个冗余任务，共派{n_tasks}个任务；"
                f"已覆盖{n_good}/{processes}子进程"
                + (f"，缺子进程号：{missing[:10]}{'...' if n_missing>10 else ''}" if n_missing > 0 else " ✅ 全覆盖")
            )

        if n_missing == 0:
            return True
        if last_missing_count is not None and last_missing_count == n_missing and attempt >= 2:
            break
        last_missing_count = n_missing

    missing = [w for w in range(processes) if w not in
               {w for w, (s, e, _) in covered.items() if s and e}]
    raise RuntimeError(
        f"[ctx_broadcast FATAL] {max_retries} 轮补派后仍有 {len(missing)}/{processes} "
        f"worker 未正确收到上下文（缺 worker_id={missing}）。"
        f"Pool 进程可能已崩溃或 worker_id 两步走失败。"
    )


def _ctx_check_sentinel(_):
    """【上下文广播 · 第3层防护】最终 None 验收（铁律③的最后安全网）。"""
    global _PROC_GLOBAL_SPOT_DF, _PROC_GLOBAL_ENABLED_STRATEGIES
    if _PROC_GLOBAL_SPOT_DF is None or _PROC_GLOBAL_ENABLED_STRATEGIES is None:
        raise RuntimeError(
            f"[ctx_sentinel FATAL pid={os.getpid()}] "
            f"第2层强保证 update 派分后仍 SPOT_DF/ENABLED_STRATEGIES is None，"
            f"Pool 进程可能已崩溃。"
        )
    return True


# ==============================================================================
# 【缓存加载器 · P0 重构版】子进程内单股核心加载（IND_CACHE + mmap + NAME_CACHE）
# ==============================================================================

def _cached_load_and_compute_global(code, spot_df_arg=None):
    """【P0 重构版 · 子进程内 · 单股核心加载函数】
    每支股票调用 1 次：IND_CACHE 省 CPU + mmap 读省内存 + NAME_VALUE_CACHE 省解析。
    """
    from src.data.loader import load_stock_history, load_stock_fund_flow
    from src.data.tools import append_today_row

    spot_df = _PROC_GLOBAL_SPOT_DF
    fund_rank_df = _PROC_GLOBAL_FUND_RANK_DF

    _FLOW_DROP_COLS = ['close_price', 'price_change_pct']
    _FLOW_COLS = [
        'main_net_inflow_amount', 'main_net_inflow_pct',
        'huge_net_inflow_amount', 'huge_net_inflow_pct',
        'large_net_inflow_amount', 'large_net_inflow_pct',
        'medium_net_inflow_amount', 'medium_net_inflow_pct',
        'small_net_inflow_amount', 'small_net_inflow_pct',
    ]

    def _merge_fund_flow(df):
        flow_df = load_stock_fund_flow(code)
        if flow_df is None or flow_df.empty:
            for _c in _FLOW_COLS:
                df[_c] = 0.0
            return df
        flow_df = flow_df.drop(columns=[c for c in _FLOW_DROP_COLS if c in flow_df.columns],
                               errors='ignore')
        df = df.merge(flow_df, on='date', how='left')
        for _c in _FLOW_COLS:
            if _c in df.columns:
                df[_c] = df[_c].fillna(0.0)
            else:
                df[_c] = 0.0
        return df

    # ==========================
    # 0. 失败哨兵
    # ==========================
    if code in _PROC_GLOBAL_HIST_FAIL_SET:
        return None

    # ==========================
    # 辅助：一次性解析 name/value（优先 NAME_VALUE_CACHE → spot → Parquet 兜底）
    # ==========================
    def _get_name_value():
        cached = _PROC_GLOBAL_NAME_VALUE_CACHE.get(code)
        if cached is not None:
            return cached
        if spot_df is not None and code in spot_df.index:
            spot = spot_df.loc[code]
            nm = str(spot.get('stock_name', code))
            if not nm or nm == 'nan':
                nm = code
            pr = float(spot.get('circulating_market_cap', 0.0))
        else:
            nm, pr = code, 0.0
        _PROC_GLOBAL_NAME_VALUE_CACHE[code] = (nm, pr)
        return nm, pr

    # ==========================
    # 1. IND_CACHE：先查 CPU 密集产物的缓存
    # ==========================
    ind_cached = _PROC_GLOBAL_IND_CACHE.get(code)
    if ind_cached is False:
        return None
    if ind_cached is None:
        _PROC_GLOBAL_CACHE_STAT[1] += 1
        raw_df = load_stock_history(code)
        if raw_df is None or len(raw_df) < 100:
            _PROC_GLOBAL_HIST_FAIL_SET.add(code)
            _PROC_GLOBAL_IND_CACHE[code] = False
            return None
        raw_df = _merge_fund_flow(raw_df)
        nm, pr = _get_name_value()
        raw_df['stock_name'] = nm
        raw_df['stock_value'] = pr
        ind_cached = compute_indicators_realtime(raw_df, stock_code=code)
        _PROC_GLOBAL_IND_CACHE[code] = ind_cached
        _last_raw_df_for_append = raw_df
    else:
        _PROC_GLOBAL_CACHE_STAT[0] += 1
        raw_df = load_stock_history(code)
        if raw_df is None or len(raw_df) < 100:
            _PROC_GLOBAL_HIST_FAIL_SET.add(code)
            _PROC_GLOBAL_IND_CACHE[code] = False
            return None
        raw_df = _merge_fund_flow(raw_df)
        nm, pr = _get_name_value()
        raw_df['stock_name'] = nm
        raw_df['stock_value'] = pr
        _last_raw_df_for_append = raw_df

    # ================================================================
    # 2. append 今日行 + 全量重算指标（铁律①：OBV/MA/MACD 绝不增量）
    # ================================================================
    hist = _last_raw_df_for_append
    df_with_today = append_today_row(hist.copy(), code, spot_df, fund_rank_df)
    nm, pr = _get_name_value()
    df_with_today['stock_name'] = nm
    df_with_today['stock_value'] = pr
    return compute_indicators_realtime(df_with_today, stock_code=code)


# ==============================================================================
# 【等分切片硬绑定 · 执行函数】概率覆盖 + 幂等屏障 → 每个 worker 恰好一次
# ==============================================================================

def _bind_worker(round_id_and_dummy):
    """【等分切片 · 执行函数】apply_async × (N×30) 概率覆盖 + round_id 幂等屏障。

    原理（避免 pool.map 短任务调度不均坑）：
        ① 主进程发 N×30 个相同任务（参数是本轮 round_id）
        ② worker 抢到后：LAST_BIND_ROUND_ID == round_id → 空返回（幂等）
        ③ 否则标记已跑 → worker_id 取 buckets[worker_id] → 检测
        ④ 漏任一个 worker 的概率 ≈ (1-1/N)^(30N) ≈ e^-30 ≈ 1e-13
    """
    global _PROC_GLOBAL_LAST_BIND_ROUND_ID
    try:
        round_id, _ = round_id_and_dummy
    except Exception:
        round_id = round_id_and_dummy

    last_bind = globals().get('_PROC_GLOBAL_LAST_BIND_ROUND_ID', None)
    if last_bind == round_id:
        return [], [0, 0]

    worker_id = globals().get('_PROC_GLOBAL_WORKER_ID', -1)
    if worker_id < 0:
        return [], [0, 0]

    buckets = globals().get('_BIND_BUCKETS', None)
    if buckets is None or worker_id < 0 or worker_id >= len(buckets):
        return [], [0, 0]
    my_codes = buckets[worker_id]
    if not my_codes:
        _PROC_GLOBAL_LAST_BIND_ROUND_ID = round_id
        return [], [-1, -1]   # 哨兵标记「空桶已处理」

    _PROC_GLOBAL_LAST_BIND_ROUND_ID = round_id
    return _chunk_worker_global(my_codes)


def _chunk_worker_global(chunk_codes):
    """【子进程内 · 批量处理】一个 chunk 批量跑策略检测。"""
    spot_df = _PROC_GLOBAL_SPOT_DF
    enabled_strategies = _PROC_GLOBAL_ENABLED_STRATEGIES

    if spot_df is None or enabled_strategies is None:
        _proc_ctx_unupdated_warn_count = globals().get('_PROC_CTX_UNUPDATED_COUNT', 0)
        globals()['_PROC_CTX_UNUPDATED_COUNT'] = _proc_ctx_unupdated_warn_count + 1
        raise RuntimeError(
            f"[worker FATAL pid={os.getpid()}] chunk_worker 启动前未收到任何 "
            f"_proc_update_context 任务！当前 spot_df={spot_df is not None}, "
            f"enabled_strategies={enabled_strategies is not None}。"
        )

    local_results = []
    for code in chunk_codes:
        try:
            rows = choose_single_stock_action(
                code,
                spot_df,
                None,
                enabled_strategies,
            )
            if rows:
                local_results.extend(rows)
        except Exception as _e:
            print(f"[worker warn] code={code} skip: {_e}\n{_tb.format_exc(limit=2)}")
    return local_results, _PROC_GLOBAL_CACHE_STAT


# ==============================================================================
# 【单股检测】多进程 worker 的实际检测单元
# ==============================================================================

def choose_single_stock_action(
        stock_code,
        spot_df,
        shared_stocks,
        enabled_strategies=None,
):
    """【单股检测】多进程 worker 的实际检测单元。

    执行：数据加载 → 完整性校验 → 涨跌停精筛 → 策略逐一 detect_signal
    返回：list[[code, name, strategy, time_str], ...]，未命中返回 []
    """
    stock_rows = []

    # ---- 数据加载：OBV 等非增量指标必须全量重算（铁律①）----
    stock_data = _cached_load_and_compute_global(
        stock_code,
        spot_df
    )

    if stock_data is None:
        return stock_rows

    ind = get_indicator_namespace(stock_data)
    stock_value = ind.stock_value[1]
    stock_name = ind.stock_name[1]
    i = len(stock_data) - 1

    # ──────────────────────────────────────────────────────────────────────
    # 涨跌停前置过滤（和买入/卖出处用同一套标准，双保险不矛盾）
    # ──────────────────────────────────────────────────────────────────────
    current_price = ind.close_price[i]
    prev_close = ind.close_price[i - 1] if i >= 1 else current_price
    if is_at_limit_up(stock_code, current_price, prev_close):
        return stock_rows
    if is_at_limit_down(stock_code, current_price, prev_close):
        return stock_rows

    # ---- 各策略逐一检测 ----
    for strategy_name in enabled_strategies:
        try:
            trading_strategy_class = get_strategy_class(strategy_name)
            if trading_strategy_class is None:
                continue
            strategy_instance = trading_strategy_class()
            signal = strategy_instance.detect_signal(ind, i)
            if signal:
                stock_rows.append([
                    stock_code,
                    stock_name,
                    strategy_name,
                ])
        except Exception as _e:
            logger.warning(
                f"[策略异常跳过] 股票={stock_code}, 策略={strategy_name}, "
                f"错误={repr(_e)}\n{_tb.format_exc(limit=3)}"
            )

    if shared_stocks is not None and stock_rows:
        for row in stock_rows:
            shared_stocks.append(row)

    return stock_rows


# ==============================================================================
# 【主进程端 · 销毁常驻池】收盘后预计算前调用，避免 engine 31 进程 + precompute 31 进程叠加
# ==============================================================================
def destroy_resident_pool(graceful: bool = True) -> int:
    """【主进程端】销毁 engine 的常驻进程池，释放提交内存。

    今日崩溃根因：15:00 收盘后，engine 的 ~28-31 个常驻进程（虽空闲但每个占
    150-200MB 提交内存）仍存活，此时 precompute_all() 又 spawn 28-31 个新
    进程 → 瞬间 56-62 个 Python 进程 × 150MB ≈ 8-9GB 提交 → 页面文件/虚拟内存
    不足触发 numpy DLL 加载失败。

    调用时机：scheduler.py 中 precompute_all() 之前。

    返回：被销毁的进程数（0 表示本来就没有常驻池）。
    """
    global _RESIDENT_POOL, _RESIDENT_POOL_SIZE, _ROUND_ID_COUNTER
    killed_n = 0
    if _RESIDENT_POOL is not None:
        killed_n = _RESIDENT_POOL_SIZE
        try:
            if graceful:
                _RESIDENT_POOL.close()
            _RESIDENT_POOL.terminate()
            _RESIDENT_POOL.join()
        except Exception:
            pass
        _RESIDENT_POOL = None
        _RESIDENT_POOL_SIZE = 0
        _ROUND_ID_COUNTER = 0
        logger.info(f"♻️  engine 常驻进程池已销毁（释放 {killed_n} 个进程的提交内存）")
    return killed_n
