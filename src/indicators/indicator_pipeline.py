"""指标组装流水线：按场景把行情/缓存 → 带指标 DataFrame。

三条组装链，全对称：
  build_realtime_indicator_df    → 实盘消费：纯 history → 追今日 → 算精简 → 补元信息
  build_precompute_indicator_df  → 离线预计算：纯 history → 算全量（供 indicator_precompute 落盘）
  build_backtest_indicator_df    → 回测消费：读预计算缓存 → 补元信息
"""

# ---------- 标准库 ----------
import logging

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.data.loader import load_stock_history, load_indicator_cache
from src.data.tools import merge_fund_flow, append_today_row, attach_name_value
from .indicator_compute import compute_indicators_realtime, compute_indicators_backtest

logger = logging.getLogger(__name__)


def build_realtime_indicator_df(stock_code: str,
                                spot_df=None,
                                fund_rank_df=None) -> pd.DataFrame | None:
    """
    【实盘消费】组装链：
    纯历史行情 → merge 历史资金流 → 追加今日实时行情（含今日资金流） → 计算精简指标 → 补 stock_name/value。
    """
    raw_df = load_stock_history(stock_code)
    if raw_df is None or len(raw_df) < 100:
        logger.debug(f"实盘组装跳过 {stock_code}: 历史行情不足（{'无数据' if raw_df is None else f'仅 {len(raw_df)} 行'}）")
        return None
    raw_df = merge_fund_flow(raw_df, stock_code)
    raw_df = append_today_row(raw_df, stock_code, spot_df, fund_rank_df)
    df = compute_indicators_realtime(raw_df, stock_code=stock_code)
    df = attach_name_value(df, stock_code, spot_df)
    return df


def build_precompute_indicator_df(stock_code: str) -> pd.DataFrame | None:
    """
    【离线预计算】组装链（写缓存侧）：
    纯历史行情 → merge 历史资金流 → 计算全量指标（不带今日行、不带元信息，落盘用）。
    由 indicator_precompute 批量调用。
    """
    raw_df = load_stock_history(stock_code)
    if raw_df is None:
        logger.debug(f"预计算跳过 {stock_code}: 无历史行情数据")
        return None
    if len(raw_df) < 100:
        logger.debug(f"预计算跳过 {stock_code}: 日线仅 {len(raw_df)} 行，不足 100 行门槛")
        return None
    raw_df = merge_fund_flow(raw_df, stock_code)
    return compute_indicators_backtest(raw_df, stock_code=stock_code)


def build_backtest_indicator_df(stock_code: str,
                                spot_df=None) -> pd.DataFrame | None:
    """
    【回测消费】组装链（读缓存侧）：
    读 indicator_precompute 预计算好的指标缓存 → 补 stock_name/value。
    """
    df = load_indicator_cache(stock_code)
    if df is None:
        return None
    df = attach_name_value(df, stock_code, spot_df)
    return df