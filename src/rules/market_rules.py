"""A股市场规则查询：板块涨跌停幅 + 交易时段常量与判断函数。"""

# ---------- 标准库 ----------
import logging
from datetime import time, datetime, date

# ---------- 第三方 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.paths import TRADE_CAL_PARQUET

logger = logging.getLogger(__name__)


TRADING_WINDOWS = (
    (time(9, 30), time(11, 30)),
    (time(13, 0), time(15, 0)),
)

# 交易日历 Parquet 的 trade_date 列是 datetime.date 对象（object dtype）
# 懒加载内存缓存：第一次调用 is_trading_day() 时读 Parquet，后续 O(1) 查表
# 前提：调用方必须先确保 Parquet 存在（scheduler 入口前调 update_trade_calendar()）
_trade_dates_cache: set | None = None


def _load_trade_dates() -> set:
    """从本地交易日历 Parquet 加载交易日集合。

    Parquet 必须提前准备好（由调用方负责，如 scheduler 入口前调 update_trade_calendar()）。
    不存在 / 为空 / 格式错 → 直接 raise RuntimeError，静默降级产生的错误判断
    （如春节周一空转一天）比程序崩溃更危险。
    """
    global _trade_dates_cache
    if _trade_dates_cache is not None:
        return _trade_dates_cache

    if not TRADE_CAL_PARQUET.exists():
        raise RuntimeError(
            f"交易日历 Parquet 不存在: {TRADE_CAL_PARQUET}\n"
            f"调用方必须在使用 is_trading_day() 之前先调 update_trade_calendar() 准备数据"
        )

    df = pd.read_parquet(TRADE_CAL_PARQUET)
    if df.empty or 'trade_date' not in df.columns:
        raise RuntimeError(
            f"交易日历 Parquet 格式异常: {TRADE_CAL_PARQUET}\n"
            f"空 df 或缺 trade_date 列，请重新跑 update_trade_calendar()"
        )

    _trade_dates_cache = set(df['trade_date'].tolist())
    logger.info(f"📅 交易日历已加载: {len(_trade_dates_cache)} 个交易日")
    return _trade_dates_cache


def is_trading_day() -> bool:
    """今天是不是A股交易日（优先查本地交易日历 Parquet）

    Parquet 必须提前准备好，不存在时直接 raise RuntimeError，不做降级。
    降级静默产生错误判断（如春节周一空转一天）比程序崩溃更危险。
    """
    today = datetime.now().date()
    trade_dates = _load_trade_dates()
    return today in trade_dates


def is_trading_time() -> bool:
    """判断当前是否在交易时段内。

    唯一真相源——全项目所有需要判断"盘中 vs 盘后"的地方必须用这个函数，
    禁止自己手写 hour/minute 判断。
    """
    now = datetime.now()
    if not is_trading_day():
        return False
    current_time = now.time()
    return any(start <= current_time <= end for start, end in TRADING_WINDOWS)


def should_run_trading() -> bool:
    """是否应该执行新一轮行情获取 + 卖出 + 选股 + 买入

    在 is_trading_time() 基础上增加了下午尾盘截止：14:57 后不再启动新一轮。
    scheduler 的主循环判断必须用这个函数，禁止自己拼条件。
    """
    if not is_trading_time():
        return False
    now = datetime.now()
    if now.hour == 14 and now.minute >= 57:
        return False
    return True


def is_close_of_day() -> bool:
    """是否收盘后执行数据更新的时段（15:00-15:59）

    market_rules.py 定义的标准收盘窗口，scheduler 禁止手写 hour==15 判断。
    """
    now = datetime.now()
    if now.hour != 15:
        return False
    return is_trading_day()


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