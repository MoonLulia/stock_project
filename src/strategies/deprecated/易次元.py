"""
@file: src/strategies/deprecated/易次元.py
@description:
    易次元策略(回测 + 实盘)
    - 统一类: YiCiYuanStrategy (BaseStrategy)
    - 买入: RSI1递增+RSI1>50+RSI1<80+DIF斜率>0+KDJ J<85+短上影线
    - 卖出: 次日振幅>20%清仓
"""

import math

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "易次元"


@register_strategy_class
class YiCiYuanStrategy(BaseStrategy):
    excel_fields = [
        FieldDef('buy_index', '买入日索引', 10, '#,##0', 'center'),
        FieldDef('position_days', '持股天数', 10, '#,##0', 'center'),
        FieldDef('high_since_buy', '买入后最高价', 14, '#,##0.00', 'center'),
        FieldDef('low_since_buy', '买入后最低价', 14, '#,##0.00', 'center'),
        FieldDef('high_amplitude', '买入后最大振幅', 14, '0.00%', 'center'),
    ]

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 0
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        if i < 2:
            return False, None, None, {}
        if ind.rsi1[i] is None or ind.rsi1[i - 1] is None:
            return False, None, None, {}
        if ind.rsi1[i] <= ind.rsi1[i - 1]:
            return False, None, None, {}
        if ind.rsi1[i] <= 50:
            return False, None, None, {}
        if ind.rsi1[i] > 80:
            return False, None, None, {}
        if not ((ind.dif[i] - ind.dif[i - 1]) > 0):
            return False, None, None, {}
        if ind.kdj_j[i] > 85:
            return False, None, None, {}
        lower_shadow = min(ind.close_price[i], ind.open_price[i]) - ind.low_price[i]
        upper_shadow = ind.high_price[i] - max(ind.close_price[i], ind.open_price[i])
        if upper_shadow > (3 * lower_shadow):
            return False, None, None, {}
        if ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i]:
            return False, None, None, {}
        return True, ind.close_price[i], "易次元: P买=P收", {}

    def sell_signal(self, ind, i, current_trade):
        buy_index = current_trade.get('buy_index', i)
        position_days = i - buy_index

        high_since_buy = current_trade.get('high_since_buy')
        low_since_buy = current_trade.get('low_since_buy')
        if high_since_buy is None or low_since_buy is None:
            high_since_buy = ind.high_price[buy_index]
            low_since_buy = ind.low_price[buy_index]
        high_since_buy = max(high_since_buy, ind.high_price[i])
        low_since_buy = min(low_since_buy, ind.low_price[i])

        if i < len(ind.close_price) - 1:
            next_low = ind.low_price[i + 1]
            if next_low > 0 and high_since_buy > 0:
                next_low_amp = (high_since_buy - next_low) / high_since_buy
                if next_low_amp > 0.20:
                    return True, ind.close_price[i + 1], f"次日振幅{next_low_amp*100:.1f}%>20%清仓，P卖=P收"
            return False, None, None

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
        return True, signal.get('reason', '')

    def should_sell(self, ind, i, position, current_time):
        buy_price = position.get('buy_price', 0)
        high_since_buy = position.get('high_since_buy', buy_price)
        low_since_buy = position.get('low_since_buy', buy_price)
        high_since_buy = max(high_since_buy, ind.high_price[i])
        low_since_buy = min(low_since_buy, ind.low_price[i])

        if i > 0 and high_since_buy > 0:
            cur_low_amp = (high_since_buy - ind.low_price[i]) / high_since_buy
            if cur_low_amp > 0.20:
                return {'sell_price': ind.close_price[i], 'reason': f"当前振幅{cur_low_amp*100:.1f}%>20%清仓"}
        return None
