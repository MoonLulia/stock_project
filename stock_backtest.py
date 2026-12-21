"""股票回测入口脚本：薄壳——日志 → 配置 → 一行 run() 全委托。"""

# ---------- 标准库 ----------
import logging
import os

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.logger import setup_logger, BACKTEST_LOG_FILE
from src.backtest.run import run as run_backtest
from src.backtest.config import BacktestConfig


# ---------- 第一时间初始化日志系统 ----------
setup_logger(log_file=BACKTEST_LOG_FILE)

logger = logging.getLogger(__name__)


# ==================== Dashboard 回调函数（入口侧实现，避免反向依赖）=====
def _start_dashboard(backtester):
    from src.dashboard.backtest_dashboard import run_backtest_dashboard
    run_backtest_dashboard(
        backtester.stock_results,
        backtester.all_trades,
        backtester.overall_performance,
        port=8050,
    )


# ==================== 主入口 ====================
if __name__ == '__main__':
    # 列名与数据对其显示
    pd.set_option('display.unicode.ambiguous_as_wide', True)
    pd.set_option('display.unicode.east_asian_width', True)
    # 显示所有列
    pd.set_option('display.max_columns', None)
    # 显示所有行
    pd.set_option('display.max_rows', None)
    # 当列太多时显示不清楚(当行数较多时取消自动换行的效果)
    pd.set_option('expand_frame_repr', False)

    # ==================== 配置区（直接修改这里） ====================
    config = BacktestConfig(
        start_date="2026-01-01", end_date="2026-12-31",
        # start_date="2025-01-01", end_date="2025-12-31",
        # start_date="2024-01-01", end_date="2024-12-31",
        # start_date="2023-01-01", end_date="2023-12-31",
        # start_date="2022-01-01", end_date="2022-12-31",
        # start_date="2021-01-01", end_date="2021-12-31",
        # start_date="2020-01-01", end_date="2020-12-31",

        enabled_strategies=[
            # "换斗移星（华锦版）",
            # "法拉利法",
            # "鲤鱼跳龙门",
            "慌境",
        ],
        stock_pool="全市场",
    )
    # ================================================================

    # 运行回测主循环（engine→report 流水线内聚在 run() 里，dashboard 启动通过回调注入避免反向依赖）
    on_start_dashboard = None if os.environ.get('DASH_DISABLE') == '1' else _start_dashboard
    if on_start_dashboard is None:
        print('[INFO] DASH_DISABLE=1，跳过 Dashboard 启动，报告仍会生成到 output/')
    run_backtest(config, on_start_dashboard=on_start_dashboard)
