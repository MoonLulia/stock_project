"""股票池解析器：根据配置解析待回测的股票代码列表，支持全市场/板块名/自定义列表三种模式。"""

# ---------- 标准库 ----------
import logging
from typing import Any, List

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.storage import read_parquet_safe
from src.utils.paths import BOARD_INDUSTRY_PARQUET
from src.data.akshare_contracts import (
    apply_contract, BOARD_CONS_COLUMN_MAP, BOARD_CONS_EN_COLS,
)

logger = logging.getLogger(__name__)


class StockPoolResolver:
    """股票池解析器

    负责将 strategy_config['stock_pool'] 解析为具体的股票代码列表。
    支持三种模式：
    - 'all': 使用已清洗（ST/前缀过滤）的全市场股票
    - str (板块名): 从板块成分表自动解析
    - list: 自定义股票代码列表（不做额外过滤）
    """

    def __init__(self, strategy_config: dict):
        self._stock_pool_config = strategy_config.get('stock_pool', 'all')

    def resolve(self, spot_df: pd.DataFrame) -> List[str]:
        """解析股票池，返回 6 位字符串格式的股票代码列表（去重、保留原顺序）。

        参数:
            spot_df: 已清洗（ST/前缀过滤）的行情快照 DataFrame，需含 'stock_code' 列

        返回:
            list[str]: 6 位股票代码列表（字符串格式，含前导零）
        """
        config = self._stock_pool_config

        if config == 'all':
            raw_list = spot_df['stock_code'].tolist()
            logger.info(f"使用全市场股票池（{len(raw_list)} 只）")

        elif isinstance(config, str):
            raw_list = self._resolve_board_stocks(config)
            logger.info(f"使用板块「{config}」股票池（{len(raw_list)} 只）")

        elif isinstance(config, list):
            raw_list = config
            logger.info(
                f"使用自定义股票池（{len(raw_list)} 只）: "
                f"{raw_list[:5]}{'...' if len(raw_list) > 5 else ''}"
            )

        else:
            raw_list = spot_df['stock_code'].tolist()
            logger.warning(
                f"未知 stock_pool 类型: {type(config)}，回退到全市场（{len(raw_list)} 只）"
            )

        normalized = [c for c in raw_list]
        return list(dict.fromkeys(normalized))

    @staticmethod
    def _resolve_board_stocks(board_name: str) -> list:
        """从板块成分表解析指定板块的全部股票代码。

        参数:
            board_name: 板块名称（如 '贵金属'）

        返回:
            list: 股票代码列表（整数格式，后续统一 zfill(6)）
        """
        try:
            board_df = read_parquet_safe(BOARD_INDUSTRY_PARQUET)
            board_df = apply_contract(board_df, BOARD_CONS_COLUMN_MAP, expected_en_cols=BOARD_CONS_EN_COLS)
            if 'board_name' not in board_df.columns or 'stock_code' not in board_df.columns:
                logger.error(
                    f"板块成分表列缺失，期望 ['board_name', 'stock_code']，"
                    f"实际: {board_df.columns.tolist()}"
                )
                return []
            sub = board_df[board_df['board_name'] == board_name]
            if sub.empty:
                all_boards = sorted(board_df['board_name'].unique().tolist())
                logger.error(
                    f"板块「{board_name}」未找到！可用板块共 {len(all_boards)} 个，"
                    f"部分: {all_boards[:10]}..."
                )
                return []
            return sub['stock_code'].unique().tolist()
        except Exception as e:
            logger.error(f"解析板块「{board_name}」失败: {e}")
            return []