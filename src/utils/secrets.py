"""密钥与敏感信息管理。"""

# ---------- 标准库 ----------
import tomllib
from dataclasses import dataclass
from typing import Optional

# ---------- 本地模块 ----------
from src.utils.paths import PROJECT_ROOT

# -------- 代理配置文件 --------
_CONFIG_FILE = PROJECT_ROOT / "proxy_config.toml"

# 配置缓存（延迟加载：首次访问才读文件，避免 import 时依赖本地文件）
_config_cache: Optional[dict] = None


def _load_config() -> dict:
    """加载本地代理配置文件，文件不存在时静默返回空字典（不抛错）。"""
    global _config_cache
    if _config_cache is None:
        _config_cache = {}
        if _CONFIG_FILE.exists():
            with open(_CONFIG_FILE, "rb") as f:
                _config_cache = tomllib.load(f)
    return _config_cache


def _get(key: str, required: bool = False) -> str:
    """
    安全读取配置项

    Args:
        key: 配置项名
        required: 是否必填，缺失时抛出异常

    Returns:
        配置值（字符串）
    """
    value = _load_config().get(key, "")
    if required and (not value or str(value).strip() == ""):
        raise RuntimeError(
            f"\n{'=' * 60}\n"
            f"❌ 缺少必填配置: {key}\n"
            f"   请在项目根目录的 proxy_config.toml 文件中添加:\n"
            f'   {key} = "你的实际值"\n'
            f"   文件路径: {_CONFIG_FILE}\n"
            f"{'=' * 60}"
        )
    return str(value)

def mask_secret(value: str, keep_start: int = 2, keep_end: int = 2) -> str:
    """
    打码敏感信息，用于安全日志打印

    示例:
        mask_secret("abcdefgh12345678") -> "ab**********5678"
        mask_secret("123")              -> "***"
    """
    if not value:
        return ""
    value = str(value)
    total_len = len(value)
    if total_len <= keep_start + keep_end:
        return "*" * total_len
    return (
        value[:keep_start]
        + "*" * (total_len - keep_start - keep_end)
        + value[-keep_end:]
    )

# ============================================================

# 数据结构定义

# ============================================================

@dataclass
class ProxySecrets:
    """代理服务凭证"""
    proxy_api_url: str
    authKey: str
    password: str

@dataclass
class Secrets:
    """私密信息统一入口（当前仅包含代理配置，后续按需扩充）"""
    proxy: ProxySecrets

def load_secrets() -> Secrets:
    """
    加载并校验所有私密信息。
    任何必填项缺失都会立即抛错，防止启动后才出问题。
    """
    proxy = ProxySecrets(
        proxy_api_url=_get("proxy_api_url", required=True),
        authKey=_get("authKey", required=True),
        password=_get("password", required=True),
    )
    return Secrets(proxy=proxy)

# ============================================================

# 全局单例（延迟加载：只有真正访问 secrets 时才校验代理配置）
# 原因：回测等场景不需要代理，但 import src.utils.secrets 不应强制校验必填项

# ============================================================
_secrets_singleton: Optional[Secrets] = None

def __getattr__(name: str):
    """模块级延迟加载（Python 3.7+）：首次访问 secrets 时才触发校验。"""
    global _secrets_singleton
    if name == "secrets":
        if _secrets_singleton is None:
            _secrets_singleton = load_secrets()
        return _secrets_singleton
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = ["secrets", "Secrets", "ProxySecrets", "mask_secret"]
