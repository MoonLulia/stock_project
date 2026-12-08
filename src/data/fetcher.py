"""akshare 接口统一入口：所有对外数据获取调用必须走这里，调用方不直接 import akshare。

统一契约（4 条铁律）：
  1. 所有异常原样上抛——不 catch、不降级、不 return None
  2. 空 df 原样返回——不做空→None 转换
  3. akshare 不守契约时防御——akshare 某些接口（如 stock_fund_flow_individual_hist_em）
     对"无数据"或"代理异常"返回 None 而非 empty DataFrame，fetcher 层统一做 None→pd.DataFrame()
     降级，确保对外永远返回 DataFrame，不让 None 泄漏到 updater/loader。
     （例子：5be0741 修复 100+ 只股票资金流因 None 炸在 new_df.empty）
  4. 列名校验——if not df.empty: check_akshare_cols(...)

proxy profile / 重试策略按反爬压力独立配置，不算契约（调用方不需要感知）。
"""

# ---------- 标准库 ----------
from datetime import datetime, timedelta
import logging

# ---------- 第三方库 ----------
import akshare as ak
import pandas as pd

# ---------- 本地模块 ----------
from src.data.akshare_contracts import (
    check_akshare_cols,
    STOCK_HIST_SCHEMA, FUND_FLOW_SCHEMA,
    MINUTE_SCHEMA, SPOT_SCHEMA,
    CYQ_SCHEMA, LHB_CN_COLS,
    FUND_FLOW_RANK_SCHEMA, HOT_RANK_SCHEMA,
    ETF_HIST_SCHEMA, ETF_SPOT_SCHEMA,
    LOF_HIST_SCHEMA, LOF_SPOT_SCHEMA,
    INDEX_HIST_EN_COLS, INDEX_INFO_EN_COLS, BOARD_NAME_CN_COLS, BOARD_CONS_CN_COLS,
    TRADE_CAL_COLS,
)
from src.proxy.network import default_proxy_manager

logger = logging.getLogger(__name__)


# ==================== 实时行情（scheduler 高频主路径） ====================

def fetch_realtime_spot():
    """拉取全 A 股实时行情（profile="spot"）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    内部: drop('序号')（东方财富分页索引，非股票属性）、check_akshare_cols。
    """
    default_proxy_manager.set_profile("spot")
    try:
        df = ak.stock_zh_a_spot_em()
        if '序号' in df.columns:
            df.drop(columns='序号', inplace=True)
        if not df.empty:
            check_akshare_cols(df, set(SPOT_SCHEMA.keys()), "stock_zh_a_spot_em (实时行情)")
        return df
    finally:
        default_proxy_manager.clear_profile()


# ==================== 日线行情（updater 批量拉取） ====================

def fetch_daily_hist(symbol, start_date, end_date, period='daily', adjust='qfq'):
    """拉取单只股票的日线行情（profile="hist"）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    default_proxy_manager.set_profile("hist")
    try:
        df = ak.stock_zh_a_hist_em(
            symbol=symbol, start_date=start_date,
            end_date=end_date, period=period, adjust=adjust,
        )
        if not df.empty:
            check_akshare_cols(df, set(STOCK_HIST_SCHEMA.keys()), f"stock_zh_a_hist_em ({symbol})")
        return df
    finally:
        default_proxy_manager.clear_profile()


# ==================== 分钟K线（实时拉取，不落盘，返回中文列名） ====================

def fetch_minute_hist(symbol, period='30', days=31):
    """拉取分钟K线（返回中文列名）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。

    Args:
        symbol: 6 位股票代码，如 '601318'
        period: '1'/'5'/'15'/'30'/'60'
        days: 拉最近 N 天
    """
    start_dt = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d 09:30:00')
    end_dt = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    df = ak.stock_zh_a_hist_min_em(
        symbol=symbol,
        start_date=start_dt,
        end_date=end_dt,
        period=period,
        adjust='qfq',
    )
    if not df.empty:
        check_akshare_cols(df, set(MINUTE_SCHEMA.keys()), f"stock_zh_a_hist_min_em ({symbol})")
    return df


# ==================== 资金流 ====================

def fetch_fund_flow(stock, market):
    """拉取单只股票的资金流（profile="fund"）。

    契约: akshare 内部因东方财富返回 null data 而炸的 TypeError/KeyError/IndexError
          降级为空 DataFrame（表示该股票无资金流数据）；其他异常（网络等）原样上抛。
    """
    default_proxy_manager.set_profile("fund")
    try:
        df = ak.stock_fund_flow_individual_hist_em(symbol=stock, market=market)
        if df is None:
            df = pd.DataFrame()
        if not df.empty:
            check_akshare_cols(df, set(FUND_FLOW_SCHEMA.keys()), f"stock_fund_flow_individual_hist_em ({stock})")
        return df
    except (TypeError, KeyError, IndexError) as e:
        logger.debug(f"资金流 {stock} ({market}): akshare 内部解析异常 {type(e).__name__}, 降级为空 DataFrame")
        return pd.DataFrame()
    finally:
        default_proxy_manager.clear_profile()


# ==================== 人气榜（stock_pool_resolver 动态选股） ====================

def fetch_hot_rank():
    """拉取东方财富人气榜前 100。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.stock_hot_rank_em()
    if not df.empty:
        check_akshare_cols(df, set(HOT_RANK_SCHEMA.keys()), "stock_hot_rank_em (人气榜)")
    return df


# ==================== ETF / LOF ====================

def fetch_etf_spot():
    """拉取 ETF 实时行情。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.fund_etf_spot_em()
    if not df.empty:
        check_akshare_cols(df, set(ETF_SPOT_SCHEMA.keys()), "fund_etf_spot_em (ETF 实时)")
    return df


def fetch_etf_hist(symbol, start_date, end_date, period='daily', adjust='qfq'):
    """拉取单只 ETF 日线行情。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.fund_etf_hist_em(
        symbol=symbol, start_date=start_date,
        end_date=end_date, period=period, adjust=adjust,
    )
    if not df.empty:
        check_akshare_cols(df, set(ETF_HIST_SCHEMA.keys()), f"fund_etf_hist_em ({symbol})")
    return df


def fetch_lof_spot():
    """拉取 LOF 实时行情。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.fund_lof_spot_em()
    if not df.empty:
        check_akshare_cols(df, set(LOF_SPOT_SCHEMA.keys()), "fund_lof_spot_em (LOF 实时)")
    return df


def fetch_lof_hist(symbol, start_date, end_date, period='daily', adjust='qfq'):
    """拉取单只 LOF 日线行情。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.fund_lof_hist_em(
        symbol=symbol, start_date=start_date,
        end_date=end_date, period=period, adjust=adjust,
    )
    if not df.empty:
        check_akshare_cols(df, set(LOF_HIST_SCHEMA.keys()), f"fund_lof_hist_em ({symbol})")
    return df


# ==================== 指数 ====================

def fetch_index_daily(symbol, start_date, end_date):
    """拉取指数日线行情。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.index_zh_daily_em(
        symbol=symbol, start_date=start_date, end_date=end_date,
    )
    if not df.empty:
        check_akshare_cols(df, INDEX_HIST_EN_COLS, f"index_zh_daily_em ({symbol})")
    return df


# ==================== 行业板块 ====================

def fetch_board_industry_name():
    """拉取所有行业板块列表。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.stock_board_industry_name_em()
    if not df.empty:
        check_akshare_cols(df, BOARD_NAME_CN_COLS, "stock_board_industry_name_em (行业板块)")
    return df


def fetch_board_industry_cons(symbol):
    """拉取单个行业板块的成分股。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.stock_board_industry_cons_em(symbol=symbol)
    if not df.empty:
        check_akshare_cols(df, BOARD_CONS_CN_COLS, f"stock_board_industry_cons_em ({symbol})")
    return df


# ==================== 筹码分布 ====================

def fetch_stock_cyq(stock_code, adjust):
    """拉取单只股票的筹码分布（近 90 个交易日）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.stock_cyq_em(symbol=stock_code, adjust=adjust)
    if not df.empty:
        check_akshare_cols(df, set(CYQ_SCHEMA.keys()), "stock_cyq_em (筹码分布)")
    return df


# ==================== 交易日历 ====================

def fetch_trade_calendar():
    """拉取交易日历（纯远程获取，不负责落盘缓存）。

    契约: 所有异常原样上抛，空 df 原样返回。
    """
    cal = ak.calendar_trade_date_hist_sina()
    if not cal.empty:
        check_akshare_cols(cal, TRADE_CAL_COLS, "calendar_trade_date_hist_sina (交易日历)")
    return cal


# ==================== 龙虎榜 ====================

def fetch_lhb_detail(start_date, end_date):
    """拉取指定日期区间的龙虎榜详情。

    参数: start_date / end_date — YYYYMMDD 字符串（由调用方决定查哪段）。
    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    result = ak.stock_lhb_detail_em(start_date=start_date, end_date=end_date)
    if not result.empty:
        check_akshare_cols(result, LHB_CN_COLS, "stock_lhb_detail_em (龙虎榜)")
    return result


# ==================== 个股资金流排名 ====================

def fetch_fund_flow_rank(indicator="今日"):
    """拉取个股资金流排名（profile="spot"，限流较严）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    内部: drop('序号')（东方财富分页索引，非股票属性）、check_akshare_cols。
    """
    default_proxy_manager.set_profile("spot")
    try:
        df = ak.stock_fund_flow_individual_rank_em(indicator=indicator)
        if '序号' in df.columns:
            df.drop(columns='序号', inplace=True)
        if not df.empty:
            check_akshare_cols(df, set(FUND_FLOW_RANK_SCHEMA.keys()), "stock_fund_flow_individual_rank_em (个股资金流排名)")
        return df
    finally:
        default_proxy_manager.clear_profile()


# ==================== 指数列表 ====================

def fetch_index_stock_info():
    """拉取所有 A 股指数列表（akshare 原生英文列）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.index_stock_info()
    if not df.empty:
        check_akshare_cols(df, INDEX_INFO_EN_COLS, "index_stock_info (指数列表)")
    return df