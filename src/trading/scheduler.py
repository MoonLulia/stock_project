"""交易调度器：定时任务调度 + 交易时段控制。"""

# ---------- 标准库 ----------
import time
import logging

# ---------- 本地模块 ----------
from src.rules.trading_calendar import is_trading_day, is_trading_time, should_run_trading, is_close_of_day
from src.data.updater import (
    update_stock_spot,
    update_stock_daily,
    update_stock_fund_flow,
    # update_fund_flow_rank,   # TODO: 暂时停用盘中资金流排名拉取，启用时取消注释
    update_trade_calendar,
)
# from src.data.loader import load_fund_flow_rank   # TODO: 同上
from src.data.akshare_contracts import (
    apply_contract, SPOT_SCHEMA,
)
from src.proxy.akshare_src.func import OutsideTradingWindowError
from src.trading.gui_automation import TradeAction
from src.trading.position_manager import daily_rollover
from src.trading.engine import choose_stock_action, buy_stock_action, sell_stock_action
from src.trading.worker_pool import destroy_resident_pool
from src.trading.config import TradingConfig
from src.indicators.indicator_precompute import precompute_all

logger = logging.getLogger(__name__)


def run(config: TradingConfig = None,
        *,
        on_start_dashboard=None):
    """
    股票自动交易主循环

    参数:
        config: TradingConfig 配置实例，如果不传则使用默认配置（全部启用）
        on_start_dashboard: 启动仪表盘的回调函数，可由入口传入（避免反向依赖 dashboard 层）
    """
    if config is None:
        config = TradingConfig()

    # 获取启用的策略列表
    enabled_list = config.enabled_strategies

    logger.info(f"🚀 股票自动交易程序，执行开始！！！！！")
    logger.info(f"📋 启用策略: {enabled_list if enabled_list is not None else '全部'}")

    # ========== 确保交易日历 Parquet 存在 ==========
    # trading_calendar.is_trading_day() 依赖此 Parquet 判断交易日（覆盖法定节假日 + 调休），
    # Parquet 不存在会直接 raise RuntimeError——不做静默降级（降级误判比崩溃更危险）。
    # update_trade_calendar 内部会判断 Parquet 覆盖距离（默认 >= 7 天就跳过远程请求），
    # 避免无意义 HTTP 请求被新浪风控。
    update_trade_calendar()

    # ========== 入口校验：非交易日直接退出，交易日任何时间都允许启动 ==========
    # 交易日开盘前（如 08:00 启动）会走主循环 else 分支 sleep 等待，到 09:30 自动进入交易
    if not is_trading_day():
        logger.warning("=" * 70)
        logger.warning(f"⚠️  今天不是交易日，自动交易程序不启动")
        logger.warning("=" * 70)
        return

    # 初始化交易应用
    trade_action = TradeAction()
    trade_action.start_trade_app()

    # 启动 Dash 监控（守护线程）—— 通过依赖注入回调调用，防止 trading 层反向依赖 dashboard
    if on_start_dashboard is not None:
        on_start_dashboard()
    else:
        logger.info("ℹ️  未配置 on_start_dashboard 回调，跳过 Dashboard 启动")

    # 主程序循环
    while True:
        # 所有时间判断都委托给 trading_calendar.py，scheduler 只调函数
        if should_run_trading():
            logger.info(f"⏰ 交易时段：行情获取 → 卖出 → 选股 → 买入")

            t0 = time.time()
            try:
                spot_df = update_stock_spot()
            except OutsideTradingWindowError as e:
                logger.warning(f"行情获取跨越交易时段边界，放弃本轮（{e}）")
                continue
            except Exception as e:
                logger.error(f"行情获取异常（{type(e).__name__}）: {e}")
                continue
            if spot_df.empty:
                logger.warning("行情获取返回空 DataFrame，跳过本轮")
                continue

            # 二次拦截：行情获取可能耗时很长跨越交易时段边界（如上午 11:27 拉到 11:30 后）
            # 此时拉回的行情数据已是休市时刻快照，不应继续跑卖出/选股/买入
            if not should_run_trading():
                logger.info("行情获取跨越交易时段边界，跳过本轮")
                continue

            raw_count = len(spot_df)
            spot_df = apply_contract(spot_df, SPOT_SCHEMA, expected_en_cols=set(SPOT_SCHEMA.values())).set_index('stock_code', drop=False)
            fetch_sec = time.time() - t0
            logger.info(
                f"📥 行情获取 & 落盘完毕：原始 {raw_count} 只，"
                f"耗时 {fetch_sec:.1f}秒"
            )

            # ---------- 盘中资金流排名（暂时停用） ----------
            # TODO: 启用时取消注释下方 try/except 块，同时恢复顶部 import
            fund_rank_df = None
            # try:
            #     update_fund_flow_rank()
            #     fund_rank_df = load_fund_flow_rank()
            #     if fund_rank_df is not None and not fund_rank_df.empty:
            #         fund_rank_df = fund_rank_df.set_index('stock_code', drop=False)
            # except Exception as _e:
            #     logger.warning(f"📥 资金流排名拉取失败（{type(_e).__name__}），本轮跳过今日资金流: {_e}")
            #     fund_rank_df = None

            # 先卖释放账户资金（给后续选股买入腾出现金）
            sell_stock_action(spot_df, fund_rank_df)
            # 再批量选股（多进程 worker_pool 跑全市场）
            choose_stock_action(
                spot_df, fund_rank_df,
                enabled_strategies=enabled_list, stock_pool_config=config.stock_pool,
            )
            # 最后买入（单股复核 + 调 position_manager.execute_buy 下单）
            buy_stock_action(spot_df, fund_rank_df)

            # 盘中不 sleep：跑完一轮立即启动下一轮，行情数据不会等你

        elif is_close_of_day():
            # 收盘后：跑一次数据更新 + 预计算
            logger.info("🌙 收盘时段：执行数据更新与预计算")

            # 销毁 worker 池，释放线程资源
            destroy_resident_pool(graceful=True)

            # 收盘后微信推送当日持仓截图
            trade_action.send_stock_message_all()
            # 持仓天数+1，重置今日买入/卖出/加仓状态标记
            daily_rollover()

            # 拉取全市场最新日线数据落盘（约 5 分钟）
            update_stock_daily()
            # 拉取全市场个股历史资金流落盘（约 25 分钟）
            update_stock_fund_flow()
            # 全量预计算所有股票技术指标（消费前两步落盘数据，约 3-4 分钟）
            precompute_all()

            logger.info(f"🏁 股票自动交易程序，执行完毕！！！！！")
            break

        else:
            # 非交易时段（盘前等待 / 午间休市 / 已收盘后循环终止前的短暂窗口）
            # 轮询间隔 5 秒足够，不需要高精度
            time.sleep(5)
