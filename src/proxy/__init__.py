"""代理基础设施包。

三个模块职责分离：
- proxy_pool.py       青果短效代理生命周期管理（ProxyManager + default_proxy_manager）
- http_patch.py       猴子补丁安装器：requests→curl_cffi TLS 指纹伪装 + akshare 并发注入
- akshare_concurrent  akshare fetch_paginated_data 并发版实现（被 http_patch 注入）
"""
