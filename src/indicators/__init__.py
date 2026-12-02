"""特征工程包：纯计算函数 + 带 IO 的指标加载入口。"""

from .indicator_core import (
    get_indicator_namespace,
    compute_all_indicators,
    add_weekly_indicators_to_daily,
)
from .indicator_compute import (
    compute_indicators_backtest,
    compute_indicators_realtime,
)

__all__ = [
    "get_indicator_namespace",
    "compute_all_indicators",
    "add_weekly_indicators_to_daily",
    "compute_indicators_backtest",
    "compute_indicators_realtime",
]