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

**2027-01-02 变更**：`tests/`（mock 回归用例）、`pytest.ini`、`scripts/`（真机探针）、根目录 `test_flow_full.py` 已全部删除。当前**没有任何自动化回归门禁**。

| 需要验证什么 | 现在怎么做 | 副作用 |
|------------|---------|--------|
| 代码逻辑有没有改坏 | 只能靠交易时段真机实测确认；不得凭「以前测过」当证据 | 真实下单，不可逆 |
| 想复验某条历史界面事实 | 按 `.trae/rules/gui-automation.md` 对应坑位的记录重写根目录临时脚本 | 取决于脚本内容 |

临时脚本运行方式：`.venv\Scripts\python.exe test_xxx.py`（直接执行）。

> ⚠️ **禁止用 pytest 运行根目录任何文件**：`pytest test_xxx.py` 会真的执行脚本内容，而根目录脚本可能是会接管鼠标键盘、启动交易端、下单的真机脚本。根目录 `/test_*.py` 仍被 `.gitignore` 忽略——那是**一次性探针**的位置，用完即删。

## 本地敏感文件（绝不进 git）

| 文件 | 内容 |
|------|------|
| `proxy_config.toml` | 代理 API 凭证（`proxy_api_url` / `authKey` / `password`） |
| `account_mapping.toml` | 抽象账户标识 → 真实姓名缩写/券商截图文件名 |
| `assets/` | GUI 模板截图（含账号名）：`button_pictures/trade`（同花顺交易端）、`button_pictures/wechat`（微信）、`button_pictures/backtest`（Excel） |
| `market_data/runtime` 下 csv | 交易日志、持仓、资金流水 |
| `output/` | 运行产物：`logs/`（交易/回测日志）、`backtest_reports/`（回测报告 Excel + 配套截图）、`wechat_report_screenshots/`（盘后微信汇报的持仓/成交截图） |
