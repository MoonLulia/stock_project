---
description: 账户映射表（account_mapping.toml）、账户名脱敏、抽象账户标识、交易密码安全边界
alwaysApply: false
globs: "src/utils/account_mapping.py"
---

# 账户映射与脱敏规范

## 数据源与加载模块

**唯一数据源**：本地 `account_mapping.toml`（仅存本地、绝不提交 git，已在 `.gitignore`）。原 `account_core_data.csv` 已废弃，账号/密码已合并进 toml。字段含义已体现在字段名中，详见文件顶部注释：

| 字段 | 含义 |
|------|------|
| `account_select_screenshot` | xiadan 账户选择下拉菜单中该账户所在行的截图，模板匹配（confidence 0.95）定位点击选账户 |
| `display_name` | 向用户展示的真实显示名，仅日志/界面展示，不参与业务判定 |
| `fund_account_number` | 资金账号（登录后显示），用其尾号 4 位校验是否选对账户 |
| `broker` | 证券公司全名，用于校验与同券商歧义判断 |
| `opening_branch` | 开户营业部 |
| `trade_password` | 交易密码，仅密码框为空时兜底填入 |

**加载模块**：`src/utils/account_mapping.py`。`load_mapping()` 首次调用才读文件并缓存整表；`get_account_screenshot(account_key)` / `get_account_display_name(account_key)` 查表返回真实值；`get_account_match_targets(account_key)` 返回 `(资金账户尾号4位, 证券公司名)`（只读 `fund_account_number`/`broker`，**绝不读取交易密码**），供测试验证登录后账号是否选对；`get_account_password(account_key)` 读 `trade_password` 返回密码字符串。`account_mapping.toml` 缺失时静默降级返回 None（不抛错），保证新 clone 者无本地映射也能启动。

## 抽象账户标识（全项目唯一合法值）

**核心原则**：真实姓名缩写、券商全名、资金规模等敏感信息**只存在于本地敏感文件、绝不进 git**。代码、runtime CSV、日志全链路只用抽象账户标识。

全项目唯一合法值：`信达证券账户A`、`信达证券账户B`、`南京证券账户A`、`模拟炒股账户A`。以下位置必须统一用这四个抽象标识，禁止写真实姓名缩写或券商全名：
- 策略白名单 `allowed_accounts`、`StockOverride.accounts` 示例
- engine.py 手续费门槛映射的 key
- position_manager.py 各层 guard 的账户匹配
- runtime CSV 的「账户类型」列、交易日志文本

## 消费点

`src/live/gui_automation.py` 的 `select_account_action()` 用 `get_account_screenshot(account_type)` 取专属截图模板匹配选账户；`_fill_login_password()` 用 `get_account_password(account_type)` 取交易密码（仅密码框为空时兜底，xiadan 已填则跳过）。具体行为细节（选账户 confidence 阈值、填密码检测逻辑、验证码处理）见 gui-automation 规则。密码缺失时打 warning 并跳过（交后续超时重启兜底），不会填错东西。真实显示名仅用于向用户展示，不参与业务逻辑判定。

## 安全边界

- `trade_password` 仅在内存中流转，**绝不打日志、不写文件、不落盘、不参与任何展示**
- `account_mapping.toml` 含真实资金账户/券商/交易密码，是高敏感文件，受 `.gitignore` + push 前检查清单（见 redlines）双重防护，绝不进 git
- 历史敏感内容清除（git filter-repo）见技能 `git-history-sanitize`
