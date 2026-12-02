"""化境卖出规则：KDJ J<K 且 LWR L1>L2。

本模块提供两个入口：
- check_hua_jing_sell_30min(code) → 实盘30分钟K线实时版，akshare拉K线→算指标→判定
- check_hua_jing_sell_daily(ind, i) → 回测跳过（化境卖出条件在30分钟K线，日线不准模拟）

设计原则：没有就是没有，不准用日线指标"装"出30分钟的判定结果。
"""

# ---------- 标准库 ----------
import logging

# ---------- 第三方库 ----------
import pandas as pd

logger = logging.getLogger(__name__)


def _check_hua_jing_conditions(j_val, k_val, lwr1_val, lwr2_val):
    """化境卖出条件：KDJ J<K 且 LWR L1>L2。"""
    if j_val is None or k_val is None or lwr1_val is None or lwr2_val is None:
        return False, None, None, None, None, None
    if any(v != v for v in (j_val, k_val, lwr1_val, lwr2_val)):
        return False, None, None, None, None, None
    j_val = round(float(j_val), 2)
    k_val = round(float(k_val), 2)
    lwr1_val = round(float(lwr1_val), 2)
    lwr2_val = round(float(lwr2_val), 2)

    c_j_lt_k = j_val < k_val
    c_l1_gt_l2 = lwr1_val > lwr2_val
    ok = c_j_lt_k and c_l1_gt_l2
    return ok, j_val, k_val, lwr1_val, lwr2_val, c_j_lt_k, c_l1_gt_l2


def _build_hua_jing_reason(ok, j_val, k_val, lwr1_val, lwr2_val,
                           c_j_lt_k, c_l1_gt_l2,
                           bar_label="日线"):
    if ok:
        return (
            f"化境卖出（{bar_label}）"
            f"KDJ J={j_val:.2f}<K={k_val:.2f}✓；"
            f"LWR L1={lwr1_val:.2f}>L2={lwr2_val:.2f}✓"
        )
    parts = [f"化境卖出判定（{bar_label}）"]
    if j_val is None:
        parts.append("指标缺失")
    else:
        if c_j_lt_k:
            parts.append(f"J<K: J={j_val:.2f}<K={k_val:.2f}✓")
        else:
            parts.append(f"J<K: J={j_val:.2f},K={k_val:.2f} 未满足")
    if lwr1_val is None:
        parts.append("LWR 缺失")
    else:
        if c_l1_gt_l2:
            parts.append(f"L1>L2: L1={lwr1_val:.2f}>L2={lwr2_val:.2f}✓")
        else:
            parts.append(f"L1>L2: L1={lwr1_val:.2f},L2={lwr2_val:.2f} 未满足")
    return "；".join(parts)


def check_hua_jing_sell_daily(ind, i):
    """回测跳过化境卖出。

    化境卖出条件（KDJ J<K 且 LWR L1>L2）是为30分钟K线设计的。
    回测引擎只有日线数据，不准用日线指标"装"出30分钟的判定结果。
    没有就是没有。回测卖出只能靠策略自定义 sell_signal 或回测结束强制平仓。
    """
    return False, None, "化境卖出：回测无30分钟K线数据，跳过"


def check_hua_jing_sell_30min(stock_code):
    if not stock_code:
        return False, None, "化境卖出（30分钟）：股票代码缺失"

    try:
        from src.data.fetcher import fetch_minute_hist
        from src.data.akshare_contracts import apply_contract, MINUTE_COLUMN_MAP, MINUTE_EN_COLS
        from src.indicators.indicator_core import compute_indicators_minute
    except Exception as e:
        return False, None, f"化境卖出（30分钟）：依赖导入异常{type(e).__name__}: {e}"

    try:
        min_df = fetch_minute_hist(stock_code, period='30', days=31)
        if min_df is None:
            return False, None, "化境卖出（30分钟）：30分钟行情缺失"
        min_df = apply_contract(min_df, MINUTE_COLUMN_MAP, sort_by='时间',
                               expected_en_cols=MINUTE_EN_COLS, sort_by_cn=True)

        min_df = compute_indicators_minute(min_df, indicator_keys=['kdj', 'lwr'])

        j_val = min_df['kdj_j'].iloc[-1]
        k_val = min_df['kdj_k'].iloc[-1]
        lwr1_val = min_df['lwr1'].iloc[-1]
        lwr2_val = min_df['lwr2'].iloc[-1]
        cur_close = float(min_df['close_price'].iloc[-1])

        if pd.isna(j_val) or pd.isna(k_val) or pd.isna(lwr1_val) or pd.isna(lwr2_val):
            return False, None, "化境卖出（30分钟）：指标计算不足"

        result = _check_hua_jing_conditions(j_val, k_val, lwr1_val, lwr2_val)
        ok, j_v, k_v, l1_v, l2_v, c1, c2 = result
        reason = _build_hua_jing_reason(ok, j_v, k_v, l1_v, l2_v, c1, c2, bar_label="30分钟K线")
        return ok, cur_close, reason

    except Exception as e:
        logger.warning(f"化境卖出（30分钟）[{stock_code}]：{type(e).__name__}: {e}")
        return False, None, f"化境卖出（30分钟）：{type(e).__name__}: {e}"