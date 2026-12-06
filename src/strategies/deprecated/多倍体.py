"""
@file: src/strategies/deprecated/多倍体.py
@description:
    多倍体策略(回测 + 实盘)
    - 统一类: DuoBeiTiStrategy (BaseStrategy)
    - 行业过滤 + 时间窗口
"""

import logging

# ---------- 本地模块 ----------
from src.utils.paths import BOARD_INDUSTRY_PARQUET
from src.utils.storage import read_parquet_safe
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class

logger = logging.getLogger(__name__)
STRATEGY_NAME = "多倍体"

_ALLOWED_BOARDS = ["电子化学品Ⅱ", "电子化学品Ⅲ", "玻璃玻纤", "煤炭开采", "贵金属", "橡胶", "化学纤维"]
_ALLOWED_STOCKS = set()
try:
    _board_df = read_parquet_safe(BOARD_INDUSTRY_PARQUET)
    _filtered = _board_df[_board_df['板块名称'].isin(_ALLOWED_BOARDS)]
    _ALLOWED_STOCKS = set(_filtered['股票代码'].tolist())
except Exception:
    _ALLOWED_STOCKS = None


@register_strategy_class
class DuoBeiTiStrategy(BaseStrategy):
    excel_fields = []

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 0
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        if (ind.low_price[i] <= ind.close_price[i] <= ind.high_price[i] and
            (ind.close_price[i] / ind.close_price[i - 1]) < 1.095 and
            4 >= ind.dif[i] >= 0.06 and
            (ind.dif[i] - ind.dif[i - 1]) > 0 and
            (ind.kdj_j[i] - ind.kdj_j[i - 1]) > 0 and ind.kdj_j[i] < 100 and
            ind.dif[i] > ind.dea[i] and ind.dif[i - 1] > ind.dea[i - 1] and
            not (ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i])):
            return True, ind.close_price[i], "多倍体：n日尾盘买入，P买=Pn收", {}
        return False, None, None, {}

    def sell_signal(self, ind, i, current_trade):
        position_days = i - current_trade.get('buy_index', 0)
        if ind.dif[i] > (ind.dif[i - position_days] * 2):
            return True, ind.close_price[i], "if l＞ln*2时，卖出，P卖=P收"
        if ind.kdj_j[i] > 100:
            return True, ind.close_price[i], "KDJ J＞100，P卖=P收"
        if (ind.dif[i] - ind.dif[i - 1]) < 0:
            return True, ind.close_price[i], "Ix＜0卖出，P卖=P收"
        if position_days >= 30:
            return True, ind.close_price[i], "持股天数30天，P卖=P收"
        return False, None, None

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        stock_code = ind.stock_code.iloc[i] if hasattr(ind, 'stock_code') else None
        if _ALLOWED_STOCKS is not None and stock_code and stock_code not in _ALLOWED_STOCKS:
            return None
        ok, price, reason, extra = self.buy_signal(ind, i)
        if not ok:
            return None
        return {'buy_price': price, 'reason': reason}

    def should_buy(self, ind, i, signal, current_time):
        hour, minute = current_time.hour, current_time.minute
        if (hour == 14 and minute >= 50) or hour > 14:
            return True, "多倍体：n日尾盘买入，P买=Pn收"
        return False, ""

    def should_sell(self, ind, i, position, current_time):
        hour, minute = current_time.hour, current_time.minute
        buy_price = position.get('buy_price', 0)
        position_days = position.get('position_days', 0)

        if (ind.dif[i] > (ind.dif[i - position_days] * 2) and
            ind.close_price[i] > (buy_price * 1.01) and
            (hour == 14 and minute >= 50)):
            return {'sell_price': ind.close_price[i], 'reason': f'I＞In*2且盈利≥1%，P卖=P收'}
        return None
