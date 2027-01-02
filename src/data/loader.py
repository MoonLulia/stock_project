"""行情数据加载器：从本地 Parquet 读取历史行情 / 指标缓存 / 静态表。

本模块是 data 层唯一公开的本地数据读取接口，业务层所有本地 parquet 读取
都应通过这里暴露的函数进行，禁止在业务代码里直接 read_parquet / 拼路径。
"""

# ---------- 标准库 ----------
import logging

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.paths import (
    STOCK_DAILY_HIST_DIR, ETF_DAILY_HIST_DIR, LOF_DAILY_HIST_DIR, STOCK_INDICATORS_DIR,
    STOCK_SPOT_PARQUET, BOARD_INDUSTRY_PARQUET, TRADE_CAL_PARQUET,
    STOCK_FUND_FLOW_DIR, STOCK_FUND_RANK_PARQUET,
)
from src.utils.storage import read_parquet_safe
from src.data.akshare_contracts import (
    apply_contract,
    STOCK_HIST_SCHEMA, ETF_HIST_SCHEMA, LOF_HIST_SCHEMA,
    SPOT_SCHEMA, BOARD_CONS_SCHEMA,
    FUND_FLOW_SCHEMA, FUND_FLOW_RANK_SCHEMA,
)

logger = logging.getLogger(__name__)


def load_stock_history(stock_code: str) -> pd.DataFrame | None:
    """读取单只股票的日线历史行情（apply_contract 转英文列名，按 date 升序）。"""
    path = STOCK_DAILY_HIST_DIR / f"{stock_code}.parquet"
    df = read_parquet_safe(path)
    if df is None or df.empty:
        return None
    try:
        df = apply_contract(df, STOCK_HIST_SCHEMA,
                            expected_en_cols=set(STOCK_HIST_SCHEMA.values()))
    except ValueError as e:
        raise ValueError(f"列名校验失败 {path}: {e}") from e
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date').reset_index(drop=True)
    return df


def load_etf_history(etf_code: str) -> pd.DataFrame | None:
    """读取 ETF 日线历史行情（apply_contract 转英文列名，按 date 升序）。"""
    path = ETF_DAILY_HIST_DIR / f"{etf_code}.parquet"
    df = read_parquet_safe(path)
    if df is None or df.empty:
        return None
    try:
        df = apply_contract(df, ETF_HIST_SCHEMA,
                            expected_en_cols=set(ETF_HIST_SCHEMA.values()))
    except ValueError as e:
        raise ValueError(f"列名校验失败 {path}: {e}") from e
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date').reset_index(drop=True)
    return df


def load_lof_history(lof_code: str) -> pd.DataFrame | None:
    """读取 LOF 日线历史行情（apply_contract 转英文列名，按 date 升序）。"""
    path = LOF_DAILY_HIST_DIR / f"{lof_code}.parquet"
    df = read_parquet_safe(path)
    if df is None or df.empty:
        return None
    try:
        df = apply_contract(df, LOF_HIST_SCHEMA,
                            expected_en_cols=set(LOF_HIST_SCHEMA.values()))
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


def load_stock_spot_snapshot() -> pd.DataFrame | None:
    """读取全市场实时行情截面快照（当天一次性，所有股票一行，已 apply_contract 转英文列名）。"""
    df = read_parquet_safe(STOCK_SPOT_PARQUET)
    if df is None or df.empty:
        logger.warning("实时行情快照为空或不存在")
        return None
    try:
        df = apply_contract(df, SPOT_SCHEMA,
                            expected_en_cols=set(SPOT_SCHEMA.values()))
    except ValueError as e:
        raise ValueError(f"列名校验失败 {STOCK_SPOT_PARQUET}: {e}") from e
    return df


def load_board_industry() -> pd.DataFrame | None:
    """读取行业板块成分映射表（静态低频数据，已 apply_contract 转英文列名）。"""
    df = read_parquet_safe(BOARD_INDUSTRY_PARQUET)
    if df is None or df.empty:
        logger.warning("行业板块映射表为空或不存在")
        return None
    try:
        df = apply_contract(df, BOARD_CONS_SCHEMA,
                            expected_en_cols=set(BOARD_CONS_SCHEMA.values()))
    except ValueError as e:
        raise ValueError(f"列名校验失败 {BOARD_INDUSTRY_PARQUET}: {e}") from e
    return df


def load_trade_calendar() -> pd.DataFrame | None:
    """读取交易日历（列名已是英文，无需 apply_contract）。"""
    df = read_parquet_safe(TRADE_CAL_PARQUET)
    if df is None or df.empty:
        logger.warning("交易日历为空或不存在")
        return None
    return df


def load_stock_fund_flow(stock_code: str) -> pd.DataFrame | None:
    """读取单只股票的资金流时间序列（apply_contract 转英文列名，按 date 升序）。

    盘后由 updater.update_stock_fund_flow() 批量落盘到 stock_fund_flow/{code}.parquet。
    未来策略需要主力净流入等资金维度指标时，通过本接口获取后按需 merge。
    """
    path = STOCK_FUND_FLOW_DIR / f"{stock_code}.parquet"
    df = read_parquet_safe(path)
    if df is None or df.empty:
        return None
    try:
        df = apply_contract(df, FUND_FLOW_SCHEMA,
                            expected_en_cols=set(FUND_FLOW_SCHEMA.values()))
    except ValueError as e:
        raise ValueError(f"列名校验失败 {path}: {e}") from e
    df['date'] = pd.to_datetime(df['date'])
    df = df.sort_values('date').reset_index(drop=True)
    return df


def load_fund_flow_rank() -> pd.DataFrame | None:
    """读取全市场个股资金流排名截面快照。

    由 updater.update_fund_flow_rank() 落盘到 fund_flow_rank.parquet。
    未来策略需要主力净流入排名等全市场资金维度数据时，通过本接口获取。
    """
    df = read_parquet_safe(STOCK_FUND_RANK_PARQUET)
    if df is None or df.empty:
        logger.warning("个股资金流排名为空或不存在")
        return None
    try:
        df = apply_contract(df, FUND_FLOW_RANK_SCHEMA,
                            expected_en_cols=set(FUND_FLOW_RANK_SCHEMA.values()))
    except ValueError as e:
        raise ValueError(f"列名校验失败 {STOCK_FUND_RANK_PARQUET}: {e}") from e
    return df
