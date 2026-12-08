"""实盘配置（与 backtest.config.BacktestConfig 对称）。"""

# ---------- 标准库 ----------
from dataclasses import dataclass, field
from typing import List, Optional, Union


@dataclass
class StockOverride:
    """【单股精细覆盖】对某只特定股票的全覆盖。

    每只被 override 的股票会自动追加到选股池。

    字段全部可选：None = 该维度不覆盖、走策略类默认值。
        strategies: 只让这些策略检测该股票（白名单限制）；None = 所有 enabled_strategies 都能扫
        accounts:  强制用这些账户下单；None = 走策略类 allowed_accounts
        buy_ratio: 强制用这个仓位买入；None = 走策略类 default_buy_ratio

    示例:
        StockOverride(
            stock_code='000636',
            strategies=['可利融义', '慌境'],
            accounts=['信达证券账户A', '信达证券账户B'],
            buy_ratio='1/1',
        )
        → 000636 只让可利融义/慌境检测，命中后绕过策略模拟盘配置、强制走信达实盘账户、全仓买入
    """

    stock_code: str
    strategies: Optional[List[str]] = None
    accounts: Optional[List[str]] = None
    buy_ratio: Optional[str] = None


@dataclass
class TradingConfig:
    """
    实盘交易配置 — 在入口脚本 stock_trade.py 中实例化。

    enabled_strategies:
        []                → 不启用任何全局策略（全局选股阶段跳过）
        ["换斗移星（华锦版）"] → 只启用列表中指定的策略

    stock_pool:
        '全市场'            → 全市场（默认）
        '人气榜前100'        → 东方财富人气榜前 100（动态，需 akshare + 代理）
        str (板块名)       → 从 BOARD_INDUSTRY_PARQUET 解析成分股（静态，如 '贵金属'）
        list[str]          → 自定义代码列表（如 ['600001', '000002']）

    stock_overrides:
        []                → 不覆盖（默认）
        list[StockOverride] → per-stock 精细配置，自动追加到选股池
    """

    enabled_strategies: List[str] = field(default_factory=list)
    stock_pool: Union[str, List[str]] = '全市场'
    stock_overrides: List[StockOverride] = field(default_factory=list)

    def extra_stock_codes(self) -> List[str]:
        return [ov.stock_code for ov in self.stock_overrides]


__all__ = ["StockOverride", "TradingConfig"]
