"""
@file: src/strategies/deprecated/MW策略.py
@description:
    MW策略(回测 + 实盘)
    - 统一类: MWStrategy (BaseStrategy)
    - 辅助函数: get_mw_last_turning
"""

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "MW策略"


def get_mw_last_turning(high, low, volume, current_idx,
                        peak_ratio=0.08,
                        min_span=3,
                        max_age=20):
    if current_idx < 10:
        return None, None, None, None

    trend = 0
    peak_p = high[0]
    peak_i = 0
    trough_p = low[0]
    trough_i = 0

    for i in range(1, current_idx + 1):
        if trend == 0:
            if high[i] > peak_p:
                trend = 1
                peak_p = high[i]
                peak_i = i
            else:
                trend = -1
                trough_p = low[i]
                trough_i = i
            continue
        if trend == 1:
            if high[i] > peak_p:
                peak_p = high[i]
                peak_i = i
            elif (peak_p - low[i]) / peak_p >= peak_ratio:
                trend = -1
                trough_p = low[i]
                trough_i = i
        elif trend == -1:
            if low[i] < trough_p:
                trough_p = low[i]
                trough_i = i
            elif (high[i] - trough_p) / trough_p >= peak_ratio:
                trend = 1
                peak_p = high[i]
                peak_i = i

    if trend != -1:
        return None, None, None, None
    span = peak_i - trough_i
    if span < min_span:
        return None, None, None, None
    age = current_idx - peak_i
    if age > max_age:
        return None, None, None, None
    return peak_p, peak_i, trough_p, trough_i


@register_strategy_class
class MWStrategy(BaseStrategy):
    excel_fields = [
        FieldDef('mw_peak_price', 'MW峰值价', 14, '#,##0.00', 'center'),
        FieldDef('mw_peak_date', 'MW峰值日期', 14, 'yyyy-mm-dd', 'center'),
        FieldDef('mw_trough_price', 'MW低点价', 14, '#,##0.00', 'center'),
        FieldDef('mw_trough_date', 'MW低点日期', 14, 'yyyy-mm-dd', 'center'),
        FieldDef('mw_amplitude', 'MW振幅', 12, '0.00%', 'center'),
        FieldDef('mw_days_since_peak', '距峰值天数', 10, '0', 'center'),
    ]

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 0
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        peak_p, peak_i, trough_p, trough_i = get_mw_last_turning(
            ind.high_price, ind.low_price, ind.trade_volume, i,
            peak_ratio=0.08, min_span=3, max_age=20
        )
        if peak_p is None or peak_i is None:
            return False, None, None, {}

        d_from_peak = i - peak_i
        span = peak_i - trough_i
        amplitude = (peak_p - trough_p) / trough_p if trough_p > 0 else 0

        if not (2 <= d_from_peak <= 6):
            return False, None, None, {}
        if not (3 <= span <= 5):
            return False, None, None, {}
        if not (0.10 <= amplitude <= 0.25):
            return False, None, None, {}
        if not (ind.rsi1[i] > ind.rsi2[i]):
            return False, None, None, {}
        if not (ind.rsi2[i] > 30 and ind.rsi2[i] < 50):
            return False, None, None, {}
        if not ((ind.kdj_j[i] - ind.kdj_j[i - 1]) > 0):
            return False, None, None, {}
        if ind.kdj_j[i] > 90:
            return False, None, None, {}
        if not (ind.ma60[i] > ind.close_price[i] > ind.close_price[peak_i]):
            return False, None, None, {}
        if ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i]:
            return False, None, None, {}

        extra = {
            'mw_peak_price': peak_p,
            'mw_peak_date': ind.date[peak_i],
            'mw_trough_price': trough_p,
            'mw_trough_date': ind.date[trough_i],
            'mw_amplitude': amplitude,
            'mw_days_since_peak': d_from_peak,
        }
        return True, ind.close_price[i], "MW策略", extra

    def sell_signal(self, ind, i, current_trade):
        peak_p = current_trade.get('mw_peak_price')
        trough_p = current_trade.get('mw_trough_price')
        position_days = i - current_trade.get('buy_index', 0)

        if peak_p is None or trough_p is None:
            return False, None, None

        if ind.high_price[i] >= peak_p:
            return True, peak_p, "MW策略:卖出P卖=b"
        if position_days >= 3:
            return True, ind.close_price[i], "持股3天强制卖出"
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
