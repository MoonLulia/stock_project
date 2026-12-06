"""技术指标计算：MACD/KDJ/MA 等指标，周线指标合成，涨跌停状态识别。"""

# ---------- 标准库 ----------
import logging

# ---------- 第三方库 ----------
import numpy as np
import pandas as pd
from numba import jit

# 关闭 Numba 的 debug 日志，只显示警告及以上
numba_logger = logging.getLogger('numba')
numba_logger.setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

# ---------- 本地模块 ----------
from src.rules.market_rules import get_limit_pct_by_code


# ==================== 涨跌停（涨停/跌停）识别 ====================
#
# 【设计说明：双层防护体系】
#
# 本模块提供 A 股涨跌停判断的完整解决方案，分为两个独立层次：
#
# 第1层 - 封死日快速拦截（is_limit_up_day / is_limit_down_day）
#   判断条件：high == low == 涨停/跌停价（查 limit_status 列）
#   含义：当日全天只有一个成交价，无任何流动性
#   用途：在回测引擎的日循环中，连策略都不用调用，直接跳过
#
# 第2层 - 价格触及检查（is_price_at_limit_up / is_price_at_limit_down）
#   判断条件：委托价 >= 涨停价 - 0.5%前收  /  委托价 <= 跌停价 + 0.5%前收
#   含义：委托价已接近涨跌停板，实际操作中无法成交
#   用途：在策略返回买卖信号后、执行交易前做最终合规性检查
#
# 【层2 为什么用 0.5% 容差而不是"触及才拦"？】
#   A 股涨停板附近流动性极差——即使差一分钱没到涨停，也基本买不到。
#   与其等委托价精确等于涨停价才发现买不到，不如提前 0.5% 就放弃。
#   这个 0.5% 容差与实盘 limit.py.is_at_limit_up/down 完全一致，
#   确保回测和实盘的涨跌停判断标准统一。
#
# 【为什么需要两层？】
#   层1 处理「完全无流动性」——high==low 意味着当天没有任何成交波动，
#   涨停价以下的卖单也不存在，无论策略返回什么价格都无法成交。
#   层2 处理「接近涨跌停」——即使有流动性，价格触及涨停时卖方稀少，
#   提前 0.5% 拦截更贴近 A 股实际操作体验。
#   两层结合覆盖所有「无法成交」的场景。
#
# 【回测 vs 实盘的差异】
#   回测引擎使用本模块的 is_limit_*_day + is_price_at_limit_* 组合，
#   基于日线 OHLC + 预计算的涨跌停列做判断；
#   实盘引擎使用 limit.py.is_at_limit_up/down，
#   基于实时行情的涨跌幅 + 0.5% 容差做判断。
#   两者标准一致（同一个 0.5% 容差 + 同一个板块涨跌停幅），
#   只是数据源不同（日线 vs 实时快照）。
#
# 【数据流链路】
#   indicator_precompute.py / compute_indicators_backtest 调 attach_backtest_limit_columns()
#     → compute_limit_prices()   算 upper_limit_price / lower_limit_price
#     → compute_limit_status()   算 limit_status（'U'/'D'/空）
#   → 写入 Parquet 缓存（回测）或仅内存（实盘）
#   → 回测引擎 worker.py 读缓存后调 is_limit_*_day / is_price_at_limit_* 查询

_LIMIT_EPSILON = 1e-9
_LIMIT_TOLERANCE = 0.005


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

    注意：
    - 该标记的是「整日封死」的极端情况，用于快速拦截。
    - 真正的"无法以涨停价买入/跌停价卖出"判断由引擎侧的价格检查完成，
      即委托价 >= 涨停价 或 委托价 <= 跌停价 时禁止成交。
    - 判断依据：high == low（当日只有一个价位，无任何波动）且该价位等于涨停/跌停价。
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

    所有需要涨跌停指标的场景统一走这里（precompute、pipeline.compute_indicators 等），
    确保不会有人绕开它直接调底层函数，避免分散。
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

    与实盘 filters.is_at_limit_up 保持一致：用「前收 × 0.5%」作为价格缓冲。
    例：主板前收 10 元 → upper=11.00, tolerance=0.05 → price >= 10.95 就视为涨停附近。
    等价于 filters 侧的「涨幅 ≥ limit_pct - 0.5%」逻辑。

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

    与实盘 filters.is_at_limit_down 保持一致：用「前收 × 0.5%」作为价格缓冲。
    例：主板前收 10 元 → lower=9.00, tolerance=0.05 → price <= 9.05 就视为跌停附近。
    等价于 filters 侧的「跌幅 ≥ limit_pct - 0.5%」逻辑。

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


# ==================== 纯指标数学计算函数 ====================

def calculate_moving_average_price(stock_data):
    """
    计算收盘价移动平均线 MA5, MA10, MA20, MA30, MA60。
    参数:
        stock_data: 包含 'close_price' 的 DataFrame
    返回:
        (ma5, ma10, ma20, ma30, ma60)
    """
    ma5 = stock_data['close_price'].rolling(window=5).mean()
    ma10 = stock_data['close_price'].rolling(window=10).mean()
    ma20 = stock_data['close_price'].rolling(window=20).mean()
    ma30 = stock_data['close_price'].rolling(window=30).mean()
    ma60 = stock_data['close_price'].rolling(window=60).mean()
    return ma5.round(2), ma10.round(2), ma20.round(2), ma30.round(2), ma60.round(2)


def calculate_moving_average_trade_volume(stock_data):
    """
    计算成交量均线 VOL_MA5, VOL_MA10。
    参数:
        stock_data: 包含 'trade_volume' 的 DataFrame
    返回:
        (vol_ma5, vol_ma10)
    """
    trade_volume_ma5 = stock_data['trade_volume'].rolling(window=5).mean()
    trade_volume_ma10 = stock_data['trade_volume'].rolling(window=10).mean()
    return trade_volume_ma5.round(2), trade_volume_ma10.round(2)


def calculate_skdj(stock_data, n=9, m=3):
    """
    计算 Stochastic K-D (SKDJ) 指标。
    参数:
        stock_data: 包含 'high_price', 'low_price', 'close_price' 的 DataFrame
        n: 周期，默认9
        m: 平滑因子，默认3
    返回:
        (skdj_k, skdj_d) 四舍五入保留两位小数
    """
    ln = stock_data['low_price'].rolling(n, min_periods=1).min()
    hn = stock_data['high_price'].rolling(n, min_periods=1).max()
    rsv = ((stock_data['close_price'] - ln) / (hn - ln) * 100).ewm(span=m, adjust=False).mean()
    k = rsv.ewm(span=m, adjust=False).mean()
    d = k.rolling(m).mean()
    return k.round(2), d.round(2)


def calculate_kdj(stock_data, n=9, m1=3, m2=3):
    """
    计算 KDJ 指标。
    参数:
        stock_data: 包含 'high_price', 'low_price', 'close_price' 的 DataFrame
        n: RSV 周期，默认9
        m1: K 值平滑因子，默认3
        m2: D 值平滑因子，默认3
    返回:
        (kdj_k, kdj_d, kdj_j)
    """
    ln = stock_data['low_price'].rolling(n, min_periods=1).min()
    hn = stock_data['high_price'].rolling(n, min_periods=1).max()
    rsv = (stock_data['close_price'] - ln) / (hn - ln + np.finfo(float).eps) * 100
    k = rsv.ewm(alpha=1 / m1, adjust=False).mean()
    d = k.ewm(alpha=1 / m2, adjust=False).mean()
    j = 3 * k - 2 * d
    return k.round(2), d.round(2), j.round(2)


def calculate_lwr(stock_data, n=9, m1=3, m2=3):
    """
    计算 LWR 慢威廉指标（KDJ 的补数，LWR1=100-KDJ_K, LWR2=100-KDJ_D）。
    参数:
        stock_data: 包含 'high_price', 'low_price', 'close_price' 的 DataFrame
        n: RSV 周期，默认9
        m1: K 值平滑因子，默认3
        m2: D 值平滑因子，默认3
    返回:
        (lwr1, lwr2) 四舍五入保留两位小数
    """
    ln = stock_data['low_price'].rolling(n, min_periods=1).min()
    hn = stock_data['high_price'].rolling(n, min_periods=1).max()
    rsv = (stock_data['close_price'] - ln) / (hn - ln + np.finfo(float).eps) * 100
    k = rsv.ewm(alpha=1 / m1, adjust=False).mean()
    d = k.ewm(alpha=1 / m2, adjust=False).mean()
    lwr1 = (100 - k).round(2)
    lwr2 = (100 - d).round(2)
    return lwr1, lwr2


def calculate_macd(stock_data, short=12, long=26, mid=9):
    """
    计算 MACD 指标 (DIF, DEA, MACD)。
    参数:
        short: 短期 EMA 周期，默认12
        long: 长期 EMA 周期，默认26
        mid: DIF 的 EMA 周期 (DEA)，默认9
    返回:
        (dif, dea, macd)
    """
    def ema(data, window):
        return data.ewm(span=window, min_periods=window, adjust=False).mean()

    dif = ema(stock_data['close_price'], short) - ema(stock_data['close_price'], long)
    dea = ema(dif, mid)
    macd = (dif - dea) * 2
    return dif.round(2), dea.round(2), macd.round(2)


def calculate_boll(stock_data, n=20, x=2, y=2):
    """
    计算布林带 (BOLL)。
    参数:
        n: 中轨周期，默认20
        x: 上轨标准差倍数，默认2
        y: 下轨标准差倍数，默认2
    返回:
        (boll, boll_upper, boll_lower)
    """
    boll = stock_data['close_price'].rolling(window=n).mean()
    std = stock_data['close_price'].rolling(window=n).std()
    boll_upper = boll + x * std
    boll_lower = boll - y * std
    return boll.round(2), boll_upper.round(2), boll_lower.round(2)


def calculate_obv(stock_data, n=30):
    """
    计算能量潮 OBV 及其移动平均 MAOBV。
    参数:
        n: 移动平均周期，默认30
    返回:
        (obv, maobv)
    """
    close = stock_data['close_price']
    volume = stock_data['trade_volume']
    diff = close.diff()
    volume_signal = volume * np.sign(diff).fillna(0)
    obv = volume_signal.cumsum()
    maobv = obv.rolling(n).mean()
    return obv.round(2), maobv.round(2)


def calculate_dpo(stock_data, n=20, m=6):
    """
    计算去趋势价格振荡器 DPO 及其移动平均 MADPO。
    参数:
        n: 移动平均周期，默认20
        m: DPO 的移动平均周期，默认6
    返回:
        (dpo, madpo)
    """
    ma = stock_data['close_price'].rolling(n).mean()
    dpo = stock_data['close_price'] - ma.shift(round(n / 2) + 1)
    madpo = dpo.rolling(m).mean()
    return dpo.round(2), madpo.round(2)


def calculate_vr(stock_data, n=26, m=6):
    """
    计算成交量比率 VR 及其移动平均 MAVR。
    参数:
        stock_data: 包含 'close_price' 和 'trade_volume' 的 DataFrame
        n: VR 周期，默认26
        m: MAVR 周期，默认6
    返回:
        (vr, mavr) 四舍五入保留两位小数
    """
    close = stock_data['close_price']
    volume = stock_data['trade_volume']

    diff = close.diff()

    av = volume.where(diff > 0, 0)
    dv = volume.where(diff < 0, 0)
    uv = volume.where(diff == 0, 0)

    avs = av.rolling(n, min_periods=m).sum()
    dvs = dv.rolling(n, min_periods=m).sum()
    uvs = uv.rolling(n, min_periods=m).sum()

    denominator = dvs + 0.5 * uvs
    vr = np.where(denominator != 0, (avs + 0.5 * uvs) / denominator * 100, 100)
    vr = pd.Series(vr, index=stock_data.index)

    mavr = vr.rolling(m).mean()

    return vr.round(2), mavr.round(2)


def calculate_wr1_wr2(stock_data):
    """
    计算威廉指标 WR1 (6日) 和 WR2 (10日)。
    参数:
        stock_data: 包含 'high_price', 'low_price', 'close_price' 的 DataFrame
    返回:
        (wr1, wr2)
    """
    def _wr(data, n):
        hn = data['high_price'].rolling(n).max()
        ln = data['low_price'].rolling(n).min()
        epsilon = np.finfo(float).eps
        wr = (hn - data['close_price']) / (hn - ln + epsilon) * 100
        return wr.round(2)

    wr1 = _wr(stock_data, 6)
    wr2 = _wr(stock_data, 10)
    return wr1, wr2


@jit(nopython=True, cache=True)
def _rsi_numba(close_vals, period):
    n = len(close_vals)
    rsi = np.full(n, np.nan)
    if n < period:
        return rsi
    gains = np.zeros(n)
    losses = np.zeros(n)
    for i in range(1, n):
        diff = close_vals[i] - close_vals[i-1]
        if diff > 0:
            gains[i] = diff
        else:
            losses[i] = -diff
    avg_gain = np.mean(gains[1:period+1])
    avg_loss = np.mean(losses[1:period+1])
    if avg_gain + avg_loss == 0:
        rsi[period-1] = 50.0
    else:
        rsi[period-1] = 100.0 * avg_gain / (avg_gain + avg_loss)
    for i in range(period, n):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        if avg_gain + avg_loss == 0:
            rsi[i] = 50.0
        else:
            rsi[i] = 100.0 * avg_gain / (avg_gain + avg_loss)
    return np.round(rsi, 2)


def calculate_rsi1_rsi2_rsi3_tdx(stock_data):
    """
    计算 RSI (6日, 12日, 24日) 通达信算法（Numba 加速版）。
    参数:
        stock_data: 包含 'close_price' 的 DataFrame
    返回:
        (rsi6, rsi12, rsi24) 四舍五入保留两位小数
    """
    close = stock_data['close_price'].values.astype(np.float64)
    rsi6 = _rsi_numba(close, 6)
    rsi12 = _rsi_numba(close, 12)
    rsi24 = _rsi_numba(close, 24)
    return rsi6, rsi12, rsi24


def calculate_cci(stock_data, n=14):
    """
    计算 CCI 指标。
    参数:
        stock_data: 包含 'high_price', 'low_price', 'close_price' 的 DataFrame
        n: 计算周期，默认14
    返回:
        cci
    """
    typical_price = (stock_data['high_price'] + stock_data['low_price'] + stock_data['close_price']) / 3
    typical_price_ma = typical_price.rolling(n).mean()
    mean_deviation = (typical_price - typical_price_ma).abs().rolling(n).mean()
    cci = (typical_price - typical_price_ma) / (0.015 * mean_deviation)
    return cci.round(2)


@jit(nopython=True, cache=True)
def _sar_numba(high, low, close, af_start, af_increment, af_max, lookback):
    n = len(high)
    sar = np.full(n, np.nan)
    if n < lookback + 1:
        return sar
    highest = np.max(high[:lookback])
    lowest = np.min(low[:lookback])
    last_close = close[lookback - 1]
    if last_close > highest:
        trend = 1
        sar[lookback - 1] = lowest
        ep = highest
    elif last_close < lowest:
        trend = -1
        sar[lookback - 1] = highest
        ep = lowest
    else:
        trend = 1
        sar[lookback - 1] = lowest
        ep = highest
    af = af_start
    for i in range(lookback, n):
        if trend == 1:
            if high[i] > ep:
                ep = high[i]
                af = min(af + af_increment, af_max)
        else:
            if low[i] < ep:
                ep = low[i]
                af = min(af + af_increment, af_max)
        prev_sar = sar[i - 1]
        if trend == 1:
            new_sar = prev_sar + af * (ep - prev_sar)
        else:
            new_sar = prev_sar - af * (prev_sar - ep)
        if trend == 1:
            new_sar = min(new_sar, low[i-1], low[i])
        else:
            new_sar = max(new_sar, high[i-1], high[i])
        flip = False
        if trend == 1 and low[i] <= new_sar:
            flip = True
        elif trend == -1 and high[i] >= new_sar:
            flip = True
        if flip:
            new_sar = ep
            trend = -trend
            af = af_start
            if trend == 1:
                ep = high[i]
            else:
                ep = low[i]
            if trend == 1:
                new_sar = min(new_sar, low[i])
            else:
                new_sar = max(new_sar, high[i])
        sar[i] = new_sar
    return np.round(sar, 2)


def calculate_sar(stock_data, af_start=0.02, af_increment=0.02, af_max=0.20, lookback=4):
    """
    计算抛物线转向 SAR（Numba 加速版）。
    参数:
        stock_data: 包含 'high_price', 'low_price', 'close_price' 的 DataFrame
        af_start: 加速因子初始值，默认0.02
        af_increment: 加速因子增量，默认0.02
        af_max: 加速因子最大值，默认0.20
        lookback: 初始判断周期，默认4
    返回:
        pandas Series，含 SAR 值
    """
    high = stock_data['high_price'].astype(float).values
    low = stock_data['low_price'].astype(float).values
    close = stock_data['close_price'].astype(float).values
    sar = _sar_numba(high, low, close, af_start, af_increment, af_max, lookback)
    return pd.Series(sar, index=stock_data.index)


def calculate_mtm(stock_data, n=12, m=6):
    """
    计算动量指标 MTM 及其移动平均 MAMTM。
    参数:
        stock_data: 包含 'close_price' 的 DataFrame
        n: 动量差分周期，默认12
        m: MTM 的移动平均周期，默认6
    返回:
        (mtm, mamtm)
    """
    mtm = stock_data['close_price'].diff(n)
    mamtm = mtm.rolling(window=m).mean()
    return mtm.round(2), mamtm.round(2)


# ==================== 指标计算配置与执行器 ====================

_INDICATOR_SPECS = [
    ('ma',   calculate_moving_average_price,        ['ma5', 'ma10', 'ma20', 'ma30', 'ma60']),
    ('vol_ma', calculate_moving_average_trade_volume, ['vol_ma5', 'vol_ma10']),
    ('skdj', calculate_skdj,                         ['skdj_k', 'skdj_d']),
    ('kdj',  calculate_kdj,                          ['kdj_k', 'kdj_d', 'kdj_j']),
    ('lwr',  calculate_lwr,                          ['lwr1', 'lwr2']),
    ('macd', calculate_macd,                         ['dif', 'dea', 'macd']),
    ('boll', calculate_boll,                         ['boll', 'boll_upper', 'boll_lower']),
    ('obv',  calculate_obv,                          ['obv', 'maobv']),
    ('dpo',  calculate_dpo,                          ['dpo', 'madpo']),
    ('vr',   calculate_vr,                           ['vr', 'mavr']),
    ('wr',   calculate_wr1_wr2,                      ['wr1', 'wr2']),
    ('rsi',  calculate_rsi1_rsi2_rsi3_tdx,           ['rsi1', 'rsi2', 'rsi3']),
    ('cci',  calculate_cci,                           ['cci']),
    ('sar',  calculate_sar,                           ['sar']),
    ('mtm',  calculate_mtm,                          ['mtm', 'mamtm']),
]

FULL_INDICATORS = ['ma', 'vol_ma', 'skdj', 'kdj', 'lwr', 'macd', 'boll', 'obv', 'dpo', 'vr', 'wr', 'rsi', 'cci', 'sar', 'mtm']

ESSENTIAL_INDICATORS = ['ma', 'kdj', 'lwr', 'macd', 'rsi', 'boll']  # 实盘精简集（由 _detect_strategy_ind_keys 自动检测验证）

_SPECS_DICT = {key: (func, cols) for key, func, cols in _INDICATOR_SPECS}

_COLUMN_TO_KEY = {}
for _key, _func, _cols in _INDICATOR_SPECS:
    for _col in _cols:
        _COLUMN_TO_KEY[_col] = _key


def _detect_strategy_ind_keys(strategy_dir: str = 'src/strategies') -> list:
    """扫描策略源码中 ind.xxx 引用，自动推导需要哪些指标 key。
    用于检测 ESSENTIAL_INDICATORS 是否遗漏或冗余。

    返回: 指标 key 列表（去重、排序），如 ['kdj', 'lwr', 'ma', 'boll', ...]
    """
    import re
    from pathlib import Path

    strategy_path = Path(strategy_dir)
    if not strategy_path.exists():
        return []

    _EXCLUDE = {
        'i', 'buy_index', 'buy_price', 'sell_price', 'buy_time', 'sell_time',
        'signal', 'current_price', 'position_days', 'quantity', 'sell_ratio',
        'account', 'stock_code', 'stock_name', 'close_price', 'high_price',
        'low_price', 'open_price', 'volume', 'trade_volume', 'amount',
        'date', 'turnover_rate', 'winner',
    }

    col_refs = set()
    for py_file in strategy_path.glob('*.py'):
        if py_file.name.startswith('_'):
            continue
        text = py_file.read_text(encoding='utf-8')
        for match in re.findall(r'ind\.(\w+)', text):
            if match not in _EXCLUDE and match in _COLUMN_TO_KEY:
                col_refs.add(match)

    keys = {_COLUMN_TO_KEY[col] for col in col_refs}
    return sorted(keys)


def _compute_indicator_set(df, prefix, indicator_keys):
    df = df.copy()
    for key in indicator_keys:
        func, cols = _SPECS_DICT[key]
        result = func(df)
        if isinstance(result, tuple):
            for i, col_name in enumerate(cols):
                df[f'{prefix}{col_name}'] = result[i]
        else:
            df[f'{prefix}{cols[0]}'] = result
    return df


def compute_backtest_indicators(df, prefix=''):
    return _compute_indicator_set(df, prefix, FULL_INDICATORS)


def compute_realtime_indicators(df, prefix=''):
    return _compute_indicator_set(df, prefix, ESSENTIAL_INDICATORS)


def compute_indicators_minute(df, column_map=None, indicator_keys=None):
    """在分钟线 / 任意 DataFrame 上复用 indicator_core 的 calculate_* 函数。

    解决场景: akshare 分钟线返回中文列名('最高','最低','收盘')，
    策略需要算 KDJ/LWR/MACD 等指标时无需自己写私有计算函数。

    Args:
        df: 原始 DataFrame
        column_map: {标准列名: 实际列名} 映射，如
            {'open_price': '开盘', 'high_price': '最高',
             'low_price': '最低', 'close_price': '收盘',
             'trade_volume': '成交量'}
            None 则假设 df 列名已为英文标准名（close_price, high_price, low_price ...）
        indicator_keys: 要计算的指标 key 列表，None 则用 ESSENTIAL_INDICATORS

    Returns:
        带指标列的 DataFrame（原始列保留，新增指标列）

    Example:
        >>> min_df = ak.stock_zh_a_hist_min_em(symbol='601318', period='30')
        >>> min_df = compute_indicators_minute(min_df,
        ...     column_map={'high_price': '最高', 'low_price': '最低', 'close_price': '收盘'},
        ...     indicator_keys=['kdj', 'lwr'])
        >>> j = min_df['kdj_j'].iloc[-1]
        >>> lwr1 = min_df['lwr1'].iloc[-1]
    """
    if indicator_keys is None:
        indicator_keys = ESSENTIAL_INDICATORS

    if column_map:
        df_std = df.rename(columns={v: k for k, v in column_map.items()})
    else:
        df_std = df
    return _compute_indicator_set(df_std, '', indicator_keys)


# ==================== 周线指标计算与日线映射 ====================

def _prepare_weekly_frame(daily_df):
    working_copy = daily_df.copy(deep=False)
    daily_indexed = working_copy.set_index('date')
    weekly = daily_indexed.resample('W-FRI').agg({
        'open_price': 'first',
        'high_price': 'max',
        'low_price': 'min',
        'close_price': 'last',
        'trade_volume': 'sum',
        'trade_amount': 'sum',
        'turnover_rate': 'sum',
    }).dropna()
    return working_copy, weekly


def _merge_weekly_to_daily(working_copy, weekly, prefix):
    weekly['week'] = weekly.index.to_period('W-FRI')
    working_copy['week'] = working_copy['date'].dt.to_period('W-FRI')
    weekly_cols = [c for c in weekly.columns if c.startswith(prefix) or c == 'week']
    merged = working_copy.merge(weekly[weekly_cols], on='week', how='left')
    merged.drop('week', axis=1, inplace=True)
    return merged


def add_backtest_weekly_indicators_to_daily(daily_df, prefix='weekly_'):
    working_copy, weekly = _prepare_weekly_frame(daily_df)
    weekly = _compute_indicator_set(weekly, prefix, FULL_INDICATORS)
    return _merge_weekly_to_daily(working_copy, weekly, prefix)


def add_realtime_weekly_ma5_to_daily(daily_df, prefix='weekly_'):
    working_copy, weekly = _prepare_weekly_frame(daily_df)
    weekly_close = weekly['close_price']
    weekly[f'{prefix}ma5'] = weekly_close.rolling(window=5, min_periods=5).mean().round(2)
    return _merge_weekly_to_daily(working_copy, weekly, prefix)


# ==================== 指标提取辅助函数 ====================

def get_indicator_namespace(df: pd.DataFrame):
    """
    从 DataFrame 中提取所有列，封装为 SimpleNamespace。
    自动发现所有列，无需手动维护列表。
    返回对象的属性名与列名一致，可直接用 . 访问（如 ind.close_price[i]）。
    """
    from types import SimpleNamespace
    return SimpleNamespace(**df.to_dict('series'))


# ==================== 筹码获利比例（通达信 WINNER 算法复现） ====================
#
# 【算法说明】
#   复现通达信客户端「筹码分布 → 获利比例 (WINNER)」指标。
#   通达信不存储筹码文件，启动后用历史K线 + 换手率 + 内置算法实时计算。
#   本模块在 Python 侧完整复现，校准参数来自通达信对话框「成本分布设置」默认值：
#
#   - 成本算法：三角形分布（对话框默认选中项）
#   - 历史换手衰减系数：1（对话框默认值，禁止调整）
#   - 累计换手率 6.5x：**初始化条件**（不是窗口截断！）
#     cumsum 第一次 >= 6.5 即启动筹码递推，之后一直递推到末尾。
#     此参数敏感性极低（4~14 范围内 MAE 差异 <0.07%），对正常换手率股票
#     无论取何值结果几乎相同（因为 cumsum 很快越过阈值）。
#   - 价格网格：0.01 元精度（与通达信客户端一致）
#   - 前复权负价格：Numba 核心内 hi<=0 or lo<=0 or cl<=0 时跳过
#
# 【验证结果】2026-09-21（三方交叉验证：通达信客户端 vs fengwo DLL vs 本算法）
#
#   vs fengwo DLL（13 只股票全量数据）：
#     MAE = 0.168%，12/13 股票偏差在 ±1% 以内
#     （fengwo 是通达信官方 DLL 的 Python 包装，本质等于通达信原生实现）
#
#   vs 通达信客户端 GUI（000001 平安银行 15 个连续交易日）：
#     MAE = 0.291%，fengwo MAE = 0.405%（本算法略优于 fengwo 拟合 TDX）
#     全部偏差在 0.72% 以内
#
#   已知局限：601166 兴业银行偏差 +5% 量级，fengwo DLL 同样有此偏差，
#   疑似 Parquet 换手率分母 vs 通达信自由流通股本分母不一致。
#   法拉利策略用相对比例（n 日 HL vs 涨停日 HL/2），绝对数值小偏差不影响。
#   完整校准数据见 AGENTS.md → 筹码获利比例算法校准章节。
#
# 【输入要求】
#   df 必须已重命名列（与 loader.COLUMN_MAPPING 一致），包含：
#   close_price / high_price / low_price / turnover_rate（换手率，百分比，如 0.42 表示 0.42%）
#
# 【输出列】
#   winner — 筹码获利比例（小数，0~1），代表在某日收盘价以下的筹码占比。
#   与通达信筹码图上的 WINNER 数值对应（通达信显示为百分比）。
#   NaN 表示累计换手率不足 6.5x 的窗口起点 或 前复权负价格的早期天。

_CHIP_CUM_TURN = 6.5
_CHIP_DECAY = 1.0


@jit(nopython=True, cache=True)
def _compute_winner_numba(highs, lows, closes, turnovers,
                                 cum_turn, decay, p_min, p_max):
    """通达信筹码算法 Numba 核心。

    三角形分布 + 累计换手率 6.5x 初始化条件 + 衰减系数 = 1.0。
    cumsum 第一次 >= cum_turn 时启动筹码递推，之后一直递推到末尾。
    hi/lo/cl <= 0 的天跳过（前复权负价格）。
    返回与 highs 等长的数组，NaN 表示窗口起点之前或负价格天。
    """
    n = len(highs)
    if n < 2:
        return np.full(n, np.nan)

    cumsum = np.zeros(n)
    cumsum[0] = turnovers[0]
    for i in range(1, n):
        cumsum[i] = cumsum[i - 1] + turnovers[i]

    start_idx = n
    for i in range(n):
        if cumsum[i] >= cum_turn:
            start_idx = i
            break
    if start_idx == n:
        return np.full(n, np.nan)

    n_grid = int((p_max - p_min) * 100) + 1
    if n_grid <= 0:
        return np.full(n, np.nan)

    chips = np.zeros(n_grid)
    result = np.full(n, np.nan)

    for i in range(start_idx, n):
        lo = lows[i]
        hi = highs[i]
        cl = closes[i]
        to = turnovers[i]

        if hi <= 0 or lo <= 0 or cl <= 0:
            continue

        if hi <= lo:
            idx = max(0, min(n_grid - 1, int((lo - p_min) * 100)))
            new_d = np.zeros(n_grid)
            new_d[idx] = 1.0
        else:
            lo_idx = max(0, int((lo - p_min) * 100))
            hi_idx = min(n_grid - 1, int((hi - p_min) * 100))
            n_bins = hi_idx - lo_idx + 1
            new_d = np.zeros(n_grid)
            if n_bins <= 1:
                new_d[lo_idx:hi_idx + 1] = 1.0
            else:
                mid_off = (hi_idx - lo_idx) // 2
                w = np.zeros(n_bins)
                for j in range(n_bins):
                    if j <= mid_off:
                        w[j] = (j + 1) / (mid_off + 1)
                    else:
                        w[j] = (n_bins - j) / (hi_idx - lo_idx - mid_off)
                wsum = 0.0
                for j in range(n_bins):
                    wsum += w[j]
                if wsum > 0:
                    for j in range(n_bins):
                        new_d[lo_idx + j] = w[j] / wsum

        ratio = min(to * decay, 1.0)
        for j in range(n_grid):
            chips[j] = new_d[j] * ratio + chips[j] * (1.0 - ratio)

        close_idx = min(n_grid - 1, max(0, int((closes[i] - p_min) * 100)))
        s = 0.0
        for j in range(close_idx + 1):
            s += chips[j]
        result[i] = s

    return result


def compute_winner_column(df: pd.DataFrame,
                                 cum_turn=_CHIP_CUM_TURN,
                                 decay=_CHIP_DECAY) -> pd.Series:
    """为 df 计算通达信风格的筹码 WINNER 列。

    Args:
        df: 已重命名列的 DataFrame，必须包含 close_price / high_price / low_price / turnover_rate。
            turnover_rate 单位为百分比（如 0.42 表示 0.42%）。
        cum_turn: 累计换手率**初始化条件**，默认 6.5。
            cumsum 第一次 >= 6.5 时启动筹码递推（不是窗口截断！）。
            此参数敏感性极低，4~14 范围内 MAE vs fengwo DLL 差异 <0.07%。
        decay: 历史换手衰减系数，默认 1.0（通达信对话框明写，禁止调整）。

    Returns:
        pd.Series，列名 winner，值为小数（0~1）。
        NaN 表示累计换手率不足 6.5x 的窗口起点 或 前复权负价格的早期天。
    """
    if df is None or df.empty:
        return pd.Series(dtype=float)

    highs = df['high_price'].values.astype(np.float64)
    lows = df['low_price'].values.astype(np.float64)
    closes = df['close_price'].values.astype(np.float64)
    turns = df['turnover_rate'].values.astype(np.float64) / 100.0

    mask = (closes > 0) & (lows > 0) & (highs > 0)
    if not mask.any():
        return pd.Series(dtype=float)

    p_min = int(lows[mask].min() * 100) / 100.0
    p_max = int(highs[mask].max() * 100) / 100.0 + 0.01

    result = _compute_winner_numba(
        highs, lows, closes, turns, cum_turn, decay, p_min, p_max
    )
    return pd.Series(result, index=df.index, name='winner')
