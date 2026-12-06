"""
@file: src/strategies/deprecated/颛顼抓涨停.py
@description:
    颛顼抓涨停策略(回测 + 实盘)
    - 统一类: ZhuanXuZhuaZhangTingStrategy (BaseStrategy)
    - 买入: MA5倾角10°±0.5° + KDJ J倾角85°±2° + P收≤P前收
    - 卖出: 涨幅>10% 或 持股1天尾盘
"""

import math

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class

STRATEGY_NAME = "颛顼抓涨停"


@register_strategy_class
class ZhuanXuZhuaZhangTingStrategy(BaseStrategy):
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
        a5_angle = math.degrees(math.atan(ind.ma5[i] - ind.ma5[i - 1]))
        kdj_j_angle = math.degrees(math.atan(ind.kdj_j[i] - ind.kdj_j[i - 1]))
        if not (9.5 <= a5_angle <= 10.5):
            return False, None, None, {}
        if not (83 <= kdj_j_angle <= 89):
            return False, None, None, {}
        if ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i]:
            return False, None, None, {}
        if not (ind.close_price[i] <= ind.close_price[i - 1]):
            return False, None, None, {}
        return True, ind.close_price[i - 1], f'颛顼抓涨停: A5倾角{a5_angle:.1f}°, J倾角{kdj_j_angle:.1f}°', {}

    def sell_signal(self, ind, i, current_trade):
        buy_price = current_trade.get('buy_price', 0)
        buy_index = current_trade.get('buy_index', 0)
        position_days = i - buy_index
        if ind.close_price[i] > (buy_price * 1.10):
            return True, ind.close_price[i], '累计涨幅大于10%卖出'
        if position_days >= 1:
            return True, ind.close_price[i], '持股1天，快收盘前卖出'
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
        if not (ind.close_price[i] <= ind.close_price[i - 1]):
            return False, ""
        return True, "颛顼抓涨停：尾盘买入，P买<=Pn-1收"

    def should_sell(self, ind, i, position, current_time):
        buy_price = position.get('buy_price', 0)
        position_days = position.get('position_days', 0)
        if ind.close_price[i] > (buy_price * 1.10):
            return {'sell_price': ind.close_price[i], 'reason': '累计涨幅大于10%卖出'}
        if position_days >= 1:
            hour, minute = current_time.hour, current_time.minute
            if (hour == 14 and minute >= 50) or hour > 14:
                return {'sell_price': ind.close_price[i], 'reason': '持股1天，快收盘前卖出'}
        return None
