"""
@file: src/strategies/deprecated/反弹琵琶.py
@description:
    反弹琵琶策略(回测 + 实盘)
    - 统一类: FanTanPiPaStrategy (BaseStrategy)
"""

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class

STRATEGY_NAME = "反弹琵琶"


@register_strategy_class
class FanTanPiPaStrategy(BaseStrategy):
    excel_fields = []

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 0
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        if i < 2:
            return False, None, None, {}
        if not ((ind.ma5[i] / ind.close_price[i]) > 1.0618):
            return False, None, None, {}
        if not (ind.ma5[i - 1] > ind.close_price[i - 1]):
            return False, None, None, {}
        if not (ind.ma5[i - 2] > ind.close_price[i - 2]):
            return False, None, None, {}
        if not (ind.open_price[i - 2] < ind.ma5[i - 2]):
            return False, None, None, {}
        if not ((ind.kdj_j[i] - ind.kdj_j[i - 1]) > 0 and
                (ind.rsi1[i] - ind.rsi1[i - 1]) > 0):
            return False, None, None, {}
        if not ((ind.ma60[i] / ind.close_price[i]) > 1.12):
            return False, None, None, {}
        if not ((ind.maobv[i] - ind.maobv[i - 1]) > 0 and ind.obv[i] > ind.maobv[i]):
            return False, None, None, {}
        if ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i]:
            return False, None, None, {}
        return True, ind.close_price[i], f'反弹琵琶: A5/Pn收={(ind.ma5[i]/ind.close_price[i]):.3f}', {}

    def sell_signal(self, ind, i, current_trade):
        buy_index = current_trade.get('buy_index', i)
        position_days = i - buy_index
        if position_days == 1:
            return True, ind.close_price[i], '持股1天平仓'
        return False, None, None

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        ok, price, reason, extra = self.buy_signal(ind, i)
        if not ok:
            return None
        return {'buy_price': price, 'reason': reason, **extra}

    def should_buy(self, ind, i, signal, current_time):
        hour, minute = current_time.hour, current_time.minute
        if (hour == 14 and minute >= 50) or hour > 14:
            return True, "反弹琵琶 n日 P买=P收n"
        return False, ""

    def should_sell(self, ind, i, position, current_time):
        ok, price, reason = self.sell_signal(ind, i, position)
        if ok:
            return {'sell_price': price, 'reason': reason}
        return None
