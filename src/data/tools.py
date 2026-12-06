"""行情数据工具：资金流 merge + 今日行拼接 + 元信息补充（纯 DataFrame 操作，不碰 parquet）。"""

# ---------- 标准库 ----------
from datetime import datetime

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from .loader import load_stock_fund_flow

# ---------- 模块级常量 ----------
_FUND_DROP_COLS = ['close_price', 'price_change_pct']

_FUND_FLOW_COLS = [
    'main_net_inflow_amount', 'main_net_inflow_pct',
    'huge_net_inflow_amount', 'huge_net_inflow_pct',
    'large_net_inflow_amount', 'large_net_inflow_pct',
    'medium_net_inflow_amount', 'medium_net_inflow_pct',
    'small_net_inflow_amount', 'small_net_inflow_pct',
]

# 今日行字段映射表：{ df 目标列 : spot_df 源列 }
_SPOT_COL_MAP = {
    'open_price': 'open_price',
    'close_price': 'last_price',
    'high_price': 'high_price',
    'low_price': 'low_price',
    'trade_volume': 'trade_volume',
    'trade_amount': 'trade_amount',
    'amplitude': 'amplitude',
    'price_change_pct': 'price_change_pct',
    'price_change_amount': 'price_change_amount',
    'turnover_rate': 'turnover_rate',
}

_FUND_FLOW_COLS = [
    'main_net_inflow_amount', 'main_net_inflow_pct',
    'huge_net_inflow_amount', 'huge_net_inflow_pct',
    'large_net_inflow_amount', 'large_net_inflow_pct',
    'medium_net_inflow_amount', 'medium_net_inflow_pct',
    'small_net_inflow_amount', 'small_net_inflow_pct',
]


def _fill_from(new_row: dict, src_row: pd.Series, col_map: dict[str, str]):
    """按 col_map 把 src_row 的值填入 new_row，缺失列自动跳过（保持 0.0 默认值）。"""
    for target_col, src_col in col_map.items():
        if src_col in src_row.index:
            new_row[target_col] = float(src_row.get(src_col, 0.0))


def merge_fund_flow(df: pd.DataFrame, stock_code: str) -> pd.DataFrame:
    """读本地资金流 Parquet → drop 重复列 → 按 date 左连接 merge。缺失列安全填 0.0。"""
    flow_df = load_stock_fund_flow(stock_code)
    if flow_df is None or flow_df.empty:
        for _c in _FUND_FLOW_COLS:
            df[_c] = 0.0
        return df
    flow_df = flow_df.drop(columns=[c for c in _FUND_DROP_COLS if c in flow_df.columns],
                           errors='ignore')
    df = df.merge(flow_df, on='date', how='left')
    for _c in _FUND_FLOW_COLS:
        if _c in df.columns:
            df[_c] = df[_c].fillna(0.0)
        else:
            df[_c] = 0.0
    return df


def append_today_row(df: pd.DataFrame, stock_code: str,
                     spot_df: pd.DataFrame,
                     fund_rank_df: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    给已 apply_contract 的纯行情 DataFrame 追加今日实时行情行。
    （不读 parquet，不做 schema 映射，只处理 df 拼接）

    若 spot_df 无此股票、或 df 最后一行已 >= 今日日期，则原样返回 df。
    若 fund_rank_df 有此股票的今日资金流（主力/超大单/大单/中单/小单 各净额+净占比），
    一并补进今日行。
    """
    if spot_df is None or stock_code not in spot_df.index:
        return df

    today_str = datetime.now().strftime('%Y-%m-%d')
    if pd.to_datetime(df['date'].iloc[-1]) >= pd.to_datetime(today_str):
        return df

    new_row = {col: 0.0 for col in df.columns}
    new_row.update({'date': pd.Timestamp(today_str), 'stock_code': stock_code})

    spot_row = spot_df.loc[stock_code]
    _fill_from(new_row, spot_row, _SPOT_COL_MAP)

    if fund_rank_df is not None and stock_code in fund_rank_df.index:
        rank_row = fund_rank_df.loc[stock_code]
        _fill_from(new_row, rank_row, {c: c for c in _FUND_FLOW_COLS})

    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date').reset_index(drop=True)
    return df


def attach_name_value(df: pd.DataFrame, stock_code: str,
                      spot_df: pd.DataFrame,
                      name_col: str = 'stock_name',
                      value_col: str = 'circulating_market_cap') -> pd.DataFrame:
    """给 DataFrame 附加 stock_name / stock_value 元信息列。"""
    if spot_df is not None and stock_code in spot_df.index:
        spot = spot_df.loc[stock_code]
        df['stock_name'] = spot.get(name_col, stock_code)
        df['stock_value'] = float(spot.get(value_col, 0.0))
    else:
        df['stock_name'] = stock_code
        df['stock_value'] = 0.0
    return df
