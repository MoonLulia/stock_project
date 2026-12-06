"""
@file: src/strategies/华神搏击.py
@description:
    华神搏击策略(回测 + 实盘)
    - 核心逻辑：BOLL 下轨斜率极平稳（|LB[n]-LB[n-1]| < 0.01）时，收盘价触及或跌破下轨买入；若最高价触及中轨且今日中轨<买入日中轨则卖在中轨B，否则卖在上轨UB；持股满21天强制平仓
    - 统一类: HuaShenBoJiStrategy (BaseStrategy)
    - 买入：|LB[n]-LB[n-1]| < 0.01 + P收 ≤ LB + P买=P收
    - 卖出：最高价 ≥ 触发价（最高价触及中轨B且B[n]<B[买入日]→触发价=B[n]，否则触发价=UB；卖价=触发价）或 持股≥21天（卖价=P收）+ 铁律
"""

import logging

from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class
from src.core.field_def import FieldDef

logger = logging.getLogger(__name__)
STRATEGY_NAME = "华神搏击"

CLIENT_RULES = """
【华神搏击】

【实盘】
买入条件（全部满足）：
1）n 日 LB 斜率绝对值 < 0.01（|LB[n] - LB[n-1]| < 0.01，下轨极平稳）
2）n 日 P收 ≤ LB（收盘价触及或跌破 BOLL 下轨）
3）买入日前 i-1, i-2, i-3 连续 3 天 P收 ∈ [B, UB]（收盘价在 BOLL 中轨 B 与上轨 UB 之间运行 ≥ 3 天）
4）n 日 P买 = P收（买入价 = 收盘价）
5）实时买入（盘中任意时刻满足 detect_signal 条件即可）

卖出条件（满足任一，铁律优先级最高）：
6）买入次日 P高/P买-1 > 3%，卖价=P实（现价）（盘中实时）
7）n 日 最高价 ≥ 触发价（满足以下分支），卖价=触发价，14:45 后卖出：
   - IF n 日 最高价 ≥ B[n]（触及今日BOLL中轨）且 B[n] < B[买入日]（今日中轨低于买入日中轨）→ 触发价=B[n]（今日BOLL中轨）
   - ELSE（未触及中轨 或 B[n] ≥ B[买入日]）→ 触发价=UB（BOLL上轨）
8）持股天数 ≥ 21 天，强制平仓，卖价=P实（现价），14:45 后卖出
9）卖出铁律一（自动止盈）：P买 × 账户手续费门槛 ≤ P实 < P高 × 0.98 → 立即卖出（盘中实时）
   （南京证券账户A门槛1.02，其余1.01）
10）卖出铁律二（一字板涨停不卖）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出（引擎层强制）

【回测】
买入条件（全部满足）：
1）n 日 LB 斜率绝对值 < 0.01（|LB[n] - LB[n-1]| < 0.01，下轨极平稳）
2）n 日 P收 ≤ LB（收盘价触及或跌破 BOLL 下轨）
3）买入日前 i-1, i-2, i-3 连续 3 天 P收 ∈ [B, UB]（收盘价在 BOLL 中轨 B 与上轨 UB 之间运行 ≥ 3 天）
4）n 日 P买 = P收（买入价 = 收盘价）

卖出条件（满足任一，铁律优先级最高）：
5）买入次日 P高/P买-1 > 3%，卖价=P买×1.03（精确触发价）
6）n 日 最高价 ≥ 触发价（满足以下分支），卖价=触发价：
   - IF n 日 最高价 ≥ B[n]（触及今日BOLL中轨）且 B[n] < B[买入日]（今日中轨低于买入日中轨）→ 触发价=B[n]（今日BOLL中轨）
   - ELSE（未触及中轨 或 B[n] ≥ B[买入日]）→ 触发价=UB（BOLL上轨）
7）持股天数 ≥ 21 天，强制平仓，卖价=P收（收盘价）
8）卖出铁律一（自动止盈）：回测日线级别无盘中概念，不生效
9）卖出铁律二（一字板涨停不卖）：拒绝一切卖出
"""


@register_strategy_class
class HuaShenBoJiStrategy(BaseStrategy):
    excel_fields = [
        FieldDef('boll_lower_prev', 'n-1日LB', 10, '0.00'),
        FieldDef('boll_lower_cur',  'n日LB',   10, '0.00'),
        FieldDef('lb_slope',        'LB斜率',  10, '0.00'),
        FieldDef('boll_upper_cur',  'n日UB',   10, '0.00'),
        FieldDef('high_price',      'n日P高',  10, '0.00'),
        FieldDef('cur_price',       'n日P收',  10, '0.00'),
    ]

    allowed_accounts = ["信达证券账户A", "信达证券账户B", "南京证券账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        if i < 25:
            return False, None, None, {}

        try:
            lb_cur = ind.boll_lower[i]
            lb_prev = ind.boll_lower[i - 1]
            cur_price = ind.close_price[i]
            if None in (lb_cur, lb_prev, cur_price):
                return False, None, None, {}
            for v in (lb_cur, lb_prev, cur_price):
                if v != v:
                    return False, None, None, {}
        except Exception:
            return False, None, None, {}

        lb_slope = round(lb_cur - lb_prev, 2)
        if abs(lb_slope) >= 0.01:
            return False, None, None, {}

        if cur_price > lb_cur:
            return False, None, None, {}

        for offset in (1, 2, 3):
            j = i - offset
            if j < 25:
                return False, None, None, {}
            try:
                p_close = ind.close_price[j]
                p_boll_mid = ind.boll[j]
                p_boll_upper = ind.boll_upper[j]
                vals = [p_close, p_boll_mid, p_boll_upper]
                if any(v is None for v in vals):
                    return False, None, None, {}
                if any(v != v for v in vals):
                    return False, None, None, {}
                if p_close < p_boll_mid or p_close > p_boll_upper:
                    return False, None, None, {}
            except Exception:
                return False, None, None, {}

        buy_reason = "P买=收盘价(P买≤LB)"
        return True, cur_price, buy_reason, {
            'boll_lower_prev': lb_prev,
            'boll_lower_cur': lb_cur,
            'lb_slope': lb_slope,
            'boll_upper_cur': ind.boll_upper[i],
            'high_price': ind.high_price[i],
            'cur_price': cur_price,
        }

    def sell_signal(self, ind, i, current_trade):
        if not current_trade:
            return False, None, None

        if i < 25:
            return False, None, None

        buy_index = current_trade.get('buy_index')

        try:
            high_price = ind.high_price[i]
            boll_upper = ind.boll_upper[i]
            boll_mid_cur = ind.boll[i]
            vals = [high_price, boll_upper, boll_mid_cur]
            if any(v is None for v in vals):
                return False, None, None
            if any(v != v for v in vals):
                return False, None, None
            boll_mid_buy = None
            if buy_index is not None and buy_index >= 25:
                boll_mid_buy = ind.boll[buy_index]
                if boll_mid_buy != boll_mid_buy:
                    boll_mid_buy = None
        except Exception:
            return False, None, None

        buy_price = current_trade.get('buy_price', 0)
        if buy_index is not None and i == buy_index + 1 and buy_price > 0:
            if (high_price - buy_price) / buy_price > 0.03:
                trigger_sell = round(buy_price * 1.03, 2)
                return True, trigger_sell, "买入次日最高价涨幅超3%卖出"

        trigger_price = boll_upper
        trigger_label = "BOLL上轨UB"

        if high_price >= boll_mid_cur and boll_mid_buy is not None and boll_mid_cur < boll_mid_buy:
            trigger_price = boll_mid_cur
            trigger_label = "BOLL中轨B"

        if high_price >= trigger_price:
            return True, trigger_price, f"最高价触及{trigger_label}卖出"

        if buy_index is not None and i - buy_index >= 21:
            return True, ind.close_price[i], "持股满21天强制平仓"

        return False, None, None

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        if i < 25:
            return None

        try:
            lb_cur = ind.boll_lower[i]
            lb_prev = ind.boll_lower[i - 1]
            cur_price = ind.close_price[i]
            if None in (lb_cur, lb_prev, cur_price):
                return None
            for v in (lb_cur, lb_prev, cur_price):
                if v != v:
                    return None
        except Exception:
            return None

        lb_slope = round(lb_cur - lb_prev, 2)
        if abs(lb_slope) >= 0.01:
            return None

        if cur_price > lb_cur:
            return None

        for offset in (1, 2, 3):
            j = i - offset
            if j < 25:
                return None
            try:
                p_close = ind.close_price[j]
                p_boll_mid = ind.boll[j]
                p_boll_upper = ind.boll_upper[j]
                vals = [p_close, p_boll_mid, p_boll_upper]
                if any(v is None for v in vals):
                    return None
                if any(v != v for v in vals):
                    return None
                if p_close < p_boll_mid or p_close > p_boll_upper:
                    return None
            except Exception:
                return None

        return {
            'buy_price': cur_price,
            'boll_lower_prev': lb_prev,
            'boll_lower_cur': lb_cur,
            'lb_slope': lb_slope,
            'boll_upper_cur': ind.boll_upper[i],
            'high_price': ind.high_price[i],
            'cur_price': cur_price,
        }

    def should_buy(self, ind, i, signal, current_time):
        lb_slope = signal.get('lb_slope')
        boll_lower_cur = signal.get('boll_lower_cur')
        boll_lower_prev = signal.get('boll_lower_prev')
        cur_price = signal.get('cur_price')

        reason_parts = ["【华神搏击买入】"]
        reason_parts.append(f"LB斜率={lb_slope:.2f}，|LB斜率|<0.01（LB[{i-1}]={boll_lower_prev:.2f}→LB[{i}]={boll_lower_cur:.2f}）")
        reason_parts.append(f"P收={cur_price:.2f}≤LB={boll_lower_cur:.2f}")

        ub_chain = []
        try:
            for offset in (3, 2, 1):
                j = i - offset
                p_close = ind.close_price[j]
                p_boll_mid = ind.boll[j]
                p_boll_upper = ind.boll_upper[j]
                ub_chain.append(f"i-{offset}:P收={p_close:.2f}∈[B={p_boll_mid:.2f},UB={p_boll_upper:.2f}]")
        except Exception:
            ub_chain = []
        if ub_chain:
            reason_parts.append(f"连续3天P收∈[B,UB]：{';'.join(ub_chain)}")

        reason_parts.append(f"P买={cur_price:.2f}")

        return True, "；".join(reason_parts)

    def should_sell(self, ind, i, position, current_time):
        if i < 1:
            return None

        real_buy_price = position.get('buy_price', 0)
        position_days = position.get('position_days', 0)
        buy_index = i - position_days

        buy_date_str = ''
        try:
            d = ind.date[buy_index]
            if hasattr(d, 'strftime'):
                buy_date_str = d.strftime('%Y-%m-%d')
            else:
                buy_date_str = str(d)
        except Exception:
            pass

        header = f"【华神搏击卖出】买入日{buy_date_str}" if buy_date_str else "【华神搏击卖出】"
        if real_buy_price > 0:
            header += f"(P买={real_buy_price:.2f})"
        header += f"，持有{position_days}天"

        if position_days == 1 and real_buy_price > 0:
            try:
                day_high = ind.high_price[i]
                day_close = ind.close_price[i]
            except Exception:
                day_high = day_close = None
            if day_high is not None and day_high == day_high:
                pct = round((day_high - real_buy_price) / real_buy_price * 100, 1)
                if pct > 3.0 and day_close is not None and day_close == day_close:
                    return {
                        'sell_price': day_close,
                        'reason': f"{header}；买入次日P高={day_high:.2f}/P买={real_buy_price:.2f}-1={pct:.1f}%>3%（盘中实时），卖价=P收={day_close:.2f}"
                    }

        hour, minute = current_time.hour, current_time.minute
        if hour < 14 or (hour == 14 and minute < 45):
            return None

        try:
            high_price = ind.high_price[i]
            boll_upper = ind.boll_upper[i]
            boll_mid_cur = ind.boll[i]
            vals = [high_price, boll_upper, boll_mid_cur]
            if any(v is None for v in vals):
                return None
            if any(v != v for v in vals):
                return None
            boll_mid_buy = None
            if buy_index is not None and buy_index >= 25:
                boll_mid_buy = ind.boll[buy_index]
                if boll_mid_buy != boll_mid_buy:
                    boll_mid_buy = None
        except Exception:
            return None

        trigger_price = boll_upper
        trigger_label = "BOLL上轨UB"

        if high_price >= boll_mid_cur and boll_mid_buy is not None and boll_mid_cur < boll_mid_buy:
            trigger_price = boll_mid_cur
            trigger_label = "BOLL中轨B"

        if high_price >= trigger_price:
            return {
                'sell_price': trigger_price,
                'reason': f"{header}；最高价={high_price:.2f}≥{trigger_label}={trigger_price:.2f}，卖价={trigger_label}={trigger_price:.2f}"
            }

        if position_days >= 21:
            cur_price = ind.close_price[i]
            return {
                'sell_price': cur_price,
                'reason': f"{header}；持股满{position_days}天≥21天强制平仓"
            }

        return None
