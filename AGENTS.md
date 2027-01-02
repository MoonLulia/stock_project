# 项目规则导航

本项目规则已从单一 `AGENTS.md` 拆分为 **Trae 原生规则/技能体系**，按文件路径和场景自动加载，无需每次操作前通读全文。

## 规则文件（`.trae/rules/`，约束类，按 globs 自动注入）

| 文件 | 触发范围 | 内容 |
|------|---------|------|
| [redlines.md](.trae/rules/redlines.md) | 全局常驻（alwaysApply） | 核心判断铁律、PowerShell 5 / 编码安全、Git 动作与 push 红线、akshare 代理前置 |
| [python-style.md](.trae/rules/python-style.md) | `**/*.py` | 文件头规范（docstring/import/`__init__`）、异常处理 |
| [data-layer.md](.trae/rules/data-layer.md) | `src/data/**`、`src/utils/{storage,paths,code_normalize}.py` | 数据层契约、Parquet 目录命名、两层契约文件、数据文件查找 |
| [indicators.md](.trae/rules/indicators.md) | `src/indicators/**`、`src/data/tools.py` | 指标计算两条独立路径、列名速查、MA/RSI/KDJ/MACD/BOLL 公式、WINNER 筹码算法、精度一致性 |
| [trading-rules.md](.trae/rules/trading-rules.md) | `src/rules/**`、`src/live/engine.py`、`src/backtest/{worker,position}.py` | 费率共享模块、涨跌停识别、0.5% 容差、epsilon 防浮点抖动、一字板不卖、自动止盈 |
| [strategy.md](.trae/rules/strategy.md) | `src/strategies/**`、`src/core/*` | BaseStrategy 类结构、CLIENT_RULES 模板、买卖信号接口、回测 vs 实盘分离、数据流 |
| [engine.md](.trae/rules/engine.md) | `src/backtest/**`、`src/live/**`、`stock_backtest.py`、`stock_live.py` | 回测/实盘引擎工作流、买入 guard 链、多进程验证方法论 |
| [proxy.md](.trae/rules/proxy.md) | `src/proxy/**`、`src/utils/{proxy_config,account_mapping}.py` | 代理池、敏感信息脱敏、账户名抽象、三把锁、profile 阈值 |
| [gui-automation.md](.trae/rules/gui-automation.md) | `src/live/gui_automation.py` | 同花顺交易端 GUI 自动化铁律：**开篇「需求定位」= 需求是什么/在实现什么/做到什么程度/为什么膨胀 3 倍**，**「全流程主线」= 六阶段全链路与核心思想**（改 GUI 代码前先读这两节），后续各节为按主题归类的踩坑铁律与当前状态 |

## 技能（`.trae/skills/`，流程类，按场景触发）

| 技能 | 触发场景 |
|------|---------|
| [multiprocess-verification](.trae/skills/multiprocess-verification/SKILL.md) | 改多进程选股（worker_pool/engine detect_signal）后做确定性 + A/B 性能验证 |
| [git-history-sanitize](.trae/skills/git-history-sanitize/SKILL.md) | 从 git 历史彻底清除敏感信息（git filter-repo） |

## 核心模块职责速查

| 目录 / 文件 | 职责 |
|------------|------|
| `stock_backtest.py` | 回测入口：配置 → 指标加载 → 股票池解析 → 并行回测 → 绩效/Excel/Dash |
| `stock_live.py` | 实盘入口：代理补丁 → scheduler 盘中轮询 / 收盘结算 |
| `src/core/` | 策略基类 `BaseStrategy`、`FieldDef`、策略注册表 `registry` |
| `src/strategies/` | 各策略实现（继承 BaseStrategy，回测 + 实盘双接口） |
| `src/backtest/` | 回测引擎、worker、position、绩效计算、Excel 报告、股票池解析 |
| `src/live/` | 实盘引擎、scheduler、worker_pool、position_manager、pre_filter、gui_automation、交易动作 |
| `src/indicators/` | 指标计算（回测全量 88 列 / 实盘精简版）、WINNER 筹码算法 |
| `src/rules/` | 跨引擎共享规则：费率 `fees.py`、涨跌停 `limit.py` |
| `src/data/` | 数据层：fetcher / updater / loader / tools、akshare 契约 schema |
| `src/proxy/` | 代理池、http_patch、akshare 并发补丁 |
| `src/utils/` | 路径 `paths.py`、存储 `storage.py`、代码规范 `code_normalize.py`、代理配置 `proxy_config.py`、账户映射 `account_mapping.py` |
| `market_data/` | 本地数据缓存（**不要删**，回测/实盘都依赖） |
| `stock_indicators/` | 预计算指标 Parquet 缓存（收盘后全量重算写入） |

## 验证体系（改代码前后必看）

| 目录 / 文件 | 用途 | 运行方式 | 副作用 |
|------------|------|---------|--------|
| `tests/` | **回归门禁**：程序自己断言 PASS/FAIL，零副作用 | `.venv\Scripts\python.exe -m pytest` | 无（不截屏/不点击/不下单） |
| `pytest.ini` | pytest 配置：`testpaths=tests`、`pythonpath=.`（让 `from src.xxx` 可导入） | — | — |
| `scripts/` | **真机诊断工具**：输出证据由人判断，按需手动跑 | `.venv\Scripts\python.exe scripts\<脚本名>.py` | 接管鼠标键盘、启动真实交易端 |

现有用例与工具：

| 文件 | 内容 |
|------|------|
| `tests/test_gui_automation.py` | GUI 自动化控制流契约（1 个 pytest 用例 / 6 个用例组 / **运行时共 33 次断言**：买入侧 P/Q/R/S/T、卖出侧 U/V、读回侧 W/X `read_orders`）。改 `exit_*`、下单循环、`take_stock_screenshots`、`_detect_order_rejected`、数量框复核、代码框输入、任何 `read_*` 读回后必须全绿 |
| `scripts/` 下 10 个真机工具 | 按用途分四类：**页面清点** `probe_trade_pages`；**控件行为** `probe_ratio_quantity` / `probe_code_box_input` / `probe_popup_identity`；**缺口取证** `probe_buy_reject` / `probe_sell_zero_ratio`；**端到端链路** `probe_order_cancel_loop` / `probe_multi_order_cancel` / `verify_buy_guard` / `verify_order_reject`。全部会接管鼠标键盘、启动真实交易端，手动按需跑 |

> ⚠️ **禁止把有副作用的脚本放进 `tests/`**：pytest 按 `test_` 前缀自动收集，会在无人值守时启动券商客户端下单。诊断工具命名不要以 `test_` 开头。
> 根目录的 `/test_*.py` 仍被 `.gitignore` 忽略——那是**一次性探针**的位置，用完即删，不要在那里做长期工具。

## 本地敏感文件（绝不进 git）

| 文件 | 内容 |
|------|------|
| `proxy_config.toml` | 代理 API 凭证（`proxy_api_url` / `authKey` / `password`） |
| `account_mapping.toml` | 抽象账户标识 → 真实姓名缩写/券商截图文件名 |
| `assets/` | 同花顺交易端 GUI 模板截图（含账号名） |
| `market_data/runtime` 下 csv | 交易日志、持仓、资金流水 |
| `output/` | 回测 Excel、日志等运行产物 |
