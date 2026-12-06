"""
@file: src/strategies/秦安.py
@description:
    秦安策略(回测 + 实盘)
    - 统一类: QinAnStrategy (BaseStrategy)
    - 思路: 30日内涨停 + n日倍量 + 突破买入
    - 买入: 14:50之后尾盘买入 + 实时价刚好突破P买
    - 卖出: MACD Mx < 0
"""

from typing import Tuple, Optional, Dict, Any

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "秦安"


@register_strategy_class
class QinAnStrategy(BaseStrategy):
    excel_fields = [
        FieldDef('limit_up_date',    '涨停日日期',     12, 'yyyy-mm-dd', 'center'),
        FieldDef('volume_ratio',     '倍量Vn/Vn-1',   12, '0.00',       'center'),
        FieldDef('buy_price_theory', '预期买入价',     14, '#,##0.00',   'center'),
        FieldDef('buy_day_type',     '买入日类型',     10, None,         'center'),
    ]

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 策略参数 ====================
    LIMIT_UP_WINDOW = 30
    VOLUME_RATIO_THRESHOLD = 2.0
    LIMIT_UP_THRESHOLD = 0.095
    BREAKOUT_TOLERANCE = 0.015

    # ==================== 辅助函数 ====================
    def _find_limit_up_in_window(self, ind, i: int) -> Optional[int]:
        if i < 1:
            return None
        end = i - 1
        if i <= self.LIMIT_UP_WINDOW:
            start = 0
        else:
            start = i - self.LIMIT_UP_WINDOW
        for k in range(end, start - 1, -1):
            if k < 1:
                continue
            prev_close = ind.close_price[k - 1]
            if prev_close <= 0:
                continue
            change_ratio = (ind.close_price[k] - prev_close) / prev_close
            if change_ratio >= self.LIMIT_UP_THRESHOLD:
                return k
        return None

    def _calc_buy_price_from_limit_up(self, ind, limit_up_idx: int) -> Tuple[float, str]:
        open_p = ind.open_price[limit_up_idx]
        close_p = ind.close_price[limit_up_idx]

        if limit_up_idx >= 1:
            prev_close = ind.close_price[limit_up_idx - 1]
            if prev_close is not None and prev_close > 0 and open_p > prev_close:
                return (close_p / 1.1 + close_p) / 2, 'P买=(涨停日P收/1.1+涨停日P收)/2（涨停日跳空高开）'
        return (open_p + close_p) / 2, 'P买=(涨停日P开+涨停日P收)/2'

    def _check_conditions(self, ind, i: int) -> Tuple[bool, Optional[int], Optional[float], Optional[float], Optional[str]]:
        if i < 1:
            return False, None, None, None, None

        if ind.close_price[i] < ind.open_price[i]:
            return False, None, None, None, None

        prev_vol = ind.trade_volume[i - 1]
        if prev_vol is None or prev_vol <= 0:
            return False, None, None, None, None
        cur_vol = ind.trade_volume[i]
        volume_ratio = cur_vol / prev_vol
        if volume_ratio < self.VOLUME_RATIO_THRESHOLD:
            return False, None, None, None, None

        limit_up_idx = self._find_limit_up_in_window(ind, i)
        if limit_up_idx is None:
            return False, None, None, None, None

        n_ma60 = ind.ma60[i]
        limit_up_ma60 = ind.ma60[limit_up_idx]
        if n_ma60 is None or limit_up_ma60 is None or n_ma60 <= 0 or limit_up_ma60 <= 0:
            return False, None, None, None, None
        if not (limit_up_ma60 >= n_ma60):
            return False, None, None, None, None

        buy_price, buy_price_formula = self._calc_buy_price_from_limit_up(ind, limit_up_idx)

        if not (ind.low_price[i] < buy_price < ind.high_price[i]):
            return False, None, None, None, None

        return True, limit_up_idx, buy_price, volume_ratio, buy_price_formula

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i: int) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]:
        extra: Dict[str, Any] = {}

        ok, limit_up_idx, buy_price, volume_ratio, buy_formula = self._check_conditions(ind, i)
        if not ok:
            return False, None, None, extra

        extra = {
            'limit_up_date': ind.date[limit_up_idx],
            'volume_ratio': round(volume_ratio, 4),
            'buy_price_theory': round(buy_price, 2),
            'buy_day_type': 'n',
        }
        return True, round(buy_price, 2), f'n日买入，{buy_formula}', extra

    def sell_signal(self, ind, i: int, current_trade: Dict[str, Any]) -> Tuple[bool, Optional[float], Optional[str]]:
        if i < 1:
            return False, None, None

        if (ind.macd[i] - ind.macd[i - 1]) < 0:
            return True, ind.close_price[i], "MACD Mx<0，P卖=P收"

        return False, None, None

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i: int) -> Optional[Dict[str, Any]]:
        ok, _limit_up_idx, buy_price, _volume_ratio, buy_formula = self._check_conditions(ind, i)
        if not ok:
            return None

        return {
            'buy_price': round(buy_price, 2),
            'buy_formula': buy_formula,
        }

    def should_buy(self, ind, i: int, signal: dict, current_time) -> Tuple[bool, str]:
        hour, minute = current_time.hour, current_time.minute
        if not ((hour == 14 and minute >= 50) or hour > 14):
            return False, ""

        buy_price = signal.get('buy_price')
        if buy_price is None or buy_price <= 0:
            return False, ""

        cur_price = ind.close_price[i]
        if cur_price is None or cur_price <= 0:
            return False, ""

        low_bound = buy_price
        high_bound = buy_price * (1.0 + self.BREAKOUT_TOLERANCE)
        if not (low_bound <= cur_price <= high_bound):
            return False, ""

        buy_formula = signal.get('buy_formula', '')
        tol_pct = self.BREAKOUT_TOLERANCE * 100
        reason = (
            f"n日尾盘买入，实时价刚好突破P买"
            f"（容忍{tol_pct:.2f}%，当前{cur_price:.2f}∈[{low_bound:.2f},{high_bound:.2f}]），"
            f"{buy_formula}"
        )
        return True, reason

    def should_sell(self, ind, i: int, position: dict, current_time) -> Optional[Dict[str, Any]]:
        if i < 1:
            return None

        try:
            macd_cur = ind.macd[i]
            macd_prev = ind.macd[i - 1]
            if macd_cur is not None and macd_prev is not None:
                if (macd_cur - macd_prev) < 0:
                    return {'sell_price': ind.close_price[i], 'reason': 'MACD Mx<0，P卖=P收'}
        except Exception:
            pass

        hour, minute = current_time.hour, current_time.minute
        if not ((hour == 14 and minute >= 50) or hour > 14):
            return None

        return None
