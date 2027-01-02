---
alwaysApply: true
---

# 全局铁律（始终生效）

本规则对当前项目的所有 AI 操作始终生效。任何 RunCommand / Edit / Write / DeleteFile / 甚至思考策略之前，都必须先过一遍本规则。领域相关约束由其他 `.trae/rules/*.md` 按文件路径自动注入，本文件只放**每次操作都不可豁免**的红线。

## 运行指令

- 所有命令在项目根目录 `D:\Personal\Code\Python_Project\Stock_Files\stock_project` 下执行。
- **所有 Python 命令必须用 `.venv` 里的 Python**：`.venv\Scripts\python.exe`，禁止系统全局 Python 或裸 `python`/`pip`。
- 运行回测：`.venv\Scripts\python.exe stock_backtest.py`；运行实盘：`.venv\Scripts\python.exe stock_live.py`；跑子模块：`.venv\Scripts\python.exe -m src.<路径>.<模块名>`（项目根目录下执行，自动走绝对 import）。
- 语法检查：`.venv\Scripts\python.exe -m py_compile <文件路径>`。
- **stock_backtest.py 会启动 Dash 阻塞**：设 `$env:DASH_DISABLE = '1'; .venv\Scripts\python.exe stock_backtest.py`。禁止用 blocking:false + StopCommand 绕过。没有 argparse，`--help` 被忽略。
- **cwd 持久性**：同一个 RunCommand 内 `cd`/`Set-Location` 后后续命令在新目录执行；不同 RunCommand 之间每次从项目根目录重新开始。绝大多数命令不需要 cd。
- 实盘程序交易日任何时间都可启动（开盘前自动 sleep 等 09:30；非交易日直接退出），入口用 `is_trading_day()` 校验。

## 环境元信息（AI 必须知道的环境层级）

| 层级 | 实际情况 | 为什么 AI 需要知道 |
|------|---------|------------------|
| 主 IDE | **PyCharm**（IntelliJ 内核） | 路径 API 是 IntelliJ 体系 |
| AI 工具层 | **Trae 插件**（嵌在 PyCharm 里） | Read/Edit/RunCommand 是 Trae 插件提供的，不是 PyCharm 原生 AI |
| 终端 | PyCharm 内置终端，shell = **PowerShell 5.1** | PS5 语法禁忌表的来源；编码**不由 PyCharm 决定**——人工开的终端靠 PowerShell profile，AI 的 RunCommand 靠 Trae 宿主启动参数，详见「编码与输出假象」 |
| 编码/格式化 | `.editorconfig` 锁定 `charset=utf-8` + `end_of_line=lf` + `trim_trailing_whitespace=true` + `insert_final_newline=true`（`*.md` 例外不去尾空格）；`.gitattributes` 再锁一层 `eol=lf`；git `core.autocrlf=input` | 跨环境 clone 后自动生效，无需手动改 IDE 设置 |

## 核心判断原则

1. **暂时凑合 = 永久债**；根治是唯一正路（改代码 / 改配置 / 写进规则）。
2. 能根治不用绕过；禁止 blocking:false 等 Stop、换写法换 shell、写临时文件不治根因。
3. 环境/命令坑必须实测写死，别假设环境行为。
4. 事前预判 > 事后补救。

## AI 输出格式铁律（防折叠）

- **重要解释/结论/说明必须放在纯文本回复里**，禁止与工具调用（RunCommand/Read/Edit 等）挤在同一条回复——文字贴着工具调用会被 Trae UI 折叠进"过程"块，用户不主动展开看不到。
- 需要"解释 + 执行工具"时分开两条：先发纯文本解释，工具跑完后再单独发纯文本结论；或工具调用单独发、解释/结论纯文本发。
- 判断标准：用户需要看到的内容（解释、结论、提醒、清单）一律纯文本；只有工具调用本身及其原始输出可以折叠。

## 🔴 事前预判（任何操作前强制）

1. **元认知自检**：我有没有在给自己开豁免权？有没有觉得"这次情况特殊"？有没有跳过某条规则心想"这次例外"？是不是正在改规则并觉得"规则优化不用遵守规则"？刚写/改过某条规则吗，此刻是否违反它？任何一个答案是"有"，立刻停下。规则制定者身份不豁免。
2. 用一句话说清意图。
3. 扫硬规则 + 工具-场景匹配。RunCommand 必须额外过三关：❌ 禁止 `python -c` 内联代码；❌ 禁止 Unix 命令（grep/wc/head/tail/awk/sed/touch/find）；❌ 引号嵌套不要超过两层（超了换 `test_xxx.py` 脚本）。
4. 文件/路径/编码安全：Edit 写精确 old_string；Write 会不会覆盖用户文件；路径是绝对路径；会不会碰 UTF-8 中文文件被 PS 写坏。
5. 后续 Git 步骤预告：commit message 用 `<type>(<scope>): <中文简述>`。
6. RunCommand 后强制扫根目录（`Get-ChildItem -Directory` / `Get-ChildItem -File`），看有没有多出奇怪东西。

## 🔴🔴🔴 Edit/Write/DeleteFile 结束 → 立即 commit

工具返回成功后立刻执行 4 步，期间禁止任何文字输出（含对用户汇报、自我思维链）：
1. `git --no-pager status` 扫改动，确认无 `test_xxx.py` 等临时脚本残留
2. `git add <被修改文件路径>`
3. `git commit -m "<type>: <中文一句话说明>"`
4. `git --no-pager log -1 --oneline` 验证有新 hash

没 commit = 没完成。

## 🔴 push 红线

仅当用户明确说 push/推送才执行 `git push`。commit 是本地存档、可逆；push 是对公开 GitHub 仓库发布、几乎不可逆，必须人确认。push 前强制过「push 前检查清单」。

## 遇到问题统一处理流程

1. 承认问题 + 捕获完整错误（`2>&1`），禁止"报错是正常的"心理。
2. 拆三层根因（表层现象 / 中层技术原因 / 深层思维模式）+ 搜代码。
3. 判断根治手段并执行：代码 bug → 改代码；环境/配置 → 改配置；思维盲区/规则缺失 → 补进规则。
4. 可复现教训写进规则 + RunCommand 后扫垃圾目录。
5. 确认根治有效（重跑验证）。

## PowerShell 5 语法禁忌

- 多命令用 `;` 分隔，不要 `&&`。
- `Select-String` 没有 `-Recurse`（PS7 才有），用 `Get-ChildItem path -Recurse | Select-String -Pattern "foo"`。
- grep/wc/head/tail/which/awk/sed/touch 完全不存在；`ls`/`cat`/`rm`/`cp`/`mv` 是 PS 别名（行为不同）；`find` 是 cmd 的 FIND 搜字符串。
- 行数用 `(Get-Content file).Count`；退出码用 `$LASTEXITCODE`；命令替换用 `$var = cmd` 或 `$var = & cmd`。
- **❌ 禁止 `原生命令 | Select-Object -First N` 截断输出**。`Select-Object -First` 收够 N 个对象后会抛 `StopUpstreamCommandsException` **主动终止上游**；上游是 `git show` / `git log` 这类还在写大段输出的进程时，写管道失败被强杀，命令以 `-1` 退出（2027-01-02 实测 `git show <commit>:<file> | Select-Object -Skip 832 -First 20` 复现）。它截的是**上游进程**，不是输出文本，所以 `--no-pager` 也救不了。**根治三选一**：① 直接跑 git 命令不接任何截断，靠 AI 工具捕获层自己截断（截断发生在 git 正常退出之后，安全）；② 要定位某段内容用 `git ... | Select-String -Pattern "xxx" -Context 3,3`，`Select-String` 会读完整个流不会提前终止；③ 要精确行段就写 `test_xxx.py` 用 `subprocess` 读 bytes 再切行。同类高危还有 `git diff` / `git show` / `git log -p` / `Get-ChildItem -Recurse` 的输出。
- **❌ 硬性禁令：禁止任何 `python -c` 内联代码**。根治：写 `test_xxx.py`，RunCommand 只执行 `python test_xxx.py`。没有例外，哪怕一行也不准。
- `Out-File xxx.py` 写 Python 源码必须加 `-Encoding UTF8`（PS5 默认 GBK）。

## 编码安全（改代码唯一方式 = Edit 工具）

- **禁止 PowerShell 重写代码文件**：`(Get-Content).Replace | Set-Content` 会把 UTF-8 中文/emoji 破坏成 GBK 或无 BOM UTF-8，导致 `UnicodeDecodeError`。PowerShell 仅限读取（Select-String / Select-Object / git 输出）。
- **禁止 Edit 的 `replace_all=true`**：逐处精确 Edit 定位替换。
- **禁止任何脚本批量修改源码**（python -c / 临时脚本 / PS 重定向写文件）：源码只允许 Edit 逐个精确操作。脚本只允许只读扫描/验证。
- 编码/行尾转换前必须字节级验尸：`ReadAllBytes` 查 BOM（UTF-8=`EF BB BF`、UTF-16 LE=`FF FE`、UTF-16 BE=`FE FF`）+ 统计 NUL（`0x00`）字节数判断 UTF-16。禁止盲目按 UTF-8 读写。

## 编码与输出假象（git/终端中文显示）

**乱码根因在解码端用错编码，不是 git 存错了**。系统默认 ACP/OEMCP 是 936(GBK)，若终端没被钉成 65001，PowerShell 就会拿 GBK 去解码 git 输出的 UTF-8 字节，得到 `绉婚櫎` 这类典型 UTF-8→GBK 乱码。PS 内部字符串（`Write-Output "中文"`）不走这条解码路径，所以只有**外部命令输出**会中招。

**当前实际配置**（实测核对，不要照旧说法假设已就位）：

| 层 | 实际状态 | 说明 |
|---|---|---|
| git 全局 | `core.pager=less`、`core.quotepath=false`（已设）；`i18n.*` 未设 | i18n 两项默认就是 utf-8，不必显式设 |
| 用户环境变量 | `PYTHONIOENCODING=utf-8`、`PYTHONUTF8=1`（已设）；`LESSCHARSET` 未设 | git 启动 pager 时自带 `LESS=FRX`、`LV=-c`（探针实测确认，非文档推断），less 也能自探测 UTF-8 |
| PowerShell profile | **已建**：`C:\Users\bearc\Documents\WindowsPowerShell\Microsoft.PowerShell_profile.ps1`（纯 ASCII、无 BOM） | 设 `OutputEncoding/InputEncoding/$OutputEncoding`=UTF8 + `chcp 65001` + `$env:PAGER`=less 绝对路径（覆盖父进程注入的 `PAGER=more`） |

**profile 只对交互式 PS 生效，AI 命令宿主不受其影响**：Trae 的 RunCommand 宿主用 `-NoProfile -NonInteractive` 启动 powershell，**永远不加载 profile**；它自己在启动参数里就把 `OutputEncoding`/`InputEncoding` 设为 UTF-8、`chcp 65001`、并兜底设 `PYTHONIOENCODING`/`PYTHONUTF8`。所以 AI 跑命令的中文显示由宿主保证，profile 管的是**人手动开的终端窗口**。排查乱码时必须先分清是哪一种会话。profile 内容必须纯 ASCII 且无 BOM——PS 5.1 解析无 BOM 的 UTF-8 脚本时会把非 ASCII 字符读错，可能导致整个 profile 失效。

**为什么 `core.pager=less` 而不是 `cat`**：本机终端会注入 `PAGER=more`，而 `more.com` 按本地代码页处理字节，是中文乱码的第二个来源。git 分页器优先级 `GIT_PAGER > core.pager > PAGER > 默认 less`，设 `core.pager=less` 可覆盖该注入值，改用 Git 自带 UTF-8 友好的 less。非 tty（AI 工具捕获、管道、重定向）时 git 自动跳过分页器，**不会阻塞 AI**；仅人手动在终端敲 git 时才进分页界面（按 `q` 退出）。

**如果乱码再现**：
1. 先确认终端代码页：`chcp` 与 `[Console]::OutputEncoding.CodePage` 都应为 65001
2. 立即修复当前会话：`[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; chcp 65001`
3. profile 已建（仅 PS5.1 生效；若将来用 PS7，需另建 `Documents\PowerShell\Microsoft.PowerShell_profile.ps1`）。仍乱则先确认该会话没被 `-NoProfile` 跳过：`powershell -Command { $env:PAGER }` 应返回 less 绝对路径，`chcp` 应为 65001

**输出截断与 pager 无关**：截断来自 AI 工具的输出捕获层（有长度上限），调 `core.pager` 无效。改动多时在命令里加 `--no-pager` 减少无关输出即可。

## Git 动作链硬事实

**commit message 规范（Conventional Commits）**：`<type>(<scope>): <中文简述>`。type 固定用：feat / fix / refactor / docs / chore / perf / test（禁止自造 `cleanup:` 等）。scope 可选，标注影响模块。commit 后 `git --no-pager log -1 --oneline` 验证。

**push 前检查清单**（公开仓库，逐项过）：`git ls-files` 确认无 `proxy_config.toml` / `cookie` / `account_mapping.toml` / `wechat_config.toml` / `assets/` / `market_data/runtime` 下 csv / `output/`。快速总检：`git ls-files | Select-String -Pattern "proxy_config\.toml|cookie|account_mapping\.toml|wechat_config\.toml|^assets/|market_data/runtime|^output/"` 应为空。有命中先修 `.gitignore` + `git rm --cached`。

## 文件/目录存在性验证铁律

只用 PowerShell `Test-Path` / `Get-ChildItem` 判断磁盘存在性。**禁止**用 Glob 子目录递归 pattern（本环境对含子目录 pattern 会失效返回 No file found）和 `git ls-files`（未跟踪 ≠ 不存在）判断存在。

## 目录命名规范

新建目录前先判类型，按类型定单复数，**禁止随手起名**。单复数本身不是问题，同一类型内不一致才是问题——读者每次都得重新猜「为什么这个是复数」。

| 目录类型 | 判据 | 风格 | 实例 |
|---------|------|------|------|
| **归档桶** | 会不断累积 N 个异质产物 | **复数** | `output/logs`、`output/backtest_reports`、`output/wechat_report_screenshots` |
| **数据集** | 名字就是它装的那张表/那类数据 | **单数** `<主体>_<内容>` | `market_data/raw/stock_daily_hist`、`etf_daily_hist`、`index_daily_hist`、`stock_cyq`、`stock_meta`、`index_cons`、`board_cons_raw`、`stock_fund_flow`、`stock_indicator` |
| **角色/状态区** | 描述区域扮演的角色，不是里面有多少个东西 | **单数** | `market_data/raw`、`market_data/runtime` |
| **不可数/集合名词** | 英文本身不分单复数 | 原样 | `src`、`assets`、`output`、`market_data`、`scratch` |
| **功能子目录** | 按使用它的功能模块划分 | **功能名，单数** | `assets/button_pictures/trade`、`wechat`、`backtest` |

**命名三条硬约束**：

1. **常量名 = 目录名大写，禁止有损缩写**。`STOCK_DAILY_HIST_DIR` 对 `stock_daily_hist`、`STOCK_META_DIR` 对 `stock_meta`；不准出现 `META_DIR`（丢了主体 `stock`）、`STOCK_DAILY_DIR`（丢了 `hist`）这类反推不出路径的名字。
2. **同物必须同名**。禁止一个东西两套叫法，也禁止 `msg` 这类有损缩写。微信模块曾 `message` 与 `wechat` 并存（`start_message_app` / `ASSETS_GUI_MESSAGE_DIR` vs `wechat_report_screenshots`），**已全部统一为 `wechat`**：目录 `assets/button_pictures/wechat`、常量 `ASSETS_GUI_WECHAT_DIR`、函数 `start_wechat_app` / `find_wechat_target`、模板 `wechat_account_picture.png`；废弃的 `send_current_trade_message` 已删除；盘后汇报入口 `send_stock_message_all` 已正名为 `send_daily_trading_report`（旧名 `all` 实指遍历账户而非全部股票、`stock` 与 `message` 皆歧义）；按键发送函数 `_send_wechat_msg` 已正名为 `_press_wechat_send_shortcut`（旧名两个错：`msg` 是 `message` 有损缩写，且它并不发送内容——内容由调用方 `pyperclip.copy` + `ctrl+v` 粘好，它只按 `alt+s` 触发发送）。
3. **通用词目录是垃圾场诱因**。`screenshots`、`temp`、`misc`、`data` 这类无归属的名字，谁都想往里塞。必须加限定词（`wechat_report_screenshots` 而非 `screenshots`）。

## 临时文件铁律

临时验证脚本直接放项目根目录，命名 `test_xxx.py` / `experiment_xxx.py`（已被 `.gitignore` 的 `/test_*.py` 覆盖）。不放 `.tmp/` 子目录（会让路径拼接多一层）。commit 前 `git --no-pager status` 扫残留。

**项目不设 `tests/` 与 `scripts/` 目录**（2027-01-02 已整体删除）：原 mock 回归用例与真机探针脚本已移除。需要验证时一律在根目录写 `test_xxx.py` 临时脚本，跑完即删。

- **临时脚本命名禁止用 `test_` 前缀冒充测试**：根目录 `test_xxx.py` 里可能是真机脚本（会接管鼠标键盘、启动交易端、可能下单）。**禁止用 `pytest` 直接运行根目录任何文件**（`pytest test_xxx.py` 会执行真机脚本），只允许 `.venv\Scripts\python.exe test_xxx.py` 直接执行。

临时脚本的**产物**（探索截图、调试文本、中间结果等用完即弃的文件）一律写 `scratch/`（`paths.py` 的 `SCRATCH_DIR`），禁止写 `output/`。原因：`output/` 是程序正式产物目录，只含 `logs/`、`backtest_reports/`、`wechat_report_screenshots/` 三个子目录，清理时严禁触碰；探索垃圾混进去会导致误删。`scratch/` 整个被 gitignore 忽略，探索完成后立即整目录清空，不残留。

## 使用原则（能不用 shell 就不用 shell）

- 文件搜索/代码扫描优先用 Glob/Grep 工具；逻辑验证优先写根目录 `test_xxx.py` 临时脚本跑；只有单条 git/py_compile 这类才直接 RunCommand。
- 遇到任何 Unix 命令（wc、grep、ls、cat、rm、cp、tail、head、find...），第一反应是"PS5 有没有等效原生命令？"——绝大多数没有，99% 用 Glob/Grep 工具或 PowerShell 原生命令搞定。

## 网络请求铁律（akshare / 东方财富接口）

任何 akshare 网络调用或东方财富 API 访问，第一行必须先装代理补丁，否则 100% 被限流/断开：

```python
from src.proxy.http_patch import install_patch
install_patch(fast=True)
```

唯一例外：`stock_live.py` 入口已装，它 import 的模块不用重复装。

## 规则文件维护（强制）

本项目的规则已拆分为 `.trae/rules/*.md`（约束类，按 `globs` 绑定文件路径自动注入）+ `.trae/skills/*/SKILL.md`（流程类，按场景触发）。维护时遵守：

- **改代码后必须同步检查规则文件**：任何行为、阈值、函数签名、数据流向变更，都要检查对应的 `.trae/rules/*.md` 是否需要同步更新。**禁止代码与规则文件分开单独 commit**——涉及同一改动的代码和规则更新必须同一次 commit 一起提交。
- **废弃规则必须删除**：规则所约束的前提条件不存在了（模块删除、函数重命名、参数废弃），对应规则条目必须一并清理，禁止留"僵尸规则"误导后续开发。
- **写规则文件的自身禁令**：
  - 禁止写精确代码行号（`worker.py:1234` 这种会随改动失效，用"函数名 + 文件"定位）
  - 禁止流水账式平铺（按"是什么 / 为什么 / 怎么改"分层）
  - 禁止有序列表从 0 开始（markdown 里 `0.` 会渲染成 `1.`，必须从 `1.` 写）
  - 禁止用 `*.py` 这类无法精确匹配的 glob 定位（规则文件用 `globs` 前先确认实际文件路径存在）
