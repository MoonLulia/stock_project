"""代理配置加载：读取项目根目录的 proxy_config.toml（本地敏感文件，不进 git）。"""

# ---------- 标准库 ----------
import tomllib
from dataclasses import dataclass

# ---------- 本地模块 ----------
from src.utils.paths import PROJECT_ROOT

# 代理配置文件路径（本地敏感文件，不进 git）
_CONFIG_FILE = PROJECT_ROOT / "proxy_config.toml"


@dataclass
class ProxyConfig:
    """代理服务凭证"""
    proxy_api_url: str
    authKey: str
    password: str


def load_proxy_config() -> ProxyConfig:
    """加载并校验代理配置，必填项缺失立即抛 RuntimeError。"""
    if not _CONFIG_FILE.exists():
        raise RuntimeError(
            f"缺少代理配置文件 {_CONFIG_FILE}\n"
            f"请创建 proxy_config.toml 并填写 proxy_api_url / authKey / password 三项"
        )

    with open(_CONFIG_FILE, "rb") as f:
        data = tomllib.load(f)

    def _require(key: str) -> str:
        value = data.get(key, "")
        if not value or not str(value).strip():
            raise RuntimeError(
                f"proxy_config.toml 缺少必填项: {key}\n文件路径: {_CONFIG_FILE}"
            )
        return str(value)

    return ProxyConfig(
        proxy_api_url=_require("proxy_api_url"),
        authKey=_require("authKey"),
        password=_require("password"),
    )


__all__ = ["ProxyConfig", "load_proxy_config"]
