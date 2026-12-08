"""回测配置（与 trading.config.TradingConfig 对称）。"""

# ---------- 标准库 ----------
from dataclasses import dataclass, field
from typing import List, Optional, Any


@dataclass
class BacktestConfig:
    """
    回测配置 — 在入口脚本 stock_backtest.py 中实例化。

    enabled_strategies:
        []                → 不启用任何策略
        ["尾盘随机"] → 只启用列表中指定的策略
    """

    initial_capital: float = 100000.0
    position_ratio: float = 1.0
    start_date: str = "2026-01-01"
    end_date: str = "2026-12-31"
    enabled_strategies: List[str] = field(default_factory=list)
    stock_pool: Any = "全市场"
    enable_screenshot: bool = True
    max_workers: Optional[int] = None


__all__ = ["BacktestConfig"]
