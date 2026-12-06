# ---------- 标准库 ----------
import logging
from typing import Optional, Dict, Any, Tuple, List

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class
from src.core.base_strategy import BaseStrategy

logger = logging.getLogger(__name__)

STRATEGY_NAME = "可利融义"

CLIENT_RULES = """
【可利融义】

【实盘】
买入条件（全部满足）：
1）时间窗口：≥ 14:45
2）J+L1 上穿 100：n-1日 kdj_j+lwr1 < 100，n日 kdj_j+lwr1 > 100
3）R1 > R3：rsi1 > rsi3
4）P买=收盘价

卖出条件（全部满足，P卖=P实（现价））：
5）时间窗口：≥ 14:45
6）满足任一：J+L1 < 100 或 R1 < R3
7）一字板不卖（引擎层强制，最高优先级）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出

【回测】
买入条件：与实盘完全相同（全部基于日线指标）
卖出条件：与实盘相同（基于日线指标，回测日终判定）
"""


@register_strategy_class
class KeLiRongYiStrategy(BaseStrategy):

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/2"
    default_sell_ratio = "1/1"

    # ==================== 回测属性 ====================
    excel_fields = [
        FieldDef('jl_sum_prev', 'J+L1前日', 10, '0.00'),
        FieldDef('jl_sum_cur',  'J+L1今日', 10, '0.00'),
        FieldDef('rsi1',        'RSI_R1',   10, '0.00'),
        FieldDef('rsi3',        'RSI_R3',   10, '0.00'),
        FieldDef('kdj_j',       'KDJ_J',    10, '0.00'),
        FieldDef('lwr1',        'LWR_L1',   10, '0.00'),
    ]

    @staticmethod
    def _safe_get(ind, col, idx):
        try:
            v = getattr(ind, col)[idx]
            if pd.isna(v):
                return None
            return round(float(v), 2)
        except Exception:
            return None

    @staticmethod
    def _compute_jl_sum(ind, idx):
        j = KeLiRongYiStrategy._safe_get(ind, 'kdj_j', idx)
        l1 = KeLiRongYiStrategy._safe_get(ind, 'lwr1', idx)
        if j is None or l1 is None:
            return None
        return round(j + l1, 2)

    @staticmethod
    def _after_deadline(current_time, dead_hour=14, dead_minute=45):
        if current_time is None:
            return False
        try:
            return (current_time.hour, current_time.minute) >= (dead_hour, dead_minute)
        except Exception:
            return False

    def _fmt_date(self, ind, idx):
        try:
            return str(ind.date.iloc[idx])
        except Exception:
            return f"idx={idx}"

    def _fmt_jl(self, j, l1, jl_sum):
        return f"J={j:.2f} L1={l1:.2f} J+L1={jl_sum:.2f}"

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i: int) -> Optional[Dict[str, Any]]:
        try:
            if i < 1:
                return None

            jl_prev = self._compute_jl_sum(ind, i - 1)
            jl_cur = self._compute_jl_sum(ind, i)
            r1 = self._safe_get(ind, 'rsi1', i)
            r3 = self._safe_get(ind, 'rsi3', i)

            if any(v is None for v in [jl_prev, jl_cur, r1, r3]):
                return None

            if not (jl_prev < 100 and jl_cur > 100 and r1 > r3):
                return None

            cur_price = ind.close_price[i]
            stock_code = ind.stock_code.iloc[i] if hasattr(ind, 'stock_code') else None

            return {
                'buy_price': cur_price,
                'stock_code': stock_code,
            }
        except Exception:
            return None

    def should_buy(self, ind, i: int, signal: dict, current_time) -> Tuple[bool, str]:
        if not signal:
            return False, "选股信号缺失"

        if not self._after_deadline(current_time):
            return False, f"未到时间窗口: 当前{current_time.hour}:{current_time.minute:02d}, 需要≥14:45"

        if i < 1:
            return False, "数据不足: i<1"

        jl_prev = self._compute_jl_sum(ind, i - 1)
        jl_cur = self._compute_jl_sum(ind, i)
        r1 = self._safe_get(ind, 'rsi1', i)
        r3 = self._safe_get(ind, 'rsi3', i)
        cur_price = self._safe_get(ind, 'close_price', i)
        date_prev = self._fmt_date(ind, i - 1)
        date_cur = self._fmt_date(ind, i)
        j_prev = self._safe_get(ind, 'kdj_j', i - 1)
        l1_prev = self._safe_get(ind, 'lwr1', i - 1)
        j_cur = self._safe_get(ind, 'kdj_j', i)
        l1_cur = self._safe_get(ind, 'lwr1', i)

        missing = []
        if jl_prev is None:
            missing.append("J+L1前日")
        if jl_cur is None:
            missing.append("J+L1今日")
        if r1 is None:
            missing.append("RSI_R1")
        if r3 is None:
            missing.append("RSI_R3")
        if missing:
            return False, "数据缺失: " + ",".join(missing)

        c1 = jl_prev < 100 and jl_cur > 100
        c2 = r1 > r3

        prev_line = f"n-1日 {date_prev} {self._fmt_jl(j_prev, l1_prev, jl_prev)}<100"
        cur_line = f"n日 {date_cur} {self._fmt_jl(j_cur, l1_cur, jl_cur)}>100"
        r1r3_line = f"R1={r1:.2f}>R3={r3:.2f}"

        if not (c1 and c2):
            return (
                False,
                f"{prev_line}；{cur_line}上穿→{'✓' if c1 else '✗'}；{r1r3_line}→{'✓' if c2 else '✗'}",
            )

        reason_parts = ["【可利融义买入】"]
        reason_parts.append(prev_line)
        reason_parts.append(f"{cur_line} 上穿✓")
        reason_parts.append(f"{r1r3_line}✓")
        if cur_price is not None:
            reason_parts.append(f"现价={cur_price:.2f}")
        return True, "；".join(reason_parts)

    def should_sell(self, ind, i: int, position: dict, current_time) -> Optional[Dict[str, Any]]:
        if not self._after_deadline(current_time):
            return None

        jl_cur = self._compute_jl_sum(ind, i)
        r1 = self._safe_get(ind, 'rsi1', i)
        r3 = self._safe_get(ind, 'rsi3', i)

        reasons = []
        if jl_cur is not None and jl_cur < 100:
            j = self._safe_get(ind, 'kdj_j', i)
            l1 = self._safe_get(ind, 'lwr1', i)
            reasons.append(f"n日 {self._fmt_jl(j, l1, jl_cur)}<100")
        if r1 is not None and r3 is not None and r1 < r3:
            reasons.append(f"n日 R1={r1:.2f}<R3={r3:.2f}")

        if reasons:
            cur_price = ind.close_price[i]
            sell_price = cur_price if cur_price is not None else position.get('buy_price')
            reason_str = "【可利融义卖出】" + "；".join(reasons)
            return {'sell_price': sell_price, 'reason': reason_str}

        return None

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]:
        if i < 1:
            return False, None, None, {}

        jl_prev = self._compute_jl_sum(ind, i - 1)
        jl_cur = self._compute_jl_sum(ind, i)
        r1 = self._safe_get(ind, 'rsi1', i)
        r3 = self._safe_get(ind, 'rsi3', i)

        if any(v is None for v in [jl_prev, jl_cur, r1, r3]):
            return False, None, None, {}

        jl_cross_up = jl_prev < 100 and jl_cur > 100
        r1_gt_r3 = r1 > r3

        if not (jl_cross_up and r1_gt_r3):
            return False, None, None, {}

        buy_price = ind.close_price[i]
        reason = "P买=收盘价"
        trade_extra = {
            'jl_sum_prev': jl_prev,
            'jl_sum_cur': jl_cur,
            'rsi1': r1,
            'rsi3': r3,
            'kdj_j': self._safe_get(ind, 'kdj_j', i),
            'lwr1': self._safe_get(ind, 'lwr1', i),
        }
        return True, buy_price, reason, trade_extra

    def sell_signal(self, ind, i, current_trade) -> Tuple[bool, Optional[float], Optional[str]]:
        jl_cur = self._compute_jl_sum(ind, i)
        r1 = self._safe_get(ind, 'rsi1', i)
        r3 = self._safe_get(ind, 'rsi3', i)

        reasons = []
        if jl_cur is not None and jl_cur < 100:
            reasons.append(f"J+L1={jl_cur:.2f}<100")
        if r1 is not None and r3 is not None and r1 < r3:
            reasons.append(f"R1={r1:.2f}<R3={r3:.2f}")

        if reasons:
            sell_price = ind.close_price[i]
            return True, sell_price, "；".join(reasons)

        return False, None, None
