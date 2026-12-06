"""
@file: src/strategies/deprecated/盘古.py
@description:
    盘古策略(回测 + 实盘)
    - 统一类: PanGuStrategy (BaseStrategy)
    - 行业过滤: _ALLOWED_BOARDS / _ALLOWED_STOCKS
"""

import logging

# ---------- 本地模块 ----------
from src.utils.paths import BOARD_INDUSTRY_PARQUET
from src.utils.storage import read_parquet_safe
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class

logger = logging.getLogger(__name__)
STRATEGY_NAME = "盘古"

_ALLOWED_BOARDS = ["电力", "半导体"]
_ALLOWED_STOCKS = None
try:
    _board_df = read_parquet_safe(BOARD_INDUSTRY_PARQUET)
    _filtered = _board_df[_board_df['板块名称'].isin(_ALLOWED_BOARDS)]
    _ALLOWED_STOCKS = set(_filtered['股票代码'].tolist())
except Exception:
    pass


@register_strategy_class
class PanGuStrategy(BaseStrategy):
    excel_fields = []

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["信达证券账户A", "信达证券账户B", "南京证券账户A", "模拟炒股账户A"]
    max_positions_per_account = 0
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        if i < 3:
            return False, None, None, {}
        stock_code = ind.stock_code.iloc[i] if hasattr(ind, 'stock_code') else None
        if _ALLOWED_STOCKS is not None and stock_code and stock_code not in _ALLOWED_STOCKS:
            return False, None, None, {}
        if not (ind.close_price[i] > ind.close_price[i - 1] < ind.close_price[i - 2] and
                ind.close_price[i] >= ind.ma5[i]):
            return False, None, None, {}
        if not ((ind.kdj_j[i] - ind.kdj_j[i - 1]) > 0 and
                (ind.kdj_j[i - 1] - ind.kdj_j[i - 2]) < 0):
            return False, None, None, {}
        if not (ind.dif[i] > ind.dea[i] and (ind.dif[i] - ind.dif[i - 1]) > 0):
            return False, None, None, {}
        if not (ind.obv[i] > ind.maobv[i] and (ind.obv[i] - ind.obv[i - 1]) > 0):
            return False, None, None, {}
        obv_prev_condition = (
            (ind.obv[i - 1] - ind.obv[i - 2]) < 0 or
            ((ind.obv[i - 1] - ind.obv[i - 2]) > 0 and
             (ind.obv[i - 2] - ind.obv[i - 3]) < 0)
        )
        if not obv_prev_condition:
            return False, None, None, {}
        if ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i]:
            return False, None, None, {}
        if not (ind.close_price[i - 2] < ind.close_price[i] < (ind.close_price[i - 2] * 1.01)):
            return False, None, None, {}
        if not ((ind.maobv[i] - ind.maobv[i - 1]) > 0 and ind.obv[i] > ind.maobv[i]):
            return False, None, None, {}
        return True, ind.close_price[i - 2], '盘古：n日 P买>=Pn-2收', {}

    def sell_signal(self, ind, i, current_trade):
        buy_price = current_trade.get('buy_price', 0)
        if (ind.kdj_j[i] - ind.kdj_j[i - 1]) < 0:
            return True, ind.close_price[i], 'JX＜0卖出'
        if buy_price < ind.close_price[i] < (buy_price * 1.008):
            return True, ind.close_price[i], '避免亏损卖出'
        return False, None, None

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        ok, price, reason, extra = self.buy_signal(ind, i)
        if not ok:
            return None
        return {'buy_price': price, 'reason': reason, **extra}

    def should_buy(self, ind, i, signal, current_time):
        hour, minute = current_time.hour, current_time.minute
        if not ((hour == 14 and minute >= 50) or hour > 14):
            return False, ""
        buy_ref_price = signal.get('buy_price', 0)
        if buy_ref_price <= 0:
            return False, ""
        if buy_ref_price < ind.close_price[i] < buy_ref_price * 1.01:
            return True, "盘古：n日 P买>=Pn-2收"
        return False, ""

    def should_sell(self, ind, i, position, current_time):
        ok, price, reason = self.sell_signal(ind, i, position)
        if ok:
            return {'sell_price': price, 'reason': reason}
        return None
