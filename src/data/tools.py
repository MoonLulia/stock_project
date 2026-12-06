"""行情数据工具：今日行拼接 + 元信息补充（纯 DataFrame 操作，不碰 parquet）。"""

# ---------- 标准库 ----------
from datetime import datetime

# ---------- 第三方库 ----------
import pandas as pd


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

    if fund_rank_df is not None and stock_code in fund_rank_df.index:
        rank_row = fund_rank_df.loc[stock_code]
        _FLOW_COLS = [
            'main_net_inflow_amount', 'main_net_inflow_pct',
            'huge_net_inflow_amount', 'huge_net_inflow_pct',
            'large_net_inflow_amount', 'large_net_inflow_pct',
            'medium_net_inflow_amount', 'medium_net_inflow_pct',
            'small_net_inflow_amount', 'small_net_inflow_pct',
        ]
        for _c in _FLOW_COLS:
            if _c in rank_row.index:
                new_row[_c] = float(rank_row.get(_c, 0.0))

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
