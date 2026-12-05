"""指标缓存层：只读预计算好的指标 Parquet（回测场景）。"""

import logging

import pandas as pd

from src.utils.paths import STOCK_INDICATORS_DIR
from src.utils.storage import read_parquet_safe
from src.data.tools import attach_name_value

logger = logging.getLogger(__name__)


def read_indicator_cache(stock_code: str, spot_df: pd.DataFrame = None) -> pd.DataFrame | None:
    """
    只读 indicator_precompute 预计算好的指标缓存。
    命中返回指标 DataFrame；miss 返回 None（不该静默重算）。
    """
    indicator_path = STOCK_INDICATORS_DIR / f"{stock_code}.parquet"

    if indicator_path.exists():
        try:
            df = read_parquet_safe(indicator_path)
            if not df.empty:
                df = attach_name_value(df, stock_code, spot_df)
                return df
        except Exception as e:
            logger.warning(f"读取缓存失败 {stock_code}: {e}")

    logger.warning(f"指标缓存 miss: {stock_code}（请确认 indicator_precompute 已覆盖此股票）")
    return None
