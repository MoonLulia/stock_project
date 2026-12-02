"""实盘专用股票池解析器（独立于回测层，不 import 回测模块）：支持全市场/板块名/自定义列表/动态人气榜四种模式。"""

# ---------- 标准库 ----------
import logging
from typing import Any, List

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.data.fetcher import fetch_hot_rank
from src.utils.storage import read_parquet_safe
from src.utils.paths import BOARD_INDUSTRY_PARQUET
from src.utils.stock_code import coerce_code
from src.data.akshare_contracts import (
    apply_contract,
    BOARD_CONS_COLUMN_MAP, BOARD_CONS_EN_COLS,
    FUND_FLOW_RANK_COLUMN_MAP, FUND_FLOW_RANK_EN_COLS,
)

logger = logging.getLogger(__name__)

HOT_RANK_MODE = 'hot_rank_top100'


def resolve_stock_pool(stock_pool_config: Any, spot_df: pd.DataFrame) -> List[str]:
    """解析实盘股票池，返回 6 位字符串格式的股票代码白名单（去重）。

    关键设计原则：用户明确选择非 'all' 模式 = 明确指定选股边界，解析失败时
    返回空列表（而非 fallback 全市场），确保不越界买股票池外的股票。

    参数:
        stock_pool_config: TradingConfig.stock_pool 字段值，支持四种：
            'all'           → 全市场（直接返回 spot_df 全部代码，不做额外处理）
            'hot_rank_top100' → 东方财富人气榜前 100（akshare 实时拉取，失败返回空列表）
            str (板块名)    → 从 BOARD_INDUSTRY_PARQUET 解析成分股（静态，找不到返回空列表）
            list[str]       → 自定义代码列表
        spot_df: 实盘本轮行情快照 DataFrame（含 'stock_code' 列），仅 'all' 模式直接使用

    返回:
        list[str]: 6 位股票代码列表（字符串格式，含前导零，已去重）
                   空列表 = 本轮选股阶段应输出空代码（不买任何新股票）
    """
    if stock_pool_config == 'all':
        _log_info(f"股票池模式: 全市场（spot_df 全部 {len(spot_df)} 只）")
        return _normalize_list(spot_df['stock_code'].tolist())

    if stock_pool_config == HOT_RANK_MODE:
        codes = _resolve_hot_rank()
        if codes:
            _log_info(f"股票池模式: 东方财富人气榜前100（解析得 {len(codes)} 只）")
            return codes
        logger.error("⚠️ 人气榜解析失败，本轮白名单为空 → 不会买入股票池外的票（卖出照常）")
        return []

    if isinstance(stock_pool_config, str):
        codes = _resolve_board_stocks(stock_pool_config)
        if codes:
            _log_info(f"股票池模式: 板块「{stock_pool_config}」（{len(codes)} 只）")
            return codes
        logger.error(f"⚠️ 板块「{stock_pool_config}」未找到或解析失败，本轮白名单为空 → 不会买入股票池外的票（卖出照常）")
        return []

    if isinstance(stock_pool_config, list):
        codes = _normalize_list(stock_pool_config)
        if codes:
            _log_info(f"股票池模式: 自定义列表（{len(codes)} 只）")
        else:
            logger.warning("自定义 list 为空，本轮白名单为空")
        return codes

    logger.warning(
        f"未知 stock_pool 类型: {type(stock_pool_config)}（值={stock_pool_config!r}），fallback 到全市场"
    )
    return _normalize_list(spot_df['stock_code'].tolist())


def _log_info(msg: str):
    if logger.isEnabledFor(logging.INFO):
        logger.info(msg)


def _resolve_hot_rank() -> List[str]:
    """实时拉取东方财富人气榜前 100，返回剥除 SZ/SH 前缀的 6 位代码列表。

    - 期望返回列: ['当前排名', '代码', '股票名称', '最新价', '涨跌额', '涨跌幅']
    - 代码格式: 'SZ002242' / 'SH600722'（剥掉 2 位前缀）
    - fetch_hot_rank 不吞异常，这里自己降级——异常时返回空列表
    """
    try:
        df = fetch_hot_rank()
    except Exception as e:
        logger.error(f"人气榜拉取异常（{type(e).__name__}）: {e}")
        return []
    if df is None or len(df) == 0:
        logger.error(f"人气榜返回异常: {type(df)}, columns={df.columns.tolist() if df is not None else 'None'}")
        return []

    df = apply_contract(df, FUND_FLOW_RANK_COLUMN_MAP, expected_en_cols=FUND_FLOW_RANK_EN_COLS)
    if 'stock_code' not in df.columns:
        logger.error(f"人气榜翻译后缺 stock_code 列，实际列: {df.columns.tolist()}")
        return []

    raw_codes = df['stock_code'].astype(str).tolist()
    return _normalize_list(raw_codes)


def _resolve_board_stocks(board_name: str) -> List[str]:
    """从板块成分表 CSV 解析指定板块的成分股代码列表（静态，无需 akshare）。"""
    try:
        board_df = read_parquet_safe(BOARD_INDUSTRY_PARQUET)
        board_df = apply_contract(board_df, BOARD_CONS_COLUMN_MAP, expected_en_cols=BOARD_CONS_EN_COLS)
        if board_df.empty or 'board_name' not in board_df.columns or 'stock_code' not in board_df.columns:
            logger.error(
                f"板块成分表列缺失，期望 ['board_name', 'stock_code']，"
                f"实际: {board_df.columns.tolist() if not board_df.empty else 'EMPTY'}"
            )
            return []
        sub = board_df[board_df['board_name'] == board_name]
        if sub.empty:
            all_boards = sorted(board_df['board_name'].unique().tolist())
            logger.error(
                f"板块「{board_name}」未找到！可用板块共 {len(all_boards)} 个"
            )
            return []
        return _normalize_list(sub['stock_code'].tolist())
    except Exception as e:
        logger.error(f"解析板块「{board_name}」失败: {e}")
        return []


def _normalize_list(raw: List[Any]) -> List[str]:
    normalized = [coerce_code(c) for c in raw]
    return list(dict.fromkeys(normalized))


__all__ = ['resolve_stock_pool', 'HOT_RANK_MODE']