"""数据加载器：读取本地 Parquet + schema 映射，返回纯行情 DataFrame。"""

# ---------- 标准库 ----------
import logging
from datetime import datetime

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.paths import STOCK_DAILY_DIR, ETF_DAILY_DIR, LOF_DAILY_DIR
from src.utils.storage import read_parquet_safe
from src.data.akshare_contracts import (
    apply_contract,
    STOCK_HIST_SCHEMA, ETF_HIST_SCHEMA, LOF_HIST_SCHEMA,
)

logger = logging.getLogger(__name__)


def load_stock_history(stock_code: str) -> pd.DataFrame:
    """读取单只股票的日线 Parquet，返回纯历史行情（无今日行，无 stock_name/value）。"""
    hist_df = read_parquet_safe(STOCK_DAILY_DIR / f"{stock_code}.parquet")
    if hist_df.empty:
        return pd.DataFrame()

    df = apply_contract(hist_df, STOCK_HIST_SCHEMA, sort_by='date',
                        expected_en_cols=set(STOCK_HIST_SCHEMA.values()))
    df['date'] = pd.to_datetime(df['date'])
    df = df.drop_duplicates(subset='date', keep='last').reset_index(drop=True)
    return df


def load_etf_history(stock_code: str) -> pd.DataFrame | None:
    """读取单只 ETF 的日线 Parquet，返回纯历史行情。"""
    df = read_parquet_safe(ETF_DAILY_DIR / f"{stock_code}.parquet")
    if df.empty:
        return None
    df = apply_contract(df, ETF_HIST_SCHEMA, sort_by='date', expected_en_cols=set(ETF_HIST_SCHEMA.values()))
    df['date'] = pd.to_datetime(df['date'])
    df = df.drop_duplicates(subset='date', keep='last').reset_index(drop=True)
    return df


def load_lof_history(stock_code: str) -> pd.DataFrame | None:
    """读取单只 LOF 的日线 Parquet，返回纯历史行情。"""
    df = read_parquet_safe(LOF_DAILY_DIR / f"{stock_code}.parquet")
    if df.empty:
        return None
    df = apply_contract(df, LOF_HIST_SCHEMA, sort_by='date', expected_en_cols=set(LOF_HIST_SCHEMA.values()))
    df['date'] = pd.to_datetime(df['date'])
    df = df.drop_duplicates(subset='date', keep='last').reset_index(drop=True)
    return df


def append_today_row(df: pd.DataFrame, stock_code: str,
                     spot_df: pd.DataFrame) -> pd.DataFrame:
    """
    给已 apply_contract 的纯行情 DataFrame 追加今日实时行情行。
    （不读 parquet，不做 schema 映射，只处理 df 拼接）

    若 spot_df 无此股票、或 df 最后一行已 >= 今日日期，则原样返回 df。
    """
    if spot_df is None or stock_code not in spot_df.index:
        return df

    today_str = datetime.now().strftime('%Y-%m-%d')
    if pd.to_datetime(df['date'].iloc[-1]) >= pd.to_datetime(today_str):
        return df

    new_row = {col: 0.0 for col in df.columns}
    new_row.update({'date': pd.Timestamp(today_str), 'stock_code': stock_code})
    spot = spot_df.loc[stock_code]
    new_row.update({
        'open_price': float(spot.get('open_price', 0.0)),
        'close_price': float(spot.get('last_price', 0.0)),
        'high_price': float(spot.get('high_price', 0.0)),
        'low_price': float(spot.get('low_price', 0.0)),
        'trade_volume': float(spot.get('trade_volume', 0.0)),
        'trade_amount': float(spot.get('trade_amount', 0.0)),
        'amplitude': float(spot.get('amplitude', 0.0)),
        'price_change_pct': float(spot.get('price_change_pct', 0.0)),
        'price_change_amount': float(spot.get('price_change_amount', 0.0)),
        'turnover_rate': float(spot.get('turnover_rate', 0.0)),
    })

    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date').reset_index(drop=True)
    return df


def attach_name_value(df: pd.DataFrame, stock_code: str,
                      spot_df: pd.DataFrame,
                      name_col: str = 'stock_name',
                      value_col: str = 'circulating_market_cap') -> pd.DataFrame:
    """给行情 DataFrame 附加 stock_name / stock_value 元信息列。"""
    if spot_df is not None and stock_code in spot_df.index:
        spot = spot_df.loc[stock_code]
        df['stock_name'] = spot.get(name_col, stock_code)
        df['stock_value'] = float(spot.get(value_col, 0.0))
    else:
        df['stock_name'] = stock_code
        df['stock_value'] = 0.0
    return df
