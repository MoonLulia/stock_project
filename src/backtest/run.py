"""回测包级入口：编排 engine → report 流水线，dashboard 启动由入口通过回调注入。入口脚本只需 import run() 并传 BacktestConfig。"""

# ---------- 标准库 ----------
import logging

# ---------- 本地模块 ----------
from .config import BacktestConfig
from .engine import StockStrategyBacktester
from .report import generate_backtest_report


def run(config: BacktestConfig, *, on_start_dashboard=None):
    """
    回测主入口（薄壳：入口脚本只需调这一行）

    串起 engine → report 流水线；dashboard 启动通过 on_start_dashboard 回调由入口注入（避免反向依赖 dashboard 层）。
    setup_logger 由入口脚本在最顶部提前调用，这里只消费 logger。

    参数:
        config: BacktestConfig 配置实例
        on_start_dashboard: 启动回测 Dashboard 的回调函数，接收 backtester 实例，由入口传入
    """
    from src.utils.paths import BACKTEST_REPORT_DIR

    logger = logging.getLogger(__name__)

    # ---------- 打印配置 ----------
    logger.info(f"初始资金: {config.initial_capital:,.0f}")
    logger.info(f"日期范围: {config.start_date} ~ {config.end_date}")
    pool_val = config.stock_pool
    if isinstance(pool_val, str):
        if pool_val == '全市场':
            logger.info("股票池: 全市场")
        else:
            logger.info(f"股票池: 板块「{pool_val}」")
    else:
        logger.info(f"股票池: 自定义 ({len(pool_val)} 只)")

    backtester = StockStrategyBacktester(config)
    backtester.run_backtest(max_workers=config.max_workers)

    generate_backtest_report(
        trades=backtester.all_trades,
        performance=backtester.overall_performance,
        strategy_names=[s.name for s in backtester.strategies],
        output_dir=BACKTEST_REPORT_DIR,
        enable_screenshot=config.enable_screenshot,
        start_date=config.start_date,
        end_date=config.end_date,
    )

    # 启动回测 Dashboard —— 通过依赖注入回调调用，防止 backtest 层反向依赖 dashboard
    if on_start_dashboard is not None:
        on_start_dashboard(backtester)
    else:
        logger.info("ℹ️  未配置 on_start_dashboard 回调，跳过 Dashboard 启动")
