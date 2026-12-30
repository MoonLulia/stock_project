---
description: 代理系统（proxy_pool/http_patch/akshare_concurrent）、敏感信息管理、账户名脱敏、三把锁、profile 阈值
alwaysApply: false
globs: "src/proxy/**/*.py, src/utils/proxy_config.py, src/utils/account_mapping.py"
---

# 代理系统规范

**位置**：代理池生命周期 → `src/proxy/proxy_pool.py`；猴子补丁安装器 → `src/proxy/http_patch.py`；akshare 并发分页实现 → `src/proxy/akshare_concurrent.py`

**代理特性**：国内-短效代理，**按量提取、按 IP 数量计费**——1 万个 IP ￥30（0.003 元/IP），每个 IP 存活周期 1-5 分钟（API 返回 `deadline` 字段转为 `expire_at` 时间戳）。提取即消耗 1 个 IP 配额。核心效率指标是 **每个 IP 能完成多少个成功请求**。

## 🔴 敏感信息管理

代理 API 凭证从 `proxy_config.toml` 文件加载（`src/utils/proxy_config.py`，`tomllib` 直接读取 + `load_proxy_config()`）。**必填项缺失会立即抛 RuntimeError 并告诉你要填什么**，防止启动后才出问题。

当前 `proxy_config.toml` 必填项（未来扩展时同步更新此表）：

| 配置项 | 来源 | 用途 |
|--------|------|------|
| `proxy_api_url` | 青果控制台 | 代理 API 端点 |
| `authKey` | 青果控制台 | 代理 API authKey |
| `password` | 青果控制台 | 代理 API 密码 |

**禁止在日志打印完整代理凭证**（`proxy_config.toml` 已在 `.gitignore` 里，但日志文件 `output/*.log` 是会留存的）。

## 🔴 账户名脱敏

**核心原则**：真实姓名缩写、券商全名、资金规模等敏感信息**只存在于本地敏感文件、绝不进 git**。代码、runtime CSV、日志全链路只用抽象账户标识。

**抽象账户标识（全项目唯一合法值）**：`信达证券账户A`、`信达证券账户B`、`南京证券账户A`、`模拟炒股账户A`。以下位置必须统一用这四个抽象标识，禁止写真实姓名缩写或券商全名：
- 策略白名单 `allowed_accounts`、`StockOverride.accounts` 示例
- engine.py 手续费门槛映射的 key
- position_manager.py 各层 guard 的账户匹配
- runtime CSV 的「账户类型」列、交易日志文本

**加载模块**：`src/utils/account_mapping.py`，唯一数据源是本地 `account_mapping.toml`（原 `account_core_data.csv` 已废弃，账号/密码已合并进 toml）。`load_mapping()` 首次调用才读文件并缓存整表；`get_account_screenshot(account_key)` / `get_account_display_name(account_key)` 查表返回真实值；`get_account_match_targets(account_key)` 返回 `(资金账户尾号4位, 证券公司名)`（读 toml 的 fund_account_number/broker，**绝不读取交易密码**），供测试验证登录后账号是否选对；`get_account_password(account_key)` 读 toml 的 trade_password 字段返回密码字符串——调用方仅在内存中用于填入登录框，**绝不打日志、不写文件、不落盘、不参与任何展示**。`account_mapping.toml` 缺失时静默降级返回 None（不抛错），保证新 clone 者无本地映射也能启动。

**消费点**：`src/live/gui_automation.py` 的 `select_account_action()` 用 `get_account_screenshot(account_type)` 取专属截图模板匹配选账户（专属截图天然无歧义，绝不静默错选同券商账户，见 gui-automation 规则）；`_fill_login_password()` 用 `get_account_password(account_type)` 取交易密码——但**仅在密码框为空时兜底填入**（xiadan 对真实账户也会记住并自动填密码，先检测非空则跳过，绝不重填）。密码缺失时打 warning 并跳过（交后续超时重启兜底），不会填错东西。真实显示名仅用于向用户展示，不参与业务逻辑判定。`account_mapping.toml` 含真实资金账户/券商/交易密码，是高敏感文件，已在 `.gitignore` + push 前检查清单双重防护，绝不进 git。

> 历史敏感内容清除（git filter-repo）见技能 `git-history-sanitize`。

## 代理服务商特性

**服务商**：青果网络（www.qg.net）——国内短效代理。**核心问题**：青果短效代理是**单出口 IP + 多接入端口模式，不是多出口 IP 代理池**。

- 无论 API 返回多少不同端口，**所有代理对外出口 IP 始终是同一个**，东方财富反爬只看**出口 IP**，不看接入端口、TLS 指纹、User-Agent 等
- 代理按 **IP 数量计费**，每个 IP 存活周期 1-5 分钟（API 返回 `deadline` 字段）
- 维护多个代理槽位（多 `current_slot`）是**无效优化**——多个代理接入端口不同，但出口 IP 相同
- 东方财富反爬的核心对策不是"多代理换 IP"（做不到），而是**降低单出口 IP 的请求密度**——减少并发数、增加请求间隔

## 核心设计原则

1. **请求线程绝不阻塞**：所有耗时操作（sleep 冷却 + HTTP 调 API）都在后台守护线程执行。`get_valid_proxy()` 耗时亚毫秒级。
2. **过期跟踪与主动替换**：API 返回 `deadline` 字段，转为 `expire_at` 时间戳。`get_valid_proxy()` 持锁后第一时间清理已过期代理，触发后台替换。
3. **失败触发替换**：连续失败达阈值启动后台替换线程。替换期间原代理标记 `is_replacing=True`，防并发重复替换。
4. **API 调用三层防护**（对付"代理 API 返回频率限制"类问题）：
   - **令牌桶限流**：所有代理 API 调用经过 `_wait_api_token()` 排队，确保 ≤ 55次/分钟（服务商限 60，留余量）
   - **真死错立即熔断 600s**：`_FATAL_ERROR_CODES`（`BALANCE_INSUFFICIENT` / `UNAVAILABLE_KEY` / `ACCESS_DENY` / `KEY_BLOCK`）命中时直接 `_circuit_open_until = now + 600`。熔断期间 `get_valid_proxy()` 返回 None，PatchedSession 连续等待超 20 次后抛 RuntimeError
   - **临时失败 sleep 短等**：HTTP 429 / `_RATE_LIMIT_CODES` / 其他临时失败 → sleep(1-2s) 后 return None，令牌桶自然限频
5. **单槽位 + thread-local 计数绑定**：全局只有一个 `current_slot`（`_ProxySlot` 对象），`get_valid_proxy()` 把对象引用存进 `_thread_local`，`mark_proxy_success/failed` 从 thread-local 取回引用操作计数器。换代理时旧对象被 GC，计数器不串。

## 三把锁（完全独立，无嵌套）

| 锁 | 类型 | 用途 |
|---|---|---|
| `slot_lock` | Lock | 保护槽位状态（`current_slot` / `_fetching_new_slot` / 所有 mark 操作）；**锁内绝不放耗时操作** |
| `api_lock` | Lock | 保证同时只有一个线程发 HTTP 到代理 API（服务商有 QPS 限制） |
| `_rate_lock` | Lock | 保护令牌桶时间戳数组 `_api_timestamps` |

**使用方式**：
- `_fetch_proxy_from_api`：**先过令牌桶（`_rate_lock`），再持 `api_lock`**，不碰 `slot_lock`。HTTP 请求（可能超时 15s）在 `api_lock` 下执行，不阻塞其他线程正常使用现有代理。
- `_wait_api_token`：**只持 `_rate_lock`**，和其他两把锁完全隔离。
- 其他所有路径（`get_valid_proxy` / `mark_proxy_*` / `_fetch_new_slot`）：**只持有 `slot_lock`**，不碰 `api_lock` / `_rate_lock`。

## 模式切换（默认层）

由 `_apply_time_based_policy()` 在以下三处自动调用：构造函数初始化、`get_valid_proxy()` 每次取代理时、`mark_proxy_failed()` 失败回调时。

- **两层关系**：默认层（时间策略）是兜底值；覆盖层（profile）针对特定数据源。`_resolve_threshold()` 优先读 profile，没有 profile 才回落到默认层。

| 模式 | 时段 | current_threshold（无 profile 时生效） |
|------|------|--------------------------------------|
| 盘中 | 工作日 09:30-11:30 / 13:00-15:00 | **50**（`_DEFAULT_TRADING_THRESHOLD`） |
| 盘后 | 其他时间 | **300**（`_DEFAULT_NON_TRADING_THRESHOLD`） |

## Profile 差异化阈值（覆盖层）

不同数据源反爬压力不同，通过 thread-local profile **全时段覆盖**默认层阈值——`_resolve_threshold()` 只要检测到当前线程有 profile，就直接返回 profile 对应的值，不再看当前是盘中还是盘后。

| Profile 标签 | 调用方 | threshold | 含义 |
|-------------|--------|-----------|------|
| `spot` | `src.live.scheduler` 盘中轮询拉 `ak.stock_zh_a_spot_em()` | 100 | 实时行情 push2 接口，每轮拉一次，反爬中等 |
| `hist` | `src.data.updater._update_single_stock_daily` | 50 | 日线行情（push2his.eastmoney.com 反爬严） |
| `fund` | `src.data.updater._update_single_stock_fund_flow` | 500 | 资金流接口重，一个代理撑久点好 |

profile 是**全时段覆盖**。`spot` profile 在盘中由 scheduler 设置，覆盖默认阈值 50→100。`hist` / `fund` profile 只在盘后 updater 里设置，不会盘中触发。

**使用方式**（必须 try/finally 清理，否则 profile 泄漏到后续任务）：

```python
default_proxy_manager.set_profile("hist")
try:
    ak.stock_zh_a_hist_em(...)
finally:
    default_proxy_manager.clear_profile()
```

## 🔴 禁止事项

- ❌ 禁止在 `with slot_lock` 块内放 HTTP 请求或 sleep
- ❌ 禁止让请求线程同步等待替换完成（必须走后台线程 `_fetch_new_slot`）
- ❌ 禁止绕过 `expire_at` 检查直接使用代理
- `src/proxy/akshare_concurrent.py` 是项目自己编写的补丁实现（以 akshare 新版 `http.request_with_retry` 为 API 底，叠加非交易时段保护、stop_flag 提前终止、结果按页重排等业务逻辑），**可以随时修改**。但修改后需要重新验证：akshare 升级时 API 路径可能变（历史上 `akshare.utils.request.request_with_retry` → `akshare.utils.http.request_with_retry`），不要硬编码旧路径
- ❌ 禁止猜测外部库的实际 HTTP 请求量（如 `ak.stock_zh_a_spot_em()` 不是 1 次请求，底层走 `fetch_paginated_data` 分页拉取），必须追到 HTTP 源码层验证
- 代理系统会在运行时动态覆盖 akshare 原有函数（`http_patch.py.install_fast_patch()` 通过 `setattr` 替换 `sys.modules['akshare.*']` 下的函数为 `akshare_concurrent.py` 里的并发版）。遇到 akshare 函数行为异常时，**先查 `http_patch.py` 和 `src/proxy/akshare_concurrent.py`，不要跑到 pip 安装的 akshare 源码里找**
- `fetch_paginated_data()` proxy patch 用 `max_workers=min(8, len(pages))` 并发分页 + 每页 `time.sleep(random.uniform(0.5, 1.5))` 降速 + 结果按页码重排（dict 收集后按 pages 顺序 extend，避免并发完成顺序导致 DataFrame 行顺序不稳定）。另外有时间哨兵：非交易时段直接 raise `OutsideTradingWindowError` 放弃本轮；并发中途越过交易时段边界时 `stop_flag` 让剩余线程提前 return None。分析请求量时注意 8 并发 × 每页随机 sleep
- `PatchedSession.request()` 用 `while True` 无限重试（"永不放弃"设计），但**请求层面没有熔断**——当出口 IP 被封但代理 API 正常返回代理时，会无限烧 IP。代理 API 层面有完整的令牌桶 + 熔断 + 错误分类三层防护，请求层面没有。这是已知的架构限制
