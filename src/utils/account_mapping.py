"""本地账户映射表：桥接代码中的抽象账户标识与本地真实资源。

映射表文件 account_mapping.toml 仅存在于本地、不提交 git（见 .gitignore），
与 proxy_config.toml 同属敏感信息防护体系。代码中只保留「南京证券账户A」这类
抽象标识，真实券商名 / 姓名缩写（截图文件名）/ 资金账户 / 交易密码只存在于本地映射表。
"""

# ---------- 标准库 ----------
import tomllib
from typing import Optional

# ---------- 本地模块 ----------
from src.utils.paths import PROJECT_ROOT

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


_FALLBACK_ACCOUNT_KEYS = ("信达证券账户A", "信达证券账户B", "南京证券账户A", "模拟炒股账户A")


def get_valid_account_keys() -> tuple:
    """合法账户标识集合：优先取 toml 实际配置的 key，toml 缺失/为空时回退硬编码兜底。

    用于入口校验：非法 account_type（拼写错、漏配、大小写不符）在最早阶段被拦下，
    避免静默在错误账户下单。toml 缺失时全部拒绝（没映射表本就不该交易），
    兜底常量保证本函数在任何情况下都返回非空集合，校验不会失效。
    """
    keys = tuple(load_mapping().keys())
    return keys if keys else _FALLBACK_ACCOUNT_KEYS


def get_account_screenshot(account_key: str) -> Optional[str]:
    """返回账户对应的本地截图文件名（真实本地命名），未配置时返回 None。"""
    entry = load_mapping().get(account_key)
    if entry is None:
        return None
    return entry.get("account_select_screenshot")


def get_account_display_name(account_key: str) -> Optional[str]:
    """返回账户对应的真实显示名，未配置时返回 None。"""
    entry = load_mapping().get(account_key)
    if entry is None:
        return None
    return entry.get("display_name")


def get_account_match_targets(account_key: str):
    """返回账户的 (资金账户尾号4位, 证券公司名)，供测试验证读取账号用。

    只读 fund_account_number / broker 两字段，绝不读取交易密码。
    account_key 缺失 / 未配置 → 返回 (None, None)。
    """
    entry = load_mapping().get(account_key)
    if entry is None:
        return None, None
    acct = (entry.get("fund_account_number") or "").strip()
    broker = (entry.get("broker") or "").strip()
    return (acct[-4:] if acct else None), (broker or None)


def get_account_password(account_key: str) -> Optional[str]:
    """返回账户的交易密码（敏感数据，仅在内存流转，调用方绝不打日志/写文件/落盘）。

    模拟账户 xiadan 会自动登录，不应走到这里；仅真实账户切换时调用。
    account_key 缺失 / 未配密码 → 返回 None（调用方跳过填密码）。
    """
    entry = load_mapping().get(account_key)
    if entry is None:
        return None
    pwd = (entry.get("trade_password") or "").strip()
    return pwd or None


__all__ = [
    "load_mapping", "get_valid_account_keys", "get_account_screenshot",
    "get_account_display_name", "get_account_match_targets", "get_account_password",
]
