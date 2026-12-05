"""数据加载器：读取本地 Parquet、列名映射、基础清洗。"""

# ---------- 标准库 ----------
import logging
from datetime import datetime

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.paths import STOCK_DAILY_DIR, STOCK_FUND_FLOW_DIR, STOCK_INDICATORS_DIR, ETF_DAILY_DIR, LOF_DAILY_DIR
from src.utils.storage import (
    read_parquet_safe,
    atomic_write_parquet,
)
from src.data.akshare_contracts import (
    apply_contract,
    STOCK_HIST_SCHEMA, FUND_FLOW_SCHEMA,
    ETF_HIST_SCHEMA, LOF_HIST_SCHEMA,
)

logger = logging.getLogger(__name__)



def load_stock_data(stock_code, update_with_today_data=False,
                    spot_df=None):
    """
    读取单只股票的日线 Parquet，返回纯行情（不含资金流）。
    若 update_with_today_data 为 True，则尝试追加今日实时行情数据。
    """
    hist_df = read_parquet_safe(STOCK_DAILY_DIR / f"{stock_code}.parquet")
    if hist_df.empty:
        return pd.DataFrame()

    df = apply_contract(hist_df, STOCK_HIST_SCHEMA, sort_by='date',
                        expected_en_cols=set(STOCK_HIST_SCHEMA.values()))
    df['date'] = pd.to_datetime(df['date'])
    df = df.drop_duplicates(subset='date', keep='last').reset_index(drop=True)

    if update_with_today_data:
        df = _append_today_data(df, stock_code, spot_df)

    if spot_df is not None and stock_code in spot_df.index:
        spot = spot_df.loc[stock_code]
        df['stock_name'] = spot.get('stock_name', stock_code)
        df['stock_value'] = float(spot.get('circulating_market_cap', 0.0))
    else:
        df['stock_name'] = stock_code
        df['stock_value'] = 0.0
    return df


def load_stock_with_flow(stock_code, update_with_today_data=False,
                         spot_df=None, flow_rank_df=None):
    """
    读取单只股票的日线行情 + 历史资金流 merge 后返回。
    若 update_with_today_data 为 True，则今日数据也会从 flow_rank_df 补资金流列。

    注意：全项目目前没有策略/指标真正消费资金流列，这个函数是为未来预留的。
    当前默认走 load_stock_data（纯行情）。
    """
    hist_df = read_parquet_safe(STOCK_DAILY_DIR / f"{stock_code}.parquet")
    if hist_df.empty:
        return pd.DataFrame()

    flow_df = read_parquet_safe(STOCK_FUND_FLOW_DIR / f"{stock_code}.parquet")
    if not flow_df.empty:
        flow_df = flow_df.drop(columns=['收盘价', '涨跌幅'], errors='ignore')
        df = pd.merge(hist_df, flow_df, on='日期', how='left')
    else:
        df = hist_df

    column_map = {**STOCK_HIST_SCHEMA, **FUND_FLOW_SCHEMA}
    expected_cols = (set(STOCK_HIST_SCHEMA.values())
                     | (set(FUND_FLOW_SCHEMA.values()) - {'close_price', 'price_change_pct'}))
    df = apply_contract(df, column_map, sort_by='date',
                        expected_en_cols=expected_cols)
    df['date'] = pd.to_datetime(df['date'])
    df = df.drop_duplicates(subset='date', keep='last').reset_index(drop=True)

    if update_with_today_data:
        df = _append_today_data(df, stock_code, spot_df, flow_rank_df)

    if spot_df is not None and stock_code in spot_df.index:
        spot = spot_df.loc[stock_code]
        df['stock_name'] = spot.get('stock_name', stock_code)
        df['stock_value'] = float(spot.get('circulating_market_cap', 0.0))
    else:
        df['stock_name'] = stock_code
        df['stock_value'] = 0.0
    return df


def _append_today_data(df: pd.DataFrame, stock_code: str,
                       spot_df: pd.DataFrame = None,
                       flow_rank_df: pd.DataFrame = None) -> pd.DataFrame:
    """若今日数据尚未存在于 df 中，则追加一行（从实时行情取数，可选资金流补全）"""
    if spot_df is None or stock_code not in spot_df.index:
        return df

    today_str = datetime.now().strftime('%Y-%m-%d')
    last_date = df['date'].iloc[-1]
    if pd.to_datetime(last_date) >= pd.to_datetime(today_str):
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

    if flow_rank_df is not None and stock_code in flow_rank_df.index:
        flow = flow_rank_df.loc[stock_code]
        new_row.update({
            'main_net_inflow_amount': float(flow.get('main_net_inflow_amount', 0.0)),
            'main_net_inflow_pct': float(flow.get('main_net_inflow_pct', 0.0)),
            'huge_net_inflow_amount': float(flow.get('huge_net_inflow_amount', 0.0)),
            'huge_net_inflow_pct': float(flow.get('huge_net_inflow_pct', 0.0)),
            'large_net_inflow_amount': float(flow.get('large_net_inflow_amount', 0.0)),
            'large_net_inflow_pct': float(flow.get('large_net_inflow_pct', 0.0)),
            'medium_net_inflow_amount': float(flow.get('medium_net_inflow_amount', 0.0)),
            'medium_net_inflow_pct': float(flow.get('medium_net_inflow_pct', 0.0)),
            'small_net_inflow_amount': float(flow.get('small_net_inflow_amount', 0.0)),
            'small_net_inflow_pct': float(flow.get('small_net_inflow_pct', 0.0)),
        })

    today_df = pd.DataFrame([new_row])
    df = pd.concat([df, today_df], ignore_index=True)
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date').reset_index(drop=True)
    return df

def load_etf_data(stock_code, update_with_today_data=False, etf_spot_df=None):
    """加载并预处理单只ETF数据（Parquet）"""
    try:
        df = read_parquet_safe(ETF_DAILY_DIR / f"{stock_code}.parquet")
        if df.empty:
            return None
        df = apply_contract(df, ETF_HIST_SCHEMA, sort_by='date', expected_en_cols=set(ETF_HIST_SCHEMA.values()))
        df['date'] = pd.to_datetime(df['date'])
        df = df.drop_duplicates(subset='date', keep='last').reset_index(drop=True)

        if update_with_today_data:
            current_date = datetime.now().strftime('%Y-%m-%d')
            if df['date'].iloc[-1] < pd.to_datetime(current_date):
                today_row = {col: 0.0 for col in df.columns}
                today_row.update({'date': current_date, 'stock_code': stock_code})
                if etf_spot_df is not None and stock_code in etf_spot_df.index:
                    spot = etf_spot_df.loc[stock_code]
                    today_row.update({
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
                today_df = pd.DataFrame([today_row])
                df = pd.concat([df, today_df], ignore_index=True)
                df.sort_values('date', inplace=True)
                df.reset_index(drop=True, inplace=True)

        if etf_spot_df is not None and stock_code in etf_spot_df.index:
            spot = etf_spot_df.loc[stock_code]
            df['stock_value'] = float(spot.get('circulating_market_cap', 0.0))
            df['stock_name'] = spot.get('etf_name', stock_code)
        else:
            df['stock_value'] = 0.0
            df['stock_name'] = '无对应名称'
        return df
    except Exception as e:
        logger.error(f"加载ETF {stock_code} 失败: {e}")
        return None

def load_lof_data(stock_code, update_with_today_data=False, lof_spot_df=None):
    """加载并预处理单只LOF数据（Parquet）"""
    try:
        df = read_parquet_safe(LOF_DAILY_DIR / f"{stock_code}.parquet")
        if df.empty:
            return None
        df = apply_contract(df, LOF_HIST_SCHEMA, sort_by='date', expected_en_cols=set(LOF_HIST_SCHEMA.values()))
        df['date'] = pd.to_datetime(df['date'])
        df = df.drop_duplicates(subset='date', keep='last').reset_index(drop=True)

        if update_with_today_data:
            current_date = datetime.now().strftime('%Y-%m-%d')
            if df['date'].iloc[-1] < pd.to_datetime(current_date):
                today_row = {col: 0.0 for col in df.columns}
                today_row.update({'date': current_date, 'stock_code': stock_code})
                if lof_spot_df is not None and stock_code in lof_spot_df.index:
                    spot = lof_spot_df.loc[stock_code]
                    today_row.update({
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
                today_df = pd.DataFrame([today_row])
                df = pd.concat([df, today_df], ignore_index=True)
                df.sort_values('date', inplace=True)
                df.reset_index(drop=True, inplace=True)

        if lof_spot_df is not None and stock_code in lof_spot_df.index:
            spot = lof_spot_df.loc[stock_code]
            df['stock_value'] = float(spot.get('circulating_market_cap', 0.0))
            df['stock_name'] = spot.get('lof_name', stock_code)
        else:
            df['stock_value'] = 0.0
            df['stock_name'] = '无对应名称'
        return df
    except Exception as e:
        logger.error(f"加载LOF {stock_code} 失败: {e}")
        return None
