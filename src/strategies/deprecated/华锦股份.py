"""
@file: src/strategies/deprecated/华锦股份.py
@description:
    华锦股份策略(回测 + 实盘)
    - 统一类: HuaJinGuFenStrategy (BaseStrategy)
"""

from typing import Tuple, Optional, Dict, Any

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "华锦股份"

CLIENT_RULES = """
【华锦股份】

买入条件（全部满足）：
1）n日 换手率 2%~7%
2）近5个交易日内有涨停
3）n日 RSI1 > 50
4）n日 P收 > MA20
5）n日 BOLL：B < P买 < UB
6）n日 RSI1 > RSI2-0.3（RSI金叉趋势，允许0.3容差）
7）n日处于低位（往前回溯120个交易日，当前收盘价相对历史最高点回撤幅度>20%）
8）P买= (涨停日P高-涨停日P低) / 3 + 涨停日P低

卖出条件（满足任一）：
9）RSI1<50卖出
10）股价跌破BOLL卖出
11）处于低位时，收盘价C>UB卖出
12）处于高位时，最高价H>UB卖出
"""


@register_strategy_class
class HuaJinGuFenStrategy(BaseStrategy):
    client_rules = CLIENT_RULES
    excel_fields = [
        FieldDef('limit_up_date',    '涨停日',       14, '',           'center'),
        FieldDef('buy_price',        '买入价格',      14, '0.00',       'center'),
        FieldDef('buy_turnover_rate', '买入日换手率', 14, '0.00',       'center'),
        FieldDef('buy_rsi1',         '买入日RSI1',    14, '0.00',       'center'),
    ]

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    HSL_MIN = 2.0
    HSL_MAX = 7.0
    RSI1_THRESHOLD = 50.0
    RSI_CROSS_TOLERANCE = 0.3
    LIMIT_UP_GAIN = 0.095
    LOOKBACK_LIMIT_UP = 5
    POSITION_LOOKBACK = 120
    LOW_POSITION_DRAWDOWN = 0.20

    def _find_limit_up_day(self, ind, i: int) -> Optional[int]:
        for j in range(i - 1, max(i - 1 - self.LOOKBACK_LIMIT_UP, 0), -1):
            if j == 0:
                continue
            try:
                close_cur = ind.close_price[j]
                close_prev = ind.close_price[j - 1]
                if close_cur is None or close_prev is None or close_prev <= 0:
                    continue
                gain = (close_cur - close_prev) / close_prev
                if gain >= self.LIMIT_UP_GAIN:
                    return j
            except Exception:
                continue
        return None

    def _is_low_position(self, ind, i: int) -> bool:
        try:
            close_cur = ind.close_price[i]
            if close_cur is None:
                return False
            start = max(0, i - self.POSITION_LOOKBACK)
            highs = []
            for j in range(start, i + 1):
                try:
                    hj = ind.high_price[j]
                    if hj is not None:
                        highs.append(hj)
                except Exception:
                    continue
            if not highs:
                return False
            hist_high = max(highs)
            if hist_high <= 0:
                return False
            drawdown = (hist_high - close_cur) / hist_high
            return drawdown >= self.LOW_POSITION_DRAWDOWN
        except Exception:
            return False

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i: int) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]:
        extra: Dict[str, Any] = {}
        if i < self.LOOKBACK_LIMIT_UP + 1:
            return False, None, None, extra

        try:
            hsl = ind.turnover_rate[i]
            if hsl is None:
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        if not (self.HSL_MIN <= hsl <= self.HSL_MAX):
            return False, None, None, extra

        limit_up_idx = self._find_limit_up_day(ind, i)
        if limit_up_idx is None:
            return False, None, None, extra

        try:
            rsi1_cur = ind.rsi1[i]
            rsi2_cur = ind.rsi2[i]
            rsi1_prev = ind.rsi1[i - 1]
            rsi2_prev = ind.rsi2[i - 1]
            if None in (rsi1_cur, rsi2_cur, rsi1_prev, rsi2_prev):
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        if not (rsi1_cur > self.RSI1_THRESHOLD):
            return False, None, None, extra

        if not (rsi1_cur > rsi2_cur - self.RSI_CROSS_TOLERANCE):
            return False, None, None, extra

        try:
            close_cur = ind.close_price[i]
            ma20_cur = ind.ma20[i]
            if close_cur is None or ma20_cur is None or ma20_cur <= 0:
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        if not (close_cur > ma20_cur):
            return False, None, None, extra

        try:
            limit_up_high = ind.high_price[limit_up_idx]
            limit_up_low = ind.low_price[limit_up_idx]
            if limit_up_high is None or limit_up_low is None:
                return False, None, None, extra
            day_range = limit_up_high - limit_up_low
            if day_range <= 0:
                return False, None, None, extra
            buy_price = day_range / 3 + limit_up_low
        except Exception:
            return False, None, None, extra

        try:
            boll_lower = ind.boll_lower[i]
            boll_upper = ind.boll_upper[i]
            if boll_lower is None or boll_upper is None:
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        if not (boll_lower < buy_price < boll_upper):
            return False, None, None, extra

        try:
            low_cur = ind.low_price[i]
            high_cur = ind.high_price[i]
            if low_cur is None or high_cur is None:
                return False, None, None, extra
            if not (low_cur <= buy_price <= high_cur):
                return False, None, None, extra
        except Exception:
            return False, None, None, extra

        if not self._is_low_position(ind, i):
            return False, None, None, extra

        try:
            limit_up_date = ind.date[limit_up_idx]
            if hasattr(limit_up_date, 'strftime'):
                limit_up_date_str = limit_up_date.strftime('%Y-%m-%d')
            else:
                limit_up_date_str = str(limit_up_date)
        except Exception:
            limit_up_date_str = ''

        extra = {
            'limit_up_date': limit_up_date_str,
            'buy_price': round(buy_price, 2),
            'buy_turnover_rate': round(hsl, 2),
            'buy_rsi1': round(rsi1_cur, 2),
            'buy_index': i,
        }
        return True, round(buy_price, 2), f'P买=({limit_up_high:.2f}-{limit_up_low:.2f})/3+{limit_up_low:.2f}={buy_price:.2f}', extra

    def sell_signal(self, ind, i: int, current_trade: Dict[str, Any]) -> Tuple[bool, Optional[float], Optional[str]]:
        try:
            cur_rsi1 = ind.rsi1[i]
            if cur_rsi1 is not None and cur_rsi1 < self.RSI1_THRESHOLD:
                return True, ind.close_price[i], f'RSI1={cur_rsi1:.1f}<{self.RSI1_THRESHOLD:.0f}卖出'
        except Exception:
            pass

        try:
            close_cur = ind.close_price[i]
            boll_lower = ind.boll_lower[i]
            if close_cur is not None and boll_lower is not None and close_cur < boll_lower:
                return True, close_cur, f'C={close_cur:.2f}跌破BOLL下轨B={boll_lower:.2f}卖出'
        except Exception:
            pass

        try:
            close_cur = ind.close_price[i]
            high_cur = ind.high_price[i]
            boll_upper = ind.boll_upper[i]
            if None not in (close_cur, high_cur, boll_upper):
                if self._is_low_position(ind, i) and close_cur > boll_upper:
                    return True, close_cur, f'低位C={close_cur:.2f}>UB={boll_upper:.2f}卖出'
                if not self._is_low_position(ind, i) and high_cur > boll_upper:
                    return True, close_cur, f'高位H={high_cur:.2f}>UB={boll_upper:.2f}卖出'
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
