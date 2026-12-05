"""行情数据加载器：从本地 Parquet 读取历史行情（纯数据、纯历史、纯纯净净）。"""

from pathlib import Path

import pandas as pd

from src.utils.storage import read_parquet_safe
from src.data import akshare_contracts as contracts
from src.data.akshare_contracts import apply_contract


def load_stock_history(stock_code: str) -> pd.DataFrame | None:
    """读取单只股票的日线历史行情（apply_contract 转英文列名）。"""
    return _load_history_parquet(
        contracts.STOCK_HIST_SCHEMA,
        Path(__file__).resolve().parents[2] / 'market_data' / 'raw' / 'stock_daily_hist',
        stock_code,
    )


def load_etf_history(etf_code: str) -> pd.DataFrame | None:
    """读取 ETF 日线历史行情。"""
    return _load_history_parquet(
        contracts.ETF_HIST_SCHEMA,
        Path(__file__).resolve().parents[2] / 'market_data' / 'raw' / 'etf_daily_hist',
        etf_code,
    )


def load_lof_history(lof_code: str) -> pd.DataFrame | None:
    """读取 LOF 日线历史行情。"""
    return _load_history_parquet(
        contracts.LOF_HIST_SCHEMA,
        Path(__file__).resolve().parents[2] / 'market_data' / 'raw' / 'lof_daily_hist',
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
