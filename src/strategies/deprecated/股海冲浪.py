"""
@file: src/strategies/deprecated/股海冲浪.py
@description:
    股海冲浪策略(回测 + 实盘)
    - 统一类: GuHaiChongLangStrategy (BaseStrategy)
"""

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class

STRATEGY_NAME = "股海冲浪"


@register_strategy_class
class GuHaiChongLangStrategy(BaseStrategy):
    excel_fields = []

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 0
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        if i < 1:
            return False, None, None, {}
        try:
            weekly_ma5_up = (ind.weekly_ma5.iloc[i] - ind.weekly_ma5.iloc[i - 1]) > 0
        except (AttributeError, IndexError):
            return False, None, None, {}
        if not weekly_ma5_up:
            return False, None, None, {}
        if not ((ind.obv[i] - ind.obv[i - 1]) < 0):
            return False, None, None, {}
        obv_ratio = ind.obv[i] / ind.maobv[i]
        if not (0.997 < obv_ratio < 1.01):
            return False, None, None, {}
        if not (ind.ma5[i] > ind.ma60[i]):
            return False, None, None, {}
        if ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i]:
            return False, None, None, {}
        return True, ind.close_price[i], f'股海冲浪: OBV/MAOBV={obv_ratio:.3f}', {}

    def sell_signal(self, ind, i, current_trade):
        if ind.kdj_j[i] > 104:
            return True, ind.close_price[i], 'KDJ J＞104卖出'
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
        if ind.high_price[i] >= ind.ma5[i]:
            return True, "股海冲浪: 尾盘买入(P高>=A5)"
        if ind.obv[i] > ind.maobv[i]:
            return True, "股海冲浪: 尾盘买入(OBV>MAOBV)"
        return False, ""

    def should_sell(self, ind, i, position, current_time):
        ok, price, reason = self.sell_signal(ind, i, position)
        if ok:
            return {'sell_price': price, 'reason': reason}
        return None
