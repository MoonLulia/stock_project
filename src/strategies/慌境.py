# ---------- 标准库 ----------
import logging

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.core import BaseStrategy
from src.core import register_strategy_class
from src.core import FieldDef

logger = logging.getLogger(__name__)
STRATEGY_NAME = "慌境"

CLIENT_RULES = """
【慌境】

【实盘】
买入条件（全部满足）：
1）30分钟K线 A5穿越A60比值（2选1）：最近一次A5下穿A60的穿越点A5值/当前A60值 < 1.028；或者最近一次A5上穿A60的穿越点A5值/当前A60值 < 1
2）30分钟K线 KDJ J＞K
3）30分钟K线 KDJ 25＜D＜55
4）30分钟K线 LWR L1＜L2
5）30分钟K线 RSI R1＞R3
6）时间窗口：AM10:00~10:10、AM10:30~10:40、AM11:00~11:10、PM14:30~14:40
7）P买=30分钟K线收盘价

卖出条件（满足任一，P卖=P实（现价））：
8）化境卖出（30分钟K线）：KDJ J<K 且 LWR L1>L2 → 立即卖出（盘中实时）
9）一字板不卖（引擎层强制，最高优先级）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出
（已禁用：自动止盈，会造成意外主动卖出，代码保留但注释中）

【回测】
买入条件：全部在30分钟K线，日线数据无法验证，不产生买入信号。
卖出条件：无自定义卖出逻辑（实盘卖出依赖引擎层化境卖出+一字板不卖；回测中因无慌境持仓不会触发）。
"""

@register_strategy_class
class HuangJingStrategy(BaseStrategy):

    # ==================== 实盘交易参数（子类按需重写） ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/2"
    default_sell_ratio = "1/1"

    # ==================== 回测属性 ====================
    excel_fields = [
        FieldDef('a60_dead_ratio',   'A60死叉比',  12, '0.0000'),
        FieldDef('a60_golden_ratio', 'A60金叉比',  12, '0.0000'),
        FieldDef('kdj_j',            'KDJ_J',      10, '0.00'),
        FieldDef('kdj_k',            'KDJ_K',      10, '0.00'),
        FieldDef('kdj_d',            'KDJ_D',      10, '0.00'),
        FieldDef('lwr1',             'LWR_L1',     10, '0.00'),
        FieldDef('lwr2',             'LWR_L2',     10, '0.00'),
        FieldDef('rsi1',             'RSI_R1',     10, '0.00'),
        FieldDef('rsi3',             'RSI_R3',     10, '0.00'),
    ]

    def _find_a5_a60_cross(self, ma5_series, ma60_series):
        """回溯找最近的 A5 与 A60 穿越点（同时返回穿越点索引，供上层取时间戳）。

        死叉 = A5 从 >= A60 下穿到 < A60（ma5[i-1]>=ma60[i-1] 且 ma5[i]<ma60[i]）
        金叉 = A5 从 <= A60 上穿到 > A60（ma5[i-1]<=ma60[i-1] 且 ma5[i]>ma60[i]）

        Returns: dict
          dead_cross_a5: float|None  最近一次死叉那一刻的 A5 值
          dead_cross_idx: int|None   最近一次死叉在 series 中的位置（i）
          golden_cross_a5: float|None 最近一次金叉那一刻的 A5 值
          golden_cross_idx: int|None 最近一次金叉在 series 中的位置（i）
        """
        n = len(ma5_series)
        if n < 2:
            return {'dead_cross_a5': None, 'dead_cross_idx': None,
                    'golden_cross_a5': None, 'golden_cross_idx': None}

        dead_cross_a5 = None
        dead_cross_idx = None
        golden_cross_a5 = None
        golden_cross_idx = None

        for i in range(n - 1, 0, -1):
            try:
                prev_diff = float(ma5_series.iloc[i - 1]) - float(ma60_series.iloc[i - 1])
                cur_diff = float(ma5_series.iloc[i]) - float(ma60_series.iloc[i])
            except (ValueError, TypeError):
                continue

            if pd.isna(prev_diff) or pd.isna(cur_diff):
                continue

            if dead_cross_a5 is None and prev_diff >= 0 and cur_diff < 0:
                dead_cross_a5 = float(ma5_series.iloc[i])
                dead_cross_idx = i

            if golden_cross_a5 is None and prev_diff <= 0 and cur_diff > 0:
                golden_cross_a5 = float(ma5_series.iloc[i])
                golden_cross_idx = i

            if dead_cross_a5 is not None and golden_cross_a5 is not None:
                break

        return {'dead_cross_a5': dead_cross_a5, 'dead_cross_idx': dead_cross_idx,
                'golden_cross_a5': golden_cross_a5, 'golden_cross_idx': golden_cross_idx}

    def _compute_a60_ratios(self, ma5_series, ma60_series, ma60_cur):
        """计算 A60 死叉比和金叉比，并返回穿越点索引（供上层取时间戳）。

        Returns: dict
          dead_ratio: float|None    最近一次死叉比 = 死叉穿时点A5 / 当前A60
          dead_cross_a5: float|None 死叉穿时点的 A5 值
          dead_cross_idx: int|None  死叉穿越点在 series 中的位置
          golden_ratio: float|None  最近一次金叉比 = 金叉穿时点A5 / 当前A60
          golden_cross_a5: float|None 金叉穿时点的 A5 值
          golden_cross_idx: int|None 金叉穿越点在 series 中的位置
        """
        crosses = self._find_a5_a60_cross(ma5_series, ma60_series)
        dead_ratio = None
        golden_ratio = None
        if crosses['dead_cross_a5'] is not None and ma60_cur != 0:
            dead_ratio = round(crosses['dead_cross_a5'] / ma60_cur, 4)
        if crosses['golden_cross_a5'] is not None and ma60_cur != 0:
            golden_ratio = round(crosses['golden_cross_a5'] / ma60_cur, 4)
        return {
            'dead_ratio': dead_ratio, 'dead_cross_a5': crosses['dead_cross_a5'],
            'dead_cross_idx': crosses['dead_cross_idx'],
            'golden_ratio': golden_ratio, 'golden_cross_a5': crosses['golden_cross_a5'],
            'golden_cross_idx': crosses['golden_cross_idx'],
        }

    def _core_conditions(self, a60_dead_ratio, a60_golden_ratio,
                         j_val, k_val, d_val, lwr1_val, lwr2_val, rsi1_val, rsi3_val):
        """慌境买入全部核心条件。

        条件A（2选1）: A60死叉比 < 1.028 或 A60金叉比 < 1
        条件B（全部满足）: KDJ J＞K 且 KDJ 25＜D＜55 且 LWR L1＜L2 且 RSI R1＞R3

        返回: dict {ok, a60_or_ok, a60_dead_ok, a60_golden_ok,
                    c1_j_gt_k, c4_d_in_range, c2_l1_lt_l2, c3_r1_gt_r3}
          每个 bool 独立，无论 ok 与否都保留真实值
        """
        a60_dead_ok = (a60_dead_ratio is not None) and (a60_dead_ratio < 1.028)
        a60_golden_ok = (a60_golden_ratio is not None) and (a60_golden_ratio < 1)
        a60_or_ok = a60_dead_ok or a60_golden_ok

        c1_j_gt_k = (j_val is not None) and (k_val is not None) and (j_val > k_val)
        c4_d_in_range = (d_val is not None) and (25 < d_val < 55)
        c2_l1_lt_l2 = (lwr1_val is not None) and (lwr2_val is not None) and (lwr1_val < lwr2_val)
        c3_r1_gt_r3 = (rsi1_val is not None) and (rsi3_val is not None) and (rsi1_val > rsi3_val)

        ok = a60_or_ok and c1_j_gt_k and c4_d_in_range and c2_l1_lt_l2 and c3_r1_gt_r3

        return {
            'ok': ok,
            'a60_or_ok': a60_or_ok,
            'a60_dead_ok': a60_dead_ok,
            'a60_golden_ok': a60_golden_ok,
            'c1_j_gt_k': c1_j_gt_k,
            'c4_d_in_range': c4_d_in_range,
            'c2_l1_lt_l2': c2_l1_lt_l2,
            'c3_r1_gt_r3': c3_r1_gt_r3,
        }

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        try:
            cur_price = ind.close_price[i]
            stock_code = ind.stock_code.iloc[i] if hasattr(ind, 'stock_code') else None
        except Exception:
            return None
        return {
            'buy_price': cur_price,
            'stock_code': stock_code,
        }

    def should_buy(self, ind, i, signal, current_time):
        """实盘买入确认：时间窗口校验 + 30分钟K线精确验证核心条件。"""
        if not signal:
            return False, "选股信号缺失"

        stock_code = ind.stock_code.iloc[i] if hasattr(ind, 'stock_code') else None
        if not stock_code:
            return False, "数据缺失: 股票代码"

        buy_windows = [(10, 0), (10, 30), (11, 0), (14, 30)]
        hour, minute = current_time.hour, current_time.minute
        in_window = False
        for wh, wm in buy_windows:
            if hour == wh and wm <= minute < wm + 10:
                in_window = True
                break

        if not in_window:
            window_str = ", ".join(f"{h}:{m:02d}~{h}:{m + 10:02d}" for h, m in buy_windows)
            return False, f"未到买入时间窗口: 当前{hour}:{minute:02d}, 需要在以下窗口内: {window_str}"

        try:
            from src.data.fetcher import fetch_minute_hist
            from src.data.akshare_contracts import apply_contract, MINUTE_COLUMN_MAP, MINUTE_EN_COLS
            from src.indicators.indicator_core import compute_indicators_minute

            min_df = fetch_minute_hist(stock_code, period='30', days=31)
            if min_df is None:
                return False, "数据缺失: 30分钟行情"
            min_df = apply_contract(min_df, MINUTE_COLUMN_MAP, sort_by='时间',
                                   expected_en_cols=MINUTE_EN_COLS, sort_by_cn=True)

            min_df = compute_indicators_minute(min_df, indicator_keys=['ma', 'kdj', 'lwr', 'rsi'])

            n = len(min_df)
            if n < 60:
                return False, "数据缺失: 30分钟K线不足以算A60"

            ma5_series = min_df['ma5']
            ma60_series = min_df['ma60']
            ma60_cur = float(ma60_series.iloc[-1])
            j_val = round(float(min_df['kdj_j'].iloc[-1]), 2)
            k_val = round(float(min_df['kdj_k'].iloc[-1]), 2)
            d_val = round(float(min_df['kdj_d'].iloc[-1]), 2)
            lwr1_val = round(float(min_df['lwr1'].iloc[-1]), 2)
            lwr2_val = round(float(min_df['lwr2'].iloc[-1]), 2)
            rsi1_val = round(float(min_df['rsi1'].iloc[-1]), 2)
            rsi3_val = round(float(min_df['rsi3'].iloc[-1]), 2)

            if any(pd.isna(v) for v in [j_val, k_val, d_val, lwr1_val, lwr2_val, rsi1_val, rsi3_val]):
                return False, "数据缺失: 30分钟指标计算不足"

            a60_info = self._compute_a60_ratios(
                ma5_series, ma60_series, ma60_cur
            )
            a60_dead_ratio = a60_info['dead_ratio']
            a60_golden_ratio = a60_info['golden_ratio']

            base_kline_time = str(min_df['time'].iloc[-1])

            result = self._core_conditions(
                a60_dead_ratio, a60_golden_ratio,
                j_val, k_val, d_val, lwr1_val, lwr2_val, rsi1_val, rsi3_val
            )

            def _cross_line(label, idx_key, a5_key, ratio, threshold, ok):
                idx = a60_info[idx_key]
                if idx is None:
                    return f"{label}: 未找到穿越"
                cross_time = str(min_df['time'].iloc[idx])
                cross_a5 = a60_info[a5_key]
                return (f"{label}: 穿时点{cross_time} A5={cross_a5:.4f} / "
                        f"当前{base_kline_time} A60={ma60_cur:.4f} = {ratio} "
                        f"< {threshold} → {'✓' if ok else '✗'}")

            if not result['ok']:
                reasons = []
                reasons.append(f"基准30分钟K线={base_kline_time}")
                reasons.append(_cross_line("A60死叉比", 'dead_cross_idx', 'dead_cross_a5',
                                            a60_dead_ratio, '1.028', result['a60_dead_ok']))
                reasons.append(_cross_line("A60金叉比", 'golden_cross_idx', 'golden_cross_a5',
                                            a60_golden_ratio, '1', result['a60_golden_ok']))
                reasons.append(f"KDJ J＞K: J={j_val:.2f},K={k_val:.2f}→{'✓' if result['c1_j_gt_k'] else '✗'}")
                reasons.append(f"KDJ 25＜D＜55: D={d_val:.2f}→{'✓' if result['c4_d_in_range'] else '✗'}")
                reasons.append(f"LWR L1＜L2: L1={lwr1_val:.2f},L2={lwr2_val:.2f}→{'✓' if result['c2_l1_lt_l2'] else '✗'}")
                reasons.append(f"RSI R1＞R3: R1={rsi1_val:.2f},R3={rsi3_val:.2f}→{'✓' if result['c3_r1_gt_r3'] else '✗'}")
                return False, "30分钟指标: " + "；".join(reasons)

            cur_price = ind.close_price[i]
            reason_parts = ["【慌境买入】"]
            reason_parts.append(f"基准30分钟K线={base_kline_time}")
            reason_parts.append(_cross_line("A60死叉比", 'dead_cross_idx', 'dead_cross_a5',
                                            a60_dead_ratio, '1.028', result['a60_dead_ok']))
            reason_parts.append(_cross_line("A60金叉比", 'golden_cross_idx', 'golden_cross_a5',
                                            a60_golden_ratio, '1', result['a60_golden_ok']))
            reason_parts.append(f"KDJ J＞K: J={j_val:.2f}>K={k_val:.2f}✓")
            reason_parts.append(f"KDJ 25＜D＜55: D={d_val:.2f}✓")
            reason_parts.append(f"LWR L1＜L2: L1={lwr1_val:.2f}<L2={lwr2_val:.2f}✓")
            reason_parts.append(f"RSI R1＞R3: R1={rsi1_val:.2f}>R3={rsi3_val:.2f}✓")
            reason_parts.append(f"买入时间={hour}:{minute:02d}")
            if cur_price is not None:
                reason_parts.append(f"现价={cur_price:.2f}")
            return True, "；".join(reason_parts)

        except Exception as e:
            return False, f"30分钟行情: 异常{type(e).__name__}: {e}"

    def should_sell(self, ind, i, position, current_time):
        return None

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        return False, None, None, {}

    def sell_signal(self, ind, i, current_trade):
        return False, None, None