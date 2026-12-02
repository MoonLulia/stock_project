"""策略注册表：回测/实盘策略类注册与查询，懒加载发现钩子，策略名称自动解析。"""

# ---------- 标准库 ----------
import logging
import sys
from dataclasses import dataclass
from typing import Dict, Optional, Type

logger = logging.getLogger(__name__)


@dataclass
class StrategyEntry:
    name: str
    module_name: str
    backtest_strategy_class: Optional[Type] = None
    trading_strategy_class: Optional[Type] = None


_REGISTRY: Dict[str, StrategyEntry] = {}
_discovered = False


def _resolve_strategy_name(cls):
    """从模块级 STRATEGY_NAME 解析策略名称。

    规则：
    1. 若模块定义了 STRATEGY_NAME，且类未显式设置 name → 自动采用模块名
    2. 若模块定义了 STRATEGY_NAME，类也显式设置了 name 且一致 → 采用（等价于自动）
    3. 若模块定义了 STRATEGY_NAME，类显式 name 不一致 → 警告并采用类显式值
    4. 若模块未定义 STRATEGY_NAME → 使用 cls.name（兼容手动指定）
    """
    module = sys.modules.get(cls.__module__)
    if module is not None:
        module_name = getattr(module, 'STRATEGY_NAME', None)
        if module_name:
            if 'name' in cls.__dict__ and cls.name != module_name:
                logger.warning(
                    f"策略类 {cls.__name__} 显式 name='{cls.name}' "
                    f"与模块 STRATEGY_NAME='{module_name}' 不一致，"
                    f"将使用类显式指定的 name"
                )
                return cls.name
            cls.name = module_name
            return module_name
    return cls.name


# ===== 注册装饰器 =====
def register_strategy_class(cls):
    """注册统一策略类（同时注册为回测和实盘）"""
    name = _resolve_strategy_name(cls)
    existing = _REGISTRY.get(name)
    if existing:
        existing.backtest_strategy_class = cls
        existing.trading_strategy_class = cls
    else:
        _REGISTRY[name] = StrategyEntry(
            name=name,
            module_name=cls.__module__,
            backtest_strategy_class=cls,
            trading_strategy_class=cls,
        )
    logger.debug(f"统一策略已注册: {name}")
    return cls


def _ensure_discovered():
    """懒加载：首次调用时扫描 src.strategies 包，触发所有 @register_* 装饰器。

    设计说明：
    - src.core 不依赖 src.strategies（保持核心层零业务依赖）
    - 但查询策略时需要确保策略文件已被 import（装饰器才能执行）
    - 解决方案：查询时通过 importlib 延迟触发，仅执行一次
    - 不需要 RLock：Python importlib 本身是线程安全的，_discovered 标志用原子写入
    """
    global _discovered
    if _discovered:
        return
    _discovered = True
    try:
        import importlib
        mod = importlib.import_module("src.strategies")
        ensure_fn = getattr(mod, "_ensure_discovered", None)
        if ensure_fn is not None and callable(ensure_fn):
            ensure_fn()
    except Exception:
        logger.debug("策略自动发现跳过（src.strategies 包可能不存在）")


# ===== 查询函数 =====
def get_backtest_strategy_class(name: str):
    """获取回测策略类"""
    _ensure_discovered()
    entry = _REGISTRY.get(name)
    if entry and entry.backtest_strategy_class is not None:
        return entry.backtest_strategy_class
    return None


def get_trading_strategy_class(name: str):
    """获取实盘策略类"""
    _ensure_discovered()
    entry = _REGISTRY.get(name)
    if entry and entry.trading_strategy_class is not None:
        return entry.trading_strategy_class
    return None


def get_backtest_strategy_names() -> list:
    """获取所有回测策略名称"""
    _ensure_discovered()
    return [n for n, e in _REGISTRY.items() if e.backtest_strategy_class is not None]


def get_trading_strategy_names() -> list:
    """获取所有实盘策略名称"""
    _ensure_discovered()
    return [n for n, e in _REGISTRY.items() if e.trading_strategy_class is not None]


__all__ = [
    "register_strategy_class",
    "get_backtest_strategy_class",
    "get_trading_strategy_class",
    "get_backtest_strategy_names",
    "get_trading_strategy_names",
]