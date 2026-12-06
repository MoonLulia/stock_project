# ---------- 标准库 ----------
from typing import Tuple, Optional, Dict, Any

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "换斗移星（华锦版）"

CLIENT_RULES = """
【换斗移星（华锦版）】

【实盘】
买入条件（全部满足）：
1）近10个交易日内某日同时出现RSI金叉（RSI1上穿RSI3）且涨停（涨幅≥9.5%）
2）涨停信号后，n日RSI金叉（RSI1由下向上穿越RSI3）
3）n日 RSI1 > 50
4）n日 P收 > MA20
5）n日 BOLL：B < P买 < UB（B=中轨MA20，UB=上轨）
6）P买 = min((涨停日H-涨停日L)/3+涨停日L, (涨停日H+涨停日L)/2)
7）n日 换手率 2%~7%
8）14:45 后才允许买入（收盘前指标收敛至稳定值，避免盘中假信号）

卖出条件（满足任一，P卖=P实（现价））：
9）化境卖出（30分钟K线）：KDJ J<K 且 LWR L1>L2 → 立即卖出（盘中实时）
10）一字板不卖（引擎层强制，最高优先级）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出
（已禁用：自动止盈，会造成意外主动卖出，代码保留但注释中）

【回测】
买入条件（全部满足）：
1）近10个交易日内某日同时出现RSI金叉（RSI1上穿RSI3）且涨停（涨幅≥9.5%）
2）涨停信号后，n日RSI金叉（RSI1由下向上穿越RSI3）
3）n日 RSI1 > 50
4）n日 P收 > MA20
5）n日 BOLL：B < P买 < UB
6）P买 = min((涨停日H-涨停日L)/3+涨停日L, (涨停日H+涨停日L)/2)
7）n日 换手率 2%~7%

卖出条件（满足任一，P卖=P收）：
8）化境卖出：跳过（化境卖出条件在30分钟K线，回测无此数据，日线不准模拟）
9）一字板不卖（引擎层强制）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出
（已禁用：自动止盈）
"""

@register_strategy_class
class HuanDouYiXingHuaJinBanStrategy(BaseStrategy):

    # ==================== 实盘交易参数（子类按需重写） ====================
    allowed_accounts = ["信达证券账户A", "信达证券账户B", "南京证券账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测属性 ====================
    excel_fields = [
        FieldDef('first_cross_date',  '1st金叉日',    14, '',     'center'),
        FieldDef('buy_price',         '买入价格',      14, '0.00', 'center'),
        FieldDef('buy_turnover_rate', '买入日换手率', 14, '0.00', 'center'),
        FieldDef('buy_rsi1',          '买入日RSI1',    14, '0.00', 'center'),
    ]

    LIMIT_UP_GAIN = 0.095
    HSL_MULTIPLIER = 2.0
    RSI1_DELTA = 15.0
    HSL_MIN = 2.0
    HSL_MAX = 7.0
    RSI1_THRESHOLD = 50.0
    POSITION_LOOKBACK = 120
    LOW_POSITION_DRAWDOWN = 0.20

    # ==================== 公共辅助方法 ====================

    def _is_rsi_cross(self, ind, i: int, tolerance: float = 0.0) -> bool:
        try:
            rsi1_cur = ind.rsi1[i]
            rsi3_cur = ind.rsi3[i]
            rsi1_prev = ind.rsi1[i - 1]
            rsi3_prev = ind.rsi3[i - 1]
            if None in (rsi1_cur, rsi3_cur, rsi1_prev, rsi3_prev):
                return False
            return rsi1_cur > rsi3_cur - tolerance and rsi1_prev <= rsi3_prev
        except Exception:
            return False

    def _is_limit_up(self, ind, i: int) -> bool:
        try:
            close_cur = ind.close_price[i]
            close_prev = ind.close_price[i - 1]
            if close_cur is None or close_prev is None or close_prev <= 0:
                return False
            return (close_cur - close_prev) / close_prev >= self.LIMIT_UP_GAIN
        except Exception:
            return False

    def _calc_buy_price(self, ind, first_day_idx: int) -> Optional[float]:
        """根据涨停日的H和L计算目标买入价"""
        try:
            first_high = ind.high_price[first_day_idx]
            first_low = ind.low_price[first_day_idx]
            if first_high is None or first_low is None:
                return None
            day_range = first_high - first_low
            if day_range <= 0:
                return None
            buy_price_1 = day_range / 3 + first_low
            buy_price_2 = (first_high + first_low) / 2
            return min(buy_price_1, buy_price_2)
        except Exception:
            return None

    def _get_first_day_str(self, ind, first_day_idx: int) -> str:
        try:
            d = ind.date[first_day_idx]
            if hasattr(d, 'strftime'):
                return d.strftime('%Y-%m-%d')
            return str(d)
        except Exception:
            return ''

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

    # ==================== 实盘接口（独立实现，不与回测混用） ====================

    def detect_signal(self, ind, i):
        # 实盘：近10日，涨停日必须同时RSI1上穿RSI3
        lookback = 10
        if i < lookback + 1:
            return None

        # 找涨停日（同时RSI1上穿RSI3）
        limit_up_idx = None
        for j in range(i - 1, max(i - 1 - lookback, 0), -1):
            if j < 1:
                continue
            if self._is_rsi_cross(ind, j) and self._is_limit_up(ind, j):
                limit_up_idx = j
                break
        if limit_up_idx is None:
            return None

        # 当日RSI1上穿RSI3
        if not self._is_rsi_cross(ind, i):
            return None

        # RSI1 > 50
        try:
            rsi1_cur = ind.rsi1[i]
            if rsi1_cur is None or not (rsi1_cur > self.RSI1_THRESHOLD):
                return None
        except Exception:
            return None

        # P收 > MA20
        try:
            close_cur = ind.close_price[i]
            ma20_cur = ind.ma20[i]
            if close_cur is None or ma20_cur is None or ma20_cur <= 0:
                return None
            if not (close_cur > ma20_cur):
                return None
        except Exception:
            return None

        # 计算目标买入价（策略理想价位，非成交价）
        target_price = self._calc_buy_price(ind, limit_up_idx)
        if target_price is None:
            return None

        # BOLL约束
        try:
            boll_mid = ind.boll[i]
            boll_upper = ind.boll_upper[i]
            if boll_mid is None or boll_upper is None:
                return None
            if not (boll_mid < target_price < boll_upper):
                return None
        except Exception:
            return None

        # 换手率检查
        try:
            hsl = ind.turnover_rate[i]
            if hsl is None or not (self.HSL_MIN <= hsl <= self.HSL_MAX):
                return None
        except Exception:
            return None

        return {
            'buy_price': round(target_price, 2),
            'first_cross_date': self._get_first_day_str(ind, limit_up_idx),
        }

    def should_buy(self, ind, i, signal, current_time):
        hour, minute = current_time.hour, current_time.minute
        if hour < 14 or (hour == 14 and minute < 45):
            return False, f"未到买入时间: 当前{hour}:{minute:02d} < 要求14:45（等指标收敛）"

        try:
            cur_price = ind.close_price[i]
            target_price = signal.get('buy_price')
            first_cross_date = signal.get('first_cross_date', '')
            low_cur = ind.low_price[i]
            high_cur = ind.high_price[i]

            if cur_price is None or target_price is None:
                return False, "数据缺失: 买入信号"

            if low_cur is not None and high_cur is not None:
                if not (low_cur <= cur_price <= high_cur):
                    return False, f"现价不在当日范围: {cur_price:.2f} ∉ [{low_cur:.2f},{high_cur:.2f}]"

            if cur_price <= target_price:
                reason_parts = [f"【换斗移星（华锦版）买入】"]
                if first_cross_date:
                    reason_parts.append(f"近10日{first_cross_date}涨停+RSI1上穿RSI3")
                reason_parts.append("今日RSI1上穿RSI3")
                try:
                    rsi1_cur = ind.rsi1[i]
                    if rsi1_cur is not None:
                        reason_parts.append(f"RSI1={rsi1_cur:.2f}>50")
                except Exception:
                    pass
                try:
                    hsl = ind.turnover_rate[i]
                    if hsl is not None:
                        reason_parts.append(f"换手率={hsl:.2f}%")
                except Exception:
                    pass
                reason_parts.append(f"现价{cur_price:.2f}≤P买{target_price:.2f}")
                return True, "；".join(reason_parts)

            return False, f"现价超目标价: {cur_price:.2f} > P买={target_price:.2f}"
        except Exception:
            return False, "买入验证: 异常"

    def should_sell(self, ind, i, position, current_time):
        return None

    # ==================== 回测接口（独立实现，不与实盘混用） ====================

    def buy_signal(self, ind, i: int) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]:
        trade_extra: Dict[str, Any] = {}

        # 回测：近10日，涨停日必须同时RSI1上穿RSI3
        lookback = 10
        if i < lookback + 1:
            return False, None, None, trade_extra

        # 找涨停日（同时RSI1上穿RSI3）
        first_cross_idx = None
        for j in range(i - 1, max(i - 1 - lookback, 0), -1):
            if j < 1:
                continue
            if self._is_rsi_cross(ind, j) and self._is_limit_up(ind, j):
                first_cross_idx = j
                break
        if first_cross_idx is None:
            return False, None, None, trade_extra

        # 当日RSI1上穿RSI3
        if not self._is_rsi_cross(ind, i):
            return False, None, None, trade_extra

        # 换手率检查（回测独有）
        try:
            hsl = ind.turnover_rate[i]
            if hsl is None or not (self.HSL_MIN <= hsl <= self.HSL_MAX):
                return False, None, None, trade_extra
        except Exception:
            return False, None, None, trade_extra

        # RSI1 > 50
        try:
            rsi1_cur = ind.rsi1[i]
            if rsi1_cur is None or not (rsi1_cur > self.RSI1_THRESHOLD):
                return False, None, None, trade_extra
        except Exception:
            return False, None, None, trade_extra

        # P收 > MA20
        try:
            close_cur = ind.close_price[i]
            ma20_cur = ind.ma20[i]
            if close_cur is None or ma20_cur is None or ma20_cur <= 0:
                return False, None, None, trade_extra
            if not (close_cur > ma20_cur):
                return False, None, None, trade_extra
        except Exception:
            return False, None, None, trade_extra

        # 计算目标买入价（策略理想价位，非成交价）
        target_price = self._calc_buy_price(ind, first_cross_idx)
        if target_price is None:
            return False, None, None, trade_extra

        # BOLL约束
        try:
            boll_mid = ind.boll[i]
            boll_upper = ind.boll_upper[i]
            if boll_mid is None or boll_upper is None:
                return False, None, None, trade_extra
            if not (boll_mid < target_price < boll_upper):
                return False, None, None, trade_extra
        except Exception:
            return False, None, None, trade_extra

        # 目标价在当日高低价范围内
        try:
            low_cur = ind.low_price[i]
            high_cur = ind.high_price[i]
            if low_cur is None or high_cur is None:
                return False, None, None, trade_extra
            if not (low_cur <= target_price <= high_cur):
                return False, None, None, trade_extra
        except Exception:
            return False, None, None, trade_extra

        trade_extra = {
            'first_cross_date': self._get_first_day_str(ind, first_cross_idx),
            'buy_price': round(target_price, 2),
            'buy_turnover_rate': round(hsl, 2) if hsl is not None else 0.0,
            'buy_rsi1': round(rsi1_cur, 2),
            'buy_index': i,
        }
        return True, round(target_price, 2), f'P买={target_price:.2f}', trade_extra

    def sell_signal(self, ind, i: int, current_trade: Dict[str, Any]) -> Tuple[bool, Optional[float], Optional[str]]:
        return False, None, None
