"""日志系统配置：日志格式与级别设置。"""

# ---------- 标准库 ----------
import logging
import multiprocessing
import sys
from logging.handlers import RotatingFileHandler

# ---------- 本地模块 ----------
from src.utils.paths import LOG_DIR

TRADE_LOG_FILE = str(LOG_DIR / "trade.log")
BACKTEST_LOG_FILE = str(LOG_DIR / "backtest.log")

def setup_logger(
        name: str = None,
        level: int = logging.DEBUG,
        log_file: str = TRADE_LOG_FILE,
        console_level: int = logging.INFO,
) -> logging.Logger:
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(level)
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(console_level)
    console.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    logger.addHandler(console)

    if multiprocessing.current_process().name == 'MainProcess':
        file_handler = RotatingFileHandler(
            log_file, maxBytes=2 * 1024 * 1024, backupCount=3, encoding='utf-8'
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(
            logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(filename)s:%(lineno)d - %(message)s')
        )
        logger.addHandler(file_handler)

    return logger
