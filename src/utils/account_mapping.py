"""本地账户映射表：桥接代码中的抽象账户标识与本地真实资源（截图文件名、显示名）。

映射表文件 account_mapping.json 仅存在于本地、不提交 git（见 .gitignore），
与 .env / cookie.txt 同属敏感信息防护体系。代码中只保留「南京证券账户A」这类
抽象标识，真实券商名 + 姓名缩写（账户截图文件名）只存在于本地映射表。
"""

# ---------- 标准库 ----------
import json
from typing import Optional

# ---------- 本地模块 ----------
from src.utils.paths import PROJECT_ROOT

# 映射表文件路径（本地敏感文件，不进 git）
_MAPPING_FILE = PROJECT_ROOT / "account_mapping.json"

# 全局单例缓存（延迟加载：首次访问才读文件，避免 import 时依赖本地文件）
_mapping_cache: Optional[dict] = None


def load_mapping() -> dict:
    """加载本地账户映射表，文件不存在时返回空字典（静默降级，不抛错）。"""
    global _mapping_cache
    if _mapping_cache is None:
        _mapping_cache = {}
        if _MAPPING_FILE.exists():
            with open(_MAPPING_FILE, "r", encoding="utf-8") as f:
                _mapping_cache = json.load(f)
    return _mapping_cache


def get_account_screenshot(account_key: str) -> Optional[str]:
    """返回账户对应的本地截图文件名（真实本地命名），未配置时返回 None。"""
    entry = load_mapping().get(account_key)
    if entry is None:
        return None
    return entry.get("screenshot")


def get_account_display_name(account_key: str) -> Optional[str]:
    """返回账户对应的真实显示名，未配置时返回 None。"""
    entry = load_mapping().get(account_key)
    if entry is None:
        return None
    return entry.get("display_name")


__all__ = ["load_mapping", "get_account_screenshot", "get_account_display_name"]
