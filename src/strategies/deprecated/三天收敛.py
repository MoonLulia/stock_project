"""
@file: src/strategies/deprecated/三天收敛.py
@description:
    三天收敛策略(回测 + 实盘)
    - 统一类: SanTianShouLianStrategy (BaseStrategy)
"""

import math

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "三天收敛"


@register_strategy_class
class SanTianShouLianStrategy(BaseStrategy):
    excel_fields = [
        FieldDef('position_date', '持仓日期', 14, 'yyyy-mm-dd', 'center'),
        FieldDef('buy_price_record', '买入价格', 12, '0.0000', 'center'),
        FieldDef('sell_price', '卖出价格', 12, '0.0000', 'center'),
        FieldDef('sell_day', '卖出日期', 14, 'yyyy-mm-dd', 'center'),
        FieldDef('total_profit_loss', '总盈亏', 12, '0.0000', 'center'),
        FieldDef('profit_loss_ratio', '盈亏比', 12, '0.0000', 'center'),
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
        c0, c1, c2 = ind.close_price[i - 2], ind.close_price[i - 1], ind.close_price[i]
        h1, h2 = ind.high_price[i - 1], ind.high_price[i]
        l1, l2 = ind.low_price[i - 1], ind.low_price[i]
        t0, t1, t2 = ind.trade_volume[i - 2], ind.trade_volume[i - 1], ind.trade_volume[i]
        if not (c0 < c1 < c2):
            return False, None, None, {}
        if not (h2 < h1):
            return False, None, None, {}
        if not (l2 > l1):
            return False, None, None, {}
        if not (t2 > t1 and t1 > t0):
            return False, None, None, {}
        rsi2 = ind.rsi2[i]
        rsi3 = ind.rsi3[i]
        if not (rsi2 > rsi3 and rsi2 < 40 and rsi3 < 40):
            return False, None, None, {}
        if ind.kdj_j[i] > 80:
            return False, None, None, {}
        if ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i]:
            return False, None, None, {}
        upper_shadow = ind.high_price[i] - max(ind.close_price[i], ind.open_price[i])
        lower_shadow = min(ind.close_price[i], ind.open_price[i]) - ind.low_price[i]
        if upper_shadow > 0 and lower_shadow > 0 and (upper_shadow / lower_shadow > 2):
            return False, None, None, {}
        extra = {}
        return True, ind.close_price[i], "三天收敛", extra

    def sell_signal(self, ind, i, current_trade):
        buy_index = current_trade.get('buy_index', i)
        position_days = i - buy_index
        buy_price = current_trade.get('buy_price', 0)

        if position_days >= 3:
            if position_days == 3 and i < len(ind.close_price) - 1:
                return False, None, None
            if position_days > 3:
                return True, ind.close_price[i], "持股超3天强制卖出"
            if position_days == 3 and i == len(ind.close_price) - 1:
                return False, None, None

        cur_price = ind.close_price[i]
        if buy_price > 0 and cur_price > buy_price:
            body = abs(ind.close_price[i] - ind.open_price[i])
            lower_shadow = min(ind.close_price[i], ind.open_price[i]) - ind.low_price[i]
            upper_shadow = ind.high_price[i] - max(ind.close_price[i], ind.open_price[i])
            if (upper_shadow > (2 * body) and lower_shadow > (2 * body) and
                    ind.close_price[i] > (ind.ma5[i] * 1.01)):
                return True, ind.close_price[i], "高位螺旋桨卖出"
            if (ind.kdj_j[i] > 80) and (ind.kdj_j[i - 1] > ind.kdj_j[i - 2]):
                return True, ind.close_price[i], "J>80且J递增卖出"
            if (ind.dif[i] - ind.dif[i - 1]) < 0:
                return True, ind.close_price[i], "DIF斜率<0卖出"
            if (ind.ma5[i] - ind.ma5[i - 1]) < 0:
                return True, ind.close_price[i], "MA5向下卖出"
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
        ok, price, reason = self.sell_signal(ind, i, position)
        if ok:
            return {'sell_price': price, 'reason': reason}
        return None
