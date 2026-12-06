"""
@file: src/strategies/deprecated/AI狙击.py
@description:
    AI狙击策略(回测 + 实盘)
    - 统一类: AiSniperStrategy (BaseStrategy)
    - 辅助函数: get_zigzag_last_band
"""

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "AI狙击"


def get_zigzag_last_band(high, low, current_idx,
                         reversal_pct=0.08,
                         min_band_days=5,
                         min_band_rise=0.10,
                         max_age_days=30):
    """获取最近一个有效的上涨波段"""
    if current_idx < 10:
        return None, None, None, None

    trend = 0
    peak_price = None
    trough_price = None
    peak_idx = None
    trough_idx = None

    last_trough = None
    last_peak = None
    last_trough_idx = None
    last_peak_idx = None

    for i in range(current_idx + 1):
        if trend == 0:
            if i == 0:
                peak_price = high[i]
                trough_price = low[i]
                peak_idx = i
                trough_idx = i
                continue
            if high[i] > peak_price:
                trend = 1
                peak_price = high[i]
                peak_idx = i
            else:
                trend = -1
                trough_price = low[i]
                trough_idx = i
            continue

        if trend == 1:
            if high[i] > peak_price:
                peak_price = high[i]
                peak_idx = i
            elif peak_price is not None and trough_price is not None:
                if (peak_price - low[i]) / peak_price >= reversal_pct:
                    band_days = peak_idx - trough_idx
                    band_rise = (peak_price - trough_price) / trough_price
                    band_age = i - peak_idx
                    if band_days >= min_band_days and band_rise >= min_band_rise and band_age <= max_age_days:
                        last_trough = trough_price
                        last_peak = peak_price
                        last_trough_idx = trough_idx
                        last_peak_idx = peak_idx
                    trend = -1
                    trough_price = low[i]
                    trough_idx = i

        elif trend == -1:
            if low[i] < trough_price:
                trough_price = low[i]
                trough_idx = i
            elif trough_price is not None and trough_price > 0:
                if (high[i] - trough_price) / trough_price >= reversal_pct:
                    trend = 1
                    peak_price = high[i]
                    peak_idx = i

    if last_trough is not None and last_peak is not None:
        if last_trough_idx < last_peak_idx:
            return last_trough, last_peak, last_trough_idx, last_peak_idx
    return None, None, None, None


@register_strategy_class
class AiSniperStrategy(BaseStrategy):
    excel_fields = [
        FieldDef('band_a', '波段最低价(a)', 10, '#,##0.00', 'center'),
        FieldDef('band_b', '波段最高价(b)', 10, '#,##0.00', 'center'),
        FieldDef('band_rise', '波段涨幅', 10, '0.00%', 'center'),
        FieldDef('band_start_date', '波段起始日期', 13, 'yyyy-mm-dd', 'center'),
        FieldDef('band_end_date', '波段结束日期', 13, 'yyyy-mm-dd', 'center'),
        FieldDef('days_from_peak', '买入距波峰天数', 10, '0', 'center'),
        FieldDef('ai_sniper_type', 'AI类型', 8, None, 'center'),
    ]

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 0
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        a, b, a_idx, b_idx = get_zigzag_last_band(
            ind.high_price, ind.low_price, i,
            reversal_pct=0.08,
            min_band_days=5,
            min_band_rise=0.10,
            max_age_days=30
        )
        if a is None or b is None:
            return False, None, None, {}

        days_from_peak = i - b_idx
        band_rise = (b - a) / a
        band_start_date = ind.date[a_idx]
        band_end_date = ind.date[b_idx]

        extra_base = {
            'band_a': a, 'band_b': b, 'band_rise': band_rise,
            'band_start_date': band_start_date, 'band_end_date': band_end_date,
            'days_from_peak': days_from_peak,
        }

        buy_price1 = a - (b - a) / 4
        if (ind.low_price[i] <= buy_price1 <= ind.high_price[i] and
            ind.low_price[i] <= ind.ma5[i] and ind.low_price[i] <= ind.ma60[i] and
            days_from_peak > 20 and
            not (ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i])):
            return True, buy_price1, "AI狙击:类型①:P买=a-（b-a）/4", {**extra_base, 'ai_sniper_type': '1'}

        buy_price2 = (b - a) / 5 + a
        if (ind.low_price[i] <= buy_price2 <= ind.high_price[i] and
            (ind.kdj_j[i] - ind.kdj_j[i - 1]) > 0 and
            (ind.kdj_j[i - 1] - ind.kdj_j[i - 2]) < 0 and
            15 < days_from_peak <= 20 and
            not (ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i])):
            return True, buy_price2, "AI狙击:类型②:P买=（b-a）/5+a", {**extra_base, 'ai_sniper_type': '2'}

        buy_price3 = (b - a) / 4 + a
        if (ind.low_price[i] <= buy_price3 <= ind.high_price[i] and
            (ind.kdj_j[i] - ind.kdj_j[i - 1]) > 0 and
            (ind.kdj_j[i - 1] - ind.kdj_j[i - 2]) < 0 and
            10 < days_from_peak <= 15 and
            not (ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i])):
            return True, buy_price3, "AI狙击:类型③:P买=（b-a）/4+a", {**extra_base, 'ai_sniper_type': '3'}

        buy_price4 = (b - a) / 3 + a
        if (ind.low_price[i] <= buy_price4 <= ind.high_price[i] and
            ind.low_price[i] > ind.ma5[i] and ind.low_price[i] > ind.ma60[i] and
            days_from_peak <= 10 and
            not (ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i])):
            return True, buy_price4, "AI狙击:类型④:P买=（b-a）/3+a", {**extra_base, 'ai_sniper_type': '4'}

        return False, None, None, {}

    def sell_signal(self, ind, i, current_trade):
        a = current_trade.get('band_a')
        b = current_trade.get('band_b')
        buy_type = current_trade.get('ai_sniper_type')
        position_days = i - current_trade.get('buy_index', 0)

        if a is None or b is None or buy_type is None:
            return False, None, None

        target_map = {'1': a, '2': a + 2 * (b - a) / 5, '3': a + 2 * (b - a) / 4, '4': a + 2 * (b - a) / 3}
        target = target_map.get(buy_type)
        if target is None:
            return False, None, None

        reason_map = {'1': "P卖=a", '2': "P卖=2*（b-a）/5+a", '3': "P卖=2*（b-a）/4+a", '4': "P卖=2*（b-a）/3+a"}
        if ind.high_price[i] >= target:
            return True, target, reason_map.get(buy_type, "触及目标价")
        if position_days >= 3:
            return True, ind.close_price[i], "持仓3天，直接平仓，P卖=P收"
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
