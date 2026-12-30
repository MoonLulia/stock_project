"""涨跌停判断：板块涨跌停幅查表 + 实盘侧实时判断 + 回测侧预计算+查询，统一 0.5% 容差标准。

两个场景、两套函数，但判断标准完全统一：
  - 涨跌停幅由本模块 get_limit_pct_by_code 决定（主板10%/创业科创板20%/北交所30%）
  - 0.5% 容差常量 _LIMIT_TOLERANCE（A 股涨跌停附近流动性差，提前放行/拦截）

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
实盘侧（实时行情，逐只计算）
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  输入：(stock_code, current_price, prev_close)  三个标量
  函数：is_at_limit_up / is_at_limit_down
  调用点：
    pre_filter.apply_pre_filter_funnel        → 9 步粗筛 Step4（向量化批量）
    worker_pool.choose_single_stock_action    → worker 精筛（单股）
    engine._check_buy / _check_sell           → 下单前最终防线（单股）

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
回测侧（日线 OHLC，预计算列 + 查询）
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  数据流：
    离线预计算（跑一次）→ attach_backtest_limit_columns 给 DataFrame 加三列：
      limit_status        'U' 涨停封死 / 'D' 跌停封死 / '' 正常
      upper_limit_price   涨停参考价（前收 × (1+涨跌停幅)）
      lower_limit_price   跌停参考价（前收 × (1-涨跌停幅)）
    → 写入 Parquet 缓存
    回测运行（读缓存）→ 四个查询函数按需查列：

  双层拦截体系：
    第一层 · 封死日快速拦截
      函数：is_limit_up_day / is_limit_down_day
      查列：limit_status
      条件：high == low（当日一字板，全天无流动性）
      时机：策略检测之前（连策略都不用跑）

    第二层 · 委托价触及检查
      函数：is_price_at_limit_up / is_price_at_limit_down
      查列：upper_limit_price / lower_limit_price + close_price
      条件：委托价 >= 涨停价 - 前收×0.5%  /  委托价 <= 跌停价 + 前收×0.5%
      时机：策略返回具体 buy_price / sell_price 之后（最终合规性检查）

  为什么两层？
    第一层处理「完全无流动性」——封死日什么价都买不到卖不出，直接跳过最省 CPU。
    第二层处理「接近涨跌停」——即使有流动性，委托价触及涨跌停板时实际操作也无法成交。
"""

# ---------- 标准库 ----------
import logging

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------

logger = logging.getLogger(__name__)

_LIMIT_EPSILON = 1e-9
_LIMIT_TOLERANCE = 0.005


# ==================== 公共工具：板块涨跌停幅查表 ====================


def get_limit_pct_by_code(stock_code: str) -> float:
    """根据股票代码前缀判断所属板块，返回对应的涨跌停幅度（小数，如 0.10=10%）

    A股涨跌停规则（简化版，不处理ST股等特殊情况）：
    - 主板（60/00开头常规股）：10%
    - 科创板（688开头）、创业板（300/301开头）：20%
    - 北交所（4/8开头）：30%
    - 其它未识别情况：保守按 10% 处理（宁可少过滤，也不错误放行）
    """
    code = str(stock_code).strip()
    if code.startswith('688') or code.startswith('300') or code.startswith('301'):
        return 0.20
    if code.startswith('4') or code.startswith('8'):
        return 0.30
    return 0.10


# ==================== 实盘侧：基于实时行情判断 ====================


def is_at_limit_up(stock_code: str, current_price: float, prev_close: float) -> bool:
    """判断是否接近涨停（封板状态下买单基本成交无望）。

    用「涨跌幅百分比」统一判定：实际涨幅 ≥ 理论涨停幅度 - 0.5 个百分点时视为「接近涨停」。
    例：主板10%涨停 → 实际涨幅≥9.5%就触发；创业板20%→≥19.5%触发。

    容差 0.5% 的原因：从程序获取行情 tick → 交易主界面窗口 UI 操作 → 真正下单，
    中间至少有 5~10 秒的时间差，期间股价可能继续上涨 0.2~0.5 个百分点。
    """
    if prev_close <= 0:
        return False
    limit_pct = get_limit_pct_by_code(stock_code)
    actual_pct = (current_price / prev_close) - 1.0
    threshold = limit_pct - _LIMIT_TOLERANCE
    return actual_pct >= (threshold - _LIMIT_EPSILON)


def is_at_limit_down(stock_code: str, current_price: float, prev_close: float) -> bool:
    """判断是否接近跌停（封板状态下卖单基本成交无望）。

    用「涨跌幅百分比」统一判定：实际跌幅 ≥ 理论跌停幅度 - 0.5 个百分点时视为「接近跌停」。
    例：主板10%跌停 → 实际跌幅≤-9.5%就触发；创业板20%→≤-19.5%触发。
    """
    if prev_close <= 0:
        return False
    limit_pct = get_limit_pct_by_code(stock_code)
    actual_pct = (current_price / prev_close) - 1.0
    threshold = -limit_pct + _LIMIT_TOLERANCE
    return actual_pct <= (threshold + _LIMIT_EPSILON)


# ==================== 回测侧：预计算 + 查询 ====================


def compute_limit_prices(df: pd.DataFrame, stock_code) -> tuple:
    """计算每一行（每个交易日）的涨停参考价和跌停参考价。

    返回 (upper_limit_price, lower_limit_price) 两个 Series。
    首个交易日因无前收，返回 NaN。

    注意：这里**不做 round(2)**，保持精确浮点值。
    下游 is_price_at_limit_up/down 用 price >= upper - prev*0.5% 的价格缓冲逻辑，
    数学上等价于实盘侧的「涨幅 >= limit_pct - 0.5%」百分比阈值。
    如果这里 round(2)，会引入 ±0.005 误差，导致回测阈值偏离实盘 0.3~0.5%。
    """
    if df is None or df.empty:
        return pd.Series(dtype=float), pd.Series(dtype=float)

    lim_ratio = get_limit_pct_by_code(stock_code)
    prev_close = df['close_price'].shift(1)
    upper = prev_close * (1 + lim_ratio)
    lower = prev_close * (1 - lim_ratio)
    return upper, lower


def compute_limit_status(df: pd.DataFrame, stock_code) -> pd.Series:
    """计算每一行（每个交易日）的涨跌停状态。

    返回一个字符串 Series，取值：
        ''  - 正常交易（未涨停未跌停）
        'U' - 涨停封死（high==low==涨停价，全天无流动性）
        'D' - 跌停封死（high==low==跌停价，全天无流动性）

    判断依据：high == low（当日只有一个价位，无任何波动）且该价位触及涨跌停幅。
    """
    if df is None or df.empty:
        return pd.Series(dtype=str)

    high = df['high_price']
    low = df['low_price']
    close = df['close_price']
    prev_close = close.shift(1)
    lim_ratio = get_limit_pct_by_code(stock_code)

    no_range = high == low
    up_pct_ok = (close - prev_close) / prev_close >= (lim_ratio - _LIMIT_TOLERANCE - _LIMIT_EPSILON)
    down_pct_ok = (close - prev_close) / prev_close <= (-lim_ratio + _LIMIT_TOLERANCE + _LIMIT_EPSILON)

    is_upper = no_range & up_pct_ok
    is_lower = no_range & down_pct_ok

    status = pd.Series('', index=df.index, dtype=str)
    status[is_lower.fillna(False)] = 'D'
    status[is_upper.fillna(False)] = 'U'
    return status


def attach_backtest_limit_columns(df: pd.DataFrame, stock_code=None) -> pd.DataFrame:
    """为 df 补充涨跌停三列：limit_status / upper_limit_price / lower_limit_price。

    所有需要涨跌停指标的场景统一走这里（precompute、pipeline.compute_indicators 等）。
    """
    code = stock_code
    if code is None and 'stock_code' in df.columns and len(df) > 0:
        code = df['stock_code'].iloc[0]
    df['limit_status'] = compute_limit_status(df, code).values
    upper, lower = compute_limit_prices(df, code)
    df['upper_limit_price'] = upper.values
    df['lower_limit_price'] = lower.values
    return df


def is_limit_up_day(ind, i: int) -> bool:
    """判断第 i 日是否为「涨停封死」日（全天无流动性）。

    注意：这不等于"无法买入"。只要委托价触及涨停价就无法买入，
    应使用 is_price_at_limit_up(ind, i, price) 做更精确的判断。

    警告：若 limit_status 列缺失（通常是旧缓存未迁移），会打 warning 并返回 False，
          此时回测结果可能严重失真，应立即重建缓存。
    """
    status = getattr(ind, 'limit_status', None)
    if status is None:
        logger.warning("limit_status 列缺失，涨跌停检测已失效，请重建指标缓存")
        return False
    try:
        val = status.iloc[i] if hasattr(status, 'iloc') else status[i]
        return val == 'U'
    except (IndexError, TypeError):
        return False


def is_limit_down_day(ind, i: int) -> bool:
    """判断第 i 日是否为「跌停封死」日（全天无流动性）。

    警告：若 limit_status 列缺失（通常是旧缓存未迁移），会打 warning 并返回 False，
          此时回测结果可能严重失真，应立即重建缓存。
    """
    status = getattr(ind, 'limit_status', None)
    if status is None:
        logger.warning("limit_status 列缺失，涨跌停检测已失效，请重建指标缓存")
        return False
    try:
        val = status.iloc[i] if hasattr(status, 'iloc') else status[i]
        return val == 'D'
    except (IndexError, TypeError):
        return False


def is_price_at_limit_up(ind, i: int, price: float) -> bool:
    """判断委托价 price 是否接近或触及第 i 日的涨停价（无法买入）。

    与实盘 is_at_limit_up 保持一致：用「前收 × 0.5%」作为价格缓冲。
    例：主板前收 10 元 → upper=11.00, tolerance=0.05 → price >= 10.95 就视为涨停附近。
    等价于实盘侧的「涨幅 ≥ limit_pct - 0.5%」逻辑。

    警告：若 upper_limit_price 列缺失，会打 warning 并返回 False。
    """
    upper = getattr(ind, 'upper_limit_price', None)
    if upper is None:
        logger.warning("upper_limit_price 列缺失，涨停价检测已失效，请重建指标缓存")
        return False
    try:
        up = upper.iloc[i] if hasattr(upper, 'iloc') else upper[i]
    except (IndexError, TypeError):
        return False
    if pd.isna(up):
        return False
    prev_close = ind.close_price.iloc[i - 1] if i >= 1 else up
    tolerance = prev_close * _LIMIT_TOLERANCE
    return price >= (up - tolerance - _LIMIT_EPSILON)


def is_price_at_limit_down(ind, i: int, price: float) -> bool:
    """判断委托价 price 是否接近或低于第 i 日的跌停价（无法卖出）。

    与实盘 is_at_limit_down 保持一致：用「前收 × 0.5%」作为价格缓冲。
    例：主板前收 10 元 → lower=9.00, tolerance=0.05 → price <= 9.05 就视为跌停附近。
    等价于实盘侧的「跌幅 ≥ limit_pct - 0.5%」逻辑。

    警告：若 lower_limit_price 列缺失，会打 warning 并返回 False。
    """
    lower = getattr(ind, 'lower_limit_price', None)
    if lower is None:
        logger.warning("lower_limit_price 列缺失，跌停价检测已失效，请重建指标缓存")
        return False
    try:
        lo = lower.iloc[i] if hasattr(lower, 'iloc') else lower[i]
    except (IndexError, TypeError):
        return False
    if pd.isna(lo):
        return False
    prev_close = ind.close_price.iloc[i - 1] if i >= 1 else lo
    tolerance = prev_close * _LIMIT_TOLERANCE
    return price <= (lo + tolerance + _LIMIT_EPSILON)
