"""
@file: src/strategies/deprecated/413或513捉妖.py
@description:
    413或513捉妖策略(回测 + 实盘)
    - 统一类: SiYiSanHuoYaoStrategy (BaseStrategy)
    - 思路: 破板(涨停未封) + 前期强势 + 不跌破最低价
    - 413: n-4至n-7共4日全阳或1阴3阳, 513: n-4至n-8共5日全阳或1阴4阳
    - 买入: 尾盘买入
    - 卖出: 持股7天 或 H/L > 1.17
"""

from typing import Tuple, Optional, Dict, Any

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "413或513捉妖"

CLIENT_RULES = """
【413或513捉妖】

买入条件（全部满足）：
1）n-3日破板：Hn-3/Cn-4 >= 1.0993（最高接近涨停但未封住），且 Vn-3/Vn-4 >= 2
2）破板后3日不跌破破板日开盘价：n日收盘价C > On-3
3）破板后3日成交量均低于破板日成交量
4）413模式：n-4至n-7共4日收盘价全收阳或仅1日收阴其余收阳
   513模式：n-4至n-8共5日收盘价全收阳或仅1日收阴其余收阳
5）n日 A5/A60 < 1.27
6）尾盘买入

卖出条件（满足任一）：
7）持股7天卖出
8）H/L > 1.17（日内振幅超过17%）
"""


@register_strategy_class
class SiYiSanHuoYaoStrategy(BaseStrategy):
    client_rules = CLIENT_RULES
    excel_fields = [
        FieldDef('board_break_date', '破板日',        14, '',     'center'),
        FieldDef('buy_price',        '买入价格',      14, '0.00', 'center'),
        FieldDef('pattern_type',     '模式',          8,  None,    'center'),
        FieldDef('pre_up_days',      '前期阳天数',    10, '0',     'center'),
        FieldDef('pre_down_days',    '前期阴天数',    10, '0',     'center'),
    ]

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 2
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 策略参数 ====================
    BOARD_BREAK_RATIO = 1.0993
    POSITION_DAYS = 3
    MA5_MA60_RATIO = 1.27
    HL_RATIO = 1.17
    VOLUME_RATIO = 2.0
    POSITION_SELL_DAYS = 7

    # ==================== 辅助函数 ====================
    def _check_board_break(self, ind, break_idx: int) -> bool:
        if break_idx < 1:
            return False
        high_cur = ind.high_price[break_idx]
        close_prev = ind.close_price[break_idx - 1]
        if high_cur is None or close_prev is None or close_prev <= 0:
            return False
        return (high_cur / close_prev) >= self.BOARD_BREAK_RATIO

    def _count_up_down(self, ind, start: int, end: int) -> Optional[Tuple[int, int]]:
        up = 0
        down = 0
        for j in range(start, end + 1):
            if j < 1:
                continue
            close_cur = ind.close_price[j]
            close_prev = ind.close_price[j - 1]
            if close_cur is None or close_prev is None:
                return None
            if close_cur > close_prev:
                up += 1
            elif close_cur < close_prev:
                down += 1
            else:
                return None
        return up, down

    def _match_pattern(self, up: int, down: int, total: int) -> bool:
        if down == 0 and up == total:
            return True
        if down == 1 and up == total - 1:
            return True
        return False

    def _find_pattern(self, ind, i: int) -> Optional[Tuple[str, int, int]]:
        if i < 8:
            return None

        start_413 = i - 7
        end_413 = i - 4
        if start_413 >= 1:
            result_413 = self._count_up_down(ind, start_413, end_413)
            if result_413 is not None:
                up, down = result_413
                if self._match_pattern(up, down, 4):
                    return "413", up, down

        start_513 = i - 8
        end_513 = i - 4
        if start_513 >= 1:
            result_513 = self._count_up_down(ind, start_513, end_513)
            if result_513 is not None:
                up, down = result_513
                if self._match_pattern(up, down, 5):
                    return "513", up, down

        return None

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i: int) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]:
        extra: Dict[str, Any] = {}

        if i < 10:
            return False, None, None, extra

        break_idx = i - self.POSITION_DAYS
        if break_idx < 1:
            return False, None, None, extra

        if not self._check_board_break(ind, break_idx):
            return False, None, None, extra

        vol_cur = ind.trade_volume[break_idx]
        vol_prev = ind.trade_volume[break_idx - 1]
        if vol_cur is None or vol_prev is None or vol_prev <= 0:
            return False, None, None, extra
        if not (vol_cur / vol_prev >= self.VOLUME_RATIO):
            return False, None, None, extra

        break_open = ind.open_price[break_idx]
        close_cur = ind.close_price[i]
        if break_open is None or close_cur is None:
            return False, None, None, extra
        if not (close_cur > break_open):
            return False, None, None, extra

        vol_break = ind.trade_volume[break_idx]
        if vol_break is None or vol_break <= 0:
            return False, None, None, extra
        for j in range(break_idx + 1, i + 1):
            vol_j = ind.trade_volume[j]
            if vol_j is None:
                return False, None, None, extra
            if not (vol_j < vol_break):
                return False, None, None, extra

        pattern_result = self._find_pattern(ind, i)
        if pattern_result is None:
            return False, None, None, extra

        pattern_type, up_days, down_days = pattern_result

        ma5_cur = ind.ma5[i]
        ma60_cur = ind.ma60[i]
        if ma5_cur is None or ma60_cur is None or ma60_cur <= 0:
            return False, None, None, extra
        if not (ma5_cur / ma60_cur < self.MA5_MA60_RATIO):
            return False, None, None, extra

        low_cur = ind.low_price[i]
        high_cur = ind.high_price[i]
        if low_cur is None or high_cur is None:
            return False, None, None, extra
        if not (low_cur <= close_cur <= high_cur):
            return False, None, None, extra

        try:
            break_date = ind.date[break_idx]
            if hasattr(break_date, 'strftime'):
                break_date_str = break_date.strftime('%Y-%m-%d')
            else:
                break_date_str = str(break_date)
        except Exception:
            break_date_str = ''

        extra = {
            'board_break_date': break_date_str,
            'buy_price': round(close_cur, 2),
            'pattern_type': pattern_type,
            'pre_up_days': up_days,
            'pre_down_days': down_days,
            'buy_index': i,
        }
        return True, round(close_cur, 2), f'P买=Pn收，前期{up_days}阳{down_days}阴', extra

    def sell_signal(self, ind, i: int, current_trade: Dict[str, Any]) -> Tuple[bool, Optional[float], Optional[str]]:
        if i < 1:
            return False, None, None

        buy_index = current_trade.get('buy_index', 0)
        position_days = i - buy_index
        if position_days >= self.POSITION_SELL_DAYS:
            return True, ind.close_price[i], f'持股{position_days}天卖出'

        try:
            high_cur = ind.high_price[i]
            low_cur = ind.low_price[i]
            if high_cur is not None and low_cur is not None and low_cur > 0:
                hl = high_cur / low_cur
                if hl > self.HL_RATIO:
                    return True, ind.close_price[i], f'H/L={hl:.2f}>1.17卖出'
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
