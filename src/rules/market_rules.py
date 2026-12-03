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
# 懒加载 + 降级：Parquet 不存在时回退到 weekday 判断（覆盖周末，但法定节假日和调休会误判）
_trade_dates_cache: set | None = None


def _load_trade_dates() -> set:
    """从本地交易日历 Parquet 加载交易日集合，失败时返回空集合。"""
    global _trade_dates_cache
    if _trade_dates_cache is not None:
        return _trade_dates_cache
    try:
        if not TRADE_CAL_PARQUET.exists():
            logger.warning(f"交易日历 Parquet 不存在（{TRADE_CAL_PARQUET}），回退到 weekday 判断")
            _trade_dates_cache = set()
            return _trade_dates_cache
        df = pd.read_parquet(TRADE_CAL_PARQUET)
        if df.empty or 'trade_date' not in df.columns:
            logger.warning("交易日历 Parquet 为空或缺 trade_date 列，回退到 weekday 判断")
            _trade_dates_cache = set()
            return _trade_dates_cache
        _trade_dates_cache = set(df['trade_date'].tolist())
        logger.info(f"📅 交易日历已加载: {len(_trade_dates_cache)} 个交易日")
    except Exception as e:
        logger.warning(f"交易日历加载失败（{e}），回退到 weekday 判断")
        _trade_dates_cache = set()
    return _trade_dates_cache


def _is_trading_day_by_calendar(today: date) -> bool | None:
    """用交易日历判断今天是不是交易日。

    返回: True=交易日 / False=非交易日 / None=Parquet 不可用（调用方降级 weekday）
    """
    trade_dates = _load_trade_dates()
    if not trade_dates:
        return None
    return today in trade_dates


def is_trading_day() -> bool:
    """今天是不是A股交易日。

    优先查本地交易日历 Parquet（覆盖法定节假日 + 调休），
    Parquet 不可用时降级为 weekday() < 5（只排除周末，法定节假日/调休可能误判）。
    """
    today = datetime.now().date()
    result = _is_trading_day_by_calendar(today)
    if result is not None:
        return result
    # 降级：只用 weekday 判断（排除周末，法定节假日/调休可能误判）
    return today.weekday() < 5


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