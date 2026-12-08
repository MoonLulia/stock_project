# ---------- 标准库 ----------
import logging

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class
from src.core.field_def import FieldDef

logger = logging.getLogger(__name__)
STRATEGY_NAME = "鲤鱼跳龙门"

CLIENT_RULES = """
【鲤鱼跳龙门】

【实盘】
买入条件（全部满足）：
1）n 日 A20X ≥ 0（MA20 斜率非负：ma20[i] - ma20[i-1] ≥ 0，MA20 走平或向上拐头）
2）n 日 A60X ≥ 0（MA60 斜率非负：ma60[i] - ma60[i-1] ≥ 0，MA60 走平或向上拐头）
3）n 日 0 ≤ MA10 - MA5 ≤ 0.11（MA10 与 MA5 间距收敛窄幅）
4）n 日 RSI 金叉（n 日 RSI1 > RSI3，n-1 日 RSI1 < RSI3）且 RSI1 > 50
5）近 10 天（不含 n 日）内找最低价日，该日击穿 BOLL 下轨 LB（low_price[low_day] ≤ boll_lower[low_day]）
6）n 日买入价 = 最低价日 (H+L)/2，允许 ±0.05 容差，且 n 日 P低 < 买入价 < n 日 P高
7）实时买入（盘中任意时刻满足 detect_signal 条件即可）

卖出条件（满足任一，P卖=P实（现价））：
8）化境卖出（30分钟K线）：KDJ J<K 且 LWR L1>L2 → 立即卖出（盘中实时）
9）一字板不卖（引擎层强制，最高优先级）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出
（已禁用：自动止盈，会造成意外主动卖出，代码保留但注释中）

【回测】
买入条件（全部满足）：
1）n 日 A20X ≥ 0（MA20 斜率非负：ma20[i] - ma20[i-1] ≥ 0，MA20 走平或向上拐头）
2）n 日 A60X ≥ 0（MA60 斜率非负：ma60[i] - ma60[i-1] ≥ 0，MA60 走平或向上拐头）
3）n 日 0 ≤ MA10 - MA5 ≤ 0.11（MA10 与 MA5 间距收敛窄幅）
4）n 日 RSI 金叉（n 日 RSI1 > RSI3，n-1 日 RSI1 < RSI3）且 RSI1 > 50
5）近 10 天（不含 n 日）内找最低价日，该日击穿 BOLL 下轨 LB（low_price[low_day] ≤ boll_lower[low_day]）
6）n 日买入价 = 最低价日 (H+L)/2，且 n 日 P低 < 买入价 < n 日 P高

卖出条件（满足任一，P卖=P收）：
7）化境卖出：跳过（化境卖出条件在30分钟K线，回测无此数据，日线不准模拟）
8）一字板不卖（引擎层强制）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出
（已禁用：自动止盈）
"""

@register_strategy_class
class LiYuTiaoLongMenStrategy(BaseStrategy):

    # ==================== 实盘交易参数（子类按需重写） ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/2"
    default_sell_ratio = "1/1"

    # ==================== 策略常量 ====================
    RSI1_THRESHOLD = 50.0
    LOW_WINDOW = 10
    BUY_TOLERANCE = 0.05

    # ==================== 回测属性 ====================
    excel_fields = [
        FieldDef('low_day_date',      '最低价日',     14, '',    'center'),
        FieldDef('low_day_delta',     '最低价距今',   10, '0'),
        FieldDef('low_day_low',       '最低价日L',   10, '0.00'),
        FieldDef('low_day_boll_lower','最低价日LB',   10, '0.00'),
        FieldDef('buy_price',         '(H+L)/2',    10, '0.00'),
        FieldDef('a20x',              'A20X',        10, '0.00'),
        FieldDef('a60x',              'A60X',        10, '0.00'),
        FieldDef('spread',            'MA10-MA5',    12, '0.00'),
        FieldDef('rsi1_cur',          'n日RSI1',     10, '0.00'),
        FieldDef('rsi3_cur',          'n日RSI3',     10, '0.00'),
    ]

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

    def _check_ma_conditions(self, ind, i):
        try:
            ma5_cur = ind.ma5[i]
            ma10_cur = ind.ma10[i]
            ma20_cur = ind.ma20[i]
            ma20_prev = ind.ma20[i - 1]
            ma60_cur = ind.ma60[i]
            ma60_prev = ind.ma60[i - 1]
            if None in (ma5_cur, ma10_cur, ma20_cur, ma20_prev, ma60_cur, ma60_prev):
                return None
            for v in (ma5_cur, ma10_cur, ma20_cur, ma20_prev, ma60_cur, ma60_prev):
                if v != v:
                    return None
        except Exception:
            return None

        a20x = round(ma20_cur - ma20_prev, 2)
        if a20x < 0:
            return None

        a60x = round(ma60_cur - ma60_prev, 2)
        if a60x < 0:
            return None

        spread = round(ma10_cur - ma5_cur, 2)
        if not (0 <= spread <= 0.11):
            return None

        return {
            'a20x': a20x,
            'a60x': a60x,
            'spread': spread,
        }

    def _check_rsi_conditions(self, ind, i):
        try:
            rsi1_cur = ind.rsi1[i]
            rsi3_cur = ind.rsi3[i]
            rsi1_prev = ind.rsi1[i - 1]
            rsi3_prev = ind.rsi3[i - 1]
            if None in (rsi1_cur, rsi3_cur, rsi1_prev, rsi3_prev):
                return None
        except Exception:
            return None

        if not (rsi1_cur > rsi3_cur and rsi1_prev < rsi3_prev):
            return None
        if rsi1_cur <= self.RSI1_THRESHOLD:
            return None

        return {
            'rsi1_cur': rsi1_cur,
            'rsi3_cur': rsi3_cur,
        }

    def _find_recent_low_break_boll(self, ind, i):
        """
        近 LOW_WINDOW 天内找最低价日，且该日击穿 BOLL 下轨 LB。
        返回 dict: {'low_day', 'low_day_low', 'low_day_boll_lower', 'target_buy_price', 'low_day_high'}
        或 None。
        """
        window_start = max(0, i - self.LOW_WINDOW)
        best_low_val = None
        best_low_j = None

        for j in range(window_start, i):
            try:
                lj = ind.low_price[j]
                if lj is None or lj != lj:
                    continue
                if best_low_val is None or lj < best_low_val:
                    best_low_val = lj
                    best_low_j = j
            except Exception:
                continue

        if best_low_j is None:
            return None

        try:
            boll_lb = ind.boll_lower[best_low_j]
            if boll_lb is None or boll_lb != boll_lb:
                return None
        except Exception:
            return None

        if best_low_val > boll_lb:
            return None

        try:
            hj = ind.high_price[best_low_j]
            if hj is None or hj != hj:
                return None
        except Exception:
            return None

        target_buy = round((hj + best_low_val) / 2, 2)

        return {
            'low_day': best_low_j,
            'low_day_date': self._get_date_str(ind, best_low_j),
            'low_day_low': best_low_val,
            'low_day_high': hj,
            'low_day_boll_lower': boll_lb,
            'target_buy_price': target_buy,
        }

    # ==================== 实盘接口 ====================

    def detect_signal(self, ind, i):
        if i < 2:
            return None

        ma_info = self._check_ma_conditions(ind, i)
        if ma_info is None:
            return None

        rsi_info = self._check_rsi_conditions(ind, i)
        if rsi_info is None:
            return None

        low_info = self._find_recent_low_break_boll(ind, i)
        if low_info is None:
            return None

        try:
            n_low = ind.low_price[i]
            n_high = ind.high_price[i]
            if n_low is None or n_high is None:
                return None
        except Exception:
            return None

        buy_price = low_info['target_buy_price']
        if not (n_low < buy_price < n_high):
            return None

        signal = {}
        signal.update(ma_info)
        signal.update(rsi_info)
        signal['buy_price'] = buy_price
        signal['low_day_date'] = low_info['low_day_date']
        signal['low_day_delta'] = i - low_info['low_day']
        signal['low_day_low'] = low_info['low_day_low']
        signal['low_day_boll_lower'] = low_info['low_day_boll_lower']
        return signal

    def should_buy(self, ind, i, signal, current_time):
        cur_price = ind.close_price[i]
        target_price = signal.get('buy_price')

        if target_price is not None and cur_price is not None:
            diff = abs(cur_price - target_price)
            if diff > self.BUY_TOLERANCE:
                direction = "高于" if cur_price > target_price else "低于"
                return False, (
                    f"现价偏离P买超容差: 现价={cur_price:.2f} {direction} P买={target_price:.2f}, "
                    f"差值={diff:.2f} > 容差={self.BUY_TOLERANCE}"
                )

        a20x = signal.get('a20x')
        a60x = signal.get('a60x')
        spread = signal.get('spread')
        rsi1_cur = signal.get('rsi1_cur')
        rsi3_cur = signal.get('rsi3_cur')
        low_day_delta = signal.get('low_day_delta')
        low_day_low = signal.get('low_day_low')
        low_day_boll_lower = signal.get('low_day_boll_lower')
        reason_parts = ["【鲤鱼跳龙门买入】"]
        reason_parts.append(f"A20X={a20x:.2f}≥0")
        reason_parts.append(f"A60X={a60x:.2f}≥0")
        reason_parts.append(f"MA10-MA5={spread:.2f}∈[0,0.11]")
        reason_parts.append(f"RSI1={rsi1_cur:.2f}>RSI3={rsi3_cur:.2f}金叉")
        reason_parts.append(f"RSI1={rsi1_cur:.2f}>50")
        reason_parts.append(f"最低价距今{low_day_delta}天 L={low_day_low:.2f}≤LB={low_day_boll_lower:.2f}")
        reason_parts.append(f"(H+L)/2={target_price:.2f}")
        reason_parts.append(f"现价={cur_price:.2f}")
        reason_parts.append(f"P买={target_price:.2f}")
        return True, "；".join(reason_parts)

    def should_sell(self, ind, i, position, current_time):
        return None

    # ==================== 回测接口 ====================

    def buy_signal(self, ind, i):
        if i < 2:
            return False, None, None, {}

        ma_info = self._check_ma_conditions(ind, i)
        if ma_info is None:
            return False, None, None, {}

        rsi_info = self._check_rsi_conditions(ind, i)
        if rsi_info is None:
            return False, None, None, {}

        low_info = self._find_recent_low_break_boll(ind, i)
        if low_info is None:
            return False, None, None, {}

        try:
            n_low = ind.low_price[i]
            n_high = ind.high_price[i]
            if n_low is None or n_high is None:
                return False, None, None, {}
        except Exception:
            return False, None, None, {}

        buy_price = low_info['target_buy_price']
        if not (n_low < buy_price < n_high):
            return False, None, None, {}

        trade_extra = {}
        trade_extra.update(ma_info)
        trade_extra.update(rsi_info)
        trade_extra['low_day_date'] = low_info['low_day_date']
        trade_extra['low_day_delta'] = i - low_info['low_day']
        trade_extra['low_day_low'] = low_info['low_day_low']
        trade_extra['low_day_boll_lower'] = low_info['low_day_boll_lower']
        trade_extra['buy_price'] = buy_price

        buy_reason = "P买=最低价日(H+L)/2"
        return True, buy_price, buy_reason, trade_extra

    def sell_signal(self, ind, i, current_trade):
        return False, None, None