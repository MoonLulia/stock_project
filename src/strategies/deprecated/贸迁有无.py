"""
@file: src/strategies/贸迁有无.py
@description:
    贸迁有无策略（回测 + 实盘）
    - 核心逻辑：MACD DIF 向上拐头 + DEA 在零轴下方 + A5上穿A20金叉 + 收盘价站上MA60且MA60斜率向上买入，DEA 从负转正第3天或收盘价 > BOLL上轨卖出
    - 统一类: MaoQianYouWuStrategy (BaseStrategy)
    - 买入：Ix ≥ 0 + DEA < 0 + MA5上穿MA20 + P收 > MA60 + A60x > 0 + P买=P收
    - 卖出：DEA 从负转正第3天 或 收盘价 > BOLL上轨UB卖出
"""

import logging

from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class
from src.core.field_def import FieldDef

logger = logging.getLogger(__name__)
STRATEGY_NAME = "贸迁有无"

CLIENT_RULES = """
【贸迁有无】

【实盘】
买入条件（全部满足）：
1）n 日 Ix ≥ 0（DIF 斜率非负：dif[i] - dif[i-1] ≥ 0，DIF 走平或向上拐头）
2）n 日 DEA < 0（DEA 在零轴下方）
3）n 日 MA5 上穿 MA20 金叉（ma5[i-1] ≤ ma20[i-1] 且 ma5[i] > ma20[i]）
4）n 日 P收 > MA60（收盘价在 MA60 上方）
5）n 日 A60x > 0（MA60 斜率为正：ma60[i] - ma60[i-1] > 0，MA60 向上）
6）n 日 P买 = P收（买入价 = 收盘价，策略无特殊买入价公式）
7）实时买入（盘中任意时刻满足 detect_signal 条件即可）

卖出条件（满足任一，P卖=P实（现价）；铁律优先级最高）：
7）DEA 从负转正（上穿零轴：穿越日 X 满足 dea[X-1] ≤ 0, dea[X] > 0）的第3天（X+2）卖出（14:45 后）
8）收盘价 C > BOLL 上轨 UB 卖出（14:45 后）
9）卖出铁律一（自动止盈）：P买 × 账户手续费门槛 ≤ P实 < P高 × 0.98 → 立即卖出（盘中实时）
   （南京证券账户A门槛1.02，其余1.01）
10）卖出铁律二（一字板涨停不卖）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出（引擎层强制）

【回测】
买入条件（全部满足）：
1）n 日 Ix ≥ 0（DIF 斜率非负：dif[i] - dif[i-1] ≥ 0，DIF 走平或向上拐头）
2）n 日 DEA < 0（DEA 在零轴下方）
3）n 日 MA5 上穿 MA20 金叉（ma5[i-1] ≤ ma20[i-1] 且 ma5[i] > ma20[i]）
4）n 日 P收 > MA60（收盘价在 MA60 上方）
5）n 日 A60x > 0（MA60 斜率为正：ma60[i] - ma60[i-1] > 0，MA60 向上）
6）n 日 P买 = P收（买入价 = 收盘价）

卖出条件（满足任一，P卖=P收；铁律优先级最高）：
7）DEA 从负转正（上穿零轴：穿越日 X 满足 dea[X-1] ≤ 0, dea[X] > 0）的第3天（X+2）卖出
8）收盘价 C > BOLL 上轨 UB 卖出
9）卖出铁律一（自动止盈）：回测日线级别无盘中概念，不生效
10）卖出铁律二（一字板涨停不卖）：拒绝一切卖出
"""


@register_strategy_class
class MaoQianYouWuStrategy(BaseStrategy):
    excel_fields = [
        FieldDef('dif_cur',  'n日DIF',  10, '0.00'),
        FieldDef('dif_prev', 'n-1日DIF', 10, '0.00'),
        FieldDef('ix_val',   'Ix(DIF斜率)', 12, '0.00'),
        FieldDef('dea_cur',  'n日DEA',  10, '0.00'),
        FieldDef('dea_prev', 'n-1日DEA', 10, '0.00'),
        FieldDef('ma5_prev', 'n-1日MA5', 10, '0.00'),
        FieldDef('ma5_cur',  'n日MA5',  10, '0.00'),
        FieldDef('ma20_cur', 'n日MA20',  10, '0.00'),
        FieldDef('ma20_prev','n-1日MA20',10, '0.00'),
        FieldDef('ma60_cur', 'n日MA60',  10, '0.00'),
        FieldDef('ma60_prev','n-1日MA60',10, '0.00'),
        FieldDef('a60x_val', 'A60x(MA60斜率)', 14, '0.00'),
    ]

    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 2
    default_buy_ratio = "1/2"
    default_sell_ratio = "1/1"

    # ==================== 公共辅助方法 ====================

    def _get_date_str(self, ind, idx):
        try:
            d = ind.date[idx]
            if d is None:
                return ''
            if hasattr(d, 'strftime'):
                return d.strftime('%Y-%m-%d')
            return str(d)
        except Exception:
            return ''

    # ==================== 回测接口 ====================

    def buy_signal(self, ind, i):
        if i < 60:
            return False, None, None, {}

        try:
            dif_cur = ind.dif[i]
            dif_prev = ind.dif[i - 1]
            dea_cur = ind.dea[i]
            ma5_cur = ind.ma5[i]
            ma5_prev = ind.ma5[i - 1]
            ma20_cur = ind.ma20[i]
            ma20_prev = ind.ma20[i - 1]
            ma60_cur = ind.ma60[i]
            ma60_prev = ind.ma60[i - 1]
            cur_price = ind.close_price[i]
            if None in (dif_cur, dif_prev, dea_cur, ma5_cur, ma5_prev, ma20_cur, ma20_prev, ma60_cur, ma60_prev, cur_price):
                return False, None, None, {}
            for v in (dif_cur, dif_prev, dea_cur, ma5_cur, ma5_prev, ma20_cur, ma20_prev, ma60_cur, ma60_prev, cur_price):
                if v != v:
                    return False, None, None, {}
        except Exception:
            return False, None, None, {}

        ix_val = round(dif_cur - dif_prev, 2)
        if ix_val < 0:
            return False, None, None, {}

        if dea_cur >= 0:
            return False, None, None, {}

        if not (ma5_prev <= ma20_prev and ma5_cur > ma20_cur):
            return False, None, None, {}

        if cur_price <= ma60_cur:
            return False, None, None, {}

        a60x_val = round(ma60_cur - ma60_prev, 2)
        if a60x_val <= 0:
            return False, None, None, {}

        buy_reason = "P买=收盘价"

        return True, cur_price, buy_reason, {
            'dif_cur': dif_cur,
            'dif_prev': dif_prev,
            'ix_val': ix_val,
            'dea_cur': dea_cur,
            'dea_prev': ind.dea[i - 1],
            'ma5_prev': ma5_prev,
            'ma5_cur': ma5_cur,
            'ma20_cur': ma20_cur,
            'ma20_prev': ma20_prev,
            'ma60_cur': ma60_cur,
            'ma60_prev': ma60_prev,
            'a60x_val': a60x_val,
        }

    def sell_signal(self, ind, i, current_trade):
        if not current_trade:
            return False, None, None

        cur_price = ind.close_price[i]
        boll_upper = ind.boll_upper[i]
        if cur_price is not None and boll_upper is not None and cur_price == cur_price and boll_upper == boll_upper:
            if cur_price > boll_upper:
                return True, cur_price, f"C={cur_price:.2f}>BOLL上轨UB={boll_upper:.2f}卖出"

        buy_index = current_trade.get('buy_index')
        if buy_index is None:
            return False, None, None

        if i - 2 <= buy_index:
            return False, None, None

        try:
            dea_before_cross = ind.dea[i - 3]
            dea_cross_day = ind.dea[i - 2]
            if None in (dea_before_cross, dea_cross_day):
                return False, None, None
            if dea_before_cross != dea_before_cross or dea_cross_day != dea_cross_day:
                return False, None, None
        except Exception:
            return False, None, None

        if dea_before_cross <= 0 and dea_cross_day > 0:
            return True, ind.close_price[i], "DEA上穿零轴第3天卖出"

        return False, None, None

    # ==================== 实盘接口 ====================

    def detect_signal(self, ind, i):
        if i < 60:
            return None

        try:
            dif_cur = ind.dif[i]
            dif_prev = ind.dif[i - 1]
            dea_cur = ind.dea[i]
            ma5_cur = ind.ma5[i]
            ma5_prev = ind.ma5[i - 1]
            ma20_cur = ind.ma20[i]
            ma20_prev = ind.ma20[i - 1]
            ma60_cur = ind.ma60[i]
            ma60_prev = ind.ma60[i - 1]
            cur_price = ind.close_price[i]
            if None in (dif_cur, dif_prev, dea_cur, ma5_cur, ma5_prev, ma20_cur, ma20_prev, ma60_cur, ma60_prev, cur_price):
                return None
            for v in (dif_cur, dif_prev, dea_cur, ma5_cur, ma5_prev, ma20_cur, ma20_prev, ma60_cur, ma60_prev, cur_price):
                if v != v:
                    return None
        except Exception:
            return None

        ix_val = round(dif_cur - dif_prev, 2)
        if ix_val < 0:
            return None

        if dea_cur >= 0:
            return None

        if not (ma5_prev <= ma20_prev and ma5_cur > ma20_cur):
            return None

        if cur_price <= ma60_cur:
            return None

        a60x_val = round(ma60_cur - ma60_prev, 2)
        if a60x_val <= 0:
            return None

        return {
            'buy_price': cur_price,
            'dif_cur': dif_cur,
            'dif_prev': dif_prev,
            'ix_val': ix_val,
            'dea_cur': dea_cur,
            'dea_prev': ind.dea[i - 1],
            'ma5_prev': ma5_prev,
            'ma5_cur': ma5_cur,
            'ma20_cur': ma20_cur,
            'ma20_prev': ma20_prev,
            'ma60_cur': ma60_cur,
            'ma60_prev': ma60_prev,
            'a60x_val': a60x_val,
        }

    def should_buy(self, ind, i, signal, current_time):
        cur_price = ind.close_price[i]
        target_price = signal.get('buy_price')

        if target_price is not None and cur_price is not None and abs(cur_price - target_price) > 0.05:
            return False, f"现价超目标价: {cur_price:.2f} vs P买={target_price:.2f}"

        ix_val = signal.get('ix_val')
        dea_cur = signal.get('dea_cur')
        ma5_prev = signal.get('ma5_prev')
        ma5_cur = signal.get('ma5_cur')
        ma20_cur = signal.get('ma20_cur')
        ma20_prev = signal.get('ma20_prev')
        ma60_cur = signal.get('ma60_cur')
        a60x_val = signal.get('a60x_val')

        reason_parts = ["【贸迁有无买入】"]
        reason_parts.append(f"Ix=DIF斜率={ix_val:.2f}≥0")
        reason_parts.append(f"DEA={dea_cur:.2f}<0")
        reason_parts.append(f"MA5上穿MA20金叉: {ma5_prev:.2f}≤{ma20_prev:.2f}→{ma5_cur:.2f}>{ma20_cur:.2f}")
        reason_parts.append(f"P收={cur_price:.2f}>MA60={ma60_cur:.2f}")
        reason_parts.append(f"A60x=MA60斜率={a60x_val:.2f}>0")
        reason_parts.append(f"现价={cur_price:.2f}")
        if target_price is not None:
            reason_parts.append(f"P买={target_price:.2f}")
        return True, "；".join(reason_parts)

    def should_sell(self, ind, i, position, current_time):
        hour, minute = current_time.hour, current_time.minute
        if hour < 14 or (hour == 14 and minute < 45):
            return None

        real_buy_price = position.get('buy_price', 0)
        cur_price = ind.close_price[i]
        boll_upper = ind.boll_upper[i]
        if cur_price is not None and boll_upper is not None and cur_price == cur_price and boll_upper == boll_upper:
            if cur_price > boll_upper:
                buy_date_str = self._get_date_str(ind, i - position.get('position_days', 0))
                header = f"【贸迁有无卖出】买入日{buy_date_str}" if buy_date_str else "【贸迁有无卖出】"
                if real_buy_price > 0:
                    header += f"(P买={real_buy_price:.2f})"
                return {
                    'sell_price': cur_price,
                    'reason': f"{header}；C={cur_price:.2f}>BOLL上轨UB={boll_upper:.2f}"
                }

        position_days = position.get('position_days', 0)
        buy_index = i - position_days

        if i - 2 <= buy_index:
            return None

        try:
            dea_before_cross = ind.dea[i - 3]
            dea_cross_day = ind.dea[i - 2]
            if None in (dea_before_cross, dea_cross_day):
                return None
            if dea_before_cross != dea_before_cross or dea_cross_day != dea_cross_day:
                return None
        except Exception:
            return None

        if not (dea_before_cross <= 0 and dea_cross_day > 0):
            return None

        buy_date_str = self._get_date_str(ind, buy_index)
        cross_date_str = self._get_date_str(ind, i - 2)

        header = f"【贸迁有无卖出】买入日{buy_date_str}" if buy_date_str else "【贸迁有无卖出】"
        if real_buy_price > 0:
            header += f"(P买={real_buy_price:.2f})"

        return {
            'sell_price': cur_price,
            'reason': f"{header}；DEA上穿零轴第3天: 穿越日{cross_date_str} DEA从{dea_before_cross:.2f}→{dea_cross_day:.2f}"
        }
