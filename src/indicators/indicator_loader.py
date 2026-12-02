"""指标构建器：带 IO 的指标加载入口（数据加载 + 纯计算调度 + 缓存管理）。"""

# ---------- 标准库 ----------
import logging

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.paths import STOCK_INDICATORS_DIR
from src.utils.storage import read_parquet_safe, atomic_write_parquet
from src.data.loader import load_stock_data
from .indicator_compute import compute_indicators_backtest, compute_indicators_realtime

logger = logging.getLogger(__name__)


def load_and_compute_indicators_backtest(
    stock_code: str,
    stock_zh_a_spot_em_df: pd.DataFrame = None,
    stock_individual_fund_flow_rank_df: pd.DataFrame = None,
) -> pd.DataFrame:
    """
    【回测/预计算】加载原始数据 + 计算指标（带 Parquet 缓存）。
    优先从 stock_indicators_df/ 读取缓存。若缓存缺失则从原始数据
    重新计算并写回缓存。
    注意：回测永远用纯历史数据，不会追加今日行情。
    """
    indicator_path = STOCK_INDICATORS_DIR / f"{stock_code}.parquet"

    if indicator_path.exists():
        try:
            df = read_parquet_safe(indicator_path)
            if not df.empty:
                if stock_zh_a_spot_em_df is not None and stock_code in stock_zh_a_spot_em_df.index:
                    spot = stock_zh_a_spot_em_df.loc[stock_code]
                    df['stock_name'] = spot.get('名称', stock_code)
                    df['stock_value'] = float(spot.get('流通市值', 0.0))
                else:
                    df['stock_name'] = stock_code
                    df['stock_value'] = 0.0
                return df
        except Exception as e:
            logger.warning(f"读取缓存失败 {stock_code}: {e}，将重新计算")

    raw_df = load_stock_data(stock_code, False,
                             stock_zh_a_spot_em_df, stock_individual_fund_flow_rank_df)
    if raw_df is None or len(raw_df) < 100:
        logger.warning(f"{stock_code} 原始数据不足100行，跳过")
        return None
    df = compute_indicators_backtest(raw_df, stock_code=stock_code)
    STOCK_INDICATORS_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_parquet(df, indicator_path)
    return df


def load_and_compute_indicators_realtime(
    stock_code: str,
    update_with_today_data: bool = True,
    stock_zh_a_spot_em_df: pd.DataFrame = None,
    stock_individual_fund_flow_rank_df: pd.DataFrame = None,
) -> pd.DataFrame:
    """
    【实盘】加载原始数据 + 计算指标（不写缓存，直接计算）。
    调用 compute_indicators_realtime 只算策略用到的 ~18 列。
    """
    raw_df = load_stock_data(
        stock_code,
        update_with_today_data,
        stock_zh_a_spot_em_df,
        stock_individual_fund_flow_rank_df
    )
    if raw_df is None or len(raw_df) < 100:
        return None
    return compute_indicators_realtime(raw_df, stock_code=stock_code)