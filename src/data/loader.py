"""行情数据加载器：从本地 Parquet 读取历史行情（纯数据、纯历史、纯纯净净）。"""

from pathlib import Path

import pandas as pd

import logging

from src.utils.paths import STOCK_DAILY_DIR, ETF_DAILY_DIR, LOF_DAILY_DIR, STOCK_INDICATORS_DIR
from src.utils.storage import read_parquet_safe
from src.data import akshare_contracts as contracts
from src.data.akshare_contracts import apply_contract

logger = logging.getLogger(__name__)


def load_stock_history(stock_code: str) -> pd.DataFrame | None:
    """读取单只股票的日线历史行情（apply_contract 转英文列名）。"""
    return _load_history_parquet(
        contracts.STOCK_HIST_SCHEMA,
        STOCK_DAILY_DIR,
        stock_code,
    )


def load_etf_history(etf_code: str) -> pd.DataFrame | None:
    """读取 ETF 日线历史行情。"""
    return _load_history_parquet(
        contracts.ETF_HIST_SCHEMA,
        ETF_DAILY_DIR,
        etf_code,
    )


def load_lof_history(lof_code: str) -> pd.DataFrame | None:
    """读取 LOF 日线历史行情。"""
    return _load_history_parquet(
        contracts.LOF_HIST_SCHEMA,
        LOF_DAILY_DIR,
        lof_code,
    )


def _load_history_parquet(schema: dict, directory: Path, code: str) -> pd.DataFrame | None:
    """通用 parquet 读取 + apply_contract，返回纯历史行情 DataFrame。"""
    path = directory / f"{code}.parquet"
    df = read_parquet_safe(path)
    if df is None or df.empty:
        return None

    try:
        df = apply_contract(df, schema, expected_en_cols=set(schema.values()))
    except ValueError as e:
        raise ValueError(f"列名校验失败 {path}: {e}") from e

    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date').reset_index(drop=True)
    return df


def load_indicator_cache(stock_code: str) -> pd.DataFrame | None:
    """只读 indicator_precompute 预计算好的指标缓存（纯 IO，不做组装）。

    命中返回指标 DataFrame；miss 返回 None 并打 warning（不静默重算）。
    """
    indicator_path = STOCK_INDICATORS_DIR / f"{stock_code}.parquet"

    if indicator_path.exists():
        try:
            df = read_parquet_safe(indicator_path)
            if df is not None and not df.empty:
                return df
        except Exception as e:
            logger.warning(f"读取指标缓存失败 {stock_code}: {e}")

    logger.warning(f"指标缓存 miss: {stock_code}（请确认 indicator_precompute 已覆盖此股票）")
    return None
