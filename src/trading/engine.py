"""实盘交易引擎核心：交易循环驱动 + 策略调度与信号判定。"""

# ---------- 标准库 ----------
import threading
import multiprocessing
import logging
import os as _os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.indicators.indicator_core import get_indicator_namespace
from src.utils.paths import (
    RUNTIME_ACCOUNT_DATA_CSV, RUNTIME_POSITION_DATA_CSV, RUNTIME_TRADE_LOG_CSV, RUNTIME_CHOSEN_STOCK_CSV,
)
from src.utils.storage import atomic_write_csv, read_csv_safe
from src.data.internal_contracts import CHOSEN_STOCK_SCHEMA, POSITION_SCHEMA
from src.utils.code_normalize import coerce_code
from src.indicators.indicator_pipeline import build_realtime_indicator_df
from src.strategies import get_strategy_class
from src.rules.stock_filters import filter_st_stocks, filter_mainboard_only
from src.rules.limit import (
    is_at_limit_up, is_at_limit_down, get_limit_pct_by_code,
)
from .position_manager import (
    execute_buy,
    execute_sell,
)
from .worker_pool import (
    # 高层 API
    get_or_create_pool, next_round_id,
    # worker_id 分配
    _proc_report_pid, _proc_assign_worker_id_staggered,
    # 上下文广播 + 屏障
    _broadcast_ctx_and_verify, _ctx_check_sentinel,
    # bind
    _bind_worker,
)

logger = logging.getLogger(__name__)


# ------------------------------------------------------------------------------
# 【Dash 监控共享变量】Dash 线程只读，choose_stock_action 写，detected_lock 原子保护
#   （必须留在 engine.py：trade_dashboard.py 是 `from src.trading.engine import detected_stocks`）
# ------------------------------------------------------------------------------
current_status = "程序尚未开始执行"
detected_stocks: List[list] = []          # 本轮完整命中行 list；检测中途不清空，Dash 无空窗期
detected_lock = threading.Lock()
last_detected_count = 0                   # 上一轮命中总数（监控增量变化用）


# ==============================================================================
# 【选股检测 · 前置过滤层】9 步向量化粗筛（合并自 selection_filter.py）
# ==============================================================================

# --- 过滤层开关 ---
FILTER_PRICE_ENABLED = True         # 价格区间 5~100 元（去仙股/超高价）
FILTER_AMOUNT_ENABLED = False       # 成交额 ≥3000万（流动性枯竭根本买不到）
FILTER_TURNOVER_ENABLED = False     # 换手率 0.5%~40%（去僵尸股/次新狂妖）
FILTER_MV_ENABLED = False           # 流通市值 50亿~1000亿（去退市风险/庄股/超大盘僵）

FILTER_CODE_PREFIX_MAINBOARD = True   # 仅保留主板（000/001/002/600/601/603/605），True=启用

# --- 多进程调参 ---
BIND_TASK_MULTIPLIER = 40             # 每进程 bind 阶段生成的任务数（排序等分不均时可调大）
PROC_POOL_HARD_CAP = 28                # 进程池硬上限（spawn 下每进程 ~100-200MB）
CPU_RESERVE_CORES = 4                  # 留给 OS / Dash / 通达信 UI 的核数
CHUNKSIZE_FACTOR = 4                   # chunksize = 股票数 / (进程数 × 此值)
CHUNKSIZE_MAX = 100                    # 单次 pool.map 任务上限


def apply_pre_filter_funnel(spot_df: pd.DataFrame, stock_pool_config: Any = '全市场',
                            extra_stocks: Optional[List[str]] = None) -> Tuple[List[str], List[str]]:
    """【前置过滤漏斗 · 9 步向量化粗筛】choose_stock_action 专用。

    性能：主进程内存内纯列标量比较，9 步合计 <50ms（全量 A 股 + 白名单内连接）。
    注意：这是「粗筛」，choose_single_stock_action 内部还有「精筛」+ buy/sell 下单前再做一次，三重保险。

    参数:
        spot_df: 原始全量实时行情快照（scheduler 层不做任何过滤，直接传入）
        stock_pool_config: 股票池配置，'全市场' / '人气榜前100' / str(板块名) / list(自定义代码)
        extra_stocks: 在股票池解析结果基础上额外追加的股票代码列表（可为 None/空列表）

    返回:
        (stock_code_list, funnel_log_lines)
        - stock_code_list: 去重后的股票代码列表（用于进程池检测）
        - funnel_log_lines: 每一步的人类可读日志行
        注：before_count = len(spot_df)、after_count = len(stock_code_list) 调用方自算。
    """
    funnel_lines: List[str] = []

    if spot_df is None or len(spot_df) == 0:
        funnel_lines.append("  [SKIP] 输入 df 为空")
        return [], funnel_lines

    before_count = len(spot_df)
    spot = spot_df.copy()   # 写时复制，绝不修改调用方传入的原始 df
    cur_count = before_count

    has_pct = 'price_change_pct' in spot.columns
    has_name = 'stock_name' in spot.columns
    has_amount = 'trade_amount' in spot.columns
    has_price = 'last_price' in spot.columns
    has_turnover = 'turnover_rate' in spot.columns
    has_mv = 'circulating_market_cap' in spot.columns
    has_code = 'stock_code' in spot.columns

    def _step(step_no: int, label: str, removed: int, new_total: int, skip_reason: Optional[str] = None):
        """统一追加日志行，格式："  [N] 标签名：A → B（剔除 X 只）" 或 "  [N] 标签名：已跳过（原因）" """
        if skip_reason is not None:
            funnel_lines.append(f"  [{step_no}] {label}：已跳过（{skip_reason}）")
        else:
            funnel_lines.append(f"  [{step_no}] {label}：{cur_count if removed>=0 else 'N/A'} → {new_total}（剔除 {removed} 只）")

    # ===== Step 1：股票池白名单过滤（非 '全市场' 模式才执行）=====
    if stock_pool_config != '全市场' and has_code:
        from src.trading.pool_resolver import resolve_stock_pool
        whitelist = resolve_stock_pool(stock_pool_config, spot_df)
        if whitelist:
            before_s1 = len(spot)
            spot = spot[spot['stock_code'].apply(coerce_code).isin(set(whitelist))].copy()
            removed_s1 = before_s1 - len(spot)
            funnel_lines.append(f"  [1] 股票池白名单({stock_pool_config})：{before_s1} → {len(spot)}（剔除 {removed_s1} 只）")
            cur_count = len(spot)
        else:
            funnel_lines.append(f"  [1] 股票池白名单({stock_pool_config})：解析为空 → 本轮选股池清空（不会买入股票池外的票）")
            spot = spot.iloc[0:0].copy()
            cur_count = 0
    elif stock_pool_config != '全市场' and not has_code:
        funnel_lines.append(f"  [1] 股票池白名单({stock_pool_config})：已跳过（列「stock_code」缺失）")

    # ===== Step 2：名称 ST/*ST/PT/退（退市风险，策略完全不碰）=====
    if has_name:
        before_count = len(spot)
        spot = filter_st_stocks(spot)
        removed = before_count - len(spot)
        new_count = len(spot)
        _step(2, "名称(ST/PT/退)", removed, new_count)
        cur_count = new_count
    else:
        _step(2, "名称(ST/PT/退)", -1, -1, "列「stock_name」缺失")

    # ===== Step 3：代码前缀（仅保留主板，排除 1/3/4/688/8/9 开头）=====
    if FILTER_CODE_PREFIX_MAINBOARD and has_code:
        before_count = len(spot)
        spot = filter_mainboard_only(spot)
        removed = before_count - len(spot)
        new_count = len(spot)
        _step(3, "代码前缀(仅主板)", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_CODE_PREFIX_MAINBOARD else "列「stock_code」缺失"
        _step(3, "代码前缀(仅主板)", -1, -1, status)

    # ===== Step 4：接近涨跌停（0.5% 容差，与 is_at_limit_up/down 规则一致）=====
    if has_pct and has_code:
        codes = spot['stock_code'].astype(str)
        limit_pct = pd.to_numeric(codes.map(get_limit_pct_by_code), errors='coerce')
        pct = pd.to_numeric(spot['price_change_pct'], errors='coerce').fillna(0.0) / 100.0
        up_thresh = (limit_pct - 0.005) * 100   # 转回和 spot 一致的「百分点」单位
        down_thresh = (-limit_pct + 0.005) * 100
        mask_not_limit = (pct * 100 < up_thresh) & (pct * 100 > down_thresh)
        removed = int((~mask_not_limit).sum())
        spot = spot.loc[mask_not_limit]
        new_count = len(spot)
        _step(4, "接近涨跌停", removed, new_count)
        cur_count = new_count
    else:
        _step(4, "接近涨跌停", -1, -1, "列缺失")

    # ===== Step 5：价格区间（5~100 元，去仙股/超高价）=====
    if FILTER_PRICE_ENABLED and has_price:
        price = pd.to_numeric(spot['last_price'], errors='coerce')
        mask_price = (price >= 5) & (price <= 100)
        removed = int((~mask_price).sum())
        spot = spot.loc[mask_price]
        new_count = len(spot)
        _step(5, "价格区间 5~100", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_PRICE_ENABLED else "列「last_price」缺失"
        _step(5, "价格区间 5~100", -1, -1, status)

    # ===== Step 6：成交额（≥3000万，流动性枯竭根本买不到）=====
    if FILTER_AMOUNT_ENABLED and has_amount:
        amount = pd.to_numeric(spot['trade_amount'], errors='coerce').fillna(0.0)
        mask_amount = amount >= 3e7
        removed = int((~mask_amount).sum())
        spot = spot.loc[mask_amount]
        new_count = len(spot)
        _step(6, "成交额≥3000万", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_AMOUNT_ENABLED else "列「trade_amount」缺失"
        _step(6, "成交额≥3000万", -1, -1, status)

    # ===== Step 7：换手率（0.5%~40%，去僵尸股/次新狂妖）=====
    if FILTER_TURNOVER_ENABLED and has_turnover:
        turnover = pd.to_numeric(spot['turnover_rate'], errors='coerce').fillna(0.0)
        mask_turnover = (turnover >= 0.5) & (turnover <= 40.0)
        removed = int((~mask_turnover).sum())
        spot = spot.loc[mask_turnover]
        new_count = len(spot)
        _step(7, "换手率 0.5~40%", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_TURNOVER_ENABLED else "列「turnover_rate」缺失"
        _step(7, "换手率 0.5~40%", -1, -1, status)

    # ===== Step 8：流通市值（50亿~1000亿，去退市风险/庄股/超大盘僵）=====
    if FILTER_MV_ENABLED and has_mv:
        mv = pd.to_numeric(spot['circulating_market_cap'], errors='coerce').fillna(0.0)
        mask_mv = (mv >= 5e9) & (mv <= 1e12)
        removed = int((~mask_mv).sum())
        spot = spot.loc[mask_mv]
        new_count = len(spot)
        _step(8, "流通市值 50亿~1000亿", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_MV_ENABLED else "列「circulating_market_cap」缺失"
        _step(8, "流通市值 50亿~1000亿", -1, -1, status)

    # ===== Step 9：代码去重（保留原顺序）=====
    if has_code:
        raw_list = spot['stock_code'].tolist()
        deduplicated = list(dict.fromkeys(raw_list))
        dup_removed = len(raw_list) - len(deduplicated)
        if dup_removed > 0:
            funnel_lines.append(f"  [9] 代码去重：{cur_count} → {len(deduplicated)}（剔除重复 {dup_removed} 只）")
            cur_count = len(deduplicated)
        else:
            funnel_lines.append(f"  [9] 代码去重：{cur_count}（无重复）")
    else:
        funnel_lines.append(f"  [9] 代码去重：已跳过（列「stock_code」缺失）")
        deduplicated = []

    # ===== Step 10：extra_stocks 追加（在股票池过滤结果基础上强制追加指定代码）=====
    extra_normalized = []
    if extra_stocks:
        for c in extra_stocks:
            try:
                n = coerce_code(c)
                if n:
                    extra_normalized.append(n)
            except Exception:
                pass
        if extra_normalized:
            before_s10 = len(deduplicated)
            merged = deduplicated[:]
            for n in extra_normalized:
                if n not in merged:
                    merged.append(n)
            added = len(merged) - before_s10
            if added > 0:
                funnel_lines.append(f"  [10] extra_stocks 追加：{before_s10} → {len(merged)}（追加 {added} 只: {extra_normalized}）")
            else:
                funnel_lines.append(f"  [10] extra_stocks 追加：{before_s10}（全部已在池中，无新增）")
            deduplicated = merged

    return deduplicated, funnel_lines


# ==============================================================================
# 【选股检测 · 主入口】choose_stock_action（scheduler 每 30s 调用）
# ==============================================================================
# 完整 7 步流程（Step0=apply_pre_filter_funnel，Step1~6=本函数串线，真正计算=worker_pool）：
#   Step0  apply_pre_filter_funnel  9步粗筛（原始行数→~2500）
#   Step1  确定 processes / chunksize / today_ts / round_id
#   Step2  常驻进程池 lazy 初始化 + 两步走分配永久 worker_id
#   Step3  上下文广播 + 哨兵屏障（铁律③：update→chunk 之间必须阻塞验证）
#          · 3a: _broadcast_ctx_and_verify 冗余派分+补派 100% 覆盖
#          · 3b: pool.map(_ctx_check_sentinel) 极端崩溃兜底 FATAL
#   Step4  sorted 等分切桶 + apply_async×(N×30) 冗余 bind 硬绑定
#   Step5  收集 chunk 返回 → 锁保护原子覆盖 detected_stocks（Dash无空窗）
#   Step6  写 CSV + 缓存统计 + 分段耗时 + 各策略命中统计
# ==============================================================================
def choose_stock_action(spot_df, fund_rank_df=None,
                        enabled_strategies=None, stock_pool_config='全市场',
                        extra_stocks: Optional[List[str]] = None,
                        stock_overrides=None):
    """【选股检测 · 实盘入口】scheduler 每 30 秒调用一次。

    参数:
        spot_df: 实时行情快照（全市场 N 支 × 价格/量/换手率/PE 等列）
        fund_rank_df: 全市场资金流排名截面（今日实时，可选）
        enabled_strategies: 启用的策略名称列表；None 表示使用默认 ENABLED_STRATEGIES
        stock_pool_config: 股票池配置，'全市场' / '人气榜前100' / str(板块名) / list(自定义代码)
        extra_stocks: 在股票池解析结果基础上额外追加的股票代码列表
        stock_overrides: List[StockOverride]，per-stock 精细覆盖；含 strategies 白名单

    返回:
        pd.DataFrame[['股票代码','股票名称','策略名称']] —— 本轮命中信号（已按 override.strategies 过滤）
    """
    t0_total = time.time()
    global detected_stocks, last_detected_count

    if not enabled_strategies:
        logger.warning("📋 enabled_strategies 为空或 None，未启用任何策略，选股将跳过全局检测")

    logger.info("🔍 股票交易方案检测分类程序，开始执行")
    logger.info(f"📋 启用策略: {enabled_strategies}")

    # ==========================================================================
    # Step 0：前置批量 spot 过滤（详见 limit.py · 9 步向量化粗筛）
    # ==========================================================================
    stock_code_list, funnel_lines = apply_pre_filter_funnel(
        spot_df, stock_pool_config=stock_pool_config, extra_stocks=extra_stocks
    )
    before_count = len(spot_df)
    after_count = len(stock_code_list)
    t_filter_done = time.time()
    reduce_pct = (1 - after_count / before_count) * 100 if before_count > 0 else 0.0
    logger.info(
        f"前置过滤: {before_count} → {after_count} 只"
        f"（剔除 {before_count - after_count} 只，减少 {reduce_pct:.1f}%），"
        f"耗时 {t_filter_done - t0_total:.2f}s"
    )

    # ==========================================================================
    # Step 1：环境准备 —— 进程数 / chunksize / today_ts / round_id
    # ==========================================================================
    cpu_count = multiprocessing.cpu_count()
    _env_procs = _os.environ.get('STOCK_PROC_POOL_SIZE', '').strip()
    if _env_procs.isdigit():
        processes = max(1, min(int(_env_procs), cpu_count))
    else:
        # Windows spawn 下每个子进程 ~100-200MB 提交内存（pandas/numpy DLL + pywinauto/Dash）
        # 32 核机器默认 31 个 → 单池本身安全（今日实盘已跑通 1 小时无崩）
        # 真正的崩溃点是【engine 常驻池 31 + precompute 临时池 31 = 62 叠加】，已在
        # scheduler.py 收盘回调前 destroy_resident_pool() 解决，此处可大胆拉满。
        # 留 CPU_RESERVE_CORES 核给 OS/Dash 前端响应 + pywinauto 通达信 UI 操作，避免 UI 卡顿点失败。
        processes = max(1, min(cpu_count - CPU_RESERVE_CORES, PROC_POOL_HARD_CAP))

    from multiprocessing import get_context
    ctx = get_context('spawn')

    total = len(stock_code_list)
    chunksize = max(1, min(CHUNKSIZE_MAX, total // max(1, processes * CHUNKSIZE_FACTOR)))

    # today_ts：优先从 spot_df 实际日期列取（防跨午夜 23:59→00:00 漂移）
    _today_ts = None
    for _cn in ('日期', 'date', '交易日期'):
        if _cn in spot_df.columns:
            try:
                s = pd.to_datetime(spot_df[_cn], errors='coerce').dropna()
                if len(s) > 0:
                    _today_ts = pd.Timestamp(s.iloc[-1]).normalize()
                    break
            except Exception:
                pass
    if _today_ts is None:
        _today_ts = pd.Timestamp.now().normalize()

    # round_id：本轮唯一标识（全局递增计数器，避免 ABA 碰撞）
    _round_id = (int(_today_ts.timestamp()), next_round_id(),
                 len(stock_code_list), int(time.time() * 1000))

    num_batches = max(1, (total + chunksize - 1) // chunksize)

    # ==========================================================================
    # Step 2：常驻进程池 lazy 初始化 + 两步走分配 worker_id（首轮 only）
    # ==========================================================================
    pool, first_init = get_or_create_pool(ctx, processes)

    if first_init:
        logger.info(f"  🛠  首次池初始化：执行两步 worker_id 分配，确保 {processes} 个 worker 各得其号...")
        reported_pids: List[int] = []
        for attempt in range(1, 8):
            extra = processes - len(set(reported_pids))
            if extra <= 0:
                break
            n_tasks = processes * 5
            tasks = [(i, processes) for i in range(n_tasks)]
            batch = list(pool.map(_proc_report_pid, tasks, chunksize=1))
            seen = set(reported_pids)
            for p in batch:
                if len(reported_pids) >= processes:
                    break
                if p not in seen:
                    reported_pids.append(p)
                    seen.add(p)
            if len(set(reported_pids)) < processes:
                logger.warning(f"  ⚠️  worker_id 报告第{attempt}轮：唯一 PID {len(set(reported_pids))}/{processes} 不足，稍后重试...")
                time.sleep(0.05)
        reported_pids = reported_pids[:processes]
        if len(reported_pids) < processes:
            raise RuntimeError(
                f"[FATAL worker_id] 7 轮重试后仍只收到 {len(reported_pids)} 个唯一 PID，"
                f"池可能初始化失败。报告: {reported_pids}"
            )
        assert len(reported_pids) == processes
        pid_to_worker_id = {pid: wid for wid, pid in enumerate(reported_pids)}
        assign_tasks = [(pid_to_worker_id, i) for i in range(processes * 5)]
        assigned_ids = list(pool.map(_proc_assign_worker_id_staggered, assign_tasks, chunksize=1))
        assigned_set = set(x for x in assigned_ids if x >= 0)
        expected_set = set(range(processes))
        if assigned_set != expected_set:
            raise RuntimeError(
                f"[FATAL worker_id] 分配失败！期望 {sorted(expected_set)}, 实际 {sorted(assigned_set)}, "
                f"报告pids={reported_pids}, mapping={pid_to_worker_id}"
            )
        logger.info(f"  ✅ worker_id 分配通过：{len(assigned_set)} 个 worker = {sorted(assigned_set)}（无重复无缺号）")

    logger.debug(
        f"进程池: {processes} 进程{' [首次初始化]' if first_init else ' [常驻复用]'}, "
        f"股票 {total} 只, chunksize={chunksize}, 任务批次≈ {num_batches} 次IPC, "
        f"启用: 精简指标计算 + Parquet历史跨轮缓存 + 常驻进程零冷启动 + 排序等分切片↔进程硬绑定"
    )
    t_pool_start = time.time()

    # ==========================================================================
    # Step 3：上下文广播 + 分桶合并 + 哨兵屏障（铁律③：update → chunk 之间必有阻塞屏障）
    #   · 3a: 预先 sorted 等分 buckets → 合并进 ctx payload（省掉独立 pool.map 轮次）
    #   · 3b: _broadcast_ctx_and_verify 冗余派分 + 补派 100% 覆盖所有 worker
    #   · 3c: pool.map 哨兵兜底，极端崩溃直接抛 FATAL
    # ==========================================================================
    sorted_codes = sorted(stock_code_list)
    total_codes = len(sorted_codes)
    if total_codes == 0:
        buckets = [[] for _ in range(processes)]
    else:
        per_chunk = (total_codes + processes - 1) // processes
        buckets = [
            sorted_codes[i * per_chunk : (i + 1) * per_chunk]
            for i in range(processes)
        ]

    _broadcast_ctx_and_verify(
        pool, processes,
        spot_df, fund_rank_df=fund_rank_df,
        enabled_strategies=enabled_strategies, today_ts=_today_ts,
        round_id=_round_id,
        buckets=buckets,
        multiplier=30,
        max_retries=5,
        logger=logger,
    )
    _ = list(pool.map(_ctx_check_sentinel, range(processes), chunksize=1))   # Step 3c：哨兵

    # ==========================================================================
    # Step 4：apply_async × N×40 概率覆盖 → 等分切片硬绑定 → 真正开始策略检测
    #         buckets 已在 Step 3 合并广播，此处直接进入 bind
    # ==========================================================================

    n_bind_tasks = processes * BIND_TASK_MULTIPLIER
    bind_futures = [
        pool.apply_async(_bind_worker, args=((_round_id, i),))
        for i in range(n_bind_tasks)
    ]
    task_results_raw = [f.get() for f in bind_futures]
    tasks = []
    for chunk_rows, cache_stat in task_results_raw:
        has_rows = chunk_rows is not None and len(chunk_rows) > 0
        has_cache = cache_stat is not None and (cache_stat[0] > 0 or cache_stat[1] > 0)
        is_empty_bucket = cache_stat is not None and cache_stat[0] == -1 and cache_stat[1] == -1
        if has_rows or has_cache or is_empty_bucket:
            if is_empty_bucket:
                tasks.append(([], None))
            else:
                tasks.append((chunk_rows, cache_stat))
    n_effective = len(tasks)
    if n_effective != processes:
        logger.warning(
            f"  ⚠️  bind 有效结果 {n_effective} ≠ 进程数 {processes}，"
            f"BIND_TASK_MULTIPLIER={BIND_TASK_MULTIPLIER} 可能不足，"
            f"建议调大到 40+。本轮可能漏处理 {processes - n_effective} 个桶。"
        )

    # ==========================================================================
    # Step 5：收集 chunk 返回值 → 锁保护原子覆盖 detected_stocks
    # ==========================================================================
    all_detected_rows = []
    total_hit = 0
    total_miss = 0
    for chunk_rows, cache_stat in tasks:
        if chunk_rows:
            all_detected_rows.extend(chunk_rows)
        if cache_stat:
            total_hit += cache_stat[0]
            total_miss += cache_stat[1]
    t_pool_done = time.time()

    with detected_lock:
        detected_stocks = list(all_detected_rows)
        last_detected_count = len(detected_stocks)

    # ==========================================================================
    # Step 5.5：stock_overrides 策略白名单过滤
    #   对被 override 的股票，如果指定了 strategies 白名单，非白名单策略发出的信号直接丢弃
    # ==========================================================================
    override_strategy_whitelist: Dict[str, Optional[set]] = {}
    if stock_overrides:
        for ov in stock_overrides:
            code = coerce_code(ov.stock_code)
            if code:
                override_strategy_whitelist[code] = (
                    set(ov.strategies) if ov.strategies else None
                )

    if override_strategy_whitelist:
        before_filter = len(detected_stocks)
        filtered = []
        dropped_whitelist = 0
        for row in detected_stocks:
            stock_code = coerce_code(row[0])
            strategy_name = row[2]
            whitelist = override_strategy_whitelist.get(stock_code)
            if whitelist is not None and strategy_name not in whitelist:
                dropped_whitelist += 1
                continue
            filtered.append(row)
        if dropped_whitelist > 0:
            logger.info(
                f"🎯 stock_overrides 策略白名单过滤：{before_filter} → {len(filtered)} "
                f"（丢弃 {dropped_whitelist} 条不在白名单内的信号）"
            )
        detected_stocks = filtered

    # ==========================================================================
    # Step 5.8：override 增量检测
    #   对 stock_overrides 里每只股票的白名单策略，单独跑 detect_signal
    #   这些策略可能根本不在 enabled_strategies 里（全局没跑），所以在这里补一次
    #   只跑这一只股票 × 指定策略，完全不影响其他股票
    # ==========================================================================
    if stock_overrides:
        global_set = set(enabled_strategies or [])
        extra_rows = []
        for ov in stock_overrides:
            if not ov.strategies:
                continue
            code = coerce_code(ov.stock_code)
            if not code:
                continue
            extra_strategies = [s for s in ov.strategies if s not in global_set]
            if not extra_strategies:
                continue
            stock_data = build_realtime_indicator_df(code, spot_df, fund_rank_df)
            if stock_data is None or len(stock_data) == 0:
                logger.warning(f"📥 override 增量检测：{code} 行情数据构建失败，跳过")
                continue
            try:
                stock_name = str(stock_data.get('股票名称', ['']).iloc[-1]) if '股票名称' in stock_data.columns else ''
            except Exception:
                stock_name = ''
            i = len(stock_data) - 1
            for strat_name in extra_strategies:
                cls = get_strategy_class(strat_name)
                if cls is None:
                    logger.warning(f"📥 override 增量检测：策略 [{strat_name}] 未注册，跳过")
                    continue
                inst = cls()
                try:
                    signal = inst.detect_signal(stock_data, i)
                except Exception as _e:
                    logger.warning(f"📥 override 增量检测：{code}×{strat_name} detect_signal 异常: {_e}")
                    continue
                if signal:
                    extra_rows.append([code, stock_name, strat_name])
        if extra_rows:
            detected_stocks.extend(extra_rows)
            logger.info(
                f"🧩 override 增量检测：追加 {len(extra_rows)} 条信号 "
                f"（{len(stock_overrides)} 只 override 股票，额外 {len(extra_rows)} 个策略-股票组合）"
            )

    # ==========================================================================
    # Step 6：写 CSV → 缓存命中率统计 → 分段耗时 → 各策略命中统计
    # ==========================================================================
    chosen_df = pd.DataFrame(detected_stocks, columns=['股票代码', '股票名称', '策略名称'])
    chosen_df = chosen_df.sort_values(by=['股票代码', '策略名称']).reset_index(drop=True)
    assert set(chosen_df.columns) == set(CHOSEN_STOCK_SCHEMA), f"RUNTIME_CHOSEN_STOCK_CSV 列不匹配: 缺少 {set(CHOSEN_STOCK_SCHEMA) - set(chosen_df.columns)}, 多余 {set(chosen_df.columns) - set(CHOSEN_STOCK_SCHEMA)}"
    atomic_write_csv(chosen_df, RUNTIME_CHOSEN_STOCK_CSV)
    t_write_done = time.time()

    cache_total = total_hit + total_miss
    if cache_total > 0 and total_miss > 0:
        logger.warning(
            f"进程池私有缓存: hit={total_hit}, miss={total_miss}, "
            f"命中率={total_hit/cache_total*100:.1f}%"
        )
    logger.info(
        f"⏱  分段耗时：前置过滤 {t_filter_done - t0_total:.2f}s | "
        f"进程池检测 {t_pool_done - t_pool_start:.2f}s | "
        f"合并写CSV {t_write_done - t_pool_done:.2f}s | "
        f"**总计 {t_write_done - t0_total:.2f}s**"
    )

    # 检测到的股票清单（按策略分组，一眼扫完，包含总览 + 明细）
    if len(chosen_df) > 0 and '策略名称' in chosen_df.columns:
        counts = chosen_df['策略名称'].value_counts().to_dict()
    else:
        counts = {name: 0 for name in (enabled_strategies or [])}

    total = sum(counts.values())
    logger.info("=" * 70)
    logger.info(f"📋 检测到的股票清单（按策略分组，共 {total} 只）")
    logger.info("=" * 70)
    for strat_name in counts:
        strat_df = chosen_df[chosen_df['策略名称'] == strat_name]
        n = len(strat_df)
        if n == 0:
            logger.info(f"  {strat_name}: 0只")
        else:
            stock_list = " | ".join(
                f"{r.股票代码} {r.股票名称}"
                for r in strat_df.itertuples(index=False)
            )
            logger.info(f"  {strat_name}: {n}只")
            logger.info(f"    {stock_list}")
    logger.info("=" * 70)

    return chosen_df


# ==============================================================================
# 【自动买入 · 核心逻辑】buy_stock_action
# ==============================================================================
# 流程：读选股CSV → 逐支重算指标（基于下单时刻最新行情）
#       → 二次策略确认（detect_signal + should_buy）
#       → 涨跌停精筛 → 执行买入（通达信UI + 持仓CSV原子更新 + 交易日志）
# ==============================================================================
def buy_stock_action(spot_df, fund_rank_df=None, stock_overrides=None):
    """【买入执行】读取选股结果 → 逐支复核 → 满足条件则执行买入。

    stock_overrides: List[StockOverride]，per-stock 精细覆盖。
                     当前股票在 override 表里 → accounts/buy_ratio 取 override 值；
                     否则正常取策略类默认值（allowed_accounts / default_buy_ratio）。
    """
    t0 = time.time()
    logger.info("📈 股票交易自动买入程序，开始执行")

    override_lookup: Dict[str, Any] = {}
    if stock_overrides:
        for ov in stock_overrides:
            code = coerce_code(ov.stock_code)
            if code:
                override_lookup[code] = ov

    chosen_stock_df = read_csv_safe(RUNTIME_CHOSEN_STOCK_CSV, dtype=CHOSEN_STOCK_SCHEMA)
    success_count = 0
    should_buy_reject_count = 0
    limit_up_skip_count = 0
    data_fail_count = 0
    class_missing_count = 0
    detect_signal_drop_count = 0
    executor_guard_skip_count = 0

    for row in chosen_stock_df.itertuples(index=False):
        stock_code = coerce_code(row.股票代码)
        stock_name = row.股票名称
        strategy_name = row.策略名称

        # 基于下单时刻的最新行情 重算指标（铁律①：OBV 全量重算）
        stock_data = build_realtime_indicator_df(stock_code, spot_df, fund_rank_df)
        if stock_data is None:
            data_fail_count += 1
            logger.warning(
                f"[{stock_code} {stock_name}] 策略[{strategy_name}]日线命中，但暂不买入: 实时行情加载失败"
            )
            continue

        ind = get_indicator_namespace(stock_data)
        stock_value = ind.stock_value[1]
        stock_name = ind.stock_name[1]
        i = len(stock_data) - 1

        current_time = datetime.now()

        account_types = []
        buy_signal = False
        buy_price = ind.close_price[i]
        buy_reason = f"符合策略:{strategy_name}"
        buy_ratio = "1/1"
        position_days = 0
        today_buy_status = 1
        today_sell_status = 0
        today_add_position_status = 0
        expect_sell_price = buy_price

        # 策略二次确认：先 detect_signal → 再 should_buy
        trading_strategy_class = get_strategy_class(strategy_name)
        if trading_strategy_class is None:
            class_missing_count += 1
            logger.warning(
                f"[{stock_code} {stock_name}] 策略[{strategy_name}]日线命中，但暂不买入: 策略类未找到"
            )
            continue
        strategy_instance = trading_strategy_class()
        signal = strategy_instance.detect_signal(ind, i)
        if not signal:
            detect_signal_drop_count += 1
            logger.info(
                f"[{stock_code} {stock_name}] 策略[{strategy_name}]日线命中，但暂不买入: 二次检测信号不匹配"
            )
            continue
        if signal:
            flag, reason = strategy_instance.should_buy(ind, i, signal, current_time)
            if flag:
                base_accounts = list(getattr(trading_strategy_class, 'allowed_accounts', []))
                base_buy_ratio = getattr(trading_strategy_class, 'default_buy_ratio', '1/1')

                ov = override_lookup.get(stock_code)
                if ov is not None:
                    account_types = list(ov.accounts) if ov.accounts else base_accounts
                    buy_ratio = ov.buy_ratio or base_buy_ratio
                    if ov.accounts:
                        logger.info(f"🔄 [{strategy_name}] {stock_name}({stock_code}) 账户覆盖：{base_accounts} → {account_types}")
                    if ov.buy_ratio:
                        logger.info(f"🔄 [{strategy_name}] {stock_name}({stock_code}) 仓位覆盖：{base_buy_ratio} → {buy_ratio}")
                else:
                    account_types = base_accounts
                    buy_ratio = base_buy_ratio
                buy_signal = True
                buy_reason = reason
            else:
                should_buy_reject_count += 1
                if reason:
                    logger.info(
                        f"[{stock_code} {stock_name}] 策略[{strategy_name}]日线命中，但暂不买入: {reason}"
                    )

        if buy_signal:
            # 【实盘硬规则】忽略策略建议的目标价（detect_signal 返回的 buy_price），
            # 强制用下单时刻的收盘价作为实际成交价，确保市价单能成交
            buy_price = ind.close_price[i]

            # 涨跌停精筛（双保险：选股检测是粗筛，下单时再做一次）
            prev_close = ind.close_price[i - 1] if i >= 1 else buy_price
            if is_at_limit_up(stock_code, buy_price, prev_close):
                limit_up_skip_count += 1
                limit_pct_disp = f"{get_limit_pct_by_code(stock_code) * 100:.0f}%"
                change_disp = f"{(buy_price / prev_close - 1) * 100:.2f}%" if prev_close > 0 else "N/A"
                logger.warning(
                    f"跳过买入：[{stock_code} {stock_name}] 已接近{limit_pct_disp}涨停（当前涨幅{change_disp}），"
                    f"涨停板买单基本成交无望，避免记录假持仓/假扣钱。"
                )
                continue

            actual_bought = execute_buy(
                stock_code, stock_name, strategy_name, account_types,
                buy_price, buy_reason, buy_ratio, position_days,
                today_buy_status, today_sell_status, today_add_position_status, expect_sell_price
            )
            if actual_bought:
                success_count += 1
            else:
                executor_guard_skip_count += 1

    t1 = time.time()
    total_checked = len(chosen_stock_df)
    total_rejected = data_fail_count + class_missing_count + detect_signal_drop_count + should_buy_reject_count + limit_up_skip_count + executor_guard_skip_count
    logger.info(
        f"📈 股票交易自动买入程序，执行完毕，"
        f"处理 {total_checked} 只，"
        f"执行买入 {success_count} 只，"
        f"实时行情加载失败 {data_fail_count} 只，"
        f"策略类未找到 {class_missing_count} 只，"
        f"二次检测信号不匹配 {detect_signal_drop_count} 只，"
        f"买入条件未满足 {should_buy_reject_count} 只，"
        f"涨停跳过 {limit_up_skip_count} 只，"
        f"引擎层约束跳过 {executor_guard_skip_count} 只，"
        f"耗时 {t1-t0:.2f}s"
    )


# ==============================================================================
# 【自动卖出 · 核心逻辑】sell_stock_action
# ==============================================================================
# 流程：读持仓CSV → T+1/重复卖出过滤 → 逐支重算指标
#       → 二级卖出判定（按执行顺序）→ 跌停精筛 → 执行卖出
#
# 二级卖出判定（引擎层强制，禁止策略绕过）：
#   ① 一字板不卖（最高优先级）→ 全天封死的一字板涨停（P高==P低且触及涨停幅度），
#      拒绝一切卖出，包括化境卖出
#   ② 化境卖出（30分钟K线）→ KDJ J<K 且 LWR L1>L2
#
# 已禁用的卖出规则：
#   · 自动止盈（双边界）→ 用户要求暂时禁用，会造成意外的主动卖出
#     原逻辑：左边界(P买×手续费补偿乘数) ≤ P实 < 右边界(P高×0.98回调2%)
#
# 账户手续费补偿最低卖价乘数（自动止盈左边界解释，已禁用保留常量）：
#   卖价不能低于 P买×X%，否则扣完佣金(最低5元双边)+印花税0.1%+过户费后会反亏。
#   小资金账户手续费占比极高，需要更高的乘数门槛。
# ==============================================================================
ACCOUNT_FEE_COMPENSATION_MULTIPLIER = {
    # 南京证券账户A：P买×1.01扣完手续费必亏，必须×1.02才不亏
    "南京证券账户A": 1.02,
    # 信达证券账户B：P买×1.01可覆盖手续费
    "信达证券账户B": 1.01,
    # 信达证券账户A：P买×1.01可覆盖手续费
    "信达证券账户A": 1.01,
    # 模拟炒股账户A：P买×1.01可覆盖手续费
    "模拟炒股账户A": 1.01,
}
DEFAULT_FEE_COMPENSATION_MULTIPLIER = 1.01


def sell_stock_action(spot_df, fund_rank_df=None):
    """【卖出执行】读取持仓 → 逐支复核卖出条件 → 满足则执行卖出。"""
    t0 = time.time()
    logger.info("📉 股票交易自动卖出程序，开始执行")

    position_df = read_csv_safe(RUNTIME_POSITION_DATA_CSV, dtype=POSITION_SCHEMA)
    success_count = 0
    one_coin_up_skip_count = 0
    hua_jing_sell_count = 0
    custom_sell_count = 0
    limit_down_skip_count = 0

    for row in position_df.itertuples(index=False):
        stock_code = coerce_code(row.股票代码)
        stock_name = row.股票名称
        account_type = row.账户类型
        strategy_name = row.策略名称
        buy_date = row.买入日期
        buy_price = row.买入价格
        buy_quantity = row.买入数量
        position_days = row.持仓天数
        today_buy_status = row.今日买入状态
        today_sell_status = row.今日卖出状态
        today_add_position_status = row.今日加仓状态
        expect_sell_price = row.预期卖出价格

        # T+1 / 重复卖出 过滤（A股今日买 → 明日才能卖）
        if today_buy_status == 1:
            continue
        if today_sell_status == 1:
            continue

        stock_data = build_realtime_indicator_df(stock_code, spot_df, fund_rank_df)
        if stock_data is None:
            continue

        ind = get_indicator_namespace(stock_data)
        stock_value = ind.stock_value[1]
        stock_name = ind.stock_name[1]
        i = len(stock_data) - 1

        current_time = datetime.now()

        sell_signal = False
        sell_price = ind.close_price[i]
        sell_reason = "默认卖出原因"
        sell_ratio = "1/1"

        profit_ratio_decimal = (ind.close_price[i] / buy_price - 1.0) if buy_price and buy_price > 0 else 0.0
        profit_ratio_display = f"{profit_ratio_decimal * 100:.2f}%"

        trading_strategy_class = get_strategy_class(strategy_name)
        strategy_sell_ratio = (
            getattr(trading_strategy_class, 'default_sell_ratio', '1/1')
            if trading_strategy_class is not None else '1/1'
        )

        # 一字板涨停铁律（引擎层实现，拒绝一切卖出）
        # 判断：high==low（全天无波动）且涨幅 ≥ limit_pct - 0.5%
        is_one_coin_up = False
        try:
            if ind.high_price[i] == ind.low_price[i]:
                limit_pct = get_limit_pct_by_code(stock_code)
                prev_close = ind.close_price[i - 1] if i >= 1 else ind.close_price[i]
                if prev_close > 0:
                    actual_pct = (ind.high_price[i] - prev_close) / prev_close
                    is_one_coin_up = actual_pct >= (limit_pct - 0.005 - 1e-9)
        except Exception:
            is_one_coin_up = False

        # 三级卖出判定（引擎层强制，禁止策略绕过）：
        #   ① 一字板不卖（最高优先级）→ 全天封死的一字板涨停，拒绝一切卖出
        #   ② 化境卖出（30分钟K线，全局统一择时信号）→ 强制全卖
        #   ③ 策略自定义卖出（各策略 should_sell，OR 关系，任一触发都卖）
        position_info = {'buy_price': buy_price, 'position_days': position_days}

        if is_one_coin_up:
            one_coin_up_skip_count += 1
        else:
            from src.rules.hua_jing_sell import check_hua_jing_sell_30min
            hj_ok, hj_price, hj_reason = check_hua_jing_sell_30min(stock_code)

            custom_result = None
            if trading_strategy_class is not None:
                try:
                    strategy_instance = trading_strategy_class()
                    custom_result = strategy_instance.should_sell(
                        ind, i, position_info, current_time
                    )
                except Exception as e:
                    logger.warning(
                        f"[{stock_code} {stock_name}] "
                        f"策略[{strategy_name}] should_sell 异常: {type(e).__name__}: {e}"
                    )

            if hj_ok:
                sell_signal = True
                hua_jing_sell_count += 1
                sell_reason = hj_reason
                sell_ratio = "1/1"
            elif custom_result is not None:
                sell_signal = True
                custom_sell_count += 1
                sell_reason = custom_result.get("reason", f"策略[{strategy_name}]卖出")
                sell_ratio = strategy_sell_ratio

        if sell_signal:
            sell_price = ind.close_price[i]
            sell_reason = sell_reason + f"，(实时盈亏比例:{profit_ratio_display})"

            # 跌停精筛（避免跌停废单被记为成交 → 假空仓）
            prev_close = ind.close_price[i - 1] if i >= 1 else sell_price
            if is_at_limit_down(stock_code, sell_price, prev_close):
                limit_down_skip_count += 1
                limit_pct_disp = f"{get_limit_pct_by_code(stock_code) * 100:.0f}%"
                change_disp = f"{(sell_price / prev_close - 1) * 100:.2f}%" if prev_close > 0 else "N/A"
                logger.warning(
                    f"跳过卖出：[{stock_code} {stock_name}] 已接近{limit_pct_disp}跌停（当前跌幅{change_disp}），"
                    f"跌停板卖单基本成交无望，避免记录假空仓/持仓数量变负数。"
                )
                continue

            execute_sell(
                stock_code, stock_name, strategy_name, account_type,
                buy_price, buy_quantity, sell_price, sell_reason, sell_ratio, expect_sell_price
            )
            success_count += 1

    t1 = time.time()
    logger.info(
        f"📉 股票交易自动卖出程序，执行完毕，"
        f"处理 {len(position_df)} 只，"
        f"执行卖出 {success_count} 只，"
        f"其中化境卖出 {hua_jing_sell_count} 只 / 策略自定义卖出 {custom_sell_count} 只，"
        f"一字板跳过 {one_coin_up_skip_count} 只，跌停跳过 {limit_down_skip_count} 只，"
        f"耗时 {t1-t0:.2f}s"
    )