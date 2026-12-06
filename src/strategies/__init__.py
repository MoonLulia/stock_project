"""策略包自动发现与懒加载。所有策略文件统一放在本目录下（合并回测+实盘类）。"""

# ---------- 标准库 ----------
import importlib
import logging
from pathlib import Path
from typing import List

# ---------- 本地模块 ----------
from src.core.registry import (
    get_backtest_strategy_class as _get_backtest_strategy_class,
    get_trading_strategy_class as _get_trading_strategy_class,
    get_backtest_strategy_names as _get_backtest_strategy_names,
    get_trading_strategy_names as _get_trading_strategy_names,
)

logger = logging.getLogger(__name__)

_initialized = False


_SKIP_DIRS = {"deprecated", "__pycache__"}


def _discover_strategies() -> set:
    """自动发现本目录下的所有策略文件（每个文件同时注册回测+实盘）"""
    loaded_stems = set()
    root_dir = Path(__file__).parent
    for file in root_dir.glob("*.py"):
        if file.name in ["__init__.py", "base.py"]:
            continue
        try:
            importlib.import_module(f".{file.stem}", package=__package__)
            loaded_stems.add(file.stem)
        except Exception as e:
            logger.warning(f"加载策略 {file.stem} 失败: {e}")
    for sub_dir in root_dir.iterdir():
        if not sub_dir.is_dir():
            continue
        if sub_dir.name in _SKIP_DIRS:
            continue
    return loaded_stems


def _ensure_discovered():
    """懒加载触发点：任何对外查询前调用一次"""
    global _initialized
    if not _initialized:
        _discover_strategies()
        _initialized = True


def get_backtest_strategy_names():
    _ensure_discovered()
    return _get_backtest_strategy_names()


def get_trading_strategy_names():
    _ensure_discovered()
    return _get_trading_strategy_names()


def get_backtest_strategy_class(name):
    _ensure_discovered()
    return _get_backtest_strategy_class(name)


def get_trading_strategy_class(name):
    _ensure_discovered()
    return _get_trading_strategy_class(name)


__all__ = [
    "get_backtest_strategy_class",
    "get_trading_strategy_class",
    "get_backtest_strategy_names",
    "get_trading_strategy_names",
]
