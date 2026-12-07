"""实盘配置（与 backtest.config.BacktestConfig 对称）。"""

# ---------- 标准库 ----------
from dataclasses import dataclass
from typing import List, Optional, Union


@dataclass
class TradingConfig:
    """
    实盘交易配置 — 在入口脚本 stock_trade.py 中实例化。

    enabled_strategies:
        None  → 全部启用（所有已注册的实盘策略）
        []    → 全部禁用
        ["换斗移星（华锦版）"] → 只启用列表中指定的策略

    stock_pool:
        'all'              → 全市场（默认）
        'hot_rank_top100'  → 东方财富人气榜前 100（动态，需 akshare + 代理）
        str (板块名)       → 从 BOARD_INDUSTRY_PARQUET 解析成分股（静态，如 '贵金属'）
        list[str]          → 自定义代码列表（如 ['600001', '000002']）
    """

    enabled_strategies: Optional[List[str]] = None
    stock_pool: Union[str, List[str]] = 'all'


__all__ = ["TradingConfig"]
