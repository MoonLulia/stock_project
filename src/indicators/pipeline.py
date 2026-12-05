"""指标组合流水线：从行情到带指标 DataFrame 的完整组装链（实盘场景）。"""

import pandas as pd

from src.data.loader import load_stock_history
from src.data.tools import append_today_row, attach_name_value
from .indicator_compute import compute_indicators_realtime


def build_realtime_indicator_df(stock_code: str,
                                spot_df=None) -> pd.DataFrame | None:
    """
    【实盘】组装一条完整链：
    纯历史行情 → 追加今日实时行情 → 计算精简指标 → 补 stock_name/value。
    """
    raw_df = load_stock_history(stock_code)
    if raw_df is None or len(raw_df) < 100:
        return None
    raw_df = append_today_row(raw_df, stock_code, spot_df)
    df = compute_indicators_realtime(raw_df, stock_code=stock_code)
    df = attach_name_value(df, stock_code, spot_df)
    return df
