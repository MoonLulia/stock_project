"""基础设施包导出。"""

from .proxy import ProxyManager, default_proxy_manager, install_patch

__all__ = [
    "ProxyManager",
    "default_proxy_manager",
    "install_patch",
]