# ---------- 标准库 ----------
import logging
from datetime import datetime

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class
from src.core.field_def import FieldDef
from src.rules.trading_calendar import get_limit_pct_by_code

logger = logging.getLogger(__name__)
STRATEGY_NAME = "法拉利法"

CLIENT_RULES = """
【法拉利法】

【实盘】
买入条件（全部满足）：
1）近 10 个交易日内有涨停（涨幅 ≥ 板块涨停幅 - 0.5% 容差）
2）记涨停日获利比例HL为 HL_limit，涨停日 (H+L)/2 为 P买
3）n-1 日获利比例HL ≤ HL_limit/2，n 日获利比例HL ≥ HL_limit/2（从下向上穿越）
4）n 日 A20X > 0（MA20 斜率为正：ma20[i] - ma20[i-1] > 0）
5）P买=涨停日 (H+L)/2
6）实时买入（盘中任意时刻满足 detect_signal 条件即可）

卖出条件（满足任一，P卖=P实（现价））：
7）化境卖出（30分钟K线）：KDJ J<K 且 LWR L1>L2 → 立即卖出（盘中实时）
8）一字板不卖（引擎层强制，最高优先级）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出
（已禁用：自动止盈，会造成意外主动卖出，代码保留但注释中）

【回测】
买入条件（全部满足）：
1）近 10 个交易日内有涨停（涨幅 ≥ 板块涨停幅 - 0.5% 容差）
2）记涨停日获利比例HL为 HL_limit，涨停日 (H+L)/2 为 P买
3）n-1 日获利比例HL ≤ HL_limit/2，n 日获利比例HL ≥ HL_limit/2（从下向上穿越）
4）n 日 A20X > 0（MA20 斜率为正：ma20[i] - ma20[i-1] > 0）
5）P买=涨停日 (H+L)/2

卖出条件（满足任一，P卖=P收）：
6）化境卖出：跳过（化境卖出条件在30分钟K线，回测无此数据，日线不准模拟）
7）一字板不卖（引擎层强制）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出
（已禁用：自动止盈）
"""

@register_strategy_class
class FaLaLiFaStrategy(BaseStrategy):

    # ==================== 实盘交易参数（子类按需重写） ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/2"
    default_sell_ratio = "1/1"

    # ==================== 回测属性 ====================
    excel_fields = [
        FieldDef('limit_day_str', '涨停日', 14),
        FieldDef('limit_win',     '涨停日HL', 14, '0.00%'),
        FieldDef('threshold',     '买入阈值HL/2', 12, '0.00%'),
        FieldDef('win_prev',     'n-1日HL', 12, '0.00%'),
        FieldDef('win_cur',      'n日HL', 12, '0.00%'),
        FieldDef('a20x',         'A20X', 10, '0.00'),
        FieldDef('limit_median',  'P买', 10, '#,##0.00'),
    ]

    # ==================== 内部辅助 ====================

    def _is_limit_up(self, ind, i: int, limit_pct: float = 0.095) -> bool:
        """判断第 i 天是否涨停（含 0.5% 容差 + 浮点抖动保护）"""
        if i <= 0:
            return False
        close_cur = ind.close_price[i]
        close_prev = ind.close_price[i - 1]
        if close_prev <= 0:
            return False
        gain = (close_cur - close_prev) / close_prev
        return gain >= limit_pct - 0.005 - 1e-9

    def _find_recent_limit_day(self, ind, i: int, limit_pct: float = 0.095, window: int = 10):
        """在 [i-window, i-1] 区间内找最近的涨停日（排除今日）。

        Returns:
            (limit_day_idx, limit_win, limit_day_str)
            涨停日索引、该日 WINNER、涨停日期字符串（YYYY-MM-DD）
            (None, None, None)  没有找到涨停日
        """
        start = max(1, i - window)
        for j in range(i - 1, start - 1, -1):
            if self._is_limit_up(ind, j, limit_pct):
                win = ind.winner[j]
                if win is None or win != win:
                    continue
                day_str = ''
                try:
                    d = ind.date[j]
                    if hasattr(d, 'strftime'):
                        day_str = d.strftime('%Y-%m-%d')
                    else:
                        day_str = str(d)
                except Exception:
                    pass
                return j, win, day_str
        return None, None, None

    # ==================== 实盘接口 ====================

    def detect_signal(self, ind, i):
        if i < 2:
            return None

        stock_code = ind.stock_code.iloc[i] if hasattr(ind, 'stock_code') else None
        limit_pct = get_limit_pct_by_code(stock_code) if stock_code else 0.095

        limit_idx, limit_win, limit_day_str = self._find_recent_limit_day(ind, i, limit_pct, window=10)
        if limit_idx is None or limit_win is None:
            return None

        limit_median = (ind.high_price[limit_idx] + ind.low_price[limit_idx]) / 2.0
        threshold    = limit_win / 2.0

        try:
            win_cur = ind.winner[i]
            win_prev = ind.winner[i - 1]
            if win_cur is None or win_prev is None:
                return None
            if win_cur != win_cur or win_prev != win_prev:
                return None
        except Exception:
            return None

        if not (win_prev <= threshold and win_cur >= threshold):
            return None

        cur_ma, prev_ma = ind.ma20[i], ind.ma20[i - 1]
        if cur_ma != cur_ma or prev_ma != prev_ma or (cur_ma - prev_ma) <= 0:
            return None

        today_high = ind.high_price[i]
        today_low = ind.low_price[i]
        if limit_median > today_high or limit_median < today_low:
            return None

        return {
            'buy_price': limit_median,
            'limit_win': limit_win,
            'limit_day_idx': limit_idx,
            'limit_day_str': limit_day_str,
            'threshold': threshold,
            'win_prev': win_prev,
            'win_cur': win_cur,
            'a20x': round(cur_ma - prev_ma, 2),
            'limit_median': limit_median,
        }

    def should_buy(self, ind, i, signal, current_time):
        cur_price = ind.close_price[i]
        target_price = signal.get('buy_price')

        if target_price is not None and cur_price is not None and cur_price > target_price:
            return False, f"现价超目标价: {cur_price:.2f} > P买={target_price:.2f}"

        limit_win = signal.get('limit_win', 0)
        limit_day_str = signal.get('limit_day_str', '')
        threshold = signal.get('threshold', 0)
        win_prev = signal.get('win_prev')
        win_cur = signal.get('win_cur')

        reason_parts = ["【法拉利法买入】"]
        if limit_day_str:
            reason_parts.append(f"涨停日={limit_day_str}")
        reason_parts.append(f"涨停HL={limit_win*100:.1f}%")
        reason_parts.append(f"阈值={threshold*100:.1f}%")
        if win_prev is not None and win_prev == win_prev:
            reason_parts.append(f"n-1日HL={win_prev*100:.1f}%")
        if win_cur is not None and win_cur == win_cur:
            reason_parts.append(f"当前HL={win_cur*100:.1f}%")
        a20x = signal.get('a20x')
        if a20x is not None and a20x == a20x:
            reason_parts.append(f"A20X={a20x:.2f}>0")
        reason_parts.append(f"现价={cur_price:.2f}")
        if target_price is not None:
            reason_parts.append(f"P买={target_price:.2f}")
        return True, "；".join(reason_parts)

    def should_sell(self, ind, i, position, current_time):
        return None

    # ==================== 回测接口 ====================

    def buy_signal(self, ind, i):
        if i < 2:
            return False, None, None, {}

        stock_code = ind.stock_code.iloc[i] if hasattr(ind, 'stock_code') else None
        limit_pct = get_limit_pct_by_code(stock_code) if stock_code else 0.095

        limit_idx, limit_win, limit_day_str = self._find_recent_limit_day(ind, i, limit_pct, window=10)
        if limit_idx is None or limit_win is None:
            return False, None, None, {}

        limit_high   = ind.high_price[limit_idx]
        limit_low    = ind.low_price[limit_idx]
        limit_median = (limit_high + limit_low) / 2.0
        threshold    = limit_win / 2.0

        try:
            win_cur = ind.winner[i]
            win_prev = ind.winner[i - 1]
            if win_cur is None or win_prev is None:
                return False, None, None, {}
            if win_cur != win_cur or win_prev != win_prev:
                return False, None, None, {}
        except Exception:
            return False, None, None, {}

        if not (win_prev <= threshold and win_cur >= threshold):
            return False, None, None, {}

        cur_ma, prev_ma = ind.ma20[i], ind.ma20[i - 1]
        if cur_ma != cur_ma or prev_ma != prev_ma or (cur_ma - prev_ma) <= 0:
            return False, None, None, {}
        a20x_val = round(cur_ma - prev_ma, 2)

        today_high = ind.high_price[i]
        today_low = ind.low_price[i]
        if limit_median > today_high or limit_median < today_low:
            return False, None, None, {}

        buy_reason = "P买=涨停日(H+L)/2"
        return True, limit_median, buy_reason, {
            'limit_idx': limit_idx,
            'limit_win': limit_win,
            'limit_day_str': limit_day_str,
            'limit_median': limit_median,
            'threshold': threshold,
            'win_prev': win_prev,
            'win_cur': win_cur,
            'a20x': a20x_val,
        }

    def sell_signal(self, ind, i, current_trade):
        return False, None, None
