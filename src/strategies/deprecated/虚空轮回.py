"""
@file: src/strategies/deprecated/虚空轮回.py
@description:
    虚空轮回策略(回测 + 实盘)
    - 统一类: XuKongLunHuiStrategy (BaseStrategy)
    - 特点: 有状态（_reset_state / _check_stock_change）
    - 思路: 近30日最高成交量 -> 缩量 -> V-MA5回升 + 周线MACD Mx>0 + 日线DIF Ix>0.03 + RSI1>50
    - 卖出: 累积涨幅>=8% / 成交量达峰值 / 量翻倍盈利1% / 持股15天 / OBV Ox<0 / RSI1>80顶背离
"""

from typing import Tuple, Optional, Dict, Any

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "虚空轮回"

CLIENT_RULES = """
【虚空轮回】

买入条件（全部满足）：
1）查找近30日最高成交量V
2）查找成交量<V/3出现日后，V-MA5越过低点回升日
3）周K线 MACD Mx＞0
4）日K线 MACD Ix＞0.03
5）n日 RSI1>50
6）回升日盘中或尾盘买入

卖出条件（满足任一）：
7）未来成交量达到前期最高成交量V卖出
8）累计涨幅超过8%卖出
9）成交量＞买入日成交量2倍，且至少盈利1%卖出
10）持股天数15天清仓
11）OBV Ox＜0卖出
12）RSI1>80且最高价不创新高卖出
"""


@register_strategy_class
class XuKongLunHuiStrategy(BaseStrategy):
    client_rules = CLIENT_RULES
    excel_fields = [
        FieldDef('peak_volume_date', '峰值V日期',     14, 'yyyy-mm-dd', 'center'),
        FieldDef('peak_volume_30d',  '30日最高量V',   14, '#,##0',      'center'),
        FieldDef('shrink_date',      '缩量日期',       14, 'yyyy-mm-dd', 'center'),
        FieldDef('shrink_volume',    '缩量日成交量',   14, '#,##0',      'center'),
        FieldDef('shrink_ratio',     '缩量比Vol/V',   12, '0.0000',     'center'),
        FieldDef('buy_volume',       '买入日成交量',   14, '#,##0',      'center'),
        FieldDef('weekly_macd',      '周线MACD',       14, '0.00',       'center'),
        FieldDef('weekly_macd_prev', '上周MACD',       14, '0.00',       'center'),
        FieldDef('weekly_macd_ix',   '周线MACD_Mx',    14, '0.00',       'center'),
        FieldDef('daily_dif_ix',     '日线DIF_Ix',     14, '0.00',       'center'),
        FieldDef('rsi1',             'RSI1',           14, '0.00',       'center'),
        FieldDef('peak_to_buy_days', '峰值到买入交易天数', 16, '0',  'center'),
    ]

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 策略参数 ====================
    PEAK_WINDOW = 30
    SHRINK_RATIO_THRESHOLD = 1.0 / 3.0
    TAKE_PROFIT_RATIO = 0.08
    MIN_PROFIT_RATIO = 0.01
    VOL_SURGE_MULTIPLIER = 2.0
    MAX_POSITION_DAYS = 15
    DAILY_DIF_IX_THRESHOLD = 0.03

    def __init__(self, **params):
        super().__init__(**params)
        self._reset_state()
        self._current_stock_code = None

    def _reset_state(self):
        self._peak_volume = None
        self._peak_index = -1
        self._peak_date = None
        self._shrink_armed = False
        self._armed_volume = None
        self._armed_ratio = None
        self._armed_date = None
        self._last_vol_ma5 = None
        self._last_weekly_macd_val = None
        self._last_weekly_macd_ix = None
        self._max_high_since_buy = None

    def _check_stock_change(self, ind, i: int):
        try:
            code = ind.stock_code[i]
            if code != self._current_stock_code:
                self._current_stock_code = code
                self._reset_state()
        except Exception:
            pass

    def _find_peak_in_window(self, ind, i: int) -> Tuple[float, int, Any]:
        start = max(0, i - self.PEAK_WINDOW + 1)
        peak_v = -1.0
        peak_idx = start
        peak_date = None
        for k in range(start, i + 1):
            v = ind.trade_volume[k]
            if v is None:
                continue
            if v > peak_v:
                peak_v = v
                peak_idx = k
                peak_date = ind.date[k]
        return peak_v, peak_idx, peak_date

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i: int) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]:
        extra: Dict[str, Any] = {}
        self._check_stock_change(ind, i)
        if i < 1:
            return False, None, None, extra

        peak_v, peak_idx, peak_date = self._find_peak_in_window(ind, i)
        if peak_v <= 0:
            return False, None, None, extra

        prev_peak = self._peak_volume if self._peak_volume is not None else 0
        self._peak_volume = peak_v
        self._peak_index = peak_idx
        self._peak_date = peak_date

        if peak_v > prev_peak and prev_peak > 0:
            self._shrink_armed = False

        cur_vol = ind.trade_volume[i]
        if cur_vol is None or cur_vol <= 0:
            self._last_vol_ma5 = ind.vol_ma5[i]
            return False, None, None, extra

        vol_ma5_cur = ind.vol_ma5[i]
        vol_ma5_prev = self._last_vol_ma5
        self._last_vol_ma5 = vol_ma5_cur

        if vol_ma5_cur is None or vol_ma5_prev is None:
            return False, None, None, extra

        shrink_ratio = cur_vol / self._peak_volume if self._peak_volume > 0 else 0.0
        if shrink_ratio < self.SHRINK_RATIO_THRESHOLD:
            self._shrink_armed = True
            self._armed_volume = cur_vol
            self._armed_ratio = shrink_ratio
            self._armed_date = ind.date[i]

        if self._shrink_armed and vol_ma5_cur > vol_ma5_prev:
            weekly_macd = None
            weekly_macd_prev = None
            weekly_macd_ix = None
            try:
                weekly_macd = ind.weekly_macd[i]
                if weekly_macd is not None:
                    if self._last_weekly_macd_val is None:
                        self._last_weekly_macd_val = weekly_macd
                    elif weekly_macd != self._last_weekly_macd_val:
                        weekly_macd_prev = self._last_weekly_macd_val
                        self._last_weekly_macd_ix = weekly_macd - weekly_macd_prev
                        self._last_weekly_macd_val = weekly_macd
                weekly_macd_ix = self._last_weekly_macd_ix
            except Exception:
                pass

            if weekly_macd_ix is not None and weekly_macd_ix <= 0:
                return False, None, None, extra

            daily_dif_ix = None
            try:
                dif_cur = ind.dif[i]
                dif_prev = ind.dif[i - 1] if i >= 1 else None
                if dif_cur is not None and dif_prev is not None:
                    daily_dif_ix = dif_cur - dif_prev
                    if daily_dif_ix <= self.DAILY_DIF_IX_THRESHOLD:
                        return False, None, None, extra
            except Exception:
                pass

            rsi1_val = None
            try:
                rsi1_val = ind.rsi1[i]
                if rsi1_val is not None and rsi1_val <= 50:
                    return False, None, None, extra
            except Exception:
                pass

            buy_price = ind.close_price[i]
            peak_to_buy_days = i - self._peak_index if self._peak_index >= 0 else None

            extra = {
                'peak_volume_date': self._peak_date,
                'peak_volume_30d': round(self._peak_volume, 2),
                'peak_to_buy_days': peak_to_buy_days,
                'buy_volume': round(cur_vol, 2),
                'buy_index': i,
                'weekly_macd': round(weekly_macd, 2) if weekly_macd is not None else None,
                'weekly_macd_prev': round(weekly_macd_prev, 2) if weekly_macd_prev is not None else None,
                'weekly_macd_ix': round(weekly_macd_ix, 2) if weekly_macd_ix is not None else None,
                'daily_dif_ix': round(daily_dif_ix, 2) if daily_dif_ix is not None else None,
                'rsi1': round(rsi1_val, 2) if rsi1_val is not None else None,
                'shrink_date': self._armed_date,
                'shrink_volume': round(self._armed_volume, 2) if self._armed_volume is not None else None,
                'shrink_ratio': round(self._armed_ratio, 4) if self._armed_ratio is not None else None,
            }
            self._shrink_armed = False
            self._max_high_since_buy = ind.high_price[i]
            return True, round(buy_price, 2), "P买=Pn收", extra

        return False, None, None, extra

    def sell_signal(self, ind, i: int, current_trade: Dict[str, Any]) -> Tuple[bool, Optional[float], Optional[str]]:
        buy_price = current_trade.get('buy_price', 0.0)
        peak_v = current_trade.get('peak_volume_30d')
        buy_vol = current_trade.get('buy_volume')
        buy_index = current_trade.get('buy_index', -1)

        cur_close = ind.close_price[i]
        profit_ratio = None
        if buy_price and buy_price > 0 and cur_close is not None and cur_close > 0:
            profit_ratio = (cur_close - buy_price) / buy_price

        if buy_index >= 0:
            cur_high = ind.high_price[i]
            if cur_high is not None:
                if self._max_high_since_buy is None:
                    self._max_high_since_buy = cur_high
                else:
                    self._max_high_since_buy = max(self._max_high_since_buy, cur_high)

        if profit_ratio is not None and profit_ratio >= self.TAKE_PROFIT_RATIO:
            return True, cur_close, f"累计涨幅{profit_ratio*100:.2f}%≥8%，P卖=P收"

        if peak_v is not None:
            cur_vol = ind.trade_volume[i]
            if cur_vol is not None and cur_vol >= peak_v:
                return True, ind.close_price[i], f"成交量{cur_vol:.0f}≥前期峰值{peak_v:.0f}，P卖=P收"

        if buy_vol is not None and buy_vol > 0:
            cur_vol = ind.trade_volume[i]
            threshold = buy_vol * self.VOL_SURGE_MULTIPLIER
            if cur_vol is not None and cur_vol >= threshold:
                if profit_ratio is not None and profit_ratio >= self.MIN_PROFIT_RATIO:
                    return True, ind.close_price[i], f"成交量{cur_vol:.0f}≥买入日量{buy_vol:.0f}×{self.VOL_SURGE_MULTIPLIER:.0f}，盈利{profit_ratio*100:.2f}%≥1%，P卖=P收"

        if buy_index >= 0:
            position_days = i - buy_index
            if position_days >= self.MAX_POSITION_DAYS:
                return True, ind.close_price[i], f"持股{position_days}天清仓，P卖=P收"

        try:
            obv_cur = ind.obv[i]
            obv_prev = ind.obv[i - 1] if i >= 1 else None
            if obv_cur is not None and obv_prev is not None:
                obv_ox = obv_cur - obv_prev
                if obv_ox < 0:
                    return True, ind.close_price[i], f"OBV Ox={obv_ox:.2f}<0，P卖=P收"
        except Exception:
            pass

        try:
            rsi1_cur = ind.rsi1[i]
            if rsi1_cur is not None and rsi1_cur > 80:
                cur_high = ind.high_price[i]
                if self._max_high_since_buy is not None and cur_high < self._max_high_since_buy:
                    return True, ind.close_price[i], f"RSI1={rsi1_cur:.1f}>80 且最高价{cur_high:.2f}<持仓最高{self._max_high_since_buy:.2f}，顶背离卖出"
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
