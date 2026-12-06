"""
@file: src/strategies/deprecated/汐来运转.py
@description:
    汐来运转策略(回测 + 实盘)
    - 统一类: XiLaiYunZhuanStrategy (BaseStrategy)
"""

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class

STRATEGY_NAME = "汐来运转"


@register_strategy_class
class XiLaiYunZhuanStrategy(BaseStrategy):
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
        if (ind.close_price[i] / ind.close_price[i - 1]) >= 1.095:
            return False, None, None, {}
        if not ((ind.obv[i - 1] - ind.obv[i - 2]) < 0 and ind.obv[i - 1] > ind.maobv[i - 1]):
            return False, None, None, {}
        if not ((ind.obv[i] - ind.obv[i - 1]) > 0 and ind.obv[i] > ind.maobv[i]):
            return False, None, None, {}
        if not (ind.kdj_j[i] > ind.kdj_d[i] and ind.rsi1[i] > ind.rsi3[i]):
            return False, None, None, {}
        if not ((ind.maobv[i] - ind.maobv[i - 1]) > 0 and
                (ind.maobv[i - 1] - ind.maobv[i - 2]) > 0):
            return False, None, None, {}
        if not ((ind.obv[i] / ind.maobv[i]) < 1.4):
            return False, None, None, {}
        if ind.kdj_j[i] > 86:
            return False, None, None, {}
        body = abs(ind.close_price[i] - ind.open_price[i])
        upper_shadow = ind.high_price[i] - max(ind.close_price[i], ind.open_price[i])
        if upper_shadow > (3 * body):
            return False, None, None, {}
        if not (ind.close_price[i] <= ((ind.close_price[i - 1] + ind.close_price[i - 2]) / 2)):
            return False, None, None, {}
        if ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i]:
            return False, None, None, {}
        return True, ind.close_price[i], '汐来运转: P<=(P-1+P-2)/2', {}

    def sell_signal(self, ind, i, current_trade):
        buy_price = current_trade.get('buy_price', 0)
        buy_index = current_trade.get('buy_index', 0)
        position_days = i - buy_index
        body = abs(ind.close_price[i] - ind.open_price[i])
        lower_shadow = min(ind.close_price[i], ind.open_price[i]) - ind.low_price[i]
        upper_shadow = ind.high_price[i] - max(ind.close_price[i], ind.open_price[i])

        if ind.kdj_j[i] > 100:
            return True, ind.close_price[i], 'J>100卖出'
        if position_days > 0:
            j_at_buy = ind.kdj_j[i - position_days] if i - position_days >= 0 else 0
            if j_at_buy > 55 and ind.kdj_j[i] > (j_at_buy + 20):
                return True, ind.close_price[i], f'J买{j_at_buy:.0f}>55，J卖{ind.kdj_j[i]:.0f}>J买+20'
        if (upper_shadow > (2 * body) and lower_shadow > (2 * body) and
                ind.close_price[i] > (ind.ma5[i] * 1.01)):
            return True, ind.close_price[i], '高位螺旋桨卖出'
        if upper_shadow > (3 * body) and (ind.close_price[i] / ind.ma60[i]) > 1.20:
            return True, ind.close_price[i], '高位掉线卖出'
        if (ind.ma5[i] - ind.ma5[i - 1]) < 0:
            return True, ind.close_price[i], 'A5X<0卖出'
        if position_days > 0:
            d_at_buy = ind.kdj_d[i - position_days] if i - position_days >= 0 else 0
            if d_at_buy > 20 and ind.kdj_d[i] > (d_at_buy + 35):
                return True, ind.close_price[i], f'D买{d_at_buy:.0f}>20，D卖{ind.kdj_d[i]:.0f}>D买+35'
        if position_days > 0:
            ma5_at_buy = ind.ma5[i - position_days] if i - position_days >= 0 else 0
            ma5_prev_at_buy = ind.ma5[i - position_days - 1] if i - position_days - 1 >= 0 else 0
            if (ma5_at_buy - ma5_prev_at_buy) < 0:
                if ind.close_price[i - 1] < ind.close_price[i] < (ind.close_price[i - 1] * 1.008):
                    return True, ind.close_price[i], 'A5X买<0，前一日P收<P实<前一日P收*1.008'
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
        if not (ind.close_price[i] <= ((ind.close_price[i - 1] + ind.close_price[i - 2]) / 2)):
            return False, ""
        return True, "汐来运转:n日 P买＜=（Pn-1收+Pn-2收）/2"

    def should_sell(self, ind, i, position, current_time):
        ok, price, reason = self.sell_signal(ind, i, position)
        if ok:
            return {'sell_price': price, 'reason': reason}
        return None
