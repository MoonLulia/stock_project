"""指标加载器：带 IO 的指标加载入口（缓存读取 + 实盘计算调度）。"""

# ---------- 标准库 ----------
import logging

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.paths import STOCK_INDICATORS_DIR
from src.utils.storage import read_parquet_safe
from src.data.loader import load_stock_history, append_today_row, attach_name_value
from .indicator_compute import compute_indicators_realtime

logger = logging.getLogger(__name__)


def read_indicator_cache(stock_code: str, spot_df: pd.DataFrame = None) -> pd.DataFrame | None:
    """
    【回测】只读预计算好的指标缓存 Parquet。
    命中返回指标 DataFrame；miss 返回 None（说明 precompute 漏了，不该静默重算）。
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


def load_and_compute_indicators_realtime(
    stock_code: str,
    spot_df: pd.DataFrame = None,
) -> pd.DataFrame | None:
    """
    【实盘】加载原始数据 + 追加今日实时行情 + 计算精简指标（不读不写缓存）。
    调用 compute_indicators_realtime 只算策略用到的 ~18 列。
    """
    raw_df = load_stock_history(stock_code)
    if raw_df is None or len(raw_df) < 100:
        return None
    raw_df = append_today_row(raw_df, stock_code, spot_df)
    df = compute_indicators_realtime(raw_df, stock_code=stock_code)
    df = attach_name_value(df, stock_code, spot_df)
    return df
