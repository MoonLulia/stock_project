"""akshare 接口统一入口：所有对外数据获取调用必须走这里，调用方不直接 import akshare。

统一契约（3 条铁律）：
  1. 所有异常原样上抛——不 catch、不降级、不 return None
  2. 空 df 原样返回——不做空→None 转换
  3. 列名校验——if not df.empty: check_akshare_cols(...)

proxy profile / 重试策略按反爬压力独立配置，不算契约（调用方不需要感知）。
"""

# ---------- 标准库 ----------
import time
from datetime import datetime, timedelta
import logging

# ---------- 第三方库 ----------
import akshare as ak

# ---------- 本地模块 ----------
from src.data.akshare_contracts import (
    check_akshare_cols,
    MINUTE_CN_COLS, SPOT_CN_COLS,
    CYQ_CN_COLS, STOCK_HIST_CN_COLS, LHB_CN_COLS,
    FUND_FLOW_CN_COLS, HOT_RANK_CN_COLS,
    ETF_HIST_CN_COLS, ETF_SPOT_CN_COLS,
    LOF_HIST_CN_COLS, LOF_SPOT_CN_COLS,
    INDEX_HIST_EN_COLS, BOARD_NAME_CN_COLS, BOARD_CONS_CN_COLS,
)
from src.proxy.proxy import default_proxy_manager
from src.utils.paths import TRADE_CAL_PARQUET
from src.utils.storage import read_parquet_safe, atomic_write_parquet

logger = logging.getLogger(__name__)


# ==================== 实时行情（scheduler 高频主路径） ====================

def fetch_realtime_spot():
    """拉取全 A 股实时行情（profile="spot"）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    内部: drop('序号')、drop_duplicates、check_akshare_cols。
    """
    default_proxy_manager.set_profile("spot")
    try:
        df = ak.stock_zh_a_spot_em()
        if '序号' in df.columns:
            df.drop(columns='序号', inplace=True)
        df.drop_duplicates(inplace=True)
        if not df.empty:
            check_akshare_cols(df, SPOT_CN_COLS, "stock_zh_a_spot_em (实时行情)")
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
            check_akshare_cols(df, STOCK_HIST_CN_COLS, f"stock_zh_a_hist_em ({symbol})")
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
        check_akshare_cols(df, MINUTE_CN_COLS, f"stock_zh_a_hist_min_em ({symbol})")
    return df


# ==================== 资金流 ====================

def fetch_fund_flow(stock, market):
    """拉取单只股票的资金流（profile="fund"）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    default_proxy_manager.set_profile("fund")
    try:
        df = ak.stock_fund_flow_individual_hist_em(symbol=stock, market=market)
        if not df.empty:
            check_akshare_cols(df, FUND_FLOW_CN_COLS, f"stock_fund_flow_individual_hist_em ({stock})")
        return df
    finally:
        default_proxy_manager.clear_profile()


# ==================== 人气榜（stock_pool_resolver 动态选股） ====================

def fetch_hot_rank():
    """拉取东方财富人气榜前 100。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.stock_hot_rank_em()
    if not df.empty:
        check_akshare_cols(df, HOT_RANK_CN_COLS, "stock_hot_rank_em (人气榜)")
    return df


# ==================== ETF / LOF ====================

def fetch_etf_spot():
    """拉取 ETF 实时行情（含 drop_duplicates）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.fund_etf_spot_em()
    df.drop_duplicates(inplace=True)
    if not df.empty:
        check_akshare_cols(df, ETF_SPOT_CN_COLS, "fund_etf_spot_em (ETF 实时)")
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
        check_akshare_cols(df, ETF_HIST_CN_COLS, f"fund_etf_hist_em ({symbol})")
    return df


def fetch_lof_spot():
    """拉取 LOF 实时行情（含 drop_duplicates）。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    df = ak.fund_lof_spot_em()
    df.drop_duplicates(inplace=True)
    if not df.empty:
        check_akshare_cols(df, LOF_SPOT_CN_COLS, "fund_lof_spot_em (LOF 实时)")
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
        check_akshare_cols(df, LOF_HIST_CN_COLS, f"fund_lof_hist_em ({symbol})")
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
    重试耗尽后 raise。
    """
    try_time = 0
    while True:
        if try_time < 3:
            try:
                df = ak.stock_cyq_em(symbol=stock_code, adjust=adjust)
                check_akshare_cols(df, CYQ_CN_COLS, "stock_cyq_em (筹码分布)")
                return df
            except Exception as e:
                logger.warning(f"获取股票{stock_code}筹码分布错误,正在重试... {e}")
                try_time += 1
                time.sleep(15)
        else:
            logger.error(f"获取股票{stock_code}筹码分布失败超过3次")
            raise


# ==================== 工具函数 ====================

def _get_trade_calendar():
    """获取交易日历：本地 Parquet 缓存，超过 30 天再从 akshare 更新。

    交易日历变化极慢（一年仅几个调休日），没必要每次远程拉 8797 行。
    """
    if TRADE_CAL_PARQUET.exists():
        mtime = datetime.fromtimestamp(TRADE_CAL_PARQUET.stat().st_mtime)
        if (datetime.now() - mtime) < timedelta(days=30):
            cal = read_parquet_safe(TRADE_CAL_PARQUET)
            if not cal.empty:
                return cal

    cal = ak.calendar_trade_date_hist_sina()
    atomic_write_parquet(cal, TRADE_CAL_PARQUET)
    return cal


# ==================== 龙虎榜 ====================

def get_stock_lhb_detail():
    """拉取最近一个已过去的交易日的龙虎榜详情。

    契约: 所有异常原样上抛，空 df 原样返回，调用方自行降级。
    """
    trade_cal = _get_trade_calendar()
    today = datetime.now().date()
    past_dates = [d for d in trade_cal['trade_date'] if d < today]
    latest = past_dates[-1].strftime('%Y%m%d')

    result = ak.stock_lhb_detail_em(start_date=latest, end_date=latest)
    check_akshare_cols(result, LHB_CN_COLS, "stock_lhb_detail_em (龙虎榜)")
    return result