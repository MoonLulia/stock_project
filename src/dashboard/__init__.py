"""Dashboard 包导出。"""

from .backtest_dashboard import create_backtest_app, run_backtest_dashboard
from .trade_dashboard import create_trade_app, run_trade_dashboard

__all__ = [
    "create_backtest_app",
    "run_backtest_dashboard",
    "create_trade_app",
    "run_trade_dashboard",
]