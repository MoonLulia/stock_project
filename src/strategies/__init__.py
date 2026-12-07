"""策略包自动发现与懒加载。所有策略文件统一放在本目录下（合并回测+实盘类）。"""

# ---------- 标准库 ----------
import importlib
import logging
from pathlib import Path

# ---------- 本地模块 ----------
from src.core.registry import (
    get_strategy_class as _get_strategy_class,
    get_strategy_names as _get_strategy_names,
)

logger = logging.getLogger(__name__)

_SKIP_FILES = {"__init__", "base"}
_SKIP_DIRS = {"deprecated", "__pycache__"}

_root_dir = Path(__file__).parent


def _list_strategy_files() -> list:
    """列出根目录所有策略 .py 文件（只看文件名，不 import）"""
    return [f for f in _root_dir.glob("*.py") if f.stem not in _SKIP_FILES]


def get_strategy_names():
    """返回策略名称列表——直接从文件名拿，零 import 开销。

    约定：文件名 = 策略注册名（STRATEGY_NAME 必须与 stem 一致）。
    """
    return [f.stem for f in _list_strategy_files()]


def get_strategy_class(name: str):
    """按名称懒加载：只 import 这一个策略文件，触发装饰器注册后返回类。

    失败时静默返回 None（和 registry._get_strategy_class 的语义一致）。
    """
    try:
        importlib.import_module(f".{name}", package=__package__)
    except Exception as e:
        logger.warning(f"加载策略 {name} 失败: {e}")
        return None
    return _get_strategy_class(name)


def _ensure_all_discovered():
    """全量加载所有策略文件（给需要遍历 registry 全条目的场景用，如 field_registry）。

    与 get_strategy_class 的区别：这是一次性全 import，代价更大但会触发所有 @register 装饰器。
    正常业务流程（回测引擎只加载它用到的几个）应该用 get_strategy_class 按需加载。
    """
    for file in _list_strategy_files():
        try:
            importlib.import_module(f".{file.stem}", package=__package__)
        except Exception as e:
            logger.warning(f"加载策略 {file.stem} 失败: {e}")


__all__ = [
    "get_strategy_class",
    "get_strategy_names",
]