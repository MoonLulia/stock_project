# AGENTS.md — 项目规则

> **AI 第一守则**：开始任何工作前，必须先完整读完本文件（从头到尾，不能只看 Banner 开头）。跨会话失忆，这是唯一持久的规则文件。读完输出「✅ AGENTS.md 完整读完」再动手。

---

## 📚 运行指令（快速启动）

所有命令必须在项目根目录 `D:\Personal\Code\Python_Project\Stock_Files\stock_project` 下执行。
**所有 Python 命令都必须使用 `.venv` 里的 Python，不要用系统全局 Python！**

| 用途 | 命令 |
|------|------|
| 运行回测 | `.venv\Scripts\python.exe stock_backtest.py` |
| 运行实盘 | `.venv\Scripts\python.exe stock_live.py` |
| 单独跑预计算 | `.venv\Scripts\python.exe -m src.indicators.indicator_precompute` |
| 单独跑任意子模块 | `.venv\Scripts\python.exe -m src.<路径>.<模块名>`（项目根目录下执行，自动走绝对 import） |
| 语法检查 | `.venv\Scripts\python.exe -m py_compile <文件路径>` |
| 安装新依赖 | `.venv\Scripts\python.exe -m pip install <包名>` |

**绝对不要**直接用 `python xxx.py` 或 `pip install xxx`——系统 Python 没有依赖。

**`stock_backtest.py` 启动 Dash 阻塞**：**根治**（代码级）：设置环境变量 `DASH_DISABLE`。命令：`$env:DASH_DISABLE = '1'; .venv\Scripts\python.exe stock_backtest.py`。回测 30 秒完成，Excel 报告照常生成在 `output/reports/`，Dash 不启就不阻塞。**禁止**用 blocking:false + StopCommand 绕过。**没有 argparse，`--help` 参数被忽略**。

**cwd 持久性**：`RunCommand` 的工作目录行为——
- **同一个 RunCommand 内**：`Set-Location` 或 `cd` 之后，后续所有命令都在新目录执行（相对路径全部跟着变）
- **不同 RunCommand 之间**：每次新命令从项目根目录重新开始，上一次的 cd 完全不生效
- 实用建议：绝大多数命令**不需要 cd**（直接写相对路径就行）；如果非要 cd，cd 完立刻把所有要跑的命令串在**同一个** RunCommand 里执行完

**实盘程序可以提前启动**：交易日任何时间（08:00、09:00、午休、收盘后）都允许启动——开盘前会自动 sleep 等待 09:30，收盘后会走数据更新分支然后退出。非交易日（周末/法定节假日/调休）启动直接退出。入口校验用 `is_trading_day()`（查 trade_calendar Parquet，覆盖法定节假日+调休），不看具体时间。

---

## AI 行为铁律

### 核心判断原则（价值基准）

1. **暂时凑合 = 永久债**——你今天绕过的坑，下次 AI 从零开始会再踩一遍。**根治是唯一正路**：改代码、改配置、写进 AGENTS.md
2. **能根治不用绕过**——任何"临时方案"都等于把同样的坑留下去。根治的三种手段：改代码、改配置、写进 AGENTS.md。绕过的三种手段（禁止）：blocking:false 等 Stop、换写法换 shell、写临时文件但不根治根因
3. **环境/命令坑必须实测写死**——网上查不到 Trae RunCommand 剥引号、PS5 没有 Select-String -Recurse、backtest.py 没有 argparse 这些项目特有硬事实。**别假设环境行为，直接测，测完把结论写进 AGENTS.md**
4. **事前预判 > 事后补救**——任何操作之前必须过事前预判检查，比事后跑补救链省 10 倍时间

---

### 🔴 事前预判（任何操作之前强制通过）

触发条件：执行任何操作（RunCommand / Edit / Write / DeleteFile / git add / git commit）之前。

### 🔴🔴🔴 最高优先级：Edit/Write/DeleteFile 结束 → 立即 commit（禁止中间汇报）

- **触发事件**：Edit / Write / DeleteFile 工具返回成功（即一次代码或文档修改完成）
- **强制动作**：工具返回后，**立刻**按以下 4 步执行，期间**禁止产生任何文字输出**（包括对用户汇报、对自己的自然语言思维链输出）：
  1. `git --no-pager status` → 扫一眼改动清单，确认无 `test_xxx.py` 等临时脚本残留
  2. `git add <被修改文件路径>`
  3. `git commit -m "<type>: <中文一句话说明>"`（type 规范见「Git 动作链硬事实 → commit message 规范」）
  4. `git --no-pager log -1 --oneline` → 验证最后一行有新的 commit hash
- **完成判定**：只有这 4 步全部走完，才能给用户汇报。**没 commit = 没完成**
- **历史教训（已发生 2026-12-08）**：AI 改完 engine.py 后没 commit 就汇报"修复完成了"，用户直接反问"AGENTS.md 没说要自己提交吗？"——commit 红线原来写在第 87 行，与触发条件隔了 40 多节，AI 读完触发条件后注意力被后续规则分流，执行 Edit 时忘记了 commit 红线。**本次改位置就是为了让 commit 规则在触发条件下方第一眼可见**

### 🔴 push 红线（远程发布，AI 禁止擅自执行）

- **触发条件**：仅当用户明确说「push」/「推送」时才执行 `git push`。用户没发话，AI 一律不得 push。
- **为什么比 commit 严格**：commit 是本地存档、可逆（`reset`/`amend`/重写历史零成本零痕迹）；push 是向**公开** GitHub 仓库发布、几乎不可逆（GitHub 会保留被 force push 覆盖的旧 commit，可能已被第三方 fork/clone/抓取）。所以 commit 可自动（在可逆区），push 必须人确认（在不可逆区）。
- **push 前强制过「push 前检查清单」**（见「Git 动作链硬事实 → push 前检查清单」），确认无敏感内容被追踪后才执行。

**事前预判前置条件：先完整 Read AGENTS.md 全文（从头到尾）。** 这是硬触发链——没完整读完 AGENTS.md，连事前预判都不允许做。

1. **🔴 元认知自检：我有没有在给自己开豁免权？**——先问自己四个问题：① 我现在觉得"这次情况特殊"吗？② 我有没有在跳过某条规则并且心里想"这次例外"？③ 我有没有在做 AGENTS.md 相关工作并且觉得"这是规则优化，所以不用遵守规则"？④ 我最近刚写了/改了某条规则吗？此刻的操作有没有违反那条刚写的规则？规则制定者身份不豁免——规则写完的那一刻就开始约束任何人，包括写它的你。**如果任何一个答案是"有"，立刻停下来**。不管你在做什么，你的身份永远是被 AGENTS.md 约束的 AI，没有例外场景
2. **用一句话说清意图**——"我现在要对改完的 AGENTS.md 跑 py_compile 验证语法"
3. **扫硬规则 + 工具-场景匹配**——命令禁忌表、编码安全、本节以下的规则里有没有明确禁止这个操作的规则？这个工具是干什么的？用在什么上？匹配吗？（py_compile 是 Python 语法检查，用在 Markdown 上 = 不匹配；bash 命令如 `grep -r` = PS5 完全不存在）

   **如果这次操作是 RunCommand，必须额外过以下三个硬性检查**（历史上反复踩这三个坑）：
   - ❌ **有没有用 `python -c` 内联代码？**——绝对禁止。根治方案：写根目录 `test_xxx.py`。完整规则见「环境硬事实 → PowerShell 5 语法禁忌」
   - ❌ **有没有用 Unix 命令？**——grep/wc/head/tail/awk/sed/touch/find 在 PS5 里完全不存在。必须用 Glob/Grep 工具或 PS5 原生命令。完整列表见「环境硬事实 → PowerShell 5 语法禁忌」
   - ❌ **引号嵌套超过两层？**——AI 无法精确预测最终引号形态，立刻换 `test_xxx.py` 脚本方案。根因同「环境硬事实 → PowerShell 5 语法禁忌」
4. **文件/路径/编码安全**——Edit 有没有写精确 old_string？Write 会不会覆盖用户文件？路径是绝对路径吗？会不会碰 UTF-8 中文文件被 PS Set-Content 写坏？
5. **后续 Git 步骤预告**——如果这次操作最终要 commit，commit message 必须用 `<type>: <中文简述>` 格式（规范见「Git 动作链硬事实 → commit message 规范」）；commit 前扫 status；commit 后用 log 确认
6. **RunCommand 后强制扫根目录**——任何 RunCommand 返回后，立刻 `Get-ChildItem -Directory` 和 `Get-ChildItem -File` 看项目根有没有多出奇怪东西（PS parser 可能静默把参数名当目录创建，exit code 0 不报错）

---

### 🔴 遇到问题统一处理流程（脑内+手上一条链走完，不能跳步）

触发条件：任何报错 / 意外行为 / 命令返回非零 exit code / 输出与预期不符 / 自己也觉得"有点奇怪"的时候。

1. **承认问题存在 + 捕获完整错误输出**——禁止心理上的"假装正常化"（"这个报错是正常的"、"忽略就行"、"下次注意"）。**报错就是问题，没有"正常的报错"**。手上：用 `2>&1` 捕获完整 stderr
2. **拆三层根因 + 搜代码**——每拆一层问"为什么"：
   - 表层：直接现象（命令炸了、文件坏了、功能不对）
   - 中层：技术原因（工具用错了、参数传错了、环境缺东西）
   - 深层：思维模式（我为什么犯这个错？习惯性行为有缺陷吗？AGENTS.md 里有规则但我违反了吗？还是规则本身缺失？）
   手上：用 Grep / SearchCodebase / Read 搜代码找根因，**同时脑内挖深层思维模式问题**
3. **判断根治手段 + 执行根治**——根据深层根因决定：
   - 是代码 bug？→ 改代码
   - 是环境/配置问题？→ 改配置/环境
   - 是思维盲区/规则缺失？→ 补进 AGENTS.md（加新坑 + 规则正文加引用）
   禁止"换种写法绕过就完事"——绕过 = 积累技术债，下次会话从零开始再踩同样的坑
4. **可复现教训写入 AGENTS.md + 扫垃圾目录**——根治完代码/配置后，**如果这是一个可复现的教训，必须写进 AGENTS.md。只修代码不写 AGENTS.md = 没根治（下次 AI 进来还是会犯）。手上：RunCommand 执行后立刻扫 `Get-ChildItem -Directory` 和 `Get-ChildItem -File` 看根目录有没有多出奇怪东西
5. **确认根治有效**——重跑命令、看结果，然后继续当前工作流

---

### 硬性约束（不管报错不报错都必须遵守）

#### 文件头部规范（docstring + import）

##### Docstring 分层原则（PEP 257 + Google 风格）

**核心：每层 docstring 只说该层该说的事，禁止越界复述。**

| 层级 | 必须回答 | 不该回答 |
|------|---------|---------|
| **模块** | 是什么、为什么存在、边界/约束 | 函数的实现细节、参数说明 |
| **类** | 是什么、为什么存在、与其他类的关系 | 方法内部的实现 |
| **函数** | 做什么、参数、返回值、副作用、边界条件 | 每一行代码在干什么 |

###### 模块 docstring（PEP 257）

**默认单行风格**（项目 ~87.5% 的模块适用）：

```python
"""实盘交易引擎核心：交易循环驱动 + 策略调度与信号判定。"""
```

- 一句话说清**模块用途**（不是"文件描述"）
- 位置：文件最顶部，紧跟 shebang/encoding 声明（如有）

**多行风格（仅当模块有复杂设计决策时使用）**：

```python
"""原子化存储工具：安全读写 CSV / Parquet。

本模块是项目唯一的磁盘 DataFrame 读写入口，在 pandas 裸 API 之上
提供了原子写入、CSV 代码列类型安全、Parquet mmap 跨进程共享三层保障。
所有磁盘读写必须通过本模块，禁止直接调用 pd.read_csv / .to_csv。
"""
```

- 短摘要（1 行）→ 空行 → 高层概括（不展开函数实现细节）
- **禁止** 在模块 docstring 里复述函数 docstring 已经写过的实现细节（如 "原子写入用 tmp + os.replace"、"dtype=str 强制" 等）——这些是 `atomic_write_csv` / `read_csv_safe` 各自 docstring 该写的事
- **何时用多行**：模块本身有"唯一入口"、"禁止绕过"、"架构分层决策"等需要提前声明的边界规则时

**硬性禁止**：
- ❌ `@file:` / `@description:` 伪标签——Python 有 `__file__`，IDE 能显示文件名，伪标签易过时且无工具解析
- ❌ 模块 docstring 里写函数级别的实现细节（如具体用了哪个 API、哪个参数、哪个阈值）——读者在模块头扫一眼就能看到，滚两行到函数定义又能看到一遍，重复浪费

**例外**：`src/strategies/*.py`（活跃策略文件）不写模块 docstring——策略的规则说明已由 `CLIENT_RULES` 字符串承担，避免双处维护

###### 函数 docstring（Google 风格，强制）

所有公开函数/方法必须写 docstring，内部私有函数（`_` 前缀）可省略但建议写关键边界条件。

```python
def atomic_write_csv(df: pd.DataFrame, path: Union[str, Path], **kwargs) -> None:
    """原子写入 CSV。

    安全措施：
      - 先写 .tmp 临时文件 → os.replace 原子替换，进程间并发不会读到半截文件
      - 自动 index=False + encoding='utf-8-sig'（Excel 打开无乱码）
      - 委托 code_normalize.normalize_code_cols 规整代码列（不修改传入 df）

    Args:
        df: 要写入的 DataFrame
        path: 目标文件路径（.csv 后缀可省略）
        **kwargs: 透传给 pd.DataFrame.to_csv 的其他参数

    Raises:
        OSError: 目标路径无写入权限或磁盘满

    Note:
        不修改传入的 df——normalize_code_cols 内部做了 copy()，调用方可安全复用原 df
    """
```

**强制规则**：
- 第一行一句话说清函数做什么（简短摘要）
- Args / Returns / Raises / Note 按需出现，不是必须全写
- **类型注解优先**：参数/返回类型已经在函数签名里写了 `def foo(x: int) -> str`，docstring 的 Args 里**不要重复类型**，只说用途
- **不写实现细节**：不说"我用了 os.replace"、"我调了 code_normalize.normalize_code_cols"——除非这个实现选择本身是重要的行为约束（如 Note 里写"不修改传入 df"）
- **边界条件必须写**：文件不存在返回什么？参数为空会怎样？副作用是什么？（如 `read_csv_safe` 必须写"文件不存在返回空 DataFrame 而非抛异常"）

##### 导入分组（PEP 8 三段式 + marker）

```python
# ---------- 标准库 ----------
import logging
import os
import threading
from datetime import datetime
from typing import List, Optional

# ---------- 第三方库 ----------
import pandas as pd
import akshare as ak

# ---------- 本地模块 ----------
from src.utils.paths import PROJECT_ROOT
from src.core.base_strategy import BaseStrategy
```

- 顺序固定：**标准库 → 第三方库 → 本地模块**（PEP 8 规定）
- 每组之间空一行，marker 与紧接的 import 之间不留空行
- 即使只有一组（如只有标准库），也要写 marker，保持全项目视觉一致
- 判断标准库：`import xxx` 里 `xxx` 是 Python `sys.stdlib_module_names` 里的模块（`logging`、`os`、`typing`、`datetime`、`abc`、`collections` 等）

##### `__init__.py` 与导入层级规范（强制）

**核心原则：公共 API 直接在子模块暴露，禁止在 `__init__.py` 层做无意义的重导出。**

###### `__init__.py` 的唯二合法用途

| 合法用途 | 示例 | 说明 |
|---|---|---|
| **有实际逻辑代码** | `src/strategies/__init__.py` 里的自动发现 + 懒加载代理函数 | 这不是"重导出"，是包本身承担了运行时逻辑 |
| **仅一个引导 docstring** | 所有其他包 `__init__.py` 形如 `"""数据层包：公共 API 在各子模块中直接导入。"""` | 没有任何 `from .xxx import` 重导出语句 |

**硬性禁止**：
- ❌ `from .submodule import SomeClass, some_func, __all__ = [...]` 这种纯重导出写法——制造了一层假门面，AI 跨会话会误以为符号来自包本身而跳转子模块定位
- ❌ `__all__` 列表——Python 会根据 `__all__` 决定 `from package import *` 的行为，但本项目从不使用 `import *`，所以 `__all__` 完全是噪音

###### 导入必须直达子模块

```python
# ✅ 正确：直达子模块
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

# ❌ 错误：包级重导出（已全局清理，禁止新增）
from src.core import BaseStrategy, FieldDef, register_strategy_class
```

**统一映射**：

| 符号 | 正确子模块路径 |
|---|---|
| `BaseStrategy` | `src.core.base_strategy` |
| `FieldDef` | `src.core.field_def` |
| `register_strategy_class` / `get_strategy_class` / `get_strategy_names` / `iter_registry_entries` | `src.core.registry` |

**例外仅一处**：`src.strategies` 包——`src/strategies/__init__.py` 有实际逻辑（自动发现所有策略文件、懒加载触发装饰器注册），且导出了 `_ensure_discovered` 内部函数。但即使这个包，也**只导出运行时必须暴露的符号**，不做额外重导出。

#### 异常处理

- `try/except Exception` 保护指标访问（回测/实盘引擎中 Parquet 缓存列可能缺失）
- 返回安全默认值（`False`, `None`, `0.0`）
- 禁止裸 `except:`

#### 编码安全

> ⚠️ **Edit 工具返回成功后，立即回到上方「🔴🔴🔴 最高优先级：commit 动作链」执行 4 步 git 操作，期间禁止向用户汇报**

- **禁止用 PowerShell 重写已有代码文件**：`(Get-Content file).Replace(...) | Set-Content file` 会把 UTF-8（带中文/emoji）文件破坏成 GBK 或无 BOM UTF-8，导致 Python `UnicodeDecodeError`。改代码只能用 Edit 工具做精确替换，PowerShell 命令仅限用于**读取**（Select-String、Select-Object、git 输出等）
- **禁止使用 Edit 工具的 `replace_all=true`**：多文件或多处修改时，逐个精确 Edit 定位替换。`replace_all` 会无差别替换所有匹配（包括注释、日志、字符串常量），极易误改。哪怕改的是同一个数字出现在 5 处，也逐个 Edit 手动定位
- **禁止任何脚本批量修改源码**：不管是 `python -c` 内联脚本、还是 `.tmp/xxx.py` 临时脚本、还是 RunCommand 里的 PowerShell 重定向写文件——**所有对 `.py` 源码文件的修改，一律只能用 Edit 工具逐个文件精确操作**。脚本批量修改极易产生：双空行残留、marker 错位、代码块边界计算错误、跳过文件等隐蔽 bug（2026-11-26 教训：脚本批量交换属性块导致双空行和 marker 缺失；2026-12-02 教训：用 PowerShell `Set-Content` 写的 Python 脚本处理 position_manager.py/engine.py 加 assert 校验，脚本里写死 4 空格缩进，但原文件 atomic_write_csv 行是在多层函数嵌套内（8-12 空格），导致 assert 行比 atomic_write_csv 多 2 空格产生 IndentationError，必须 git checkout 两个文件后重跑正确版本）。脚本只允许用于**只读扫描/验证**（如统计某个模式在哪些文件出现），绝不允许用于写回修改
- **编码/行尾转换前必须字节级验尸，禁止盲目用 UTF-8 读写**：`[System.IO.File]::ReadAllText($f)` 默认按 UTF-8 解码，遇到非 UTF-8 编码文件会静默破坏。转换任何文件的行尾/编码前，先 `ReadAllBytes` 读字节验尸：查开头 BOM（UTF-8=`EF BB BF`、UTF-16 LE=`FF FE`、UTF-16 BE=`FE FF`），并统计 NUL（`0x00`）字节数——UTF-16 的每个 ASCII 字符后都跟一个 `0x00`，NUL 大量存在即说明是 UTF-16。**2026-12-21 教训**：统一行尾时把 UTF-16 LE 的 `requirements.txt`（BOM `FF FE`、170 个 NUL）当 UTF-8 读写，破坏成「ÿþ+每字符后 NUL」的损坏文件（376→345 字节，pip 无法读取）。正确流程：字节验尸确认真实编码 → 按真实编码解码 → 转 LF → 写 UTF-8 无 BOM

#### 🔴 费率计算：全局共享模块

**费用计算是跨回测+实盘的共享模块**——`src/rules/fees.py` 提供统一口径的费率函数，回测 `PositionManager` 和实盘 `position_manager.py` 都调它：
- `calc_buy_fees` / `calc_sell_fees` — 单笔费用计算（佣金万2.5 最低5元 + 过户费万1 + 印花税万5 卖出单边）
- `calc_buy_total_cost` — 买入总成本（含买入手续费）
- `calc_sell_proceeds_and_profit` — 卖出净收入 + 实际盈亏（按卖出比例分摊买入成本）
- `calc_max_buy_units` — 可用资金精算最大可买数量（先粗估再精确迭代试算，确保总支出 ≤ 可用资金）

**铁律**：费率调整只改 `fees.py` 一处。回测 `PositionManager` 和实盘 `position_manager` 禁止各自硬编码费率或复制计算逻辑——如果在回测/实盘代码里看到 `0.00025` 之类的裸数字，直接改成调 `fees.py` 的函数。

> 同一套独立原则在**指标计算层**的应用见「数据层 → 指标计算（回测 vs 实盘两条独立路径，互不干扰）」（指标计算是独立的，不走共享）。

### 🔴 代码-文档同步 & AGENTS.md 自身写作规则（强制）

AGENTS.md 记录的内容范围：硬编码数值（如 proxy threshold、熔断阈值、涨跌停容差）、函数名、文件路径、行为描述（如"盘中不 sleep"）。

#### 🔴 任何操作前的前置强制条件（每次必做）

> 以下是实测后补上的最关键约束——AI 在同一个会话里改 AGENTS.md 时，会因为"我已经读过了"的幻觉跳过完整阅读，导致违反自己写的规则。后来发现这个问题不仅限于改 AGENTS.md，是**所有操作的通病**：跑回测、改代码、RunCommand 之前都可能因为"我记得规则是什么"而跳过完整阅读。

- **任何操作之前（RunCommand / Edit / Write / DeleteFile / Grep / Glob / 甚至思考策略），必须先用 Read 工具完整读一遍 AGENTS.md 全文**（从头到尾，不是只读 Banner 或要改的区域）。不管你是不是刚读过、不管你是不是"知道里面有什么"、不管你是不是在同一个会话里——**完整读一遍是所有操作的前置硬性要求**。实测：跳过完整阅读 = 90% 概率违反规则
- 完整读完后，先在对话里输出一行"✅ AGENTS.md 完整读完"，然后才能开始任何动作（事前预判、Edit、RunCommand、甚至内部思考）

#### 写 AGENTS.md 自身的禁令（本文件自己怎么写）

- ❌ **禁止写精确代码行号**：行号随代码改动必然过期。引用代码位置用**函数名 + 逻辑描述**（如 `execute_buy` 函数内持仓去重 guard）
- ❌ **禁止写开发流水账、版本历史、调参过程**：只写规则和结论
- ❌ **禁止代码与文档分开 commit**：代码改动和 AGENTS.md 里被它影响的条目，必须一起改、一起 commit
- ❌ **禁止 CommonMark 有序列表从 0 开头 / 不连续**：`1. 2. 3.` 必须从 1 连续编号，不能 `0.` 开头、不能跳号、不能重复。优先级用 emoji（🔴）或括号标注，不搞编号插队

#### 代码改动后的同步要求

- ✅ **改代码后必须检查 AGENTS.md 是否需要同步更新**：用 Grep 工具搜被改函数名/列名/路径，找出所有引用了被改内容的条目，逐条确认是否需要同步更新

#### 🔴 废弃规则清理（强制）

- 如果某条规则的前置条件已不存在（如编码环境已修复导致原规则失去存在理由、上游 API 已改名导致旧契约无效），**必须在发现时显式删除或重写**，禁止残留过期规则
- 代码改动涉及公开函数签名、类名、文件路径变更时，**强制 Grep AGENTS.md 检查所有引用点**，不允许"改了代码但忘了改文档"

---

## 📚 架构视图

### 核心模块职责速查

| 模块 | 路径 | 职责 |
|------|------|------|
| 核心层 | `src/core/` | BaseStrategy、register_strategy_class、FieldDef（零业务依赖） |
| 策略实现 | `src/strategies/` | 每个文件 = 一个完整策略类（中文文件名，自动发现注册） |
| 指标计算 | `src/indicators/` | KDJ/MA/LWR/RSI/BOLL 等数学公式 |
| 回测引擎 | `src/backtest/` | 回测编排/单股回测/持仓管理/批量并行/绩效/Excel 报告 |
| 实盘引擎 | `src/live/` | 调度器/选股/买入/卖出/通达信 GUI 自动化/进程池/**pool_resolver 股票池解析** |
| 数据层 | `src/data/` | fetcher（akshare抓取）/ loader（读Parquet）/ updater（批量更新） |
| 代理层 | `src/proxy/` | proxy_pool.py（代理池）+ http_patch.py（猴子补丁安装器）+ akshare_concurrent.py（并发分页实现） |
| 可视化 | `src/dashboard/` | Dash 回测报告 + 实盘监控 |
| 业务规则 | `src/rules/` | 费率/涨跌停/化境卖出/选股过滤（人类制定的交易规则，跨回测+实盘共用） |
| 开发工具 | `src/utils/` | 路径常量/CSV+Parquet原子读写/日志/敏感信息（领域无关的辅助工具） |
| 入口脚本 | `stock_backtest.py` / `stock_live.py` | 回测 / 实盘启动入口 |

### 数据目录（**不要删**，除非你清楚知道丢了什么）

| 目录 | 内容 | 删除后果 |
|------|------|---------|
| `market_data/raw/` | 原始行情 Parquet（日线/资金流/指标缓存/筹码/板块等） | 日线/ETF/指数/指标缓存可以通过 akshare 重拉重算；但 **stock_cyq（筹码快照）、board_cons_raw（板块历史成分）、stock_fund_flow（远期资金流）** 接口只返回当前/近期数据，**删了就是永久丢失** |
| `market_data/runtime/` | 实盘运行时 CSV（账户/持仓/交易日志/选股） | **绝对不要删**——这些是 position_manager/engine 自己写的实盘状态，不是从 akshare 拉的，删了没有任何接口能恢复 |
| `output/` | 日志 + 回测 Excel 报告 | 日志可从运行时重查，回测报告可重新跑回测生成 |

### 本地敏感文件（**不进 git、勿删**）

| 文件 | 位置 | 内容 | 说明 |
|------|------|------|------|
| `account_mapping.json` | 项目根目录 | 账户抽象标识 → 真实截图文件名/显示名 的映射 | 已在 `.gitignore`（与 `.env`/`cookie.txt` 同防护体系）；删了会导致 GUI 自动化无法定位账户截图，`select_account_action` 静默跳过账户选择 |

### Parquet 目录命名规则（强制）

`market_data/raw/` 下每个业务数据对应一个 Parquet 目录，命名规则：

```
{业务语义名}
```

**核心设计原则**：目录名反映业务含义，**不直接镜像上游依赖名**。akshare API 名是不稳定的上游依赖（随时可能改名），磁盘目录是稳定的历史资产。API 名 → 业务目录名的映射隔离在 `fetcher.py` 层完成——将来 akshare 再改名，只改 fetcher.py 一个文件，目录、paths、updater、文档全不动。

映射关系（API 名 → 业务目录名）：

| akshare 接口函数 | 业务目录名 | fetcher.py 函数 |
|---|---|---|
| `ak.stock_zh_a_hist_em()` | `stock_daily_hist` | `fetch_daily_hist()` |
| `ak.stock_fund_flow_individual_hist_em()` | `stock_fund_flow` | `fetch_fund_flow()` |
| `ak.stock_cyq_em()` | `stock_cyq` | `fetch_stock_cyq()` |
| `ak.fund_etf_hist_em()` | `etf_daily_hist` | `fetch_etf_hist()` |
| `ak.fund_lof_hist_em()` | `lof_daily_hist` | `fetch_lof_hist()` |
| `ak.index_zh_daily_em()` | `index_daily` | `fetch_index_daily()` |

**要点**：
1. 目录名小写 + 下划线分隔，不带任何后缀（没有 `_df`），反映业务语义而非上游 API 名
2. API → 业务映射关系在 `fetcher.py` 维护，**不要**在磁盘目录或 paths 常量里体现上游 API 名
3. 对应常量定义在 `src/utils/paths.py`（如 `STOCK_DAILY_DIR`、`STOCK_FUND_FLOW_DIR`），目录名与常量值必须严格一致
4. 上游 API 改名时，**搜索范围仅限 fetcher.py** 和 AGENTS.md 的映射表区域——其他文件零改动

### Parquet 元数据命名规则

`stock_meta/`（元数据快照）和 `index_cons/`（指数成分股）下的 Parquet 文件同样遵循**业务语义命名**规则——与子目录命名完全一致，**不镜像上游 API 名**。

命名格式：`{业务语义名}.parquet`（`.parquet` 后缀明确了文件格式）。

当前元数据文件与 API 的映射关系（仅用于理解数据来源，不影响命名）：

| 业务文件名 | 含义 | 上游 API（仅参考） |
|---|---|---|
| `stock_spot.parquet` | 全市场 A 股实时行情快照 | `ak.stock_zh_a_spot_em()` |
| `fund_flow_rank.parquet` | 个股资金流排名快照 | `ak.stock_fund_flow_rank_em()` |
| `etf_spot.parquet` | ETF 实时行情快照 | `ak.fund_etf_spot_em()` |
| `lof_spot.parquet` | LOF 实时行情快照 | `ak.fund_lof_spot_em()` |
| `board_industry_cons.parquet` | 行业板块成分股 DWD 层（全行业合并表） | `ak.stock_board_industry_cons_em()` |
| `board_industry_names.parquet` | 行业板块名称列表 | `ak.stock_board_industry_name_em()` |
| `index_stock_info.parquet` | 指数列表（732 个指数） | `ak.index_stock_info()` |

板块成分股 ODS 层（`board_cons_raw/`，每板块一个文件）：

| 业务文件名 | 含义 | 上游 API（仅参考） |
|---|---|---|
| `{板块代码}.parquet` | 单板块成分股原始 16 列（严格保真） | `ak.stock_board_industry_cons_em(symbol)` |

> 指数成分股目录 `index_cons/` 下目前有 `hs300_df.parquet` 等 4 个手动维护的文件（无 `_df` 后缀的旧版本常量定义在 `paths.py` 但全项目零调用），目前没有 fetcher/updater 自动拉取链路，也没有代码消费。

---

## 环境硬事实

以下是跨所有场景的外部约束——不管你是跑 Git 命令、跑 Python 脚本、还是写验证脚本，**在执行第一条 RunCommand 之前必须全读完**。

### 📚 环境元信息（AI 必须知道的环境层级）

| 层级 | 实际情况 | 为什么 AI 需要知道 |
|------|---------|------------------|
| 主 IDE | **PyCharm**（IntelliJ 内核） | 路径 API 是 IntelliJ 体系 |
| AI 工具层 | **Trae 插件**（嵌在 PyCharm 里） | Read/Edit/RunCommand 是 Trae 插件提供的，不是 PyCharm 原生 AI |
| 终端 | PyCharm 内置终端，shell = **PowerShell 5.1** | PS5 语法禁忌表的来源；终端编码由 PyCharm 设置决定 |
| 编码/格式化 | `.editorconfig` 锁定 `charset=utf-8` + `end_of_line=lf` + `trim_trailing_whitespace=true` + `insert_final_newline=true`（`*.md` 例外不去尾空格）；`.gitattributes` 再锁一层 `eol=lf`；git `core.autocrlf=input` | 跨环境 clone 后自动生效，无需手动改 IDE 设置 |

### 🔴 PowerShell 5 语法禁忌（极易踩坑）

多条命令用 PowerShell 5 的 `;` 分隔（不要用 `&&`）。

| ❌ 错误写法 | ✅ 正确写法 | 说明 |
|-------------|-------------|------|
| `Select-String -Recurse -Pattern "foo" path` | `Get-ChildItem path -Recurse \| Select-String -Pattern "foo"` | Select-String 没有 `-Recurse` 参数（PS7 才有，PS5 没有） |
| `grep -r foo path` | Glob/Grep 工具或 `Get-ChildItem \| Select-String` | **完全不存在的 Unix 命令**（实测）：grep、wc、head、tail、which、awk、sed、touch。`ls`/`cat`/`rm`/`cp`/`mv` 是 PS 别名（能跑但行为不同）。`mkdir`/`find` 是 cmd.exe 内建（`find` 是 cmd 的 FIND 搜索字符串，不是 Unix 找文件） |
| `wc -l file` | `(Get-Content file).Count` 或 Glob/Grep 工具的行数参数 | Unix word count，PS5 完全没有 |
| `echo $?` | `$LASTEXITCODE` | `$?` 是 bash 语法，PS5 里是自动变量但含义不同 |
| `var=$(cmd)` | `$var = cmd` 或 `$var = & cmd` | bash 命令替换，PS5 不支持 |
| `python -c "..."` 引号嵌套 | **❌ 硬性禁令：禁止任何 python -c 内联代码** | **根治**：把验证逻辑写 `.tmp/xxx.py`，RunCommand 只执行 `python .tmp/xxx.py`——完全消灭三层引号嵌套问题（Trae 剥引号 → PS 解析 → Python 解析，三层各自为政，AI 无法精确预测最终到达 Python 的引号形态）。想怎么写 Python 就怎么写（f-string dict 双引号、subprocess list、多行代码全自由）。**没有例外**，哪怕代码只有一行也不准用 python -c |
| `Out-File xxx.py` 写 Python 源码 | 必须加 `-Encoding UTF8` | PS5 的 `Out-File` 默认用系统编码（中文 Windows = GBK），Python 源码默认要 UTF8，不加会报 `Non-UTF-8 code starting with '\xb0'` |

### 编码与输出假象

**UTF-8 永久修复已就位**（三层，2026-11-27 完成）：

| 层 | 配置 | 作用域 |
|---|---|---|
| git 全局 | `core.pager=cat`, `core.quotepath=false`, `i18n.commitEncoding=utf-8`, `i18n.logOutputEncoding=utf-8` | 所有仓库 |
| 用户环境变量 | `LESSCHARSET=utf-8`, `PYTHONIOENCODING=utf-8` | 所有程序 |
| PowerShell profile | `[Console]::OutputEncoding/InputEncoding=UTF8` + `chcp 65001` | 每次开新 PS 窗口自动生效 |

**修复后中文正常**：`git log`/`git diff`/`git commit -m "中文消息"` 现在完全正常显示，**commit message 可以写中文**。

**如果乱码再现**（AI 改了环境或 profile 丢了）：
1. 验证 `.git/COMMIT_EDITMSG`：`python -c "print(open('.git/COMMIT_EDITMSG').read())"` → 能正确解码说明 git 存的没问题，是 PS 显示层问题
2. 立即修复当前会话：`[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; chcp 65001`
3. 永久修复：重新执行三层配置命令（见上文）

**git diff 输出截断**：`core.pager=cat` 已全局设置，永久生效。改动多时仍可加 `--no-pager` 保险。

### Git 动作链硬事实

**commit message 规范（Conventional Commits，2026-12-21 起强制）**：

统一格式 `<type>(<scope>): <中文简述>`。UTF-8 已修复，中文无乱码。

`type` 固定用以下之一（禁止自造 `cleanup:` 等非标准前缀）：
- `feat`：新功能
- `fix`：修复 bug
- `refactor`：重构（不改行为）
- `docs`：文档（AGENTS.md、注释、README）
- `chore`：杂务/清理（import 清理、格式统一、依赖、.gitignore）
- `perf`：性能优化
- `test`：测试相关

`scope` 可选，标注影响模块（如 `engine`、`proxy`、`AGENTS.md`），无明确模块可省略。

示例：
- `feat(engine): 回测引擎接线自定义卖出 sell_signal`
- `fix(proxy): 行情熔断异常与线程信号命名`
- `chore: 忽略 assets/（含敏感账户截图）`

**commit 后必须验证**：`git --no-pager log -1 --oneline`——有新 hash 就是成功。这是保险步骤，和编码无关。

**push 前检查清单（隐私闸门，push 前强制逐项过）**：

远程仓库是公开的，push = 对外发布。执行 `git push` 前必须确认以下敏感内容**均未被 git 追踪**：

| 敏感内容 | 验证 |
|---|---|
| `.env`（代理凭证） | `git ls-files` 无 `.env` |
| `cookie.txt` | `git ls-files` 无 `cookie` |
| `account_mapping.json`（账户脱敏映射表） | `git ls-files` 无 `account_mapping.json`（`account_mapping.py` 代码可追踪） |
| `assets/`（含敏感账户截图） | `git ls-files assets/` 为空 |
| `market_data/runtime/*.csv`（实盘资金/持仓/流水） | `git ls-files` 无 runtime 下 csv |
| `output/`（日志 + 回测报告，含真实盈亏） | `git ls-files` 无 `output/` |

快速总检一条命令：`git ls-files | Select-String -Pattern "\.env$|cookie|account_mapping\.json|^assets/|market_data/runtime|^output/"` → **应为空**。有命中 = 有敏感内容被追踪，先修 `.gitignore` + `git rm --cached` 再谈 push。

### 🔴 文件/目录存在性验证铁律

**验证磁盘上文件/目录是否真实存在，只用 PowerShell `Test-Path` / `Get-ChildItem`，禁止用下面两种"看似能判断"的假信号：**

| ❌ 错误依据 | 为什么不可靠 | ✅ 正确做法 |
|---|---|---|
| Glob 工具的子目录/递归 pattern（`src/**/*.py`、`market_data/runtime/*`）返回 `No file found` | 本环境下 Glob 对**含子目录的 pattern 会失效**，目录明明存在也返回 No file found（简单 pattern 如根目录 `*.py` 可用） | `Test-Path <相对路径>`（返回 True/False）或 `Get-ChildItem <路径>` 直接探测磁盘 |
| `git ls-files <路径>` 返回空 | **未被 git 跟踪 ≠ 不存在**——运行时数据（如 `market_data/runtime/`）本就在 `.gitignore` 里，git 里永远没有 | 同上，用 `Test-Path` 探测文件系统，别信 git |

**历史教训（2026-12-21）**：审计时用 Glob `market_data/runtime/*` 返回 No file found，加上 `git ls-files` 返回空，就误判"runtime 目录不存在"；实际 `Test-Path market_data/runtime` 返回 True，里面 4 个实盘状态 CSV 当天还在更新。**判断存在性只信 `Test-Path`，不信 Glob、不信 git ls-files。**

### 🔴 临时文件铁律

**所有临时验证脚本直接放项目根目录**，命名规则 `test_xxx.py` 或 `experiment_xxx.py`（已被 `.gitignore` 的 `/test_*.py` 规则覆盖，不会被追踪）。

**为什么不放 `.tmp/` 子目录？**——实测 `.tmp/` 子目录会导致 `Path(__file__).resolve().parent.parent` 这类路径拼接多出一层，容易把 `sys.path` 插错位置，而且调试时也不方便直接 `python test_xxx.py`。直接放根目录最简单、最不会出错。

**commit 前必须 `git --no-pager status` 扫一眼**：改动文件列表里有没有临时脚本残留？有就 DeleteFile 删掉再继续。

### 🔴 网络请求铁律（akshare / 任何东方财富接口）

**任何涉及 `akshare` 网络调用、或任何访问东方财富 API 的代码，第一行必须先装代理补丁，否则 100% 会被限流/断开，没有成功的可能。**

```python
from src.proxy.http_patch import install_patch
install_patch(fast=True)
```

**触发场景**（全部适用）：
- RunCommand 里直接调 `.venv\Scripts\python.exe -c "import akshare ..."`
- 写 `test_xxx.py` / `experiment_xxx.py` 临时验证脚本测 akshare 接口
- 写任何触发网络请求的单元测试
- **唯一例外**：`stock_live.py` 入口已经装过了，它 import 的模块里不用重复装

**反例教训**：2026-11-25 实测 `ak.stock_zh_a_spot_em()` 未装补丁直接调 → 东方财富 push2 服务器断连 → `Push2RateLimitError` 限流 5 分钟以上。装补丁后 3.5s 成功。补丁不仅换 IP，还会在非交易时段自动跳过剩余分页，避免浪费请求。

### 使用原则

**记忆口诀**：遇到任何 Unix 命令（wc、grep、ls、cat、rm、cp、tail、head、find...），第一反应是"PS5 有没有等效原生命令？"——绝大多数没有。99% 的场景可以用 Glob/Grep 工具或 RunCommand 里的 PowerShell 原生命令搞定

**原则**：能不用 shell 就不用 shell。文件搜索/代码扫描优先用 Glob/Grep 工具；逻辑验证优先写 `.tmp/` 下的临时 Python 脚本跑；只有单条 git/py_compile 这种才直接 RunCommand。

---

## 数据层

### 🔴 三层职责总览（改动前先判定归属）

**数据层所有改动必须先判定"我现在做的事属于哪一层"，再在对应文件里动手**。不确定时先搜索现有同类函数在哪个文件里。

| 层 | 文件 | 核心职责 | 禁止 |
|---|---|---|---|
| **fetcher** | `src/data/fetcher.py` | 纯远程 API 适配：调 `ak.*`、代理 profile、列名校验 | 落盘缓存、异常捕获、业务推算 |
| **updater** | `src/data/updater.py` | 调 fetcher + `atomic_write_parquet` 落盘 + 缓存过期策略 | 直接调 `ak.*`、纯远程不拉 |
| **loader** | `src/data/loader.py` | 纯本地 Parquet/CSV 读取 + 列名翻译 | 远程拉取、落盘 |

**典型判定场景**：

| 需求 | 正确层 | 错误做法 |
|---|---|---|
| "远程拉交易日历" | fetcher: `fetch_trade_calendar()` | — |
| "交易日历本地缓存覆盖距离 >=7 天则跳过远程" | updater: `update_trade_calendar(min_future_days=7)` | ❌ 在 fetcher 里调 `atomic_write_parquet` |
| "查最近一个已过去的交易日" | **调用方**（业务逻辑，组装 fetcher 接口的参数） | ❌ 在 fetcher 里做日期推算 |
| "读本地 stock_daily_hist 拼行情" | loader: `load_stock_data()` | ❌ 在 loader 里远程补拉缺失日期 |
| "每只股票日线增量追加" | updater: `update_stock_daily()` | ❌ 在 fetcher 里调 `to_parquet` |

### 🔴 读写工具链（强制使用）

**位置**：`src/utils/storage.py`。所有数据文件读写**禁止直接调 `pd.read_csv` / `df.to_parquet`**，必须走 storage 提供的原子读写函数——否则 Windows Defender / 并发 mmap 锁会导致半写文件损坏（已有多次记录）。

**存储分层决策**：
- `market_data/raw/`（历史行情/资金流/指标/元数据）：**全 Parquet**。高频读写（盘后批量 6000+ 只 + 回测反复读）、需要 `memory_map=True` 共享物理页省内存、需要 `zstd` 压缩省磁盘。
- `market_data/runtime/`（账户/持仓/交易日志/选股）：**全 CSV**。低频读写（实盘每轮几次）、需要人类可读（记事本可直接打开查看/手动修正持仓）、数据量小（单文件 < 10KB）。

| 场景 | 函数 | 关键特性 |
|---|---|---|
| 写 CSV（仅 runtime/ 层） | `atomic_write_csv` | 先写 `.tmp` 临时文件 → `os.replace` 原子替换 → 自动 `index=False` + `encoding='utf-8-sig'` |
| 写 Parquet（仅 raw/ 层） | `atomic_write_parquet` | 同上原子替换 → 自动 `engine='pyarrow'` + `compression='zstd'` |
| 读 CSV（仅 runtime/ 层） | `read_csv_safe` | 文件不存在返回空 DataFrame → `guess_code_cols` 自动识别代码列并强制 `dtype=str`（防 `000034` 被 pandas 读成 `34`）→ 调用方传 `dtype` 时先全 str 读再按需转数值 |
| 读 Parquet（仅 raw/ 层） | `read_parquet_safe` | 默认 `memory_map=True`（多进程共享物理页，省内存）→ 文件不存在返回空 DataFrame |

akshare 接口返回的代码列（`stock_zh_a_spot_em`、`stock_board_industry_cons_em` 等）已保证 str 类型 + 6 位长度。**格式契约由 fetcher 层负责**，updater 直接透传不做多余 `str().zfill(6)` 空转。例外：直接 `requests` 爬取的第三方 JSON（如新浪除权除息 `SECURITY_CODE` 字段），可能返回数字类型，需手动 `str().zfill(6)` 兜底。

### 🔴 fetcher.py 统一契约（强制）

**位置**：`src/data/fetcher.py`。**核心职责**——akshare API 适配隔离层：所有对外数据获取调用必须走这里，调用方禁止直接 `import akshare`。上游 API 改名时仅需修改此处。

#### 写 fetcher 函数前必须过的 checklist（强制）

**每次写/改 fetcher 函数，先在脑子里过这 4 项，缺任何一项都不算完成**。这是事前约束，不是事后检查。

| # | 检查项 | 具体动作 |
|---|--------|----------|
| 1 | 明确 akshare 接口 | 这个函数对应哪个 `ak.*` 函数？写下来 |
| 2 | 定义源头契约常量 | `akshare_contracts.py` 里有没有这个接口的 `_CN_COLS` / `_EN_COLS`？没有就先加（远程拉一次实测列名） |
| 3 | 四铁律实现 | ① 无 try/except 捕获异常 ② 空 df 原样返回 ③ akshare 不守契约（返回 None 而非 empty）时做 None→pd.DataFrame() 降级 ④ `if not df.empty: check_akshare_cols(...)` |
| 4 | 禁止项确认 | 函数体内有没有 `atomic_write_parquet`、`to_parquet`、日期推算、异常降级、`return None`？有就砍掉 |

**我之前踩的坑**：
- 重构 `fetch_trade_calendar`：只过了 1 号（明确接口），没过 2 号（缺 TRADE_CAL_COLS）+ 3 号（漏列名校验）
- `get_stock_lhb_detail`：没过 4 号（加了日期推算、之前还加了 atomic_write_parquet）
- 批量补契约那次：多个函数漏 2 号和 3 号

#### fetcher 只做四件事
1. 调用对应的 `ak.*` 函数
2. 设置/清理代理 profile（反爬压力独立配置）
3. akshare 不守契约时降级——极少数接口（如 `stock_fund_flow_individual_hist_em`）对无数据返回 `None` 而非 empty DataFrame，这不是业务降级，是契约对齐
4. 列名校验：`if not df.empty: check_akshare_cols(df, 常量, "描述")`

**fetcher 绝不做**：异常捕获（除 None→empty 契约对齐外）、业务降级决策、空 df → None 转换、重试耗尽后静默跳过。

#### 4 条铁律（所有函数统一）

| # | 规则 | 说明 |
|---|------|------|
| 1 | **所有异常原样上抛** | fetcher 内部禁止 try/except 捕获异常后 `return None` 或降级。akshare 抛什么、proxy 抛什么、`OutsideTradingWindowError` 抛什么，fetcher 就原样抛什么 |
| 2 | **空 df 原样返回** | 禁止做空 df → None 转换。akshare 接口返回空 DataFrame 时，fetcher 原样 return 空 df |
| 3 | **akshare 不守契约时对齐** | akshare 少数接口（如 `stock_fund_flow_individual_hist_em`）对"无数据"或"代理异常"返回 `None` 而非 empty DataFrame，fetcher 统一做 `if df is None: df = pd.DataFrame()` 降级。**这不是业务降级，是契约对齐**——确保对外永远返回 DataFrame，不让 None 泄漏到 updater/loader（例子：commit `5be0741` 修复 100+ 只股票资金流因 `new_df.empty` 炸掉） |
| 4 | **列名校验带 empty 保护** | 统一写法：`if not df.empty: check_akshare_cols(...)`。空 df 不校验（没有列可校验） |

#### 调用方责任边界

**fetcher 不知道业务上下文，降级策略必须在调用方实现**：

| 调用方 | 降级策略 | 理由 |
|--------|----------|------|
| `scheduler.py` 盘中轮询 | try/except 包裹 + `spot_df.empty` 判空 → `continue` 跳过本轮 | 实时行情拉不到就等下一轮，不该让整个交易循环崩溃 |
| `hua_jing_sell.py` / `慌境.py` 分钟行情 | 已有大 try 包裹 fetch 链，异常自动被捕获 → 返回 "数据缺失" 信号 | 策略判断链本身就是容错的，数据缺失 = 条件不满足，不是崩溃 |
| `updater.py` 筹码分布 | ThreadPoolExecutor 的 `future.result(timeout=900)` 已有 try/except → 单股失败不影响其他 | 批量更新天然支持单条失败隔离 |

#### proxy profile / 重试策略 ≠ 契约

`default_proxy_manager.set_profile("spot" / "hist" / "fund")` 是反爬压力的内部实现，不属于对外暴露的异常契约。调用方不需要感知 profile 存在，只需要按 3 条铁律对待 fetcher 的返回值和异常。

#### 📚 两层契约文件（核心设计，必须理解）

`src/data/` 下有两个契约文件，覆盖项目所有列名定义：

| 文件 | 职责 | 列名风格 | 适用对象 |
|------|------|---------|---------|
| `akshare_contracts.py` | **上游 API 契约** — akshare 返回的 Parquet 原始中文列 → 消费端英文列 | 磁盘存中文（保真快照），消费端 `apply_contract()` 翻译为英文 | 所有从 Parquet 读取的模块（scheduler/gui_automation/position_manager/loader/backtest/indicator_pipeline） |
| `internal_contracts.py` | **内部运行时契约** — position_manager/engine 自己定义的 CSV 格式 | 中文（给人看 + 通达信风格一致，无上游 API 风险） | `market_data/runtime/` 下 4 个 CSV（account / position / trade_log / chosen_stock） |

##### akshare_contracts.py 关键约束

- **本地存储原则（铁律）**：所有 raw/ 层 Parquet **严格保留上游原始列和原始数据**——不 rename、不加工、不补列、不删除列。Parquet 是"保真快照"，下游消费端需要什么列/格式由 loader 层 `apply_contract()` 负责翻译和筛选。上游 API 变更时，快照能直接对比出差异。**例外 1**：板块成分股有两层落盘，ODS 层 `board_cons_raw/` 严格保真上游 16 列，DWD 层 `board_industry_cons.parquet` 是消费端需要的 4 列映射表（由 updater 手工重构，两层之间由代码连接）。**例外 2**：fetcher 层统一 drop 东方财富 API 的 `序号` 列——这是 akshare 从东方财富 `f1` 字段 rename 来的分页行索引（1,2,3...），不是股票行情数据，每次拉取都变，无持久化价值，全项目无下游消费。所有涉及东方财富 `stock_zh_a_spot_em` / `fund_etf_spot_em` / `fund_lof_spot_em` / `stock_fund_flow_individual_rank_em` 的 fetcher 函数都 drop 此列
- **`apply_contract(df, column_map, expected_en_cols)` 是全项目唯一翻译入口** — 读 Parquet 后必须调（`expected_en_cols` 必填，缺失抛 RuntimeError），禁止手动 `df.rename()` 或硬编码中文列消费
- 源头层 Parquet 列名风格：**中文**（akshare 原生列名，保真快照）；消费端 DataFrame 列名风格：**英文**（由 `apply_contract()` 翻译）
- 板块成分股 DWD 层的"股票代码"列是 updater 从上游 `'代码'` rename 来的（不是我们凭空加的），板块代码/名称也是 updater 合并时从函数参数带入的（上游返回里没有板块标识，因为成分股是按板块代码查的）
- 当前维护 13 组 CN→EN 映射 schema（dict，作为 `apply_contract` 的 `column_map` 参数）+ 6 组源头校验专用列集（set，下游不消费）：
  - 日线行情：`STOCK_HIST_SCHEMA`、`ETF_HIST_SCHEMA`、`LOF_HIST_SCHEMA`
  - 资金流：`FUND_FLOW_SCHEMA`（独立接口，与日线 merge 时 loader 会 drop 重复的 `close_price`/`price_change_pct` 列）
  - 分钟线：`MINUTE_SCHEMA`
  - 实时行情：`SPOT_SCHEMA`、`ETF_SPOT_SCHEMA`、`LOF_SPOT_SCHEMA`、`FUND_FLOW_RANK_SCHEMA`
  - 人气榜：`HOT_RANK_SCHEMA`
  - 板块：`BOARD_NAME_SCHEMA`（板块名→代码）、`BOARD_CONS_SCHEMA`（板块成分 DWD 4 列）
  - 技术指标：`CYQ_SCHEMA`（筹码分布）
  - 源头校验专用（set）：`BOARD_NAME_CN_COLS`、`BOARD_CONS_CN_COLS`、`LHB_CN_COLS`、`INDEX_HIST_EN_COLS`、`INDEX_INFO_EN_COLS`、`TRADE_CAL_COLS`

##### internal_contracts.py 关键约束

- 4 个 CSV 的列定义为 `dict` 常量（单一真相源，同时承担完整性校验 + dtype 约束 + 写入顺序）：`ACCOUNT_SCHEMA`、`POSITION_SCHEMA`、`TRADE_LOG_SCHEMA`、`CHOSEN_STOCK_SCHEMA`
- **所有向这 4 个 CSV 写 `atomic_write_csv(df, PATH)` 的位置，紧前面必须加 `assert set(df.columns) == set(对应_SCHEMA)`** — position_manager.py 10 处 + engine.py 1 处，共 11 处已强制。改写入列时只需改 internal_contracts.py 里对应 dict 的 key（`set()` 取的是 dict 的 key）
- 列名用中文是因为 runtime CSV 同时给**人手动查看/修正**，跟通达信导出风格一致。如果将来想统一英文，只改 internal_contracts.py dict 的 key + position_manager/engine 里引用常量替换硬编码即可，影响范围清晰可控
- **账户类型列必须用抽象标识**——`ACCOUNT_SCHEMA`/`POSITION_SCHEMA`/`TRADE_LOG_SCHEMA` 的「账户类型」字段，以及 runtime CSV 实际数据，只能填 `信达证券账户A`/`信达证券账户B`/`南京证券账户A`/`模拟炒股账户A` 四个抽象标识，禁止写真实姓名缩写或券商全名。真实截图文件名/显示名只存在于本地 `account_mapping.json`；若 CSV 里残留旧缩写，position_manager/engine 的账户匹配会失败（详见「账户名脱敏」章节）

### 🔴 loader.py 统一契约（强制）

**位置**：`src/data/loader.py`。**核心职责**——本地数据读取 + 消费侧 Dtype 归一化的**唯一边界**：所有本地 Parquet/CSV 读取必须走这里，禁止业务代码直接 `pd.read_parquet`。

#### loader 只做四件事

| # | 职责 | 说明 |
|---|------|------|
| 1 | 拼正确的 Parquet/CSV 路径 | 从 `src/utils/paths.py` 拿常量，不硬编码路径 |
| 2 | `read_parquet_safe` 读文件 | 必须走 storage 工具链（防 Windows Defender 半写损坏） |
| 3 | `apply_contract` 列名翻译 | 磁盘存中文列（保真快照），消费端统一转英文列 |
| 4 | **Dtype 归一化** | `date` 列强制 `pd.to_datetime`、代码列强制 `str`（防 `000034` 被 pandas 读成 `34`）——**这是全项目唯一应该做 dtype 归一化的地方** |

#### loader 绝不做

| 禁止 | 理由 |
|------|------|
| 远程拉取 | 职责分离，远程归 fetcher |
| 落盘写文件 | 职责分离，写入归 updater |
| 业务推算（如 merge 资金流、补今日行） | 业务组装归 pipeline / tools.py |
| 中间层反复 `pd.to_datetime` / `strftime` | dtype 归一化只在 loader 做一次，下游全程 Timestamp/str 直接用 |
| `try/except` 包裹后静默返回 None | 文件不存在 → 让 `read_parquet_safe` 返回空 → loader 返回 None，调用方决定降级策略 |

#### 为什么中间层不能做 dtype 归一化

**反模式实例（已修复）**：之前 `tools.append_today_row` 里有 4 次日期格式转换——`datetime.now().strftime('%Y-%m-%d')` → `pd.to_datetime(df['date'].iloc[-1]) >= pd.to_datetime(today_str)` → `pd.Timestamp(today_str)` 塞新行 → concat 完再 `pd.to_datetime(df['date'])` 整列转一次。

**根因**：不确定 df['date'] 是 str 还是 Timestamp，所以每一步都防御性转换。但 Parquet 读出来本来就是 `datetime64[ms]`，loader 已经做了归一化——中间层的防御全是冗余的。

**正确做法**：dtype 不确定的问题**在 loader 边界层解决一次**，下游全程放心用。如果未来某个 updater 改了存法把 date 列写成 object dtype，loader 那一行 `pd.to_datetime` 就能兜住，下游零感知。

#### 输出契约（调用方可依赖）

所有 `load_*_history()` / `load_*_snapshot()` 函数返回的 DataFrame 满足：

| 列 | Dtype | 保证 |
|----|-------|------|
| `date` | `datetime64[ns]`（或 Parquet 原生 `datetime64[ms]`） | 升序排列，无 NaT |
| `stock_code` / `股票代码` | `str` | 6 位，如 `"000001"` / `"600519.SH"` |
| OHLCV 等数值列 | `float64` / `int64` | 无 object dtype |

### 🔴 updater.py 统一契约（强制）

**位置**：`src/data/updater.py`。**核心职责**——调 fetcher 拿远程数据 + `atomic_write_parquet` 落盘 + 缓存过期策略。

#### updater 只做四件事

| # | 职责 | 说明 |
|---|------|------|
| 1 | 调 fetcher 获取远程数据 | `fetch_stock_daily()` / `fetch_stock_spot()` 等，**不直接调 akshare** |
| 2 | 列名对齐 | akshare 返回中文列 → `apply_contract` 转英文后再存（或者保持中文存，让 loader 转），**必须和 loader 消费侧契约一致** |
| 3 | Dtype 落盘规范 | 日期列存 `datetime64[ms]`（Parquet 原生支持，读取自动还原）、代码列存 `str` —— **不要存 object dtype 的日期字符串** |
| 4 | 缓存过期 / 增量策略 | `update_stock_daily()` 判断本地覆盖到哪天 → 决定增量补还是全量重拉；`update_trade_calendar()` 判断覆盖距离 → 决定跳过还是重拉 |

#### updater 绝不做

| 禁止 | 理由 |
|------|------|
| 直接 `import akshare` / 调 `ak.*` | 远程 API 适配全归 fetcher |
| 业务推算（如算指标、merge 资金流） | 落盘是原始快照，业务组装归 pipeline |
| `pd.to_datetime` 后又 `strftime` 回去存字符串 | Parquet 原生支持 datetime，没必要转字符串落盘 |
| 异常静默吞掉 | fetcher 抛异常让它上抛，批量更新用 ThreadPoolExecutor 隔离单条失败 |

#### 读写闭环契约

fetcher → updater → Parquet 落盘 → loader → pipeline → 策略消费，全链路 dtype 不退化：

```
fetcher 返回 df（akshare 原始 dtype）
  → updater 用 atomic_write_parquet 落盘
    → Parquet 原生 datetime64[ms] 日期 / str 代码
      → loader 读入 + pd.to_datetime（边界层归一化，兜底）
        → 下游全程 Timestamp，不再转换
```

### 📚 数据源

- **akshare**：实时行情、历史日线、资金流、行业板块（主力数据源）
- **通达信本地数据**：通过 GUI 自动化获取（补充数据源）

### 📚 指标计算（回测 vs 实盘两条独立路径，互不干扰）

| 维度 | 回测引擎 | 实盘引擎 |
|------|----------|----------|
| 入口函数 | `indicator_pipeline.build_backtest_indicator_df()` | **sell/buy**：`indicator_pipeline.build_live_indicator_df()` <br> **choose_stock**：`worker_pool._cached_load_and_compute_global()`（内联不走 pipeline，见下文） |
| 数据源 | 直接读 `stock_indicators/` Parquet 缓存（**预计算时已经算好全部指标**） | 两条路径相同：`loader.load_stock_history()` 读日线 Parquet → `tools.append_today_row()` 拼今日实时行情 |
| 计算函数 | **不计算**（缓存就是最终成品） | 两条路径相同：`indicator_compute.compute_indicators_live()` — 精简版（只算策略实际引用的 **~18 列指标** + 1 列 weekly_ma5 + winner，快 40-50%；资金流 10 列来自原始数据，非本函数计算） |
| 是否碰缓存 | ✅ 只读缓存，**不会主动检查是否过期** | ❌ 每次强制重新计算，完全不碰 `stock_indicators/` |
| 缓存写入方 | `indicator_precompute.py` → `indicator_pipeline.build_precompute_indicator_df()` → `indicator_compute.compute_indicators_backtest()` — 全量（**88 列**），收盘后全量重算 → 写入 `stock_indicators/` | 不写缓存 |

#### 实盘指标加载的两条路径（为什么分叉）

两条路径的**核心步骤完全相同**：读日线 → merge 历史资金流 → 拼今日行情 → 算指标 → 补元信息（`stock_name`/`stock_value`）。差异只在性能优化层：

| 步骤 | pipeline 路径（sell_stock_action / buy_stock_action） | worker_pool 内联路径（choose_stock_action） |
|---|---|---|
| 读日线 | `loader.load_stock_history(code)` | **同** |
| merge 历史资金流 | `tools.merge_fund_flow(raw_df, code)` | **同** |
| 拼今日行情 | `tools.append_today_row(raw_df, code, spot_df, fund_rank_df)` | **同** |
| 算指标 | `compute_indicators_live(df, code)` | **同** |
| 补元信息 | `tools.attach_name_value(df, code, spot_df)` | **同**（已统一复用 tools 函数） |
| 性能优化 | 无（单股只调一次，无需缓存） | **HIST_FAIL_SET**（记录读不到/长度不足的股票下次跳过）+ **常驻进程池**（4-5GB 内存换省掉 fork 开销） |

**为什么 choose_stock 不走 pipeline？** pipeline 是"组装链"，单股只调一次没问题。但 choose_stock 在 `multiprocessing.Pool` 里跑 28 个子进程，每进程处理约 200 只股票、每只股票要过多个策略检测——如果每只都走 pipeline，CPU 开销是现在的 2-3 倍。worker_pool 的内联路径把"读日线 → 算指标"这两步数据密集操作收敛到一个函数里（`_cached_load_and_compute_global`），避免每只股票重复做函数调用链组装的 Python 层开销。这是盘中选股能跑完的关键性能设计。

**维护注意**：所有数据组装逻辑（merge 资金流、append 今日行、补元信息）**单点封装在 `src/data/tools.py`**，pipeline 和 worker_pool 都直接调用——不存在"两处手动维护同一份逻辑"的问题。

#### 列级差异（精确到每一列）

**原始行情 + 资金流列**（两条路径完全相同，来自 `src/data/akshare_contracts.py` `STOCK_HIST_SCHEMA` + `FUND_FLOW_SCHEMA` + loader.py 行情追加）：

`date`, `stock_code`, `open_price`, `close_price`, `high_price`, `low_price`, `trade_volume`, `trade_amount`, `amplitude`, `price_change_pct`, `price_change_amount`, `turnover_rate`, `main_net_inflow_amount`, `main_net_inflow_pct`, `huge_net_inflow_amount`, `huge_net_inflow_pct`, `large_net_inflow_amount`, `large_net_inflow_pct`, `medium_net_inflow_amount`, `medium_net_inflow_pct`, `small_net_inflow_amount`, `small_net_inflow_pct`, `stock_name`, `stock_value` — **回测 ✅ | 实盘 ✅**

**指标列**：

| 指标组 | 具体列 | 回测 | 实盘 | 砍掉原因 |
|--------|--------|------|------|---------|
| MA | ma5, ma10, ma20, ma30, ma60 | ✅ | ✅ | — |
| vol_ma | vol_ma5, vol_ma10 | ✅ | ❌ | 无实盘策略引用 |
| SKDJ | skdj_k, skdj_d | ✅ | ❌ | 同上 |
| KDJ | kdj_k, kdj_d, kdj_j | ✅ | ✅ | — |
| MACD | dif, dea, macd | ✅ | ✅ | — |
| BOLL | boll, boll_upper, boll_lower | ✅ | ✅ | — |
| OBV | obv, maobv | ✅ | ❌ | ESSENTIAL_INDICATORS 里没有 'obv'，无实盘策略引用 |
| DPO | dpo, madpo | ✅ | ❌ | 无实盘策略引用 |
| VR | vr, mavr | ✅ | ❌ | 同上 |
| WR | wr1, wr2 | ✅ | ❌ | 同上 |
| LWR | lwr1, lwr2 | ✅ | ✅ | — |
| RSI | rsi1, rsi2, rsi3 | ✅ | ✅ | — |
| CCI | cci | ✅ | ❌ | 无实盘策略引用 |
| SAR | sar | ✅ | ❌ | 同上 |
| MTM | mtm, mamtm | ✅ | ❌ | 同上 |
| **涨跌停列** | limit_status, upper_limit_price, lower_limit_price（`rules.limit.attach_backtest_limit_columns` 输出） | ✅ | ❌ | 实盘用 `rules.limit.is_at_limit_up()` 直接算百分比，不依赖 ind 列 |
| **筹码** | winner | ✅ | ✅ | — |
| **周线** | weekly_ma5 | ✅ | ✅ | 实盘只算 weekly_ma5（`add_live_weekly_ma5_to_daily`） |
| **周线全量** | weekly_ma5/10/20/30/60, weekly_vol_ma*, weekly_kdj*, weekly_macd*, weekly_boll*, weekly_obv*, weekly_rsi* ...（`add_backtest_weekly_indicators_to_daily` 输出） | ✅ | ❌ | 砍掉 30+ 个从未引用的 weekly_* 列 |

**新增策略引用新指标时**：只需在 `indicator_core.py` 的 `ESSENTIAL_INDICATORS` 列表中追加对应 key（如加 `'cci'`），`compute_indicators_live` 下次运行自动补回该指标列，不需要改 compute 层代码。

#### 精度一致性规则（强制）

**改任何指标相关的精度/格式/round 行为前，先 grep + Read `src/indicators/indicator_core.py` 看实际 round 定义**，不要凭"rolling mean 通常出多位小数"这种印象瞎猜——MA5/MA10/MA20/MA30/MA60 全都是 `.round(2)`，指标源头已经锁了精度。

**三条具体规则**：

1. **round 过的 float 之间做算术运算，结果必须再 round 一次消除浮点抖动**——`ma20[i].round(2) - ma20[i-1].round(2)` 在 Python 浮点运算中会产生 `-3.8500000000000014` 这样的噪声，存进 dict 或写日志前必须 `round(..., 2)`
2. **同一个值出现在多个展示/存储位置时，所有位置的精度格式必须一起改**——典型如 A20X 同时出现在四处：detect_signal dict 的值、回测 buy_signal trade_extra 的值、should_buy reason 的 f-string 精度、`excel_fields` 的 `number_format`。改其中一个位置的 round/f-string/format 时，必须同步改其余所有位置
3. **excel_fields 的 number_format 必须与实际数据精度匹配**——`FieldDef('a20x', 'A20X', 10, '0.0000')` 在实际精度只有 2 位时会显示 `1.4300` 这种尾零噪音。number_format 的小数位数 = 该字段实际 round 后的最大精度，不要多写也不要少写

### 📚 数据文件速查表

#### A 股基础数据（Parquet，每只一个文件，文件数随市场动态变化）

| 路径 | 文件数 | 写入方 | 读取方 | 更新频率 | 内容 |
|------|------------------------|--------|--------|---------|------|
| `market_data/raw/stock_daily_hist/` | `STOCK_SPOT_PARQUET` 行数 | `src.data.updater.update_stock_daily()` | `src.data.loader.load_stock_data()`、回测引擎 | 收盘后智能分流（除权股全量重拉 + 普通股增量追加） | 日线行情：日期/开高低收/量/额（前复权） |
| `market_data/raw/stock_fund_flow/` | 日线子集（部分股票无资金流） | `src.data.updater.update_stock_fund_flow()` | `src.data.loader.load_stock_data(load_fund_flow=True)` | 收盘后全量 | 资金流：主力/超大户/大户/中户/散户净流入 |
| `market_data/raw/stock_indicators/` | 与日线同步 | `src/indicators/indicator_precompute.py`（`precompute_all()`） | **回测引擎优先读此缓存**，实盘不碰 | 收盘后全量重算 | 预计算指标（MA/MACD/BOLL/ATR 等技术指标 + **winner 筹码获利比例**） |

#### 已关闭数据源（调度调用已注释，磁盘仍保留历史数据）

| 路径 | 原用途 |
|------|--------|
| `market_data/raw/stock_cyq/` | 筹码分布（CYQ 成本分布） |
| `market_data/raw/etf_daily_hist/` | ETF 日线行情（1448 文件） |
| `market_data/raw/lof_daily_hist/` | LOF 日线行情（390 文件） |
| `market_data/raw/index_daily/` | 指数日线行情（2 文件） |
| `market_data/raw/board_cons_raw/` | 行业板块成分股 ODS 层（496 文件） |

#### 元数据快照（Parquet，每类一个文件，活跃使用）

| 路径 | 文件 | 写入方函数 | 触发方式 | 内容 |
|------|------|-----------|---------|------|
| `market_data/raw/stock_meta/` | `stock_spot.parquet` | `updater.update_stock_spot()` | ✅ 盘中每轮（scheduler 调） | 全市场 A 股实时行情快照（22 列） |
| ↑ | `board_industry_cons.parquet` | `updater.update_board_industry_cons()` | ✅ 手动/盘后 | 行业板块成分股 DWD 层（4 列映射表） |
| ↑ | `board_industry_names.parquet` | ↑ | ✅ 手动/盘后 | 行业板块名称列表（13 列上游原样） |
| ↑ | `hot_rank.parquet` | `updater.update_hot_rank()` | ✅ 手动/盘后 | 人气榜前 100 名（6 列） |
| ↑ | `etf_spot.parquet` | `updater.update_etf_spot()` | ✅ 手动/盘后 | ETF 实时行情（37 列，限流较严） |
| ↑ | `lof_spot.parquet` | `updater.update_lof_spot()` | ✅ 手动/盘后 | LOF 实时行情（14 列） |
| ↑ | `fund_flow_rank.parquet` | `updater.update_fund_flow_rank()` | ⚠️ 手动/盘后（限流最严） | 个股资金流排名（14 列） |
| ↑ | `index_stock_info.parquet` | `updater.update_index_stock_info()` | ✅ 手动/盘后 | 指数列表（3 列，相对静态） |

> **统一原则**：所有 `market_data/` 下的 Parquet/CSV 落盘逻辑**全部归 `updater.py`**。scheduler.py 只负责"盘中循环 + 交易逻辑调度"，调 `updater.update_stock_spot()` 拿 df 用于交易，不直接写 Parquet。
> ETF/LOF/资金流/指数不在盘中自动刷新——push2 接口限流严格，只在盘后或手动触发时通过 updater 拉取。

#### 指数成分股（Parquet，每指数一个文件，**无代码消费**）

| 路径 | 文件 | 常量名 | 读取方 | 更新频率 | 内容 |
|------|------|--------|--------|---------|------|
| `market_data/raw/index_cons/` | `hs300_df.parquet` | — | **无代码消费** | 手动维护 | 沪深 300 成分股列表（手动放的，目前没有自动更新链路） |
| ↑ | `zz500_df.parquet` | — | ↑ | ↑ | 中证 500 成分股列表 |
| ↑ | `zz1000_df.parquet` | — | ↑ | ↑ | 中证 1000 成分股列表 |
| ↑ | `zz2000_df.parquet` | — | ↑ | ↑ | 中证 2000 成分股列表 |

#### 实盘运行时状态（CSV，进程间共享）

| 路径 | 内容 | 写入方 | 读取方 | 刷新时机 |
|------|------|--------|--------|---------|
| `market_data/runtime/account_data.csv` | 账户资金/总资产 | `src/live/position_manager.py` | 主循环每轮 | 盘中每轮刷新（无固定间隔） |
| `market_data/runtime/position_data.csv` | 当前持仓明细 | `src/live/position_manager.py` | 卖出/选股/尾盘更新 | 有交易时实时 + 收盘后更新持仓天数 |
| `market_data/runtime/trade_log.csv` | 买卖交易记录 | `src/live/position_manager.py` | 尾盘消息 + 回测 | 有交易时实时 |
| `market_data/runtime/chosen_stock.csv` | 选股结果 | `src/live/engine.py` | 买入轮 + 日志 | 选股阶段写入 |

**运行时 CSV 写入列名校验（强制）**：所有向上述 4 个 CSV 写 `atomic_write_csv(df, PATH)` 的位置，紧前面必须加一行 `assert set(df.columns) == set(对应的 _SCHEMA)`（常量定义在 `src/data/internal_contracts.py`，是 dict，`set()` 取的是 dict 的 key）。改写入列时必须同步更新 internal_contracts.py 里对应 _SCHEMA 的 key——assert 是"写磁盘前最后一道安检门"，漏列/多列会在写入瞬间爆炸，错误信息精确到差集（缺少哪几列 / 多余哪几列）。position_manager.py 10 处 + engine.py 1 处已全覆盖。

#### src/data/updater.py 线程池配置（影响数据更新速度）

| 函数 | max_workers | 请求数 | 备注 |
|------|------------|--------|------|
| `update_stock_daily` | **8** | **动态分流**：今日除权股全量（1990~今日，通常 0~20 只） + 新股全量 + 其余普通股增量（仅 last_date+1~今日，~5900 只） | 日线行情（**当前盘后实际执行**） |
| `update_stock_fund_flow` | **100** | 每只股票 1 次 | 资金流（**当前盘后实际执行**） |
| `update_etf_daily` | **100** | 每只 ETF 1 次 | ETF 日线 |
| `update_lof_daily` | **100** | 每只 LOF 1 次 | LOF 日线 |
| `update_stock_cyq` | **3** | 每只股票 1 次 | 筹码分布 |
| `update_board_industry_cons` | **15** | 每板块 1 次 | 板块成分股 |

#### 日线智能分流机制详解

日线更新不再每只股票都从 1990 年全量拉取，而是**提前识别前复权系数可能变动的股票，对剩余股票只拉增量**：

| 分流条件 | 路径 | 行为 | 触发时机 |
|----------|------|------|---------|
| 除权除息日 == 今天（东方财富 datacenter-web API 识别） | 全量 | `ak.stock_zh_a_hist_em(start_date='19900101')` 整体覆盖 | 日常运行 |
| 本地无 parquet（新股） | 全量 | 同上 | 日常运行 |
| 以上都不满足 | **增量** | 读本地最后日期 → 只拉 `last_date+1 ~ today` → `concat + drop_duplicates(keep='last')` 写入 | 日常运行 |

**除权识别方法**：直接请求东方财富 datacenter-web API（`reportName=RPT_SHAREBONUS_DET`），按 `EX_DIVIDEND_DATE=今天` + `ASSIGN_PROGRESS="实施分配"` 过滤，一次请求即得今日除权股票代码集合。保证每天盘后运行不漏跑即可——前复权系数在除权日当天开盘前已更新，过了那天就稳定了。

**安全保障**：
1. **除权股强制全量** — 东方财富 datacenter-web API 捕获到今日除权的股票（通常 0~20 只）全量重拉
2. **新股自动全量** — 本地无 parquet → 自动走全量分支

**预期效果**：正常盘后更新时 ~99.7% 股票走增量（每只 1-2 行 vs 全量 3000 行，快 1500 倍），盘后总耗时从 40-60 分钟降至 1-3 分钟，代理 IP 消耗降 ~95%。

#### 关键事实速查

| 问题 | 答案 |
|------|------|
| 有多少只股票？ | `market_data/raw/stock_daily_hist/` 下的 parquet 文件数（与 `STOCK_SPOT_PARQUET` 行数一致） |
| `src.data.updater` 从哪拿股票列表？ | `read_parquet_safe(STOCK_SPOT_PARQUET)` → `market_data/raw/stock_meta/stock_spot.parquet` |
| 代理池实际并行量？ | **单槽位设计（`ProxyManager` 始终只维护一个 `current_slot`），失效后异步 fetch 新槽位替换** |
| 盘后总请求量？ | 日线（动态分流：今日除权股 0~20 只全量 + 新股 + 其余 ~5900 只增量）+ 资金流（每只股票 1 次）+ 1 次 datacenter-web API 除权识别 |

### 📚 指标与列名速查

#### 两层命名体系

本文档中 `A5`、`BOLL.UB`、`MACD.DIF` 等是**语义速记**（给人看的写法），实际 DataFrame 列名**全是小写下划线风格**。策略代码里通过 `get_indicator_namespace()` 封装为 `SimpleNamespace`，访问方式是 `ind.列名[i]`。

##### 行情原始列映射速查（akshare_contracts.py STOCK_HIST_SCHEMA）

| 原始中文列 | 映射后英文列 | 类别 |
|-----------|-------------|------|
| 日期 | `date` | 基础行情 |
| 股票代码 | `stock_code` | 基础行情 |
| 开盘 / 收盘 / 最高 / 最低 | `open_price` / `close_price` / `high_price` / `low_price` | 基础行情 |
| 成交量 / 成交额 | `trade_volume` / `trade_amount` | 基础行情 |
| 振幅 / 涨跌幅 / 涨跌额 / 换手率 | `amplitude` / `price_change_pct` / `price_change_amount` / `turnover_rate` | 基础行情 |
| 主力净流入-净额 / 主力净流入-净占比 | `main_net_inflow_amount` / `main_net_inflow_pct` | 资金流 |
| 超大单 / 大单 / 中单 / 小单 净流入-净额 / -净占比 | `huge_*` / `large_*` / `medium_*` / `small_*` | 资金流 |

**不要绕过 loader/scheduler 的 apply_contract 直接 `pd.read_parquet()` 读原始数据**——跳过 `STOCK_HIST_SCHEMA` 会得到中文列名，下游所有指标计算函数都会因为 KeyError 找不到 `close_price` 而崩。

---

#### 第一层：行情基础列（每个策略都要用）

| 语义 | 实际列名 | 访问方式 | 备注 |
|------|---------|---------|------|
| 收盘价 | `close_price` | `ind.close_price[i]` | |
| 最高价 | `high_price` | `ind.high_price[i]` | |
| 最低价 | `low_price` | `ind.low_price[i]` | |
| 开盘价 | `open_price` | `ind.open_price[i]` | |
| 成交量 | `trade_volume` | `ind.trade_volume[i]` | 不是 `volume` |
| 换手率 | `turnover_rate` | `ind.turnover_rate[i]` | 小数形式，`0.05` = 5% |

---

#### 第二层：筹码指标（法拉利法等专用）

| 语义 | 实际列名 | 访问方式 | 备注 |
|------|---------|---------|------|
| **筹码获利比例** | `winner` | `ind.winner[i]` | 小数 0~1，对应通达信 WINNER 百分比 |

---

#### 第三层：技术指标（均线 / RSI / 布林 / KDJ / MACD / OBV）

**均线（MA）**

| 语义速记 | 实际列名 | 窗口 |
|---------|---------|------|
| `A5` / `MA5` | `ma5` | 5日 |
| `A10` / `MA10` | `ma10` | 10日 |
| `A20` / `MA20` | `ma20` | 20日 |
| `A30` | `ma30` | 30日 |
| `A60` / `MA60` | `ma60` | 60日 |

成交量均线：`vol_ma5`、`vol_ma10`

**斜率/差分命名约定（通用）**

任何指标名后加 `X` 表示该指标的**一阶差分（斜率）**，即 `indicator[i] - indicator[i-1]`。

| 语义速记 | 含义 | 计算 | 使用策略 |
|---------|------|------|---------|
| `A5X` | MA5 斜率 | `ma5[i] - ma5[i-1]` | 鲤鱼跳龙门 |
| `A20X` | MA20 斜率 | `ma20[i] - ma20[i-1]` | 法拉利法 |
| `DIFX` / `Ix` | MACD DIF 斜率 | `dif[i] - dif[i-1]` | 鲤鱼跳龙门 |

> **约定**：`X` = 斜率/差分（一阶差分）。前缀含义：`A` = MA（移动平均），`DIF` = MACD 的 DIF 线。`A20X > 0` 等价于 MA20 今日值 > 昨日值（均线上行）；`DIFX > 0` 等价于 DIF 今日值 > 昨日值（MACD 动量增强）。用户文档里 `Ix` 是 `DIFX` 的简写，看到 `Ix` 就理解为 DIF 斜率。

**RSI**

| 语义速记 | 实际列名 | 含义 |
|---------|---------|------|
| `rsi1` | `rsi1` | 6日RSI（短期） |
| `rsi2` | `rsi2` | 12日RSI（中期） |
| `rsi3` | `rsi3` | 24日RSI（长期） |

金叉：`ind.rsi1[i] > ind.rsi2[i]` 且 `ind.rsi1[i-1] <= ind.rsi2[i-1]`

**布林带**

| 语义 | 实际列名 | 访问方式 | 备注 |
|------|---------|---------|------|
| 布林下轨 | `boll_lower` | `ind.boll_lower[i]` | |
| 布林中轨 | `boll` | `ind.boll[i]` | MA20 |
| 布林上轨 | `boll_upper` | `ind.boll_upper[i]` | |

**KDJ**

| 语义 | 实际列名 | 访问方式 |
|------|---------|---------|
| KDJ K线 | `kdj_k` | `ind.kdj_k[i]` |
| KDJ D线 | `kdj_d` | `ind.kdj_d[i]` |
| KDJ J线 | `kdj_j` | `ind.kdj_j[i]` |

**LWR（慢威廉指标 = 100 - KDJ 补数，N=9, M1=3, M2=3）**

| 语义 | 实际列名 | 访问方式 | 计算 |
|------|---------|---------|------|
| LWR1 | `lwr1` | `ind.lwr1[i]` | `100 - kdj_k` |
| LWR2 | `lwr2` | `ind.lwr2[i]` | `100 - kdj_d` |

> LWR 是 KDJ 的补数，取值 0~100。通达信 LWR 指标定义即 `LWR1=100-KDJ_K, LWR2=100-KDJ_D`，参数与 KDJ 完全相同。

**MACD**

| 语义 | 实际列名 | 访问方式 | 备注 |
|------|---------|---------|------|
| MACD DIF | `dif` | `ind.dif[i]` | 不是 `macd_dif` |
| MACD DEA | `dea` | `ind.dea[i]` | 不是 `macd_dea` |
| MACD 柱状 | `macd` | `ind.macd[i]` | |

**OBV**

| 语义 | 实际列名 | 访问方式 |
|------|---------|---------|------|
| OBV 能量潮 | `obv` | `ind.obv[i]` |
| OBV 均线 | `maobv` | `ind.maobv[i]` |

#### 通达信筹码获利比例算法

> ✅ **已验证**：参数已锁定，通过 Fengwo DLL 三方交叉验证（通达信客户端 vs fengwo DLL vs 本算法），MAE 0.168%，可视为通达信 WINNER 的 Python 等价实现

**位置**：`src/indicators/indicator_core.py` → `compute_winner_column()` + `_compute_winner_numba()`（Numba JIT 核心）

**算法复现思路**：通达信客户端本身不存储筹码数据文件，而是启动后用历史 K 线 + 换手率 + 内置算法实时计算。本项目在 Python 侧完整复现了该算法，参数来自通达信对话框「成本分布设置」的默认值。

**校准参数（已锁定，禁止调整）**：

| 参数 | 值 | 来源 |
|------|-----|------|
| 筹码分布模型 | 三角分布（三角形面积≈当日换手率） | 通达信源码行为推断 |
| 衰减系数 `_CHIP_DECAY` | **1.0** | 通达信对话框明写「衰减率=1」 |
| `_CHIP_CUM_TURN` | **6.5**（**初始化条件，不是窗口截断！**） | 累计换手率首次达到此值后才开始筹码递推，之后一直累加到末尾 |
| 价格精度 | 1 分钱网格（×100 取整） | 通达信整数分钱处理 |
| 前复权负价格处理 | **Numba 核心内 `hi<=0 or lo<=0 or close<=0` 时 `continue`** | Fengwo DLL 内部行为交叉验证 |

**输入列**（来自 precompute 后的 Parquet）：`close_price` / `high_price` / `low_price` / `turnover_rate`（百分比形式，0.42 = 0.42%，indicator_core.py 内部 /100 转小数）

**输出**：`winner` 列（小数 0~1），NaN 表示累计换手率不足 6.5x 的窗口起点 **或** 前复权负价格的早期天

#### 涨跌幅

所有涨跌幅**内部存储为小数形式**（`0.012` = +1.2%），展示层直接内联 `f"{x * 100:.2f}%"` 格式化，不经过工具函数。

---

## 策略开发规则

### 🔴 统一策略类结构

每个策略一个类，继承 `BaseStrategy`，同时实现回测接口和实盘接口：

```python
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class

STRATEGY_NAME = "策略中文名"

CLIENT_RULES = """按 CLIENT_RULES 模板填写"""

@register_strategy_class
class MyStrategy(BaseStrategy):

    # ==================== 实盘交易参数（子类按需重写） ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测属性 ====================
    excel_fields: List[FieldDef] = []

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i) -> Optional[Dict[str, Any]]: ...
    def should_buy(self, ind, i, signal, current_time) -> Tuple[bool, str]: ...
    def should_sell(self, ind, i, position, current_time) -> Optional[Dict[str, Any]]: ...

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]: ...
    def sell_signal(self, ind, i, current_trade) -> Tuple[bool, Optional[float], Optional[str]]: ...
    # position dict 只有 buy_price + position_days 两个 key，禁止 position.get('xxx') 读其他字段
    #    买入日指标（如 buy_rsi1）从 ind 反推：buy_index = i - position['position_days']
    #    完整约束见  三通道数据流
```

#### 类名命名规范（强制）

类名 = `STRATEGY_NAME` 的拼音转换（首字母大写，去掉非字母字符） + `Strategy` 后缀。**禁止自译或意译**（避免拼音/翻译混用导致风格分裂）。

| 策略名类型 | 转换规则 | 例子 |
|-----------|---------|------|
| 中文（纯汉字） | 每个汉字拼音首字母大写 + 连写 | "慌境" → `HuangJingStrategy` |
| 中文（含括号/标点） | 去掉括号和标点后按纯汉字处理 | "换斗移星（华锦版）" → `HuanDouYiXingHuaJinBanStrategy` |
| 纯英文/缩写 | 直接保留原样 + Strategy | "MW策略" → `MWStrategy` |
| 外来音译词 | **优先拼音**（不使用原外文） | "法拉利法" → `FaLaLiFaStrategy` |

#### 策略注册机制（隐式，自动完成）

`@register_strategy_class` 装饰器执行时，注册表会自动：
1. 读取模块级 `STRATEGY_NAME` 作为策略唯一名称（**禁止手动设类属性 `name`**，除非故意覆盖）
2. 同时注册为回测和实盘策略类（因为继承同一个 `BaseStrategy`，两个接口都实现了）
3. 懒加载：首次查询策略列表时，registry 会 import `src.strategies` 包触发所有装饰器，不需要手动 import 每个策略文件

**策略名冲突**：如果两个模块的 `STRATEGY_NAME` 相同，后加载的会覆盖前者的类引用（不报错）。开发新策略前先确认 `src/strategies/` 下没有同名策略。

### 🔴 必须声明的内容

| 声明项 | 位置 | 作用 |
|--------|------|------|
| `STRATEGY_NAME` | 模块级变量 | 注册表自动读取；文件名应与其保持一致（仅为可读性，注册不依赖文件名） |
| `CLIENT_RULES` | 模块级变量 | 客户规则说明（见 CLIENT_RULES 模板） |
| `@register_strategy_class` | 类装饰器 | 注册为回测+实盘策略 |
| `allowed_accounts` | 类属性（实盘优先） | 实盘允许的账户类型 |
| `max_positions_per_account` | 类属性（实盘优先） | 单账户最大持仓数（0 = 禁止开仓） |
| `default_buy_ratio` | 类属性（实盘优先） | 默认买入仓位比例 |
| `default_sell_ratio` | 类属性（实盘优先） | 默认卖出仓位比例 |
| `excel_fields` | 类属性（回测，实盘参数之后） | 回测 Excel 报告扩展列声明（List[FieldDef]），纯展示，和 trade_extra 完全独立 |

> **excel_fields vs trade_extra 分工**：两者完全独立，无自动关联。

#### excel_fields 字段注册机制（隐式，自动批量注册）

回测引擎启动时会调用 `register_strategy_excel_fields`，自动扫注册表中所有策略类，把每个策略的 `excel_fields` 批量注册到 `field_registry`。注册时带 `owner=STRATEGY_NAME`，实现：
- **多策略共享同名字段**：比如两个策略都声明了 `FieldDef('buy_rsi1', ...)`，field_registry 里只会存一份，owners 集合包含两个策略名
- **单策略回测时只显示自己的扩展列**：`get_all_fields(enabled_strategies=[当前策略])` 会过滤 owners 不包含当前策略的字段
- **字段顺序**：策略声明的 `excel_fields` 列表顺序就是 Excel 列的顺序（单策略回测时用 `set_strategy_field_order` 记录）

**FieldDef 定义**（`src/core/field_def.py`）：`(field_name, display_name, width=10, number_format=None, align='center')`。`field_name` 是 trade dict 取值的 key，必须和 buy_signal trade_extra / sell_signal current_trade 里的 key 对齐，否则 Excel 列会全空。

### 🔴 CLIENT_RULES 模板（强制）

三引号字符串，必须同时覆盖实盘和回测的策略行为：

```python
CLIENT_RULES = """
【策略中文名】

【实盘】
买入条件（全部满足）：
1）... 2）...，P买=XXX
N）时间窗口条件（如 14:45 后 / 10:00 后价格始终高于均价线）

卖出条件（满足任一，P卖=P实（现价））：
N+1）化境卖出（30分钟K线）：KDJ J<K 且 LWR L1>L2 → 立即卖出（盘中实时）
N+2）一字板不卖（引擎层强制，最高优先级）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出
（已禁用：自动止盈，会造成意外主动卖出，代码保留但注释中）

【回测】
买入条件（全部满足）：
1）... 2）...，P买=XXX
N'）...（回测独有的差异条件，如"无分时数据，实盘条件 7 跳过"）

卖出条件（满足任一，P卖=P收）：
N'+1）化境卖出：跳过（化境卖出条件在30分钟K线，回测无此数据，日线不准模拟）
N'+2）一字板不卖（引擎层强制）：今日全天封死一字板（P低=P高）且触及涨停幅度 → 拒绝一切卖出
（已禁用：自动止盈）
"""
```

**强制要求**：
- 标题与 STRATEGY_NAME 一致；实盘/回测各成一块
- **买入条件如有时间窗口也必须标注执行时间**（如 `（14:45 后）`、`（盘中实时）`），不涉及时间的条件可以不标
- **卖出条件必须每条标注执行时间**：每个卖出条件的条目末尾必须用括号标注自己的执行时间（如 `（14:45 后）`、`（次日 9:55~10:05）`、`（盘中实时）`），禁止用一条约束型条目统说明"哪些条件什么时间、哪些条件什么时间"——每条直接标，用户不用跳读就能知道每条什么时候触发
- 标注价格（P买/P卖）；卖出条件编号延续本块买入条件，不从 1 重新开始；标注两边独有的条件和差异原因
- **回测 buy_signal reason 格式**：**只写 P买 来源公式**（如 `P买=收盘价`、`P买=涨停日(H+L)/2`），策略条件本身禁止写入（策略条件的精确数值已通过 excel_fields 独立列承载，Excel buy_date + buy_price 列也已展示价量信息，buy_reason 唯一作用是说明 buy_price 的计算来源）。多策略同回测场景下，buy_reason 是区分不同策略买入价格模型的唯一标记
- **卖出条件说明**：引擎层三级卖出判定——① 一字板不卖（最高优先级，拒绝一切卖出）→ ② 化境卖出（30分钟K线全局统一择时信号）→ ③ 策略自定义卖出（各策略 `should_sell`，OR 关系，② 未触发时才查 ③）。所有活跃策略可根据自身特点实现 `should_sell`（如可利融义有 J+L1<100 / R1<R3 清仓条件），慌境等策略可直接 `return None` 表示无自定义卖出
- **实盘 should_buy reason 格式**：多信息点用中文分号 `；` 分隔。每条写**动作标签 + 判定关系 + 精确数值**（如 `HL向上穿越: n-1日HL=47.1% ≤ 阈值=47.1% ≤ n日HL=53.9%`），以 `【策略名+动作】` 开头
- **变量名必须对应用户原始条件**：reason 中写条件时，变量名、时间锚点必须和用户给的条件**逐字对应**。用户写 `J+L1` 就写 `J+L1`，不准自作主张转成 `kdj_j+lwr1` 或其他内部名；用户写 `n-1日`/`n日`，reason 里就必须用 `n-1日`/`n日` 做锚点，不准说"前日"、"今天"、"当前"、"基准"。原因：reason 的第一读者是写条件的那个用户，不是看代码的开发者，他扫一眼就要确认"这一条正是我写的那条"
- **日期必须完整**：reason 中所有日期锚点必须用完整日期字符串（`str(ind.date.iloc[idx])` → `2026-12-04`），不准截成年份/月日/时分数值。跨年月日相同会混淆，丢年份等于丢了排查时最关键的时间锚
- **算式排版**：多分量求和/对比时，每个分量独立一段，结果在最右。例：`J=45.80 L1=58.60 J+L1=104.40`。不准 `J=45.80+L1=58.60=(104.40)`——赋值、加法、括号是三种不同语义，混在一起读不出来
- **禁止冗余基准声明**：不要起独立一行写 `基准日线=xxx`、`基准30分钟K线=xxx` 之类。如果有真正用到的时间锚点（如穿越点 vs 当前K线），内嵌到需要时间对比的那条里（比如穿越条件写 `当前2026-12-04 14:00 A60=...`）；纯单时点条件（如 KDJ、RSI 值判断）默认基于当根K线，无需声明

### 🔴 策略条件实现铁律（强制）

**代码必须逐字对应用户写的条件，禁止任何形式的隐式推导或想当然替换**。

- 用户写 `J>K`，代码就写 `j_val > k_val`，**不准**因为知道 `J>K ≡ K>D` 就写成 `k_val > d_val`
- 用户写 `L1<L2`，代码就写 `lwr1_val < lwr2_val`，**不准**因为它和 `J>K` 数学等价就用后者代替
- 用户写了几条条件，代码就独立算几条，**不准**因为"它们现在等价"就只算一条、其余丢弃
- 返回值中的条件结果（bool），**无论成败必须保留真实值**，禁止在失败出口统一 `return (False, None, None, ...)` 把已经算出的中间结果一并丢弃

**为什么**：
1. 数学等价依赖当前指标公式（如 `J=3K-2D`、`L1=100-K`），公式一变等价就破了，代码不会报错只会静默判错
2. 维护者不应该需要手动推导才能确认"条件 A 到底是在检查用户说的那条"
3. 失败时丢 bool 值 → reason 打印误导（如 K>D 明明满足但 J≥20 失败，日志却显示"KD金叉不满足"），排查极难

**反例**（慌境策略之前的错误写法）：

```python
# 用户写: J>K
# 错误代码:
kd_golden = k_val > d_val     # 用 K>D 代替 J>K，虽然当前等价但隐式推导
if not kd_golden:
    return False, None, None, None, None   # 失败时 kd_golden 明明是 True 也被丢弃成 None
# 正确代码:
c1 = j_val > k_val            # 直接对应用户原话
return ok, c1, c2, c3, c4, c5, diff, s   # 每条条件无论成败都保留
```

### 🔴 回测 vs 实盘规则（强制）

#### 运行模式术语约定（强制）

术语按**正交维度**区分，禁止混用——`live` 唯一承担"运行模式=实盘"语义，`trading` 还给"交易/交易日"中性语义：

| 术语 | 语义维度 | 正确用法 | 禁止 |
|------|---------|---------|------|
| `live` | 运行模式=实盘 | 目录 `src/live/`、入口 `stock_live.py`、配置 `LiveConfig`、指标 `compute_live_indicators` / `build_live_indicator_df` / `add_live_weekly_ma5_to_daily`、dashboard `live_dashboard.py` | 用 `trading` / `realtime` 兼指"实盘运行模式" |
| `backtest` | 运行模式=回测 | 目录 `src/backtest/`、入口 `stock_backtest.py`、配置 `BacktestConfig`、指标 `build_backtest_indicator_df` | 与 `live` 混用 |
| `trading` | 中性=交易/交易日 | `TradeAction`、`trading_calendar`、`is_trading_day()`、`TRADE_LOG_*` | 用 `trading` 兼指"实盘" |
| `realtime` | 数据时态=实时 vs 历史 | `fetch_realtime_spot()` | 用 `realtime` 兼指"实盘运行模式" |

**判定铁律**：对立面是 `backtest` 的才改 `live`；对立面是"历史数据"的 `realtime`（如 `fetch_realtime_spot`）保留；无回测对立的中性词（`TradeAction` / `trading_calendar`）保留。

**回测和实盘的信号逻辑必须分开写**，禁止互相调用：

- 回测接口：`buy_signal`、`sell_signal`
- 实盘接口：`detect_signal`、`should_buy`、`should_sell`

即使两边逻辑暂时完全一样，也不能互相调用，必须各自独立实现——因为回测和实盘的数据粒度、交易价格模型天然不同，今天一致不代表明天不会分叉。

**铁律：禁止用日线模拟分钟线**——回测引擎只有日线数据，策略买入/卖出条件如果完全在30分钟K线（或其他分钟级），回测接口（buy_signal/sell_signal）直接返回 False，不准用日线硬算 A5/A60、KDJ、LWR、RSI 等指标"装"出结果。没有就是没有，不能想当然。CLIENT_RULES 回测部分必须诚实标注"此条件无法回测验证"。

**坑：不要尝试在本地存分钟线数据**——这条路走不通，根因：
1. akshare 所有分钟级接口（5/15/30/60分钟）的历史数据**固定31天滑动窗口**，不像日线能拉几年
2. 即使每次全量覆盖，31天窗口也只够回测最近一个多月，慌境 A60 需要60根30分钟K线=7.5个交易日能跑，但深度回测（比如半年、一年）根本没数据
3. 除权日一来，窗口内旧K线的前复权价格过期，全量覆盖只能拉31天，修不了更早的（也不存在更早的）——本地数据永远是"活不过两个月"的临时数据
4. 实盘 should_buy 本来就是实时候选时才拉30分钟K线验证，正确路径不需要本地存储

如果未来确实需要分钟线回测，必须等有能提供"几年级分钟线历史"的数据源（如通达信本地、tushare付费、聚宽），否则别在这条路上浪费时间。

#### 日线指标策略：强制 14:45 时间窗口（实盘）

**铁律：实盘接口 `should_buy` 和 `should_sell` 必须校验当前时间 ≥ 14:45**，禁止日线指标策略在 14:45 之前产生任何买入或卖出动作。

**根因**：日线指标（KDJ、LWR、RSI、MACD 等）基于当日收盘价计算。14:45 之前，当日收盘价尚未收敛（盘中最后 15 分钟仍可能剧烈波动，尤其是尾盘拉升/砸盘的股票），用盘中价算出来的日线指标和收盘后算出来的可能差几个百分点，条件判断完全不可靠。必须等价格基本收敛后再做决策。

**实现规范**：

```python
# 策略类中写一个静态方法（可复用）
@staticmethod
def _after_deadline(current_time, dead_hour=14, dead_minute=45):
    if current_time is None:
        return False
    try:
        return (current_time.hour, current_time.minute) >= (dead_hour, dead_minute)
    except Exception:
        return False

# should_buy 开头：
def should_buy(self, ind, i, signal, current_time):
    if not self._after_deadline(current_time):
        return False, f"未到时间窗口: 当前{current_time.hour}:{current_time.minute:02d}, 需要≥14:45"
    # ... 后续条件校验

# should_sell 开头：
def should_sell(self, ind, i, position, current_time):
    if not self._after_deadline(current_time):
        return None
    # ... 后续条件校验
```

**对回测的影响**：回测接口（`buy_signal` / `sell_signal`）**不受影响**——回测引擎以日线收盘价建模交易，天然是收盘后判定，没有时间概念。时间窗口约束只在实盘接口生效。

**CLIENT_RULES 必须诚实标注**：策略文档中必须写明"时间窗口：≥ 14:45"，禁止省略。如果策略同时使用日线和分钟线指标，则以日线为下限——只要有日线指标参与判定，就必须遵守 14:45 窗口。

**唯一例外**：策略完全不使用日线指标（纯分钟线，如慌境策略），时间窗口由策略自身需求决定（慌境就用 10:00/10:30/11:00/14:30 等），不受此铁律约束。

#### 卖出信号：策略自定义 vs 引擎层化境卖出

**设计原则**：策略自定义卖出是合理设计——每条策略可根据自身特点定义个性化卖出条件（如某策略适合盘中 9% 止盈，另一条适合次日 10:00 强平），回测/实盘各自独立实现，互不干扰。

**引擎层卖出判定优先级**（`src/live/engine.py` `sell_stock_action`，命中即截断）：
1. **一字板不卖**（最高优先级）：当日全天封死一字板涨停 → 拒绝一切卖出
2. **化境卖出**：KDJ J<K 且 LWR L1>L2
   - 实盘：实时拉 akshare 30分钟K线 → 算 KDJ/LWR 指标 → 判定
   - 回测：跳过（化境卖出条件在30分钟K线，日线不准模拟）
   - 实盘 reason 前缀：以 `【统一卖出：化境卖出】` 开头（如 `【统一卖出：化境卖出】（30分钟K线）KDJ J=…✓；LWR L1=…>L2=…✓`）。"统一卖出"标明这是引擎层全局卖出、不是某条策略的自定义卖出——禁止写成 `【化境卖出】`，否则会被误读成"名为化境的策略"在卖出
3. **策略自定义卖出**：各策略 `should_sell(ind, i, position, current_time) → Optional[Dict]`
   - 实盘：化境未触发才调用。返回 dict 时 `reason` 字段记入卖出原因
   - 回测：化境未触发时调用 `sell_signal(ind, i, current_trade)`（接口签名不同于实盘 `should_sell`，由买入该持仓的策略判定）
   - 慌境等无自定义卖出的策略直接 `return None` 即可

**已禁用的引擎层规则**：自动止盈，用户要求暂时禁用（会造成意外主动卖出），代码保留但注释中。

**回测结束强制平仓**（独立于化境卖出）：回测区间最后一天，无论任何条件，以收盘价强制平仓（跌停除外）。

### 🔴 数据流规范（必读）

#### 函数签名与数据流向

##### 回测接口（仅被 `src/backtest/worker.py` 调用）

| 函数 | 返回值 | 产生者 | 消费者 | 最终去向 |
|------|--------|--------|--------|----------|
| `buy_signal(ind, i)` | `(bool, buy_price, reason, trade_extra)` | 策略实现 | src/backtest/worker.py | bool→是否买入；price→成交价；**reason**→Excel buy_reason 列（宽40，**只写 P买 来源公式**如"P买=收盘价"，策略条件禁止写入——excel_fields 独立列承载条件精确值）；**trade_extra**→展开进 Position.current_trade |
| `sell_signal(ind, i, current_trade)` | `(bool, sell_price, reason)` | 策略实现 | src/backtest/worker.py（化境卖出未触发时调用） | 策略可定义个性化卖出条件（如盘中止盈、期限平仓、清仓指标）。多数策略返回 `(False, None, None)` 占位，可利融义已实现（J+L1<100 / R1<R3 清仓）。已接线，未来策略实现真实逻辑即自动生效，无需再改 worker.py |

`current_trade` 由回测引擎构建（src/backtest/position.py），包含 `buy_index` + buy_signal 的 trade_extra 所有字段 → 供 sell_signal 读取（如可利融义读 buy_price/buy_index 算持股天数与止损）。

> **excel_fields vs trade_extra 分工**（两者完全独立，无自动关联）：
> - `excel_fields`（类属性）= Excel 展示用的字段声明列表，决定回测报告多哪些列，纯展示
> - `trade_extra`（buy_signal 第 4 返回值）= 运行时跨期数据通道，展开进 `current_trade`，供 sell_signal 读取（如可利融义读 buy_price/buy_index）

##### 实盘接口（被 `src/live/` 调用）

| 函数 | 返回值 | 产生者 | 消费者 | 最终去向 |
|------|--------|--------|--------|----------|
| `detect_signal(ind, i)` | `dict 或 None` | 策略实现 | src/live/worker_pool.py、src/live/engine.py | worker_pool→dict 直接丢弃（包括 reason，没人读），只记 [code,strategy] 到 CSV；engine→dict 传给 should_buy |
| `should_buy(ind, i, signal, current_time)` | `(bool, reason)` | 策略实现 | src/live/engine.py | bool→是否下单；**reason**→控制台 logger.info + 交易日志 CSV '交易理由' 列 + position CSV '买入理由' 列（无长度限制，写详细带精确数值如"HL向上穿越: n-1日HL=47.1% ≤ 阈值=47.1% ≤ n日HL=53.9%"，`【策略名+买入】` 开头） |
| `should_sell(ind, i, position, current_time)` | `dict 或 None` | 策略实现（接口保留，当前阶段暂返回空值） | src/live/engine.py（当前阶段暂不调用） | **设计意图**：策略可定义个性化卖出条件，返回 `dict={'sell_price','reason'}` 执行卖出。当前阶段用户要求统一用化境卖出，策略暂返回 `None`。恢复时只需在策略里实现实际逻辑，engine.py 会自动调用（详见"卖出信号：策略自定义 vs 引擎层化境卖出"） |

##### detect_signal / should_buy 职责分离（强制）

实盘买入分两轮执行：`src/live/worker_pool.py` **批量选股** → `src/live/engine.py` **下单确认**。两者之间的信号通道只有 detect_signal 的返回 dict（一次性用完即弃）。为了避免 worker_pool 选股时跑脏实盘独有校验、避免 should_buy 重复跑核心条件，必须严格分工：

| 职责 | detect_signal | should_buy |
|------|:---:|:---:|
| 策略核心条件判定（涨停/HL穿越/指标等） | ✅ 负责（用日线 ind 算；若条件全在分钟级则直接放行） | ❌ **不重复跑**（信任 detect_signal 已判过；若 detect_signal 放行则自行拉分钟行情重算） |
| 实盘独有校验（时间窗口/现价 vs 目标价） | ❌ **不准跑**（worker_pool 批量选股时 current_time 还不存在） | ✅ 负责 |
| 返回中间值给对方用 | ✅ dict 装中间值（如 `buy_price`、`limit_win`、`threshold`） | ✅ 读 detect_signal 的 dict |
| 组装完整 reason | ❌ 不负责（dict 无 reason 字段，engine/worker_pool 也不读） | ✅ 负责 |

**具体规则**：

- **detect_signal 只跑"与回测 buy_signal 一一对应"的核心条件**——它的逻辑应该很接近（但禁止调用）回测 `buy_signal(ind, i)` 里的条件判定部分，返回的 dict 就是 should_buy 需要的中间值快照。所有实盘启用策略（换斗移星（华锦版）、法拉利法、鲤鱼跳龙门、慌境）都按此规范实现
- **detect_signal 里禁止出现时间相关校验**（如 `hour < 14:45`）——worker_pool 批量选股时传的是 spot DataFrame 行，策略在 detect_signal 里根本拿不到 current_time 参数；就算拿得到，worker_pool 跑一轮扫几百只股票的时间点也不一致，会导致同一股票在 worker_pool 和 engine 两次 detect_signal 判定结果不同
- **should_buy 里禁止重复跑核心条件**——如果你在 should_buy 里又判了一遍"HL 是否穿越阈值"，说明 detect_signal 没把核心条件跑完。正确做法是 detect_signal 把判定结果塞在 dict 里（比如加一个 `hl_crossed: True` 字段），should_buy 直接读
- **如果策略核心条件完全不在日线 ind 上（全是 30 分钟 K 线或其他分钟级条件），detect_signal 直接放行**——detect_signal 的职责是"用日线数据跑核心条件"，如果用户根本没给日线条件，就不该硬加。此时 detect_signal 返回含 `buy_price` 和 `stock_code` 的 dict 即可，should_buy 负责主动拉取分钟级行情、跑全部核心条件 + 时间窗口。**回测 buy_signal 直接返回 False**——没有分钟线数据就诚实返回 False，不准用日线硬算近似（见下方「禁止用日线模拟分钟线」铁律）
- **detect_signal 与 buy_signal 的中间值字段必须对齐**——detect_signal（实盘选股）和 buy_signal（回测选股）做同一件事：判定"是否满足核心买入条件"。两者返回的中间值集合（detect_signal dict 的所有 key；buy_signal 第 4 返回值 trade_extra 的所有 key）必须完全一致。回测版有什么 key，实盘版就必须有什么 key。should_buy 期望从 signal dict 读到什么字段，detect_signal 就必须塞什么字段。禁止出现"回测版一直有 win_prev/win_cur，实盘版忘了塞"的字段漂移
- **should_buy 返回 (False, reason) 的 reason 语义**——空串 `""` = 静默拒绝不打日志（极少数预期极其频繁、不想刷屏的场景）；非空 = 有意义的拒绝原因，engine 打 `logger.info`。所有实盘启用策略已统一为拒绝必带 reason，禁止空串静默
- **should_buy 拒绝 reason 格式**——强制 `原因类型: 关键参数` 前缀，便于日志 grep/比对。以下为当前实盘策略已使用的前缀（**示例，不穷尽**；新策略可按需新增前缀，但格式必须保持 `类型关键字: 具体值`）：`未到买入时间`（时间门槛，附当前时间 vs 要求时间）、`现价超目标价`（价格验证）、`数据缺失`（字段/行情缺失）、`现价不在当日范围`（当日振幅越界）、`分钟行情`（隔夜盘专属分钟数据异常）、`实时验证`（隔夜盘均价线验证）、`买入验证`（通用验证异常）。示例：`未到买入时间: 当前9:58 < 要求14:30`、`现价超目标价: 5.67 > P买=5.54`
- **should_buy 返回 True 时的 reason 必须完整列出 CLIENT_RULES 所有买入条件**——不是"走到这一步剩下什么"，而是"决策链全貌"。CLIENT_RULES 声明了几个买入条件（A20X>0、HL 穿越、涨停、MA20 斜率...），reason 里就必须列出几个条件的具体数值证据。即使某个条件在上层 detect_signal 已隐含通过，reason 里也要列出来给复盘看。reason 给人看的是"为什么这单买了"，不是"当前状态摘要"。比如法拉利法的 reason 必须列：涨停日、涨停HL、阈值、n-1日HL、当前HL（穿越证据链）、A20X（MA20 斜率条件）、现价、P买——七个条件一个不能少
- **穿越事件（金叉/死叉/HL穿越/阈值穿越）的 reason 必须可独立验证**——任何涉及"X 从 Y 侧穿越到 Z 侧"的条件（MA 金叉死叉、K 上穿 D、HL 穿越阈值、A5/A60 穿比等），reason 里必须同时写出：① **穿越触发的那根 K 线的完整时间戳**（让用户能在通达信/同花顺上滚到那根 K 线看原始指标值）；② **计算公式 + 分子分母各自的原始数值**（让用户能手动复算出 reason 里的最终比值/结果）；③ **基准 K 线时间**（所有指标截至哪根 K 线算的，用户切到那个时间点就能看到所有指标的精确值）。**禁止只写最终结果**（如"死叉比=0.9872"）——用户拿到这个数字无法知道是哪次穿越算出来的、分母当前 A60 到底是多少，根本没法对照通达信验证对错
  - 反例：`A60死叉比: 0.9872 < 1.028 → ✓`（用户无法验证——哪次穿越？穿越时点 A5 是多少？当前 A60 是多少？）
  - 正例：`基准30分钟K线=2026-11-30 10:30；A60死叉比: 穿时点2026-11-28 10:00 A5=12.3400 / 当前2026-11-30 10:30 A60=12.5050 = 0.9868 < 1.028 → ✓`（用户在通达信滚到 2026-11-28 10:00 看 MA5=12.34、滚到 2026-11-30 10:30 看 MA60=12.505、手动算 12.34/12.505≈0.9868、确认阈值 1.028——全链条独立验证）
  - 实现要求：穿越事件的检测函数（如 `_find_a5_a60_cross`、`_cross_line`、`_is_rsi_cross`）返回值必须同时带穿越点在 series 中的位置索引（`cross_idx` / `dead_cross_idx` / `golden_cross_idx` 等），让上层 reason 组装时能从原始 DataFrame 取到穿越点的时间戳。禁止只返回穿越那一刻的指标值而丢弃位置信息——位置丢了 = 时间戳就丢了 = reason 就不可验证了

#### 数据流中的价格命名约定

策略内部局部变量**禁止裸用 `buy_price`/`sell_price`**，必须按语义区分：

| 语义 | 变量名 | 出现位置 |
|------|--------|----------|
| 策略理想目标价 | `target_price` | buy_signal/should_buy 内部 |
| position CSV 真实成交价 | `real_buy_price` | should_sell 从 position 取出后 |
| 跨层契约名（不可改） | `buy_price`/`sell_price` | 接口返回值、position CSV schema |

流转链（实盘）：`target_price`（策略内）→ detect_signal/should_buy 接口返回时叫 `buy_price` → **engine 硬编码丢弃，用下单时刻 `ind.close_price[i]` 覆盖为最终成交价** → position CSV → should_sell 读出时叫 `real_buy_price`

> **detect_signal 返回的 `buy_price` 不是最终成交价**（engine 强制覆盖），它只用于 should_buy 内部做"现价是否在目标价内"的验证（如法拉利法 `cur_price > target_price → 暂缓买入`）。position_manager docstring 明确要求：传入 execute_buy 的必须是下单时刻的实时市价，严禁策略计算的理论价。

#### 实盘关键约束（违反即 bug）

##### 三通道数据流：detect dict → position dict → ind 反推

should_sell 拿不到 detect_signal 的返回值，也拿不到完整的买入日指标，只能走硬编码的三通道：

**通道 A：detect_signal dict（一次性通道，用完即弃）**

dict 只在同一次 buy_stock_action 里从 detect_signal → should_buy 传一次，**不会进 position CSV，也不会透传到 should_sell**：
- ✅ 只放 should_buy 真正需要的字段（通常只有 `buy_price`；偶尔有 `buy_formula` 这种拼 reason 要用的）
- ❌ 不放 `reason`（没人读，should_buy 自己会拼）
- ❌ 不放 `buy_rsi1` / `buy_turnover_rate` 等买入日指标（should_sell 从 ind 反推，见通道 C）

**通道 B：position dict（engine 硬编码构建，只有 2 个 key）**

```python
position_info = {'buy_price': buy_price, 'position_days': position_days}   # engine 写死的
```
- `buy_price`：实盘实际成交价（含手续费调整），日线 ind 里没有，**必须从 position 读**
- `position_days`：买入日=0，每天收盘 +1
- ❌ **禁止** `position.get('任何其他字段')`——包括 `limit_win`、`buy_rsi1`、`limit_day_str`、`threshold` 等。即使你在 detect_signal 里返回过、即使 position CSV 里存了 13 个字段，engine 也**不会**塞进 position dict

**通道 C：ind 反推历史指标**（should_sell 的唯一信息来源）

```python
buy_index = i - position['position_days']   # 通用公式
buy_rsi1 = ind.rsi1[buy_index]             # ind 里本来就有
buy_turnover_rate = ind.turnover_rate[buy_index]
```

ind 加载的是 Parquet 里存的**全部历史日线**（~4000 行 ≈ 16 年），远大于最大持仓天数，不会越界。如果反推逻辑复杂（如法拉利法需要重找涨停日），直接调策略内部已有的辅助方法（如 `_find_recent_limit_day(ind, buy_index)`）。

##### should_buy/should_sell 的 reason 日志语义（独有）

reason 格式规范遵循 CLIENT_RULES 模板；空串 `""` = 静默拒绝不打日志，非空 = 有意义的拒绝原因。

本节只补充 should_sell 独有的一条：should_sell 返回 `None` 时**不打日志**（engine 只在返回 dict 执行卖出时打 reason）。如果将来需要对 None 也打日志，可复用 should_buy 的空串语义。

### 🔴 策略开发流程

1. 在 `src/strategies/` 下创建新文件（中文命名，文件名应与 STRATEGY_NAME 保持一致）
2. 声明模块级 `STRATEGY_NAME` 和 `CLIENT_RULES`
3. 定义策略类，继承 `BaseStrategy`，加 `@register_strategy_class`
4. 声明类属性（交易参数 + `excel_fields`）
5. 实现 5 个抽象方法（回测 2 个 + 实盘 3 个，各自独立）
6. 在 `stock_backtest.py` 的 `enabled_strategies` 中启用，回测验证
7. 在 `stock_live.py` 的 `enabled_strategies` 中启用，实盘验证
8. 验证通过后提交

#### 批量回测股票池三种模式

`src/backtest/pool_resolver.py` 根据策略配置中的 `stock_pool` 字段解析待回测股票代码列表：

| `stock_pool` 值 | 含义 | 数据源 |
|---|---|---|
| `'全市场'`（默认） | 全市场 | 已清洗（ST/前缀过滤）的行情快照 DataFrame |
| 字符串（如 `'贵金属'`） | 指定板块 | `BOARD_INDUSTRY_PARQUET` 中 `board_name` 匹配的成分股 |
| 列表（如 `['600001','000002']`） | 自定义代码 | 直接使用，**不做 ST/前缀过滤** |

三种模式都输出 6 位字符串格式股票代码（自动 zfill(6)），自动去重。

#### 实盘股票池四种模式（独立 resolver，不 import 回测层）

`src/live/pool_resolver.py` 实盘专用，根据 `LiveConfig.stock_pool` 解析，支持多一个**动态**模式：

| `stock_pool` 值 | 含义 | 数据源 | 实盘独有 |
|---|---|---|---|
| `'全市场'`（默认） | 全市场 | 直接返回 `spot_df` 全部代码 | ❌ |
| `'人气榜前100'` | 东方财富人气榜前 100 | `ak.stock_hot_rank_em()` 实时拉取（剥 SZ/SH/BJ 前缀） | ✅ |
| 字符串（如 `'贵金属'`） | 指定板块 | 同回测侧 `BOARD_INDUSTRY_PARQUET` 静态解析 | ❌ |
| 列表（如 `['600001','000002']`） | 自定义代码 | 直接 list → zfill(6) → 去重 | ❌ |

三种静态模式（'全市场'/板块/列表）的 resolver 代码独立拷贝（不 import 回测层），边界干净。

**白名单内连接时机**：`pre_filter.py` `apply_pre_filter_funnel` 的 **Step 1**（漏斗第一步，非 `'全市场'` 模式才执行）。白名单解析出的代码跟全市场 spot_df 做内连接，之后继续跑 ST 剔除 / 主板过滤 / 涨跌停 / 价格区间 等 8 步粗筛（Step 2-9）。

**边界铁律（不静默放宽）**：用户明确选择非 `'全市场'` 模式 = 明确指定选股边界。解析失败时**绝不 fallback 全市场**：
- `'人气榜前100'` 拉取失败（网络/限流）→ 白名单为空 → Step 1 内连接后选股池变空 → 本轮不买任何新股票（卖出照常）
- 板块名找不到 → 同上，空池不买
- 自定义 list 为空 → 同上，空池不买
- **仅当 `stock_pool_config` 本身是完全未知类型（防御性兜底）时，才 fallback 全市场**（属于配置层 bug，非预期正常路径）

**不省掉全市场行情获取**：`'人气榜前100'` 模式下 `scheduler.py` 仍然要拉 `ak.stock_zh_a_spot_em()` 全市场行情——卖出轮次需要全量持仓匹配，白名单只缩选股范围，不缩行情获取量。

#### 🔴 策略相关日志必须带策略名（强制）

engine 打 should_buy 拒绝/买入日志时，`strategy_name` 变量就在作用域里，**必须拼进 f-string**。禁止出现"同一股票被多策略分别拒绝，但日志无法区分是哪个策略拒绝的"场景。

---

## 引擎工作流

### 📚 回测引擎

#### 宏观工作流

```
stock_backtest.py
  │
  ├── 实例化 BacktestConfig（import from `src/backtest/config.py`）
  │
  ├── StockStrategyBacktester（src/backtest/engine.py）
  │   ├── indicator_pipeline.build_backtest_indicator_df()  ← 直接读 stock_indicators/ Parquet 缓存
  │   │                                                       （预计算已经是全量成品，不重新计算）
  │   ├── StockPoolResolver                      ← 解析股票池
  │   ├── ProcessPoolExecutor(batch.py)          ← 并行调度
  │   └── StockBacktestWorker（src/backtest/worker.py）
  │       ├── 逐股回测
  │       ├── 每日卖出＝一字板不卖 → 化境卖出（日线跳过）→ 策略 sell_signal → 结束日强平；买入＝策略 buy_signal
  │       ├── 结束日强制平仓（跌停除外以收盘价卖出）
  │       ├── 涨跌停双层防护
  │       └── PositionManager 记录交易
  │
  ├── PerformanceCalculator                      ← 绩效计算
  ├── Excel Report Generator                     ← 生成 .xlsx
  └── Dash Dashboard                             ← 启动可视化
```

#### 函数级调用链路（微观）

```
worker.py 遍历 i
  ├─ 化境卖出 check_hua_jing_sell_daily(ind, i)（回测日线数据永远返回 False，占位跳过）
  ├─ 策略自定义卖出 sell_signal(ind, i, current_trade)（多数策略返回空占位，可利融义已实现清仓逻辑）
  └─ buy_signal(ind, i)
        → bool=True → worker 构建 trade_info（buy_index + trade_extra 全部展开）
                      → PositionManager.execute_buy(trade_info)
                      → 下次循环 current_trade = 完整 trade_info
  ── 回测区间最后一天 ── 强制平仓（收盘价，跌停除外）
```

#### 关键设计

- **结束日强制平仓**：worker.py，跌停除外以收盘价卖出（回测没有盘中止盈概念）
- **涨跌停早拦截**：worker.py 在化境卖出判定之前，先检查 `is_limit_down_day(ind, i)` 和 `is_limit_up_day(ind, i)`，命中任一直接 `return`（全天封死的一字板，无流动性，不需要进卖出逻辑）
- **涨跌停价格触及检查**：`is_price_at_limit_up()` / `is_price_at_limit_down()` 作为第二层防护，买/卖价触及涨跌停价也拒绝成交
- **并行回测**：ProcessPoolExecutor，`executor.submit` 逐个提交股票任务，`as_completed` 收集结果；默认 max_workers = CPU核心数 - 1

### 📚 实盘引擎

#### 宏观工作流

```
stock_live.py
  │       ├── ProxyManager() + install_patch()            ← 全局代理补丁生效
  │
  ├── scheduler.run()（src/live/scheduler.py）
  │   └── 盘中持续轮询（跑完立即下一轮），非盘中 5 秒轮询检查
  │       │   所有时段判断委托 trading_calendar.py 的 should_run_trading() / is_close_of_day()
  │       │
  │       ├── should_run_trading()=True（09:30~14:57 盘中）
  │       │   ├── update_stock_spot()           ← 拉全量实时行情（A 股全部）→ fetcher 剥序号列 → 落盘 STOCK_SPOT_PARQUET
  │       │   ├── sell_stock_action()             ← 先卖：持仓卖出检查（一字板不卖 → 化境卖出30min）
  │       │   ├── choose_stock_action()           ← 选股：pool_resolver.resolve_stock_pool 白名单(Step 1) + pre_filter.apply_pre_filter_funnel(9步粗筛) → multiprocessing.Pool(28 硬上限常驻进程池 → worker_pool._chunk_worker_global 并行 detect_signal)
  │       │   ├── buy_stock_action()              ← 后买：should_buy 确认 → position_manager.execute_buy() → TradeAction.place_buy_order()（pywinauto → 通达信 GUI）
  │       │   └── 无 sleep，立即启动下一轮
  │       │
  │       └── is_close_of_day()=True（15:00 收盘后）
  │           ├── destroy_resident_pool()         ← 释放 4-5GB 内存
  │           ├── send_stock_message_all()        ← 微信推送
  │           ├── daily_rollover()             ← 持仓天数+1，重置今日买入/卖出/加仓状态标记
  │           ├── update_stock_daily()             ← 智能分流日线更新（除权股全量重拉 + 普通股增量追加）
  │           ├── update_stock_fund_flow()         ← 全量资金流更新
  │           └── precompute_all()                ← 重算全量指标 Parquet
  │
  └── Dash Dashboard
```

#### 函数级调用链路（微观）

```
scheduler.py 盘中持续轮询（交易时段）
  ├─ update_stock_spot() → fetcher 剥序号列 → 落盘 STOCK_SPOT_PARQUET ← 拉全量实时行情（同一份 DataFrame）
  │
  ├─ sell_stock_action()                ← 先卖
  │     读持仓 CSV → indicator_pipeline.build_live_indicator_df(code, spot_df)
  │       → load_stock_history → append_today_row → compute_indicators_live → attach_name_value
  │       → 一字板不卖（跳过）→ 化境卖出 check_hua_jing_sell_30min（拉30minK线）
  │
  ├─ choose_stock_action()              ← 选股（worker_pool.py 多进程，**内联不走 pipeline**）
  │     全市场前置过滤 → worker_pool._cached_load_and_compute_global(code)
  │       → load_stock_history → append_today_row → compute_indicators_live
  │       → detect_signal → dict 丢弃，只记 [code,strategy] 到 CSV
  │
  └─ buy_stock_action()                 ← 后买
        读选股 CSV → indicator_pipeline.build_live_indicator_df(code, spot_df)   ← 和 sell 同一条 pipeline
          → detect_signal（第二次调，数据与 choose_stock 完全相同）
          → should_buy → 执行下单
```

**关键设计（非二次确认）**：`detect_signal` 在同一 scheduler 循环中被调用两次（选股 pool + 买入确认），输入数据完全相同（spot_df 是同一个对象），结果必然一致。这是多进程架构分层的设计（pool 多进程不能把 ind 传回主进程），不是二次确认。

#### 运行时参数

- **非盘中轮询间隔 5 秒**：`src/live/scheduler.py` 硬编码 `time.sleep(5)`（无对应常量），仅用于非盘中（11:30~13:00、14:57~15:00）的时间检查。**盘中不 sleep**，跑完一轮行情获取→卖出→选股→买入后立即启动下一轮；行情获取跨点触发 `OutsideTradingWindowError` 时直接 `continue` 回循环顶部，让 `should_run_trading()` / `is_close_of_day()` 自行决定走哪个分支
- **进程池硬上限 28**：`src/live/engine.py` `PROC_POOL_HARD_CAP = 28`，28-31 进程占 4-5GB 内存
- **destroy_resident_pool 收盘后必调**：常驻进程池只在盘中有用，收盘后销毁释放内存

#### 多进程检测性能与确定性验证方法论（实战总结）

修改 `src/live/worker_pool.py` 或 `src/live/engine.py` 中涉及多进程选股（detect_signal 批量调用）的逻辑后，**必须用这套方法验证修改正确、无负优化**。禁止"改了就算"。

##### 一、确定性验证（最高优先级）

目标：同一轮内所有 worker 对同一只股票 + 同一策略的 detect_signal 结果完全一致，跨轮次结果完全可重现（确定性排序已保证，核心逻辑禁止任何随机源）。

**已知两个独立随机源，必须全部消除**：

| 随机源 | 表现 | 根因 | 修复位置 |
|--------|------|------|----------|
| DataFrame 行顺序波动 | 同样 N 行但 `stock_code, strategy` 排列每轮不同 | `apply_async` 异步收集完成顺序不固定 | `engine.py` L282 已加 `chosen_df.sort_values(by=['股票代码','策略名称']).reset_index(drop=True)` — **已消除** |
| 核心检测逻辑波动 | 命中数每轮不同 | 策略 detect_signal 里有 `random` / `datetime.now()` / 读实时数据 | 检查所有策略 `detect_signal` 方法，禁止出现上述调用 |

> ~~`检测时间` 字段跨 worker 波动~~ — 已消除。早期版本 time_str 字段由 worker 侧各自 `datetime.now()` 生成导致波动，**该字段已从返回值中彻底移除**（返回列 = `['股票代码','股票名称','策略名称']`），不再存在此随机源。

**验证脚本模板**：

```python
import os, sys, hashlib, time
sys.path.insert(0, '.')
if __name__ == '__main__':       # ← Windows spawn 必须，否则无限递归
    os.environ['STOCK_PROC_POOL_SIZE'] = '28'
    from src.live.worker_pool import destroy_resident_pool
    from src.live.engine import choose_stock_action
    from src.utils.paths import STOCK_SPOT_PARQUET
    from src.utils.storage import read_parquet_safe

    spot = read_parquet_safe(STOCK_SPOT_PARQUET)
    strategies = ['慌境', '换斗移星（华锦版）', '法拉利法']
    destroy_resident_pool()        # 只销毁一次，后面复用进程池 = 实盘正常状态

    hashes = []
    for i in range(3):
        df = choose_stock_action(spot, None, enabled_strategies=strategies, stock_pool_config='全市场')
        cols = [c for c in df.columns if c != '检测时间']   # 排除时间列
        h = hashlib.md5(df[cols].sort_values(by=cols).reset_index(drop=True).to_csv(index=False).encode()).hexdigest()
        hashes.append(h)
    assert len(set(hashes)) == 1, f'确定性失败！hash 不一致: {hashes}'
    print(f'✅ 3 轮 hash 完全一致: {hashes[0]}')
```

##### 二、性能验证（A/B 对比，必须在真实数据上跑）

**严禁用 mock 数据、严禁只看一轮、严禁 destroy_resident_pool 后每轮重建进程池**。

**A/B 对比步骤**：

1. **跑原始版**：`git stash` 存当前改动 → `git checkout <目标commit> -- src/live/` 恢复原始版 → 跑完原始版测量 → `git checkout HEAD -- src/live/` 恢复当前版
2. **冷启动 vs 热状态分开测**：先 `destroy_resident_pool()`，第一轮是冷启动（进程 spawn + parquet 首次从磁盘加载，14-20s），第二轮起是热状态（进程已常驻 + parquet 被 OS page cache 命中，7-8s）。**实盘永远是热状态**，以热状态为准
3. **先 warmup 再测量**：`choose_stock_action()` 先跑 1 轮 warmup（让进程池常驻 + OS 页缓存填充），然后测 5 轮取 median/mean
4. **必须记录三个指标**：热状态 median 时间、命中股票数量、不含时间戳的结果 hash

**实测数据参考**（28 进程 + 5931 只股票 + 3 策略 + 本地 5926 parquet 缓存）：

| 版本 | 冷启动首轮 | 热状态 median | 命中数 | hash |
|------|-----------|--------------|--------|------|
| 原始版 aa06a3f | 14.34s | 7.99s | 2131 | 08efbd0ddf63974e |
| 确定性修复 bfbc63f | 14.69s | 7.41s | 2131 | 08efbd0ddf63974e |

**判定标准**：
- ❌ 负优化：热状态 median 变慢超过 **0.5s**（冷启动波动大，热状态波动小，以热状态为准）
- ❌ 命中数变化（排除策略本身修改的情况）
- ❌ 不含时间戳的 hash 变化
- ✅ 可接受：热状态差异 < 0.5s、命中数不变、hash 不变

##### 三、常见陷阱

1. **测试脚本每轮 destroy_resident_pool()**：这是把实盘当冷启动测，进程池销毁重建 = 下次重新 spawn + parquet 重新从磁盘加载。正确做法是只在最开始 destroy 一次，后面复用
2. **Windows spawn 无限递归**：测试脚本忘了 `if __name__ == '__main__'` 保护 → 子进程重复 import 脚本 → 重复创建进程池 → RuntimeError。**任何涉及 multiprocessing 的测试脚本必须加此保护**
3. **git checkout 恢复旧文件名**：`git checkout <旧commit> -- src/live/` 会把历史上的旧文件名恢复出来。跑完 A/B 对比后要检查：`Get-ChildItem src\live\*.py`，旧文件名必须手动 `Remove-Item` 删掉
4. **异步完成顺序 = 行顺序不稳定**：`pool.map()` 返回顺序固定（按输入顺序），`apply_async()` 收集顺序不固定。worker_pool 用的是 `apply_async`，主进程收集后**必须按业务主键排序**才能稳定
5. **pickle payload 膨胀**：ctx 广播时 `pickle.dumps` 的 payload 大小影响 IPC 开销。不要塞大对象（DataFrame、numpy 数组）进 payload，只塞配置常量

#### 🔴 买入执行层 guard 与统计计数

**position_manager guard 链**（engine 的 `buy_stock_action` → position_manager `execute_buy`）：
position_manager 内部有多层 guard 会提前返回 False 跳过实际执行（均位于 `execute_buy` 函数体内）：
| # | 跳过条件 |
|---|---------|
| ① | `buy_quantity <= 0`（没钱买） |
| ② | 同账户已持有同股票（持仓去重） |
| ③ | 模拟炒股余额 < 1w |
| ④ | 南京证券账户A不买0开头股票 |
| ⑤ | 策略 max_positions 超限 |

**guard 触发后 engine 侧表现**：任一层 guard 触发 → position_manager.execute_buy 返回 False → 跳过 CSV 写入 → 函数末尾 `return False` → engine 外层 `if execute_buy(...) return True: success_count += 1` 条件不满足 → **position CSV 不写行、不打"执行买入"日志**；但 engine summary 里会计入 `position_manager_guard_skip_count`（引擎层约束跳过），确保 `total_checked = success + sum(所有拒绝项)` 数字闭合。debug 时如果发现日志里"选股命中 N 只"但实际持仓没变，看一下是不是 guard 挡了（position_manager 内部每层 guard 都有自己的 logger.warning 记录具体跳过原因）。

#### 🔴 交易规则与涨跌停识别

##### 自动止盈（已禁用，原引擎层卖出规则）

```
P买 × 账户手续费门槛 ≤ P实 < P高 × 0.98  →  立即卖出锁定利润
```

- **状态**：用户要求暂时禁用，会造成意外主动卖出。代码保留但在 engine.py 中注释
- **P高 定义**：`ind.high_price[i]`（当前交易日的最高价），不是持仓期间的历史最高价
- **原优先级**：一字板不卖之后，化境卖出之前
- **账户门槛**：南京证券账户A=1.02，其余=1.01
- **回测无此规则**：回测引擎只有结束日强制平仓（自动止盈是盘中止盈，回测不模拟盘中价格变化）

##### 一字板不卖（引擎层强制执行，回测 + 实盘）

**原则**：如果今天全天封死一字板（P低=P高）且触及涨停幅度，拒绝一切卖出（包括化境卖出），继续持仓。这是引擎层最高优先级的卖出保护。

**判断条件**（回测实盘统一，百分比 + 0.5% 容差，不用 round/ceil 精确匹配）：

```
ind.high_price[i] == ind.low_price[i]                          # 全天只有一个价位，无流动性
且 (ind.high_price[i] - prev_close) / prev_close >= limit_pct - 0.005 - _LIMIT_EPSILON   # 涨幅 ≥ 9.5%（主板），含浮点抖动缓冲
```

**代码位置**：
| 层 | 函数 / 位置 | 文件 |
|---|---|---|
| 回测 | `compute_limit_status()` 生成 `limit_status == 'U'` → `is_limit_up_day()` 读取 → worker.py 在化境卖出之前拦截 | `src/rules/limit.py` + `src/backtest/worker.py` |
| 实盘 | engine.py 内联判断，`is_one_coin_up=True` 时跳过整个卖出分支（化境卖出也不触发） | `src/live/engine.py` |

**（跨引擎通用）涨停判定统一用百分比容差（涨停 `≥ lim - 0.5%`，跌停 `≤ -lim + 0.5%`），不用 `round(prev*1.1, 2)` 精确匹配**——A 股交易所真实涨停价向上取整（ceil），round(2) 对约 50% 低价股会算出不同结果。百分比容差 100% 覆盖所有真实一字板。

##### 涨跌停幅度识别（跨引擎通用）

`src/rules/limit.py` 的 `get_limit_pct_by_code(stock_code)`

| 板块 | 代码前缀 | limit_pct | 涨停（0.5% 容差） | 跌停（0.5% 容差） |
|------|---------|-----------|-------------------|-------------------|
| 主板 | `600/601/603/000/001/002/003` | 0.10 | 涨幅 ≥ 9.5% | 跌幅 ≤ -9.5% |
| 创业板 | `300/301` | 0.20 | 涨幅 ≥ 19.5% | 跌幅 ≤ -19.5% |
| 科创板 | `688` | 0.20 | 涨幅 ≥ 19.5% | 跌幅 ≤ -19.5% |
| 北交所 | `4xx/8xx` | 0.30 | 涨幅 ≥ 29.5% | 跌幅 ≤ -29.5% |

> **关于 ST 股**：`get_limit_pct_by_code(stock_code)` 仅按**股票代码前缀**判断板块（688/300/301→20%、4/8→30%、其他→10%），ST 标识在股票名称里不在代码里，所以**本函数不区分 ST 股**。ST 股在实盘选股环节（`engine.py` → 名称过滤步骤）已被完全剔除，涨跌停计算不涉及 ST 股场景，因此此函数不处理 ST 股 5% 幅度是有意为之。

##### 0.5% 容差的设计原因（跨引擎通用）

| 场景 | 用精确 round(prev*1.1, 2) | 用 limit_pct - 0.5% 容差 |
|------|--------------------------|--------------------------|
| 识别真实一字板 | ~50% 股票被漏判（round 与交易所 ceil 结果不同） | **100% 全覆盖** |
| 下单拦截时机 | 等股价真到 10% 才拦截 → 下单时可能已封死 | 提前 0.5% 拦截 → 给下单 5-10 秒时间差留缓冲 |
| 维护成本 | 每层自己实现 round/ceil 逻辑 → 容易写分叉 | 统一用同一个百分比阈值 → 零分叉 |

##### 额外精度保护（跨引擎通用）：`_LIMIT_EPSILON = 1e-9` 防浮点抖动

IEEE754 双精度浮点中，0.1、0.005、0.195 等十进制数是无限循环小数，存不下只能截断。截断后两边计算方向不同，会导致「数学上应该相等的值」在计算机里实际差了一丢丢。

**真实案例**：创业板前收 10.00、high=11.95（正好涨 19.5%，一字板封板）：

```
实际涨幅 (11.95-10.00)/10.00 = 0.19499999999999992   ← IEEE754 截断结果
阈值 lim-0.005 = 0.2-0.005   = 0.195                 ← 精确

严格 >= 比较: 0.19499999999999992 >= 0.195 → False  ← 漏判！加 epsilon 后正确
```

回测和实盘两侧**都在阈值端减/加 `-1e-9`**：
- 涨停 `actual_pct >= (lim - 0.005 - 1e-9)` → 阈值稍微往下调，宁可多识别不要漏掉
- 跌停 `actual_pct <= (-lim + 0.005 + 1e-9)` → 阈值稍微往上调，同理

`1e-9` 是安全值：占 10 元股价的 0.00001 分，远小于任何真实交易精度；但足够覆盖 IEEE754 双精度在加减乘除后的截断误差（标准科学计算领域共识）。

回测侧常量名 `_LIMIT_EPSILON` 定义在 `src/rules/limit.py`，实盘侧 `engine.py` 有一处内联的 `1e-9`。`engine.py` 不自己算涨跌停，统一 import `rules.limit` 的函数。

**全链路统一用 0.5% 容差（跨引擎通用）**：
| 用途 | 函数 | 文件 |
|------|------|------|
| 实盘下单前拦截（不让买涨停股） | `limit.is_at_limit_up(stock_code, price, prev_close)` | `src/rules/limit.py` |
| 实盘跌停卖出拦截 | `limit.is_at_limit_down()` | `src/rules/limit.py` |
| 回测涨停买入拦截 | `limit.is_price_at_limit_up(ind, i, buy_price)` | `src/rules/limit.py` |
| 回测跌停卖出拦截 | `limit.is_price_at_limit_down()` | `src/rules/limit.py` |
| 回测一字板封死日检测 | `limit.compute_limit_status()` | `src/rules/limit.py` |
| 实盘一字板不卖 | `src/live/engine.py` 内联实现 | `src/live/engine.py` |
| 策略自身识别涨停日 | `_is_limit_up()`（百分比比较） | 策略文件内部局部实现 |
---

## 代理系统

**位置**：代理池生命周期 → `src/proxy/proxy_pool.py`；猴子补丁安装器 → `src/proxy/http_patch.py`；akshare 并发分页实现 → `src/proxy/akshare_concurrent.py`

**代理特性**：国内-短效代理，**按量提取、按 IP 数量计费**——1 万个 IP ￥30（0.003 元/IP），每个 IP 存活周期 1-5 分钟（API 返回 `deadline` 字段转为 `expire_at` 时间戳）。提取即消耗 1 个 IP 配额，无论该 IP 最终用了 1 秒还是活满 5 分钟。核心效率指标是 **每个 IP 能完成多少个成功请求**。

### 敏感信息管理

代理 API 凭证从 `.env` 文件加载（`src/utils/secrets.py`，`load_dotenv` + `load_secrets()` 全局单例）。**必填项缺失会立即抛 RuntimeError 并告诉你要填什么**，防止启动后才出问题。

当前 `.env` 必填变量（未来扩展时同步更新此表）：

| 变量名 | 来源 | 用途 |
|--------|------|------|
| `PROXY_API_URL` | 青果控制台 | 代理 API 端点 |
| `AUTHKEY` | 青果控制台 | 代理 API authKey |
| `PASSWORD` | 青果控制台 | 代理 API 密码 |

**日志打印敏感信息时必须用 `mask_secret`**（`src/utils/secrets.py`）——默认保留前 2 后 2 位，其余替换为 `*`。比如 `mask_secret("abcdefgh12345678")` → `"ab78"`（`keep_start=2, keep_end=2`，共 12 个 `*`）。**禁止直接打印完整 key**（`.env` 已在 `.gitignore` 里，但日志文件 `output/*.log` 是会留存的）。

### 账户名脱敏（精准 B 方案）

**核心原则**：真实姓名缩写、券商全名、资金规模等敏感信息**只存在于本地敏感文件、绝不进 git**。代码、runtime CSV、日志全链路只用抽象账户标识。

**抽象账户标识（全项目唯一合法值）**：`信达证券账户A`、`信达证券账户B`、`南京证券账户A`、`模拟炒股账户A`。以下位置必须统一用这四个抽象标识，禁止写真实姓名缩写或券商全名：
- 策略白名单 `allowed_accounts`、`StockOverride.accounts` 示例
- engine.py 手续费门槛映射的 key
- position_manager.py 各层 guard 的账户匹配
- runtime CSV 的「账户类型」列、交易日志文本

**加载模块**：`src/utils/account_mapping.py`，复用 `secrets.py` 的延迟加载单例范式。`load_mapping()` 缓存整表；`get_account_screenshot(account_key)` / `get_account_display_name(account_key)` 查表返回真实值。本地 `account_mapping.json` 缺失时静默降级返回 None（不抛错），保证新 clone 者无本地映射也能启动。

**唯一消费点**：`src/live/gui_automation.py` 的 `select_account_action()` 用 `get_account_screenshot(account_type)` 查真实截图文件名；映射缺失时打 warning 并跳过账户选择。真实显示名仅用于向用户展示，不参与任何业务逻辑判定。

### 历史敏感内容清除（git filter-repo）

**核心原则**：敏感信息不能只删当前工作区——**已 commit 进历史的也必须彻底清除**，否则别人翻历史 commit 仍能看到。删当前 + 留历史 = 没脱敏。

**流程**（本仓库 2026-12-21 已执行过一次，全部 commit 重写、HEAD 变 `c5c02a1`）：
1. `pip install git-filter-repo`，写 `replacements.txt`（逐行 `旧敏感字符串==>新抽象字符串`，**所有变体都要列**，含带空格变体如「南京证券 XCM」，漏一个就清不干净）
2. `git filter-repo --replace-text replacements.txt --force` 重写全部 commit
3. 验证：`git log --all -S "<旧缩写>"` 为空；`git rev-list --all --objects` 无残留路径
4. `git remote add origin <url>`（filter-repo 会清空 remote）→ `git push --force-with-lease` 覆盖远程
5. 重写后旧 commit hash 全变；本地旧备份（bundle 等）也必须删，否则旧敏感历史会从备份复活

### 代理服务商特性

**服务商**：青果网络（www.qg.net）——国内短效代理。**核心问题**：青果短效代理是**单出口 IP + 多接入端口模式，不是多出口 IP 代理池**。

- 无论 API 返回多少不同端口，**所有代理对外出口 IP 始终是同一个**，东方财富反爬只看**出口 IP**，不看接入端口、TLS 指纹、User-Agent 等
- 代理按 **IP 数量计费**，每个 IP 存活周期 1-5 分钟（API 返回 `deadline` 字段）
- 维护多个代理槽位（多 `current_slot`）是**无效优化**——多个代理接入端口不同，但出口 IP 相同
- 东方财富反爬的核心对策不是"多代理换 IP"（做不到），而是**降低单出口 IP 的请求密度**——减少并发数、增加请求间隔

### 核心设计原则

1. **请求线程绝不阻塞**：所有耗时操作（sleep 冷却 + HTTP 调 API）都在后台守护线程执行。`get_valid_proxy()` 耗时亚毫秒级。
2. **过期跟踪与主动替换**：API 返回 `deadline` 字段，转为 `expire_at` 时间戳。`get_valid_proxy()` 持锁后第一时间清理已过期代理，触发后台替换。避免用到过期代理浪费请求。
3. **失败触发替换**：连续失败达阈值启动后台替换线程。替换期间原代理标记 `is_replacing=True`，防并发重复替换。
4. **API 调用三层防护**（对付"代理 API 返回频率限制"类问题）：
   - **令牌桶限流**：所有代理 API 调用经过 `_wait_api_token()` 排队，确保 ≤ 55次/分钟（服务商限 60，留余量）。源头控制，不触发服务商限流
   - **真死错立即熔断 600s**：`_FATAL_ERROR_CODES`（`BALANCE_INSUFFICIENT` / `UNAVAILABLE_KEY` / `ACCESS_DENY` / `KEY_BLOCK`）命中时直接 `_circuit_open_until = now + 600`。熔断期间 `get_valid_proxy()` 返回 None，PatchedSession 连续等待超 20 次后抛 RuntimeError
   - **临时失败 sleep 短等**：HTTP 429 / `_RATE_LIMIT_CODES` / 其他临时失败 → sleep(1-2s) 后 return None，令牌桶自然限频
5. **单槽位 + thread-local 计数绑定**：全局只有一个 `current_slot`（`_ProxySlot` 对象），`get_valid_proxy()` 把对象引用存进 `_thread_local`，`mark_proxy_success/failed` 从 thread-local 取回引用操作计数器。换代理时旧对象被 GC，计数器不串。

### 三把锁（完全独立，无嵌套）

| 锁 | 类型 | 用途 |
|---|---|---|
| `slot_lock` | Lock | 保护槽位状态（`current_slot` / `_fetching_new_slot` / 所有 mark 操作）；**锁内绝不放耗时操作** |
| `api_lock` | Lock | 保证同时只有一个线程发 HTTP 到代理 API（服务商有 QPS 限制） |
| `_rate_lock` | Lock | 保护令牌桶时间戳数组 `_api_timestamps` |

**使用方式**：
- `_fetch_proxy_from_api`：**先过令牌桶（`_rate_lock`），再持 `api_lock`**，不碰 `slot_lock`。HTTP 请求（可能超时 15s）在 `api_lock` 下执行，不阻塞其他线程正常使用现有代理。
- `_wait_api_token`：**只持 `_rate_lock`**，和其他两把锁完全隔离。
- 其他所有路径（`get_valid_proxy` / `mark_proxy_*` / `_fetch_new_slot`）：**只持有 `slot_lock`**，不碰 `api_lock` / `_rate_lock`。

### 模式切换（默认层）

由 `_apply_time_based_policy()` 在以下三处自动调用：构造函数初始化、`get_valid_proxy()` 每次取代理时、`mark_proxy_failed()` 失败回调时。

- **两层关系**：默认层（时间策略）是兜底值；覆盖层（profile）针对特定数据源。`_resolve_threshold()` 优先读 profile，没有 profile 才回落到默认层。

| 模式 | 时段 | current_threshold（无 profile 时生效） |
|------|------|--------------------------------------|
| 盘中 | 工作日 09:30-11:30 / 13:00-15:00 | **50**（`_DEFAULT_TRADING_THRESHOLD`） |
| 盘后 | 其他时间 | **300**（`_DEFAULT_NON_TRADING_THRESHOLD`） |

### Profile 差异化阈值（覆盖层）

不同数据源反爬压力不同，通过 thread-local profile **全时段覆盖**默认层阈值——`_resolve_threshold()` 只要检测到当前线程有 profile，就直接返回 profile 对应的值，不再看当前是盘中还是盘后。

| Profile 标签 | 调用方 | threshold | 含义 |
|-------------|--------|-----------|------|
| `spot` | `src.live.scheduler` 盘中轮询拉 `ak.stock_zh_a_spot_em()` | 100 | 实时行情 push2 接口，每轮拉一次，反爬中等 |
| `hist` | `src.data.updater._update_single_stock_daily` | 50 | 日线行情（push2his.eastmoney.com 反爬严） |
| `fund` | `src.data.updater._update_single_stock_fund_flow` | 500 | 资金流接口重，一个代理撑久点好 |

profile 是**全时段覆盖**。`spot` profile 在盘中由 scheduler 设置，覆盖默认阈值 50→100（盘中实时行情拉取，每轮一次，反爬压力小于日线历史 pull，所以 100 次换代理）。`hist` / `fund` profile 只在盘后 updater 里设置，不会盘中触发。

**使用方式**（必须 try/finally 清理，否则 profile 泄漏到后续任务）：

```python
default_proxy_manager.set_profile("hist")
try:
    ak.stock_zh_a_hist_em(...)
finally:
    default_proxy_manager.clear_profile()
```

### 🔴 禁止事项

- ❌ 禁止在 `with slot_lock` 块内放 HTTP 请求或 sleep
- ❌ 禁止让请求线程同步等待替换完成（必须走后台线程 `_fetch_new_slot`）
- ❌ 禁止绕过 `expire_at` 检查直接使用代理
- `src/proxy/akshare_concurrent.py` 是项目自己编写的补丁实现（以 akshare 新版 `http.request_with_retry` 为 API 底，叠加非交易时段保护、stop_flag 提前终止、结果按页重排等业务逻辑），**可以随时修改**。但修改后需要重新验证：akshare 升级时 API 路径可能变（历史上 `akshare.utils.request.request_with_retry` → `akshare.utils.http.request_with_retry`），不要硬编码旧路径
- ❌ 禁止猜测外部库的实际 HTTP 请求量（如 `ak.stock_zh_a_spot_em()` 不是 1 次请求，底层走 `fetch_paginated_data` 分页拉取），必须追到 HTTP 源码层验证
- 代理系统会在运行时动态覆盖 akshare 原有函数（`http_patch.py.install_fast_patch()` 通过 `setattr` 替换 `sys.modules['akshare.*']` 下的函数为 `akshare_concurrent.py` 里的并发版）。遇到 akshare 函数行为异常时，**先查 `http_patch.py` 和 `src/proxy/akshare_concurrent.py`，不要跑到 pip 安装的 akshare 源码里找**
- `fetch_paginated_data()` proxy patch（`src/proxy/akshare_concurrent.py`）用 `max_workers=min(8, len(pages))` 并发分页 + 每页 `time.sleep(random.uniform(0.5, 1.5))` 降速 + 结果按页码重排（dict 收集后按 pages 顺序 extend，避免并发完成顺序导致 DataFrame 行顺序不稳定）。另外有时间哨兵：非交易时段直接 raise `OutsideTradingWindowError` 放弃本轮；并发中途越过交易时段边界时 `stop_flag` 让剩余线程提前 return None。分析请求量时注意 8 并发 × 每页随机 sleep
- `PatchedSession.request()` 用 `while True` 无限重试（"永不放弃"设计），但**请求层面没有熔断**——当出口 IP 被封但代理 API 正常返回代理时，会无限烧 IP。代理 API 层面有完整的令牌桶 + 熔断 + 错误分类三层防护，请求层面没有。这是已知的架构限制

---

## GUI 自动化铁律

`src/live/gui_automation.py` 通达信 GUI 自动化层经多轮重构，以下是踩过的坑和必须遵守的规则。**修改 GUI 自动化相关代码前必须读完本节**。

### 1. pyautogui click 后鼠标必然遮挡（高频坑）

**凡是点完 A → 立刻要用 `locateOnScreen` 在 A 附近（下拉列表、重试同一按钮、任务栏刚点开的窗口）找东西**，必须 `pg.moveTo(box.left - offset, ...)` 把鼠标移开。`locateOnScreen` 是像素匹配，鼠标光标本身就是一个像素色块，会让匹配失败。

**典型场景**：
- 点 `select_account.png` → 下拉列表在按钮正下方 → 鼠标不移开，`locateOnScreen` 找 `account_xxx.png` 每次都失败
- 点 `ths_icon.png` → 任务栏图标 → 鼠标不移开，重试时永远找不到自己刚点过的图标
- 点 `order_btn.png` → 交易界面弹出 → 鼠标不移开，重试时可能挡住交易界面标志

### 2. `locateCenterOnScreen` vs `locateOnScreen` 的选择

| 函数 | 返回类型 | 可用属性 |
|---|---|---|
| `locateCenterOnScreen` | `Point(x, y)` | 只有 `.x` `.y`，**没有** `.left` `.top` `.height` |
| `locateOnScreen` | `Box(left, top, right, bottom)` | 四个边 `.left` `.top` `.right` `.bottom`，还有 `.width` `.height` |

**要算鼠标偏移 = 必须用 `locateOnScreen`**。混用会导致 `AttributeError: 'Point' object has no attribute 'left'`。

**分工原则**：
- 只需要点中心 → `locateCenterOnScreen`，简洁
- 需要 `.left`/`.top`/`.height` 算偏移（鼠标移开）→ `locateOnScreen`

### 3. 通达信交易端不能直接 start 子进程

**`xiadan.exe` 不能用 `Application.start(xiadan.exe)` 直接启动** —— 那样绕过了同花顺主程序的账号管理，会丢账户配置数据（重新启动后通达信无法自动登录，卡在登录对话框）。

**正确启动方式**（从同花顺主程序间接进入）：
```
点任务栏 ths_icon.png → 启动/激活同花顺主程序
等 order_button.png 出现（主程序登录完成，最多 30s）
connect hexin.exe → set_focus + maximize（确保主窗口在最前可见）
点 order_button.png → 进入交易界面
等 login_account.png 出现（交易界面就绪，最多 30s）
```

### 4. 杀进程后必须等它真的退干净

`taskkill /F /IM xiadan.exe` 返回 exit code 0 不代表进程已退出。必须轮询 `tasklist` 确认进程真正消失，再拉起新实例 —— 不然写账户配置文件时会冲突导致数据损坏。

当前实现：`_kill_xiadan()` 用 `tasklist | find "xiadan.exe"` 轮询，每次间隔 2s，最多 20s。

### 5. pywinauto connect 用进程名即可，不需要完整路径

之前存 `THS_EXE_PATH = r"C:\同花顺软件\同花顺\xiadan.exe"` 是冗余的。`connect(path='xiadan.exe')` 一样能找到进程，还不依赖安装路径。`hexin.exe` 同理。

### 6. `start_trade_app` 三层策略（禁止改回盲目 kill+重启）

| 路径 | 条件 | 动作 | 耗时 |
|---|---|---|---|
| ① | 屏幕上已能看到 `login_account.png`（交易界面已在最前） | 直接 return，啥都不动 | 2-3s |
| ② | xiadan 进程在跑但主窗口被盖住/最小化 | connect + set_focus + maximize + ShowWindow(SW_SHOW) | 3-5s |
| ③ | 以上都不行（进程没跑或窗口完全不可见） | `_kill_xiadan()` + 从同花顺主程序间接启动 | 15-25s |

**99% 的场景走路径①秒返回**。只有在进程完全挂死或从未启动时才走到路径③。

### 7. DPI 缩放影响模板图片匹配

系统 DPI 缩放 150% 时，pyautogui 的 `locateOnScreen` 截图和模板图片如果分辨率不一致会完全匹配失败。**截取模板图片时必须和运行环境 DPI 完全一致**。如果将来换机器或改了系统缩放，所有 `assets/button_picture/trade_app/*.png` 模板都要重新截取。
