"""
@file: src/strategies/deprecated/换斗移星.py
@description:
    换斗移星策略(回测 + 实盘)
    - 统一类: HuanDouYiXingStrategy (BaseStrategy)
"""

from typing import Tuple, Optional, Dict, Any

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "换斗移星"

CLIENT_RULES = """
【换斗移星】

买入条件（全部满足）：
1）n日 RSI金叉（n日 RSI1>RSI2，n-1日 RSI1<=RSI2）
2）n日换手率HSL介于3%-7%且RSI1>50
3）n日 RSI1＞RSI2
4）RSI金叉前一日收盘价C＞A60
5）A5/A20之比，RSI金叉日的比值＞前一日的比值
6）n日 A20x＞0
7）n日 RSI1＞n-2日RSI1
8）n日尾盘买入

卖出条件（满足任一）：
9）换手率HSL>n日HSL*2卖出
10）RSI1>n日RSI1+15卖出
11）持股5天后启用RSI死叉卖出
12）收盘价C或最高价H>UB（布林线上轨）卖出
"""


@register_strategy_class
class HuanDouYiXingStrategy(BaseStrategy):
    client_rules = CLIENT_RULES
    excel_fields = [
        FieldDef('buy_turnover_rate', '买入日换手率', 14, '0.00',       'center'),
        FieldDef('buy_rsi1',         '买入日RSI1',    14, '0.00',       'center'),
        FieldDef('buy_rsi2',         '买入日RSI2',    14, '0.00',       'center'),
    ]

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    HSL_MIN = 3.0
    HSL_MAX = 7.0
    RSI1_THRESHOLD = 50.0
    HSL_MULTIPLIER = 2.0
    RSI1_DELTA = 15.0
    RSI_DEATH_CROSS_MIN_DAYS = 5

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i: int) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]:
        extra: Dict[str, Any] = {}
        if i < 2:
            return False, None, None, extra

        try:
            rsi1_cur = ind.rsi1[i]
            rsi1_prev = ind.rsi1[i - 1]
            rsi2_cur = ind.rsi2[i]
            rsi2_prev = ind.rsi2[i - 1]
            if None in (rsi1_cur, rsi1_prev, rsi2_cur, rsi2_prev):
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        if not (rsi1_cur > rsi2_cur and rsi1_prev <= rsi2_prev):
            return False, None, None, extra

        try:
            close_prev = ind.close_price[i - 1]
            ma60_prev = ind.ma60[i - 1]
            if close_prev is None or ma60_prev is None:
                return False, None, None, extra
            if not (close_prev > ma60_prev):
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        try:
            ma5_cur = ind.ma5[i]
            ma20_cur = ind.ma20[i]
            ma5_prev = ind.ma5[i - 1]
            ma20_prev = ind.ma20[i - 1]
            if None in (ma5_cur, ma20_cur, ma5_prev, ma20_prev):
                return False, None, None, extra
            if ma20_cur == 0 or ma20_prev == 0:
                return False, None, None, extra
            ratio_cur = ma5_cur / ma20_cur
            ratio_prev = ma5_prev / ma20_prev
            if not (ratio_cur > ratio_prev):
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        if rsi1_cur <= self.RSI1_THRESHOLD:
            return False, None, None, extra

        try:
            rsi1_prev2 = ind.rsi1[i - 2]
            if rsi1_prev2 is None:
                return False, None, None, extra
            if not (rsi1_cur > rsi1_prev2):
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        try:
            hsl = ind.turnover_rate[i]
            if hsl is None:
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        try:
            ma20_cur = ind.ma20[i]
            ma20_prev = ind.ma20[i - 1]
            if ma20_cur is None or ma20_prev is None:
                return False, None, None, extra
            if not (ma20_cur > ma20_prev):
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        if not (self.HSL_MIN <= hsl <= self.HSL_MAX):
            return False, None, None, extra

        buy_price = ind.close_price[i]

        extra = {
            'buy_turnover_rate': round(hsl, 2),
            'buy_rsi1': round(rsi1_cur, 2),
            'buy_rsi2': round(rsi2_cur, 2),
            'buy_index': i,
        }
        return True, round(buy_price, 2), f'HSL={hsl:.2f}% RSI1={rsi1_cur:.1f} RSI2={rsi2_cur:.1f} P买={buy_price:.2f}', extra

    def sell_signal(self, ind, i: int, current_trade: Dict[str, Any]) -> Tuple[bool, Optional[float], Optional[str]]:
        buy_hsl = current_trade.get('buy_turnover_rate')
        buy_rsi1 = current_trade.get('buy_rsi1')

        try:
            cur_hsl = ind.turnover_rate[i]
            if cur_hsl is not None and buy_hsl is not None and buy_hsl > 0:
                threshold = buy_hsl * self.HSL_MULTIPLIER
                if cur_hsl >= threshold:
                    return True, ind.close_price[i], f'HSL={cur_hsl:.2f}%≥买入日{buy_hsl:.2f}%×{self.HSL_MULTIPLIER:.0f}，P卖=P收'
        except Exception:
            pass

        try:
            cur_rsi1 = ind.rsi1[i]
            if cur_rsi1 is not None and buy_rsi1 is not None:
                threshold = buy_rsi1 + self.RSI1_DELTA
                if cur_rsi1 >= threshold:
                    return True, ind.close_price[i], f'RSI1={cur_rsi1:.1f}≥买入日{buy_rsi1:.1f}+{self.RSI1_DELTA:.0f}，P卖=P收'
        except Exception:
            pass

        buy_idx = current_trade.get('buy_index', i)
        position_days = i - buy_idx

        if position_days >= self.RSI_DEATH_CROSS_MIN_DAYS:
            try:
                rsi1_cur = ind.rsi1[i]
                rsi1_prev = ind.rsi1[i - 1]
                rsi2_cur = ind.rsi2[i]
                rsi2_prev = ind.rsi2[i - 1]
                if None not in (rsi1_cur, rsi1_prev, rsi2_cur, rsi2_prev):
                    if rsi1_cur < rsi2_cur and rsi1_prev >= rsi2_prev:
                        return True, ind.close_price[i], f'持股{position_days}天RSI1={rsi1_cur:.1f}下穿RSI2={rsi2_cur:.1f}死叉卖出'
            except Exception:
                pass

        try:
            close_cur = ind.close_price[i]
            high_cur = ind.high_price[i]
            boll_upper = ind.boll_upper[i]
            if None not in (close_cur, high_cur, boll_upper):
                if close_cur > boll_upper or high_cur > boll_upper:
                    return True, close_cur, f'C={close_cur:.2f}或H={high_cur:.2f}>UB={boll_upper:.2f}，布林线上轨卖出'
        except Exception:
            pass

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
