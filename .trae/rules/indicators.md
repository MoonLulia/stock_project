---
description: 技术指标计算（回测 vs 实盘两条独立路径）、指标列名速查、MA/RSI/KDJ/MACD/BOLL 等公式、WINNER 筹码算法、精度一致性规则
alwaysApply: false
globs: "src/indicators/**/*.py, src/data/tools.py"
---

# 指标计算规范

## 🔴 指标计算：回测 vs 实盘两条独立路径（互不干扰）

| 维度 | 回测引擎 | 实盘引擎 |
|------|----------|----------|
| 入口函数 | `indicator_pipeline.build_backtest_indicator_df()` | **sell/buy**：`indicator_pipeline.build_live_indicator_df()` <br> **choose_stock**：`worker_pool._cached_load_and_compute_global()`（内联不走 pipeline） |
| 数据源 | 直接读 `stock_indicators/` Parquet 缓存（**预计算时已经算好全部指标**） | 两条路径相同：`loader.load_stock_history()` 读日线 Parquet → `tools.append_today_row()` 拼今日实时行情 |
| 计算函数 | **不计算**（缓存就是最终成品） | 两条路径相同：`indicator_compute.compute_indicators_live()` — 精简版（只算策略实际引用的 ~18 列指标 + 1 列 weekly_ma5 + winner，快 40-50%；资金流 10 列来自原始数据，非本函数计算） |
| 是否碰缓存 | ✅ 只读缓存，**不会主动检查是否过期** | ❌ 每次强制重新计算，完全不碰 `stock_indicators/` |
| 缓存写入方 | `indicator_precompute.py` → `indicator_pipeline.build_precompute_indicator_df()` → `indicator_compute.compute_indicators_backtest()` — 全量（**88 列**），收盘后全量重算 → 写入 `stock_indicators/` | 不写缓存 |

### 实盘指标加载的两条路径（为什么分叉）

两条路径的核心步骤完全相同：读日线 → merge 历史资金流 → 拼今日行情 → 算指标 → 补元信息。差异只在性能优化层：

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

### 列级差异（精确到每一列）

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

## 🔴 精度一致性规则（强制）

**改任何指标相关的精度/格式/round 行为前，先 grep + Read `src/indicators/indicator_core.py` 看实际 round 定义**，不要凭"rolling mean 通常出多位小数"这种印象瞎猜——MA5/MA10/MA20/MA30/MA60 全都是 `.round(2)`，指标源头已经锁了精度。

**三条具体规则**：

1. **round 过的 float 之间做算术运算，结果必须再 round 一次消除浮点抖动**——`ma20[i].round(2) - ma20[i-1].round(2)` 在 Python 浮点运算中会产生 `-3.8500000000000014` 这样的噪声，存进 dict 或写日志前必须 `round(..., 2)`
2. **同一个值出现在多个展示/存储位置时，所有位置的精度格式必须一起改**——典型如 A20X 同时出现在四处：detect_signal dict 的值、回测 buy_signal trade_extra 的值、should_buy reason 的 f-string 精度、`excel_fields` 的 `number_format`。改其中一个位置的 round/f-string/format 时，必须同步改其余所有位置
3. **excel_fields 的 number_format 必须与实际数据精度匹配**——`FieldDef('a20x', 'A20X', 10, '0.0000')` 在实际精度只有 2 位时会显示 `1.4300` 这种尾零噪音。number_format 的小数位数 = 该字段实际 round 后的最大精度，不要多写也不要少写

## 📚 指标列名速查

### 两层命名体系

文档中 `A5`、`BOLL.UB`、`MACD.DIF` 等是**语义速记**（给人看的写法），实际 DataFrame 列名**全是小写下划线风格**。策略代码里通过 `get_indicator_namespace()` 封装为 `SimpleNamespace`，访问方式是 `ind.列名[i]`。

> 行情原始列映射（`akshare_contracts.py STOCK_HIST_SCHEMA`）见 `data-layer.md`。**不要绕过 loader/scheduler 的 apply_contract 直接 `pd.read_parquet()` 读原始数据**——跳过 `STOCK_HIST_SCHEMA` 会得到中文列名，下游所有指标计算函数都会因为 KeyError 找不到 `close_price` 而崩。

### 第一层：行情基础列（每个策略都要用）

| 语义 | 实际列名 | 访问方式 | 备注 |
|------|---------|---------|------|
| 收盘价 | `close_price` | `ind.close_price[i]` | |
| 最高价 | `high_price` | `ind.high_price[i]` | |
| 最低价 | `low_price` | `ind.low_price[i]` | |
| 开盘价 | `open_price` | `ind.open_price[i]` | |
| 成交量 | `trade_volume` | `ind.trade_volume[i]` | 不是 `volume` |
| 换手率 | `turnover_rate` | `ind.turnover_rate[i]` | 小数形式，`0.05` = 5% |

### 第二层：筹码指标

| 语义 | 实际列名 | 访问方式 | 备注 |
|------|---------|---------|------|
| **筹码获利比例** | `winner` | `ind.winner[i]` | 小数 0~1，对应通达信 WINNER 百分比 |

### 第三层：技术指标

**均线（MA）**：`ma5`/`ma10`/`ma20`/`ma30`/`ma60`（语义速记 A5/A10/A20/A30/A60）。成交量均线：`vol_ma5`、`vol_ma10`。

**斜率/差分命名约定（通用）**：任何指标名后加 `X` 表示该指标的**一阶差分（斜率）**，即 `indicator[i] - indicator[i-1]`。`A5X` = MA5 斜率、`A20X` = MA20 斜率、`DIFX`/`Ix` = MACD DIF 斜率。`A20X > 0` 等价于 MA20 今日值 > 昨日值（均线上行）；`DIFX > 0` 等价于 DIF 今日值 > 昨日值（MACD 动量增强）。用户文档里 `Ix` 是 `DIFX` 的简写。

**RSI**：`rsi1`（6日）、`rsi2`（12日）、`rsi3`（24日）。金叉：`ind.rsi1[i] > ind.rsi2[i]` 且 `ind.rsi1[i-1] <= ind.rsi2[i-1]`。

**布林带**：`boll_lower`（下轨）、`boll`（中轨 = MA20）、`boll_upper`（上轨）。

**KDJ**：`kdj_k` / `kdj_d` / `kdj_j`。

**LWR（慢威廉 = 100 - KDJ 补数，N=9, M1=3, M2=3）**：`lwr1 = 100 - kdj_k`、`lwr2 = 100 - kdj_d`，取值 0~100。

**MACD**：`dif`（不是 `macd_dif`）、`dea`（不是 `macd_dea`）、`macd`（柱状）。

**OBV**：`obv` / `maobv`。

### 涨跌幅

所有涨跌幅**内部存储为小数形式**（`0.012` = +1.2%），展示层直接内联 `f"{x * 100:.2f}%"` 格式化，不经过工具函数。

## 🔴 通达信筹码获利比例算法（WINNER）

> ✅ 已验证：参数已锁定，通过 Fengwo DLL 三方交叉验证（通达信客户端 vs fengwo DLL vs 本算法），MAE 0.168%，可视为通达信 WINNER 的 Python 等价实现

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
