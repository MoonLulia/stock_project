"""A股市场规则查询：板块涨跌停幅 + 交易时段常量与判断函数。"""

# ---------- 标准库 ----------
from datetime import time, datetime


TRADING_WINDOWS = (
    (time(9, 30), time(11, 30)),
    (time(13, 0), time(15, 0)),
)


def is_trading_day() -> bool:
    """今天是不是A股交易日（只看星期，不看具体时间）

    用于 scheduler 入口校验：交易日任何时间都允许启动（开盘前自动等待，收盘后走
    收盘处理），非交易日（周末）直接退出避免空转。
    """
    return datetime.now().weekday() < 5


def is_trading_time() -> bool:
    """判断当前是否在交易时段内（排除周末）

    唯一真相源——全项目所有需要判断"盘中 vs 盘后"的地方必须用这个函数，
    禁止自己手写 hour/minute 判断。
    """
    now = datetime.now()
    if now.weekday() >= 5:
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
    return now.hour == 15 and now.weekday() < 5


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