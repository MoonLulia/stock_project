"""特征工程流水线：纯指标计算入口（零 IO，零 data.* 反向依赖）。"""

# ---------- 标准库 ----------
import logging

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from .indicator_core import (
    compute_backtest_indicators, add_backtest_weekly_indicators_to_daily,
    compute_realtime_indicators, add_realtime_weekly_ma5_to_daily,
    compute_winner_column,
)
from src.rules.limit import attach_backtest_limit_columns

logger = logging.getLogger(__name__)


def compute_indicators_backtest(df: pd.DataFrame, stock_code=None) -> pd.DataFrame:
    """【回测/预计算】计算所有指标（日线+周线）。
    全量算所有指标 + 周线 30+ 列 + 涨跌停列 + 筹码 WINNER。
    实盘场景请使用 compute_indicators_realtime（只算策略用到的 ~18 列）。
    """
    df = compute_backtest_indicators(df, prefix='')
    df = add_backtest_weekly_indicators_to_daily(df, prefix='weekly_')
    df = attach_backtest_limit_columns(df, stock_code)
    df['winner'] = compute_winner_column(df).values
    return df


def compute_indicators_realtime(df: pd.DataFrame, stock_code=None) -> pd.DataFrame:
    """【实盘专用】仅计算实盘策略实际引用的指标列。
    - 日线：只算 MA 系列、KDJ、MACD、OBV/MAOBV、RSI1/RSI3、BOLL 共 ~18 列
      （砍掉 vol_ma*, skdj_*, dpo*, vr*, wr*, cci, sar, mtm*, rsi2 等 50% 的计算）
    - 周线：只算 weekly_ma5 1 列（砍掉 30+ 个从未引用的 weekly_* 列）
    - 涨跌停：不算（实盘用 filters.is_at_limit_up 直接算百分比，不依赖 ind 列）
    - 筹码 WINNER：算（全量历史计算，因策略依赖）
    全量 grep 11 个实盘策略文件验证，没有策略使用被砍掉的任何一列。
    如后续新增策略引用新指标，只需在 compute_realtime_indicators / add_realtime_weekly_ma5_to_daily
    内补回对应列即可，不影响正确性。
    """
    df = compute_realtime_indicators(df, prefix='')
    df = add_realtime_weekly_ma5_to_daily(df, prefix='weekly_')
    df['winner'] = compute_winner_column(df).values
    return df
