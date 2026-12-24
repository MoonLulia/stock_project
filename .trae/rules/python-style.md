---
description: 编写或修改 Python 源码时的代码风格与文件头规范（docstring、import、__init__、异常处理）
alwaysApply: false
globs: "**/*.py"
---

# Python 代码风格规范

## 文件头部规范（docstring + import）

### Docstring 分层原则（PEP 257 + Google 风格）

每层 docstring 只说该层该说的事，禁止越界复述。

| 层级 | 必须回答 | 不该回答 |
|------|---------|---------|
| 模块 | 是什么、为什么存在、边界/约束 | 函数实现细节、参数说明 |
| 类 | 是什么、为什么存在、与其他类的关系 | 方法内部实现 |
| 函数 | 做什么、参数、返回值、副作用、边界条件 | 每一行代码在干什么 |

### 模块 docstring

默认单行（项目 ~87.5% 模块适用）：`"""实盘交易引擎核心：交易循环驱动 + 策略调度与信号判定。"""`，位置在文件最顶部，紧跟 shebang/encoding 声明。

多行（仅复杂设计决策时）：短摘要（1 行）→ 空行 → 高层概括（不展开函数实现细节）。禁止复述函数 docstring 已写的实现细节。

**硬性禁止**：❌ `@file:` / `@description:` 伪标签；❌ 模块 docstring 写函数级实现细节（具体 API、参数、阈值）。

**例外**：`src/strategies/*.py`（活跃策略文件）不写模块 docstring——策略说明已由 `CLIENT_RULES` 字符串承担，避免双处维护。

### 函数 docstring（Google 风格，强制）

公开函数/方法必须写；私有 `_` 前缀可省略但建议写关键边界条件。

强制规则：第一行简短摘要；Args/Returns/Raises/Note 按需出现；类型注解已在签名里则 Args 不重复类型；不写实现细节（除非该实现本身是行为约束）；边界条件必须写（文件不存在返回什么、参数为空怎样、副作用是什么）。

### 导入分组（PEP 8 三段式 + marker）

```python
# ---------- 标准库 ----------
import logging
import os

# ---------- 第三方库 ----------
import pandas as pd
import akshare as ak

# ---------- 本地模块 ----------
from src.utils.paths import PROJECT_ROOT
```

顺序固定：标准库 → 第三方库 → 本地模块。每组之间空一行，marker 与紧接的 import 之间不留空行。即使只有一组也要写 marker。标准库判定：`import xxx` 里 `xxx` 是 `sys.stdlib_module_names` 里的模块。

### `__init__.py` 与导入层级规范（强制）

公共 API 直接在子模块暴露，禁止在 `__init__.py` 做无意义重导出。

- 合法用途：① 有实际逻辑代码（如 `src/strategies/__init__.py` 的自动发现 + 懒加载代理函数）；② 仅一个引导 docstring。
- 硬性禁止：❌ `from .submodule import SomeClass, __all__ = [...]` 纯重导出；❌ `__all__` 列表（项目从不用 `import *`）。

导入必须直达子模块：

```python
# ✅
from src.core.base_strategy import BaseStrategy
from src.core.field_def import FieldDef
from src.core.registry import register_strategy_class
# ❌
from src.core import BaseStrategy, FieldDef
```

统一映射：`BaseStrategy`→`src.core.base_strategy`；`FieldDef`→`src.core.field_def`；`register_strategy_class`/`get_strategy_class`/`get_strategy_names`/`iter_registry_entries`→`src.core.registry`。例外仅 `src.strategies` 包（有实际逻辑，且只导出运行时必须暴露的符号）。

## 异常处理

- `try/except Exception` 保护指标访问（回测/实盘引擎中 Parquet 缓存列可能缺失）。
- 返回安全默认值（`False`、`None`、`0.0`）。
- 禁止裸 `except:`。
