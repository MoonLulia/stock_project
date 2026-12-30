"""本地账户映射表：桥接代码中的抽象账户标识与本地真实资源（截图文件名、显示名）。

映射表文件 account_mapping.toml 仅存在于本地、不提交 git（见 .gitignore），
与 proxy_config.toml 同属敏感信息防护体系。代码中只保留「南京证券账户A」这类
抽象标识，真实券商名 + 姓名缩写（账户截图文件名）只存在于本地映射表。
"""

# ---------- 标准库 ----------
import csv
import tomllib
from typing import Optional

# ---------- 本地模块 ----------
from src.utils.paths import PROJECT_ROOT, ACCOUNT_CORE_DATA_CSV

# 映射表文件路径（本地敏感文件，不进 git）
_MAPPING_FILE = PROJECT_ROOT / "account_mapping.toml"

# 全局单例缓存（延迟加载：首次访问才读文件，避免 import 时依赖本地文件）
_mapping_cache: Optional[dict] = None


def load_mapping() -> dict:
    """加载本地账户映射表，文件不存在时返回空字典（静默降级，不抛错）。"""
    global _mapping_cache
    if _mapping_cache is None:
        _mapping_cache = {}
        if _MAPPING_FILE.exists():
            with open(_MAPPING_FILE, "rb") as f:
                _mapping_cache = tomllib.load(f)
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


def get_account_match_targets(account_key: str):
    """返回账户在登录菜单 OCR 匹配所需的线索：(资金账户尾号4位, 证券公司名)。

    登录菜单文本格式如「信达证券-8300****1638」：优先用账号尾号精确命中，
    尾号无法命中（如模拟账户菜单不显示完整账号）时回退到券商名匹配。
    只读「资金账户」「证券公司」两列，绝不读取交易密码。
    account_key 缺失 / 映射表无 display_name / CSV 无对应行 → 返回 (None, None)。
    """
    display = get_account_display_name(account_key)
    if not display:
        return None, None
    if not ACCOUNT_CORE_DATA_CSV.exists():
        return None, None
    with open(ACCOUNT_CORE_DATA_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("账户类型") == display:
                acct = (row.get("资金账户") or "").strip()
                broker = (row.get("证券公司") or "").strip()
                return (acct[-4:] if acct else None), (broker or None)
    return None, None


def get_account_password(account_key: str) -> Optional[str]:
    """返回账户的交易密码（敏感数据，仅在内存流转，调用方绝不打日志/写文件/落盘）。

    模拟账户 xiadan 会自动登录，不应走到这里；仅真实账户切换时调用。
    映射表无 display_name / CSV 缺失 / 该账户无密码 → 返回 None（调用方跳过填密码）。
    """
    display = get_account_display_name(account_key)
    if not display:
        return None
    if not ACCOUNT_CORE_DATA_CSV.exists():
        return None
    with open(ACCOUNT_CORE_DATA_CSV, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("账户类型") == display:
                pwd = (row.get("交易密码") or "").strip()
                return pwd or None
    return None


__all__ = [
    "load_mapping", "get_account_screenshot", "get_account_display_name",
    "get_account_match_targets", "get_account_password",
]
