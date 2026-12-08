"""选股前置过滤层：9 步向量化粗筛漏斗（choose_stock_action Step0 专用）。

职责：在多进程池策略检测之前，用纯向量化列比较从全量 A 股快照中粗筛掉
明显不满足基本条件的股票，将进入进程池的股票数从 5000+ 压到 ~2500 左右。

9 步漏斗顺序：
  Step 1 股票池白名单（板块/人气榜/自定义）
  Step 2 名称 ST/PT/退市风险
  Step 3 代码前缀（仅主板 000/001/002/600/601/603/605）
  Step 4 接近涨跌停（0.5% 容差）
  Step 5 价格区间 5~100 元
  Step 6 成交额 ≥3000万（流动性）
  Step 7 换手率 0.5%~40%
  Step 8 流通市值 50亿~1000亿
  Step 9 代码去重
  Step 10 extra_stocks 强制追加

每步独立开关（FILTER_*_ENABLED），禁用时该步整段跳过并记录日志说明。
"""

# ---------- 标准库 ----------
from typing import Any, List, Optional, Tuple

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.rules.stock_filters import filter_st_stocks, filter_mainboard_only
from src.rules.limit import get_limit_pct_by_code
from src.utils.code_normalize import coerce_code
from .pool_resolver import resolve_stock_pool


# --- 过滤层开关 ---
FILTER_PRICE_ENABLED = True         # 价格区间 5~100 元（去仙股/超高价）
FILTER_AMOUNT_ENABLED = False       # 成交额 ≥3000万（流动性枯竭根本买不到）
FILTER_TURNOVER_ENABLED = False     # 换手率 0.5%~40%（去僵尸股/次新狂妖）
FILTER_MV_ENABLED = False           # 流通市值 50亿~1000亿（去退市风险/庄股/超大盘僵）

FILTER_CODE_PREFIX_MAINBOARD = True   # 仅保留主板（000/001/002/600/601/603/605），True=启用


def apply_pre_filter_funnel(spot_df, stock_pool_config='全市场',
                            extra_stocks=None):
    """【前置过滤漏斗 · 9 步向量化粗筛】choose_stock_action 专用。

    性能：主进程内存内纯列标量比较，9 步合计 <50ms（全量 A 股 + 白名单内连接）。
    注意：这是「粗筛」，choose_single_stock_action 内部还有「精筛」+ buy/sell 下单前再做一次，三重保险。

    参数:
        spot_df: 原始全量实时行情快照（scheduler 层不做任何过滤，直接传入）
        stock_pool_config: 股票池配置，'全市场' / '人气榜前100' / str(板块名) / list(自定义代码)
        extra_stocks: 在股票池解析结果基础上额外追加的股票代码列表（可为 None/空列表）

    返回:
        (stock_code_list, funnel_log_lines)
        - stock_code_list: 去重后的股票代码列表（用于进程池检测）
        - funnel_log_lines: 每一步的人类可读日志行
        注：before_count = len(spot_df)、after_count = len(stock_code_list) 调用方自算。
    """
    funnel_lines: List[str] = []

    if spot_df is None or len(spot_df) == 0:
        funnel_lines.append("  [SKIP] 输入 df 为空")
        return [], funnel_lines

    before_count = len(spot_df)
    spot = spot_df.copy()
    cur_count = before_count

    has_pct = 'price_change_pct' in spot.columns
    has_name = 'stock_name' in spot.columns
    has_amount = 'trade_amount' in spot.columns
    has_price = 'last_price' in spot.columns
    has_turnover = 'turnover_rate' in spot.columns
    has_mv = 'circulating_market_cap' in spot.columns
    has_code = 'stock_code' in spot.columns

    def _step(step_no, label, removed, new_total, skip_reason=None):
        """统一追加日志行"""
        if skip_reason is not None:
            funnel_lines.append(f"  [{step_no}] {label}：已跳过（{skip_reason}）")
        else:
            funnel_lines.append(f"  [{step_no}] {label}：{cur_count if removed>=0 else 'N/A'} → {new_total}（剔除 {removed} 只）")

    # ===== Step 1：股票池白名单过滤（非 '全市场' 模式才执行）=====
    if stock_pool_config != '全市场' and has_code:
        whitelist = resolve_stock_pool(stock_pool_config, spot_df)
        if whitelist:
            before_s1 = len(spot)
            spot = spot[spot['stock_code'].apply(coerce_code).isin(set(whitelist))].copy()
            removed_s1 = before_s1 - len(spot)
            funnel_lines.append(f"  [1] 股票池白名单({stock_pool_config})：{before_s1} → {len(spot)}（剔除 {removed_s1} 只）")
            cur_count = len(spot)
        else:
            funnel_lines.append(f"  [1] 股票池白名单({stock_pool_config})：解析为空 → 本轮选股池清空（不会买入股票池外的票）")
            spot = spot.iloc[0:0].copy()
            cur_count = 0
    elif stock_pool_config != '全市场' and not has_code:
        funnel_lines.append(f"  [1] 股票池白名单({stock_pool_config})：已跳过（列「stock_code」缺失）")

    # ===== Step 2：名称 ST/*ST/PT/退（退市风险，策略完全不碰）=====
    if has_name:
        before_count = len(spot)
        spot = filter_st_stocks(spot)
        removed = before_count - len(spot)
        new_count = len(spot)
        _step(2, "名称(ST/PT/退)", removed, new_count)
        cur_count = new_count
    else:
        _step(2, "名称(ST/PT/退)", -1, -1, "列「stock_name」缺失")

    # ===== Step 3：代码前缀（仅保留主板，排除 1/3/4/688/8/9 开头）=====
    if FILTER_CODE_PREFIX_MAINBOARD and has_code:
        before_count = len(spot)
        spot = filter_mainboard_only(spot)
        removed = before_count - len(spot)
        new_count = len(spot)
        _step(3, "代码前缀(仅主板)", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_CODE_PREFIX_MAINBOARD else "列「stock_code」缺失"
        _step(3, "代码前缀(仅主板)", -1, -1, status)

    # ===== Step 4：接近涨跌停（0.5% 容差，与 is_at_limit_up/down 规则一致）=====
    if has_pct and has_code:
        codes = spot['stock_code'].astype(str)
        limit_pct = pd.to_numeric(codes.map(get_limit_pct_by_code), errors='coerce')
        pct = pd.to_numeric(spot['price_change_pct'], errors='coerce').fillna(0.0) / 100.0
        up_thresh = (limit_pct - 0.005) * 100
        down_thresh = (-limit_pct + 0.005) * 100
        mask_not_limit = (pct * 100 < up_thresh) & (pct * 100 > down_thresh)
        removed = int((~mask_not_limit).sum())
        spot = spot.loc[mask_not_limit]
        new_count = len(spot)
        _step(4, "接近涨跌停", removed, new_count)
        cur_count = new_count
    else:
        _step(4, "接近涨跌停", -1, -1, "列缺失")

    # ===== Step 5：价格区间（5~100 元，去仙股/超高价）=====
    if FILTER_PRICE_ENABLED and has_price:
        price = pd.to_numeric(spot['last_price'], errors='coerce')
        mask_price = (price >= 5) & (price <= 100)
        removed = int((~mask_price).sum())
        spot = spot.loc[mask_price]
        new_count = len(spot)
        _step(5, "价格区间 5~100", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_PRICE_ENABLED else "列「last_price」缺失"
        _step(5, "价格区间 5~100", -1, -1, status)

    # ===== Step 6：成交额（≥3000万，流动性枯竭根本买不到）=====
    if FILTER_AMOUNT_ENABLED and has_amount:
        amount = pd.to_numeric(spot['trade_amount'], errors='coerce').fillna(0.0)
        mask_amount = amount >= 3e7
        removed = int((~mask_amount).sum())
        spot = spot.loc[mask_amount]
        new_count = len(spot)
        _step(6, "成交额≥3000万", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_AMOUNT_ENABLED else "列「trade_amount」缺失"
        _step(6, "成交额≥3000万", -1, -1, status)

    # ===== Step 7：换手率（0.5%~40%，去僵尸股/次新狂妖）=====
    if FILTER_TURNOVER_ENABLED and has_turnover:
        turnover = pd.to_numeric(spot['turnover_rate'], errors='coerce').fillna(0.0)
        mask_turnover = (turnover >= 0.5) & (turnover <= 40.0)
        removed = int((~mask_turnover).sum())
        spot = spot.loc[mask_turnover]
        new_count = len(spot)
        _step(7, "换手率 0.5~40%", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_TURNOVER_ENABLED else "列「turnover_rate」缺失"
        _step(7, "换手率 0.5~40%", -1, -1, status)

    # ===== Step 8：流通市值（50亿~1000亿，去退市风险/庄股/超大盘僵）=====
    if FILTER_MV_ENABLED and has_mv:
        mv = pd.to_numeric(spot['circulating_market_cap'], errors='coerce').fillna(0.0)
        mask_mv = (mv >= 5e9) & (mv <= 1e12)
        removed = int((~mask_mv).sum())
        spot = spot.loc[mask_mv]
        new_count = len(spot)
        _step(8, "流通市值 50亿~1000亿", removed, new_count)
        cur_count = new_count
    else:
        status = "规则禁用" if not FILTER_MV_ENABLED else "列「circulating_market_cap」缺失"
        _step(8, "流通市值 50亿~1000亿", -1, -1, status)

    # ===== Step 9：代码去重（保留原顺序）=====
    if has_code:
        raw_list = spot['stock_code'].tolist()
        deduplicated = list(dict.fromkeys(raw_list))
        dup_removed = len(raw_list) - len(deduplicated)
        if dup_removed > 0:
            funnel_lines.append(f"  [9] 代码去重：{cur_count} → {len(deduplicated)}（剔除重复 {dup_removed} 只）")
            cur_count = len(deduplicated)
        else:
            funnel_lines.append(f"  [9] 代码去重：{cur_count}（无重复）")
    else:
        funnel_lines.append(f"  [9] 代码去重：已跳过（列「stock_code」缺失）")
        deduplicated = []

    # ===== Step 10：extra_stocks 追加（在股票池过滤结果基础上强制追加指定代码）=====
    extra_normalized = []
    if extra_stocks:
        for c in extra_stocks:
            try:
                n = coerce_code(c)
                if n:
                    extra_normalized.append(n)
            except Exception:
                pass
        if extra_normalized:
            before_s10 = len(deduplicated)
            merged = deduplicated[:]
            for n in extra_normalized:
                if n not in merged:
                    merged.append(n)
            added = len(merged) - before_s10
            if added > 0:
                funnel_lines.append(f"  [10] extra_stocks 追加：{before_s10} → {len(merged)}（追加 {added} 只: {extra_normalized}）")
            else:
                funnel_lines.append(f"  [10] extra_stocks 追加：{before_s10}（全部已在池中，无新增）")
            deduplicated = merged

    return deduplicated, funnel_lines
