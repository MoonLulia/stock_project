"""回测引擎包导出。run() 业务逻辑在 run.py，这里只 re-export。"""

from .config import BacktestConfig
from .position import PositionManager
from .performance import PerformanceCalculator
from .batch import run_batch_backtest, collect_results
from .report import generate_backtest_report
from .field_registry import register_field, get_all_fields
from .engine import StockStrategyBacktester
from .pool_resolver import StockPoolResolver
from .worker import StockBacktestWorker
from .run import run


__all__ = [
    "BacktestConfig",
    "PositionManager",
    "PerformanceCalculator",
    "run_batch_backtest",
    "collect_results",
    "generate_backtest_report",
    "register_field",
    "get_all_fields",
    "StockStrategyBacktester",
    "StockPoolResolver",
    "StockBacktestWorker",
    "run",
]