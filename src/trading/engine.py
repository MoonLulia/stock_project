"""实盘交易引擎核心：交易循环驱动 + 策略调度与信号判定。"""

# ---------- 标准库 ----------
import threading
import multiprocessing
import logging
import os as _os
import time
from datetime import datetime
from typing import List, Optional

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.indicators.indicator_core import get_indicator_namespace
from src.utils.paths import (
    RUNTIME_ACCOUNT_DATA_CSV, RUNTIME_HOLD_POSITION_DATA_CSV, RUNTIME_TRADE_LOG_CSV, RUNTIME_CHOSEN_STOCK_CSV,
)
from src.utils.storage import atomic_write_csv, read_csv_safe
from src.indicators.indicator_loader import load_and_compute_indicators_realtime
from src.core import get_trading_strategy_class, get_trading_strategy_names
from .executor import (
    execute_buy_action_and_update_records,
    execute_sell_action_and_update_records,
)
# ---- 拆分后的子模块 ----
from .selection_filter import (
    apply_pre_filter_funnel,
    is_at_limit_up, is_at_limit_down, get_limit_pct_by_code,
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
# 【选股检测 · 主入口】choose_stock_action（scheduler 每 30s 调用）
# ==============================================================================
# 完整 7 步流程（Step0=limit.py，Step1~6=本函数串线，真正计算=pool.py）：
#   Step0  limit.apply_pre_filter_funnel  9步粗筛（原始行数→~2500）
#   Step1  确定 processes / chunksize / today_ts / round_id
#   Step2  常驻进程池 lazy 初始化 + 两步走分配永久 worker_id
#   Step3  上下文广播 + 哨兵屏障（铁律③：update→chunk 之间必须阻塞验证）
#          · 3a: _broadcast_ctx_and_verify 冗余派分+补派 100% 覆盖
#          · 3b: pool.map(_ctx_check_sentinel) 极端崩溃兜底 FATAL
#   Step4  sorted 等分切桶 + apply_async×(N×30) 冗余 bind 硬绑定
#   Step5  收集 chunk 返回 → 锁保护原子覆盖 detected_stocks（Dash无空窗）
#   Step6  写 CSV + 缓存统计 + 分段耗时 + 各策略命中统计
# ==============================================================================
def choose_stock_action(stock_zh_a_spot_em_df, stock_individual_fund_flow_rank_df, enabled_strategies=None, stock_pool_config='all'):
    """【选股检测 · 实盘入口】scheduler 每 30 秒调用一次。

    参数:
        stock_zh_a_spot_em_df: 实时行情快照（全市场 N 支 × 价格/量/换手率/PE 等列）
        stock_individual_fund_flow_rank_df: 个股资金流排名快照（可选）
        enabled_strategies: 启用的策略名称列表；None 表示使用默认 ENABLED_STRATEGIES
        stock_pool_config: 股票池配置，'all' / 'hot_rank_top100' / str(板块名) / list(自定义代码)

    返回:
        pd.DataFrame[['股票代码','股票名称','策略名称']] —— 本轮命中信号
    """
    t0_total = time.time()
    global detected_stocks, last_detected_count

    if enabled_strategies is None:
        enabled_strategies = get_trading_strategy_names()
        logger.warning(f"choose_stock_action 未传 enabled_strategies，动态加载所有已注册实盘策略：{enabled_strategies}")

    logger.info("🔍 股票交易方案检测分类程序，开始执行")
    logger.info(f"📋 启用策略: {enabled_strategies if enabled_strategies is not None else '全部'}")

    # ==========================================================================
    # Step 0：前置批量 spot 过滤（详见 limit.py · 9 步向量化粗筛）
    # ==========================================================================
    stock_code_list, funnel_lines = apply_pre_filter_funnel(
        stock_zh_a_spot_em_df, stock_pool_config=stock_pool_config
    )
    before_count = len(stock_zh_a_spot_em_df)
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
    _PROC_POOL_HARD_CAP = 28
    _env_procs = _os.environ.get('STOCK_PROC_POOL_SIZE', '').strip()
    if _env_procs.isdigit():
        processes = max(1, min(int(_env_procs), cpu_count))
    else:
        # Windows spawn 下每个子进程 ~100-200MB 提交内存（pandas/numpy DLL + pywinauto/Dash）
        # 32 核机器默认 31 个 → 单池本身安全（今日实盘已跑通 1 小时无崩）
        # 真正的崩溃点是【engine 常驻池 31 + precompute 临时池 31 = 62 叠加】，已在
        # scheduler.py 收盘回调前 destroy_resident_pool() 解决，此处可大胆拉满。
        # 留 4 核给 OS/Dash 前端响应 + pywinauto 通达信 UI 操作，避免 UI 卡顿点失败。
        processes = max(1, min(cpu_count - 4, _PROC_POOL_HARD_CAP))

    from multiprocessing import get_context
    ctx = get_context('spawn')

    total = len(stock_code_list)
    chunksize = max(1, min(100, total // max(1, processes * 4)))

    # today_ts：优先从 spot_df 实际日期列取（防跨午夜 23:59→00:00 漂移）
    _today_ts = None
    for _cn in ('日期', 'date', '交易日期'):
        if _cn in stock_zh_a_spot_em_df.columns:
            try:
                s = pd.to_datetime(stock_zh_a_spot_em_df[_cn], errors='coerce').dropna()
                if len(s) > 0:
                    _today_ts = pd.Timestamp(s.iloc[-1]).normalize()
                    break
            except Exception:
                pass
    if _today_ts is None:
        _today_ts = pd.Timestamp(datetime.now().strftime('%Y-%m-%d'))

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
        stock_zh_a_spot_em_df, stock_individual_fund_flow_rank_df,
        enabled_strategies, _today_ts, _round_id,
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

    BIND_TASK_MULTIPLIER = 40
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
    # Step 6：写 CSV → 缓存命中率统计 → 分段耗时 → 各策略命中统计
    # ==========================================================================
    chosen_df = pd.DataFrame(detected_stocks, columns=['股票代码', '股票名称', '策略名称'])
    chosen_df = chosen_df.sort_values(by=['股票代码', '策略名称']).reset_index(drop=True)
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
                f"{row['股票代码']} {row['股票名称']}"
                for _, row in strat_df.iterrows()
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
def buy_stock_action(stock_zh_a_spot_em_df, stock_individual_fund_flow_rank_df):
    """【买入执行】读取选股结果 → 逐支复核 → 满足条件则执行买入。"""
    t0 = time.time()
    logger.info("📈 股票交易自动买入程序，开始执行")

    chosen_stock_df = read_csv_safe(RUNTIME_CHOSEN_STOCK_CSV)
    success_count = 0
    should_buy_reject_count = 0
    limit_up_skip_count = 0
    data_fail_count = 0
    class_missing_count = 0
    detect_signal_drop_count = 0
    executor_guard_skip_count = 0

    for _, row in chosen_stock_df.iterrows():
        stock_code = str(row['股票代码']).zfill(6)
        stock_name = str(row['股票名称'])
        strategy_name = str(row['策略名称'])

        # 基于下单时刻的最新行情 重算指标（铁律①：OBV 全量重算）
        update_with_today_data = True
        stock_data = load_and_compute_indicators_realtime(
            stock_code, update_with_today_data,
            stock_zh_a_spot_em_df, stock_individual_fund_flow_rank_df
        )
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
        holding_days = 0
        today_buy_status = 1
        today_sell_status = 0
        today_add_position_status = 0
        expect_sell_price = buy_price

        # 策略二次确认：先 detect_signal → 再 should_buy
        trading_strategy_class = get_trading_strategy_class(strategy_name)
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
                account_types = list(getattr(trading_strategy_class, 'allowed_accounts', []))
                buy_ratio = getattr(trading_strategy_class, 'default_buy_ratio', '1/1')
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

            actual_bought = execute_buy_action_and_update_records(
                stock_code, stock_name, strategy_name, account_types,
                buy_price, buy_reason, buy_ratio, holding_days,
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


def sell_stock_action(stock_zh_a_spot_em_df, stock_individual_fund_flow_rank_df):
    """【卖出执行】读取持仓 → 逐支复核卖出条件 → 满足则执行卖出。"""
    t0 = time.time()
    logger.info("📉 股票交易自动卖出程序，开始执行")

    hold_position_df = read_csv_safe(RUNTIME_HOLD_POSITION_DATA_CSV)
    success_count = 0
    one_coin_up_skip_count = 0
    take_profit_count = 0
    strategy_sell_count = 0
    limit_down_skip_count = 0

    for index, row in hold_position_df.iterrows():
        stock_code = str(row['股票代码']).zfill(6)
        stock_name = str(row['股票名称'])
        account_type = str(row['账户类型'])
        strategy_name = str(row['策略名称'])
        buy_date = str(row['买入日期'])
        buy_price = float(row['买入价格'])
        buy_quantity = int(float(row['买入数量']))
        holding_days = int(row['持仓天数'])
        today_buy_status = int(row['今日买入状态'])
        today_sell_status = int(row['今日卖出状态'])
        today_add_position_status = int(row['今日加仓状态'])
        expect_sell_price = float(row['预期卖出价格'])

        # T+1 / 重复卖出 过滤（A股今日买 → 明日才能卖）
        if today_buy_status == 1:
            continue
        if today_sell_status == 1:
            continue

        update_with_today_data = True
        stock_data = load_and_compute_indicators_realtime(
            stock_code, update_with_today_data,
            stock_zh_a_spot_em_df, stock_individual_fund_flow_rank_df
        )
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

        trading_strategy_class = get_trading_strategy_class(strategy_name)
        if trading_strategy_class is not None:
            sell_ratio = getattr(trading_strategy_class, 'default_sell_ratio', '1/1')

            # 一字板涨停铁律（实盘独立实现，拒绝一切卖出包括自动止盈）
            # 判断：high==low（全天无波动）且涨幅 ≥ limit_pct - 0.5%（与 limit.is_at_limit_up 一致）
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

            # 二级卖出判定（引擎层强制，禁止策略绕过，按执行顺序）：
            #   ① 一字板不卖（最高优先级）→ 全天封死的一字板涨停，连化境卖出都不触发
            #   ② 化境卖出（30分钟K线，全局唯一策略级择时信号）
            #
            # 已禁用：自动止盈（用户要求，会造成意外主动卖出）
            holding_info = {'buy_price': buy_price, 'holding_days': holding_days}
            # fee_comp_mult = ACCOUNT_FEE_COMPENSATION_MULTIPLIER.get(
            #     account_type, DEFAULT_FEE_COMPENSATION_MULTIPLIER
            # )
            # # 自动止盈双边界解释（已禁用）：
            # #   左边界 P买×X = 手续费补偿最低卖价（卖低了扣完手续费反亏，X 按账户大小配）
            # #   右边界 P高×0.98 = 当日从最高点回落≥2%的触发线（硬编码，择时信号）
            # #   两个边界同时满足才触发自动止盈 → 保证"卖得掉 + 不亏手续费"
            # min_sell_price = buy_price * fee_comp_mult         # 左边界
            # pullback_price = ind.high_price[i] * 0.98          # 右边界（回调2%）

            if is_one_coin_up:
                one_coin_up_skip_count += 1
            # elif (min_sell_price <= ind.close_price[i] < pullback_price):
            #     sell_signal = True
            #     take_profit_count += 1
            #     sell_reason = (
            #         f"自动止盈：最高价回落2%（{account_type}："
            #         f"P买×{fee_comp_mult:.4g}={min_sell_price:.2f} "
            #         f"≤ P实={ind.close_price[i]:.2f} "
            #         f"< P高×0.98={pullback_price:.2f}）"
            #     )
            else:
                from src.rules.hua_jing_sell import check_hua_jing_sell_30min
                hj_ok, hj_price, hj_reason = check_hua_jing_sell_30min(stock_code)
                if hj_ok:
                    sell_signal = True
                    strategy_sell_count += 1
                    sell_reason = hj_reason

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

            execute_sell_action_and_update_records(
                stock_code, stock_name, strategy_name, account_type,
                buy_price, buy_quantity, sell_price, sell_reason, sell_ratio, expect_sell_price
            )
            success_count += 1

    t1 = time.time()
    logger.info(
        f"📉 股票交易自动卖出程序，执行完毕，"
        f"处理 {len(hold_position_df)} 只，"
        f"执行卖出 {success_count} 只，"
        f"其中自动止盈 {take_profit_count} 只 / 策略卖出 {strategy_sell_count} 只，"
        f"一字板跳过 {one_coin_up_skip_count} 只，跌停跳过 {limit_down_skip_count} 只，"
        f"耗时 {t1-t0:.2f}s"
    )