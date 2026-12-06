"""
@file: src/strategies/尾盘随机.py
@description:
    尾盘随机策略(回测 + 实盘)
    - 统一类: WeiPanSuiJiStrategy (BaseStrategy)
    - 思路: RSI1依次上穿RSI3、RSI2, 尾盘买入, 次日卖出
    - 涨停1(同天): RSI1上穿RSI3且上穿RSI2, 40<RSI1<90, A5/A60<1.30
    - 涨停2(二天): 前一日RSI1上穿RSI3, 当日RSI1上穿RSI2, 40<RSI1<90, A5/A60<1.30
    - 卖出: n+1日卖出
"""

from typing import Tuple, Optional, Dict, Any

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "尾盘随机"

CLIENT_RULES = """
【尾盘随机】

买入条件（全部满足）：
1）涨停1（同天模式）：n日 RSI1上穿RSI3 且 RSI1上穿RSI2
   - RSI1>RSI3 且 前一日RSI1<=RSI3
   - RSI1>RSI2 且 前一日RSI1<=RSI2
2）涨停2（二天模式）：n-1日 RSI1上穿RSI3，n日 RSI1上穿RSI2
   - n-1日：RSI1>RSI3 且 前一日RSI1<=RSI3
   - n日：RSI1>RSI2 且 前一日RSI1<=RSI2
3）n日 40 < RSI1 < 90
4）n日 A5/A60 < 1.30
5）尾盘买入

卖出条件：
6）n+1日卖出（持股1天）
"""


@register_strategy_class
class WeiPanSuiJiStrategy(BaseStrategy):
    client_rules = CLIENT_RULES
    excel_fields = [
        FieldDef('buy_price', '买入价格', 14, '0.00', 'center'),
    ]

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 2
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 辅助函数 ====================
    def _is_zhang_ting_1(self, ind, i: int) -> bool:
        """涨停1：同一天 RSI1上穿RSI3 且 RSI1上穿RSI2"""
        if i < 1:
            return False
        try:
            rsi1_cur = ind.rsi1[i]
            rsi3_cur = ind.rsi3[i]
            rsi2_cur = ind.rsi2[i]
            rsi1_prev = ind.rsi1[i - 1]
            rsi3_prev = ind.rsi3[i - 1]
            rsi2_prev = ind.rsi2[i - 1]
            if None in (rsi1_cur, rsi3_cur, rsi2_cur, rsi1_prev, rsi3_prev, rsi2_prev):
                return False
            cross_3 = rsi1_cur > rsi3_cur and rsi1_prev <= rsi3_prev
            cross_2 = rsi1_cur > rsi2_cur and rsi1_prev <= rsi2_prev
            return cross_3 and cross_2
        except Exception:
            return False

    def _is_zhang_ting_2(self, ind, i: int) -> bool:
        """涨停2：前一日RSI1上穿RSI3，当日RSI1上穿RSI2"""
        if i < 2:
            return False
        try:
            # 当日：RSI1上穿RSI2
            rsi1_cur = ind.rsi1[i]
            rsi2_cur = ind.rsi2[i]
            rsi1_prev = ind.rsi1[i - 1]
            rsi2_prev = ind.rsi2[i - 1]
            if None in (rsi1_cur, rsi2_cur, rsi1_prev, rsi2_prev):
                return False
            cross_2_today = rsi1_cur > rsi2_cur and rsi1_prev <= rsi2_prev

            # 前一日：RSI1上穿RSI3
            rsi1_yest = ind.rsi1[i - 1]
            rsi3_yest = ind.rsi3[i - 1]
            rsi1_prev2 = ind.rsi1[i - 2]
            rsi3_prev2 = ind.rsi3[i - 2]
            if None in (rsi1_yest, rsi3_yest, rsi1_prev2, rsi3_prev2):
                return False
            cross_3_yesterday = rsi1_yest > rsi3_yest and rsi1_prev2 <= rsi3_prev2

            return cross_2_today and cross_3_yesterday
        except Exception:
            return False

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i: int) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]:
        extra: Dict[str, Any] = {}

        if i < 2:
            return False, None, None, extra

        is_zt1 = self._is_zhang_ting_1(ind, i)
        is_zt2 = self._is_zhang_ting_2(ind, i)
        if not is_zt1 and not is_zt2:
            return False, None, None, extra

        rsi1_cur = ind.rsi1[i]
        if rsi1_cur is None or not (40 < rsi1_cur < 90):
            return False, None, None, extra

        ma5_cur = ind.ma5[i]
        ma60_cur = ind.ma60[i]
        if ma5_cur is None or ma60_cur is None or ma60_cur <= 0:
            return False, None, None, extra
        if not (ma5_cur / ma60_cur < 1.30):
            return False, None, None, extra

        close_cur = ind.close_price[i]
        if close_cur is None:
            return False, None, None, extra

        pattern = "涨停1(同天)" if is_zt1 else "涨停2(二天)"
        extra = {
            'buy_price': round(close_cur, 2),
            'buy_index': i,
        }
        return True, round(close_cur, 2), f'{pattern}, RSI1金叉共振, P买=Pn收', extra

    def sell_signal(self, ind, i: int, current_trade: Dict[str, Any]) -> Tuple[bool, Optional[float], Optional[str]]:
        buy_index = current_trade.get('buy_index', 0)
        position_days = i - buy_index
        if position_days >= 1:
            return True, ind.close_price[i], f'次日卖出(持股{position_days}天)'
        return False, None, None

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        if i < 2:
            return None

        is_zt1 = self._is_zhang_ting_1(ind, i)
        is_zt2 = self._is_zhang_ting_2(ind, i)
        if not is_zt1 and not is_zt2:
            return None

        rsi1_cur = ind.rsi1[i]
        if rsi1_cur is None or not (40 < rsi1_cur < 90):
            return None

        ma5_cur = ind.ma5[i]
        ma60_cur = ind.ma60[i]
        if ma5_cur is None or ma60_cur is None or ma60_cur <= 0:
            return None
        if not (ma5_cur / ma60_cur < 1.30):
            return None

        close_cur = ind.close_price[i]
        if close_cur is None:
            return None

        return {'buy_price': round(close_cur, 2)}

    def should_buy(self, ind, i, signal, current_time):
        hour, minute = current_time.hour, current_time.minute
        if not ((hour == 14 and minute >= 50) or hour > 14):
            return False, ""
        return True, f"尾盘{hour}:{minute}买入 P买={signal.get('buy_price', 0)}"

    def should_sell(self, ind, i, position, current_time):
        position_days = position.get('position_days', 0)
        if position_days >= 1:
            return {'sell_price': ind.close_price[i], 'reason': f'次日卖出(持股{position_days}天)'}
        return None
