"""选股检测 · 过滤层：9 步前置漏斗批量粗筛 + 涨跌停单股精确判断。

两层防线，服务于不同时机：
1. apply_pre_filter_funnel：选股检测入口（engine.py Step0），多进程之前快速砍候选数
2. is_at_limit_up / is_at_limit_down：worker 精筛 + 下单前最终防线
"""

# ---------- 标准库 ----------
import logging
from typing import Any, List, Optional, Tuple

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.rules.stock_filters import filter_st_stocks, filter_mainboard_only
from src.rules.market_rules import get_limit_pct_by_code
from src.utils.stock_code import coerce_code

logger = logging.getLogger(__name__)


# ==================== 涨跌停辅助判断（下单前过滤涨跌停股） ====================


def is_at_limit_up(stock_code: str, current_price: float, prev_close: float) -> bool:
    """判断是否接近涨停（封板状态下买单基本成交无望）

    用「涨跌幅百分比」统一判定：实际涨幅 ≥ 理论涨停幅度 - 0.5个百分点时视为「接近涨停」。
    例：主板10%涨停 → 实际涨幅≥9.5%就触发；创业板20%→≥19.5%触发；北交所30%→≥29.5%触发。
    为什么容差设成 0.5%（而非更小）：
    从程序获取行情 tick → 通达信UI操作（输入代码sleep5秒+点比例按钮）→ 真正下单，
    中间至少有 5~10 秒的时间差，期间股价可能继续上涨 0.2~0.5 个百分点。
    如果容差设太紧（比如0.2%），程序判断时涨9.7%（放行）→ 下单时已到9.9% → 排涨停板但记录假成交。
    容差设为 0.5% 给下单动作留出足够缓冲，避免追高追到涨停板排一天队还记假持仓。
    """
    if prev_close <= 0:
        return False
    limit_pct = get_limit_pct_by_code(stock_code)
    actual_pct = (current_price / prev_close) - 1.0  # +0.10 表示涨10%
    # 差值比较 + epsilon 容差（1e-9）：避免两边各自 round 后方向相反的边界误判
    threshold = limit_pct - 0.005
    return actual_pct >= (threshold - 1e-9)


def is_at_limit_down(stock_code: str, current_price: float, prev_close: float) -> bool:
    """判断是否接近跌停（封板状态下卖单基本成交无望）

    用「涨跌幅百分比」统一判定：实际跌幅 ≥ 理论跌停幅度 - 0.5个百分点时视为「接近跌停」。
    例：主板10%跌停 → 实际跌幅≤-9.5%就触发；创业板20%→≤-19.5%触发；北交所30%→≤-29.5%触发。
    容差设成 0.5% 的原因同涨停判断：给下单的 5~10 秒时间差留出缓冲，避免从跌9.7%继续
    跌到跌停板，卖单挂出去排一天队还记假空仓。
    """
    if prev_close <= 0:
        return False
    limit_pct = get_limit_pct_by_code(stock_code)
    actual_pct = (current_price / prev_close) - 1.0  # -0.10 表示跌10%
    threshold = -limit_pct + 0.005
    return actual_pct <= (threshold + 1e-9)


# ==================== 前置过滤开关常量（调规则就改这里，不用翻 1000 行找） ====================

FILTER_PRICE_ENABLED = True         # 价格区间 5~100 元（去仙股/超高价）
FILTER_AMOUNT_ENABLED = False       # 成交额 ≥3000万（流动性枯竭根本买不到）
FILTER_TURNOVER_ENABLED = False     # 换手率 0.5%~40%（去僵尸股/次新狂妖）
FILTER_MV_ENABLED = False           # 流通市值 50亿~1000亿（去退市风险/庄股/超大盘僵）

FILTER_CODE_PREFIX_MAINBOARD = True   # 仅保留主板（000/001/002/600/601/603/605），True=启用


def apply_pre_filter_funnel(spot_df: pd.DataFrame, stock_pool_config: Any = 'all') -> Tuple[List[str], List[str]]:
    """【前置过滤漏斗 · 9 步向量化粗筛】choose_stock_action 专用。

    性能：主进程内存内纯列标量比较，9 步合计 <50ms（全量 A 股 + 白名单内连接）。
    注意：这是「粗筛」，choose_single_stock_action 内部还有「精筛」+ buy/sell 下单前再做一次，三重保险。

    参数:
        spot_df: 原始全量实时行情快照（scheduler 层不做任何过滤，直接传入）
        stock_pool_config: 股票池配置，'all' / 'hot_rank_top100' / str(板块名) / list(自定义代码)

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
    spot = spot_df.copy()   # 写时复制，绝不修改调用方传入的原始 df
    cur_count = before_count

    # 列缺失保护：任何一步列不存在就跳过该项过滤（绝不崩溃）
    has_pct = 'price_change_pct' in spot.columns
    has_name = 'stock_name' in spot.columns
    has_amount = 'trade_amount' in spot.columns
    has_price = 'last_price' in spot.columns
    has_turnover = 'turnover_rate' in spot.columns
    has_mv = 'circulating_market_cap' in spot.columns
    has_code = 'stock_code' in spot.columns

    def _step(step_no: int, label: str, removed: int, new_total: int, skip_reason: str = None):
        """统一追加日志行，格式："  [N] 标签名：A → B（剔除 X 只）" 或 "  [N] 标签名：已跳过（原因）" """
        if skip_reason is not None:
            funnel_lines.append(f"  [{step_no}] {label}：已跳过（{skip_reason}）")
        else:
            funnel_lines.append(f"  [{step_no}] {label}：{cur_count if removed>=0 else 'N/A'} → {new_total}（剔除 {removed} 只）")

    # ===== Step 1：股票池白名单过滤（非 'all' 模式才执行）=====
    if stock_pool_config != 'all' and has_code:
        from src.trading.stock_pool_resolver import resolve_stock_pool
        whitelist = resolve_stock_pool(stock_pool_config, spot_df)
        if whitelist:
            before_s1 = len(spot)
            spot = spot[spot['stock_code'].apply(coerce_code).isin(set(whitelist))].copy()
            removed_s1 = before_s1 - len(spot)
            funnel_lines.append(f"  [1] 股票池白名单({stock_pool_config})：{before_s1} → {len(spot)}（剔除 {removed_s1} 只）")
            cur_count = len(spot)
        else:
            # 白名单为空（动态拉取失败 / 板块找不到 / 自定义 list 为空）→ spot 变空
            # 设计原则：用户明确指定股票池边界，解析失败不静默放宽边界（不 fallback 全市场）
            funnel_lines.append(f"  [1] 股票池白名单({stock_pool_config})：解析为空 → 本轮选股池清空（不会买入股票池外的票）")
            spot = spot.iloc[0:0].copy()
            cur_count = 0
    elif stock_pool_config != 'all' and not has_code:
        funnel_lines.append(f"  [1] 股票池白名单({stock_pool_config})：已跳过（列「stock_code」缺失）")
    else:
        pass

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
        up_thresh = (limit_pct - 0.005) * 100   # 转回和 spot 一致的「百分点」单位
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
        # 有序去重：dict.fromkeys（3.7+ 保留插入顺序）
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

    return deduplicated, funnel_lines