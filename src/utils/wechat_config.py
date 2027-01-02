"""本地微信汇报对象配置：桥接代码中的抽象「微信汇报对象」与本地真实微信联系人。

配置文件 wechat_config.toml 仅存在于本地、不提交 git（见 .gitignore），
与 proxy_config.toml / account_mapping.toml 同属敏感信息防护体系。代码里只保留
抽象概念「微信汇报对象」，真实联系人搜索关键字 / 搜索结果截图文件名只存在于本地配置。
"""

# ---------- 标准库 ----------
import tomllib
from typing import Optional

# ---------- 本地模块 ----------
from src.utils.paths import PROJECT_ROOT

# 微信汇报对象配置文件路径（本地敏感文件，不进 git）
_CONFIG_FILE = PROJECT_ROOT / "wechat_config.toml"

# 搜索结果模板文件名兜底：未配置 target_screenshot 时用这个中性名（不含真实姓名）
_DEFAULT_TARGET_SCREENSHOT = "wechat_target_user.png"

# 全局单例缓存（延迟加载：首次访问才读文件，避免 import 时依赖本地文件）
_config_cache: Optional[dict] = None


def load_config() -> dict:
    """加载本地微信汇报对象配置，文件不存在时返回空字典（静默降级，不抛错）。"""
    global _config_cache
    if _config_cache is None:
        _config_cache = {}
        if _CONFIG_FILE.exists():
            with open(_CONFIG_FILE, "rb") as f:
                _config_cache = tomllib.load(f)
    return _config_cache


def get_wechat_target_search_key() -> Optional[str]:
    """返回微信汇报对象的搜索关键字（真实姓名拼音，敏感数据仅本地留存），未配置时返回 None。

    调用方拿不到关键字时必须放弃本轮推送，绝不允许拿空字符串去搜索——
    空搜索会把微信搜索框停在默认列表，后续模板匹配可能点到任意联系人。
    """
    value = (load_config().get("target_search_key") or "").strip()
    return value or None


def get_wechat_target_screenshot() -> str:
    """返回微信汇报对象搜索结果模板文件名，未配置时回退中性默认名。"""
    value = (load_config().get("target_screenshot") or "").strip()
    return value or _DEFAULT_TARGET_SCREENSHOT


__all__ = [
    "load_config", "get_wechat_target_search_key", "get_wechat_target_screenshot",
]
