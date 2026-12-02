"""akshare 接口统一入口：所有对外数据获取调用必须走这里，调用方不直接 import akshare。

每个函数保留自己的 proxy profile / 重试策略 / 清洗逻辑——不强制统一行为，
只强制统一入口。feess.py 模式复制：数据源调用只改 fetcher.py 一处。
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
    MINUTE_CN_COLS,
    CYQ_CN_COLS, STOCK_HIST_CN_COLS, LHB_CN_COLS,
    FUND_FLOW_CN_COLS, ETF_HIST_CN_COLS, LOF_HIST_CN_COLS,
    INDEX_HIST_EN_COLS, BOARD_NAME_CN_COLS, BOARD_CONS_CN_COLS,
)
from src.proxy.proxy import default_proxy_manager
from src.proxy.akshare_src.func import OutsideTradingWindowError

logger = logging.getLogger(__name__)


# ==================== 实时行情（scheduler 高频主路径） ====================

def fetch_realtime_spot():
    """拉取全 A 股实时行情。

    内部处理: profile="spot"、drop('序号')、drop_duplicates、
    OutsideTradingWindowError + Exception 吞掉后 return None。
    永远不 set_index——索引由调用方按需设置。

    返回:
        DataFrame（未加索引），失败返回 None。
    """
    default_proxy_manager.set_profile("spot")
    try:
        df = ak.stock_zh_a_spot_em()
        if '序号' in df.columns:
            df.drop(columns='序号', inplace=True)
        df.drop_duplicates(inplace=True)
        return df
    except OutsideTradingWindowError as e:
        logger.warning(f"行情获取跨越交易时段边界，放弃本轮（{e}）")
        return None
    except Exception as e:
        logger.error(f"行情获取异常（{type(e).__name__}）: {e}")
        return None
    finally:
        default_proxy_manager.clear_profile()


# ==================== 日线行情（updater 批量拉取） ====================

def fetch_daily_hist(symbol, start_date, end_date, period='daily', adjust='qfq'):
    """拉取单只股票的日线行情（profile="hist"）。"""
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
    """拉取分钟K线（返回中文列名，和其他 fetcher 函数风格一致）。

    调用方拿到后如果要算指标，需要自己 sort_values + rename 英文列。
    （loader.prepare_minute_df 提供了这个消费侧准备步骤。）

    Args:
        symbol: 6 位股票代码，如 '601318'
        period: '1'/'5'/'15'/'30'/'60'
        days: 拉最近 N 天

    Returns:
        pd.DataFrame (中文列名: 时间, 开盘, 收盘, 最高, 最低, ...)
        或 None（拉取失败 / 数据不足）
    """
    if not symbol:
        return None

    try:
        start_dt = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d 09:30:00')
        end_dt = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        df = ak.stock_zh_a_hist_min_em(
            symbol=symbol,
            start_date=start_dt,
            end_date=end_dt,
            period=period,
            adjust='qfq',
        )
    except Exception as e:
        logger.warning(f"分钟K线拉取失败 [{symbol}]: {type(e).__name__}: {e}")
        return None

    if df is None or df.empty:
        return None

    check_akshare_cols(df, MINUTE_CN_COLS, f"stock_zh_a_hist_min_em ({symbol})")

    return df


# ==================== 资金流 ====================

def fetch_fund_flow(stock, market):
    """拉取单只股票的资金流（profile="fund"）。"""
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

    不捕获异常——由调用方决定异常时的降级策略（返回空列表 / 重试 / 崩溃）。
    返回 None / 空 / 缺 '代码' 列是 akshare 的返回值问题，不是异常，原样返回。
    """
    df = ak.stock_hot_rank_em()
    return df


# ==================== ETF / LOF ====================

def fetch_etf_spot():
    """拉取 ETF 实时行情（含 drop_duplicates）。"""
    df = ak.fund_etf_spot_em()
    df.drop_duplicates(inplace=True)
    return df


def fetch_etf_hist(symbol, start_date, end_date, period='daily', adjust='qfq'):
    """拉取单只 ETF 日线行情。"""
    df = ak.fund_etf_hist_em(
        symbol=symbol, start_date=start_date,
        end_date=end_date, period=period, adjust=adjust,
    )
    if not df.empty:
        check_akshare_cols(df, ETF_HIST_CN_COLS, f"fund_etf_hist_em ({symbol})")
    return df


def fetch_lof_spot():
    """拉取 LOF 实时行情（含 drop_duplicates）。"""
    df = ak.fund_lof_spot_em()
    df.drop_duplicates(inplace=True)
    return df


def fetch_lof_hist(symbol, start_date, end_date, period='daily', adjust='qfq'):
    """拉取单只 LOF 日线行情。"""
    df = ak.fund_lof_hist_em(
        symbol=symbol, start_date=start_date,
        end_date=end_date, period=period, adjust=adjust,
    )
    if not df.empty:
        check_akshare_cols(df, LOF_HIST_CN_COLS, f"fund_lof_hist_em ({symbol})")
    return df


# ==================== 指数 ====================

def fetch_index_daily(symbol, start_date, end_date):
    """拉取指数日线行情。"""
    df = ak.stock_zh_index_daily_em(
        symbol=symbol, start_date=start_date, end_date=end_date,
    )
    if not df.empty:
        check_akshare_cols(df, INDEX_HIST_EN_COLS, f"stock_zh_index_daily_em ({symbol})")
    return df


# ==================== 行业板块 ====================

def fetch_board_industry_name():
    """拉取所有行业板块列表。"""
    df = ak.stock_board_industry_name_em()
    check_akshare_cols(df, BOARD_NAME_CN_COLS, "stock_board_industry_name_em (行业板块)")
    return df


def fetch_board_industry_cons(symbol):
    """拉取单个行业板块的成分股。"""
    df = ak.stock_board_industry_cons_em(symbol=symbol)
    check_akshare_cols(df, BOARD_CONS_CN_COLS, f"stock_board_industry_cons_em ({symbol})")
    return df


# ==================== 筹码分布（原 fetcher 已有，保留不动） ====================

def fetch_stock_cyq_em_df(stock_code, adjust):
    """拉取单只股票的筹码分布（近 90 个交易日）。"""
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
            logger.error(f"获取股票{stock_code}筹码分布失败超过3次,跳过")
            return None


# ==================== 龙虎榜（原 fetcher 已有，保留不动） ====================

def get_stock_lhb_detail_em_df():
    """拉取最近两个交易日的龙虎榜详情。"""
    stock_code = "000001"
    start_date = "19900101"
    end_date = datetime.now().strftime('%Y%m%d')
    period = "daily"
    adjust = "qfq"

    stock_zh_a_hist_df_daily = ak.stock_zh_a_hist_em(
        symbol=stock_code, start_date=start_date, end_date=end_date, period=period, adjust=adjust
    )
    check_akshare_cols(stock_zh_a_hist_df_daily, STOCK_HIST_CN_COLS, "stock_zh_a_hist_em (日线, 龙虎榜辅助)")
    i = len(stock_zh_a_hist_df_daily) - 1
    date_list = stock_zh_a_hist_df_daily["日期"]
    start_date = date_list[i - 1].strftime('%Y%m%d')
    end_date = date_list[i].strftime('%Y%m%d')

    result = ak.stock_lhb_detail_em(start_date=start_date, end_date=end_date)
    check_akshare_cols(result, LHB_CN_COLS, "stock_lhb_detail_em (龙虎榜)")
    return result