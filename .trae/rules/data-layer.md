---
description: 数据层（fetcher/updater/loader）、读写工具链、两层契约文件、Parquet 目录命名与数据文件速查
alwaysApply: false
globs: "src/data/**/*.py, src/utils/storage.py, src/utils/paths.py, src/utils/code_normalize.py"
---

# 数据层规范

## 🔴 三层职责总览（改动前先判定归属）

数据层所有改动必须先判定"我现在做的事属于哪一层"，再在对应文件动手。不确定时先搜同类函数在哪个文件。

| 层 | 文件 | 核心职责 | 禁止 |
|---|---|---|---|
| **fetcher** | `src/data/fetcher.py` | 纯远程 API 适配：调 `ak.*`、代理 profile、列名校验 | 落盘缓存、异常捕获、业务推算 |
| **updater** | `src/data/updater.py` | 调 fetcher + `atomic_write_parquet` 落盘 + 缓存过期策略 | 直接调 `ak.*`、纯远程不拉 |
| **loader** | `src/data/loader.py` | 纯本地 Parquet/CSV 读取 + 列名翻译 | 远程拉取、落盘 |

典型判定：远程拉交易日历→fetcher `fetch_trade_calendar()`；缓存覆盖距离判断→updater `update_trade_calendar(min_future_days=7)`；查最近已过交易日→调用方业务逻辑；读本地拼行情→loader `load_stock_data()`；日线增量追加→updater `update_stock_daily()`。

## 🔴 读写工具链（强制）

位置 `src/utils/storage.py`。所有数据文件读写**禁止直接 `pd.read_csv` / `df.to_parquet`**，必须走 storage 原子读写函数（防 Windows Defender / 并发 mmap 锁半写损坏）。

存储分层：`market_data/raw/`（历史行情/资金流/指标/元数据）= **全 Parquet**（`memory_map=True` + `zstd`）；`market_data/runtime/`（账户/持仓/交易日志/选股）= **全 CSV**（人类可读、数据量小）。

| 场景 | 函数 | 关键特性 |
|---|---|---|
| 写 CSV（仅 runtime） | `atomic_write_csv` | tmp + `os.replace` 原子替换，`index=False` + `encoding='utf-8-sig'` |
| 写 Parquet（仅 raw） | `atomic_write_parquet` | 同上，`engine='pyarrow'` + `compression='zstd'` |
| 读 CSV（仅 runtime） | `read_csv_safe` | 不存在返回空 DataFrame，`guess_code_cols` 强制代码列 `dtype=str`（防 `000034`→`34`） |
| 读 Parquet（仅 raw） | `read_parquet_safe` | 默认 `memory_map=True`，不存在返回空 DataFrame |

akshare 返回的代码列已保证 str + 6 位，格式契约由 fetcher 负责，updater 透传不做 `str().zfill(6)` 空转。例外：直接 `requests` 爬的第三方 JSON（如新浪 `SECURITY_CODE`）需手动 `str().zfill(6)` 兜底。

## 🔴 fetcher.py 统一契约

核心职责：akshare API 适配隔离层，所有对外数据获取都走这里，调用方禁止直接 `import akshare`。

**写/改 fetcher 函数前过 4 项 checklist**：① 明确对应哪个 `ak.*`；② `akshare_contracts.py` 有没有该接口的 `_CN_COLS`/`_EN_COLS`（没有先加，远程拉一次实测列名）；③ 四铁律实现；④ 禁止项确认（函数体内有没有 `atomic_write_parquet`/`to_parquet`/日期推算/异常降级/`return None`）。

**fetcher 只做四件事**：调 `ak.*`；设置/清理代理 profile；akshare 不守契约时降级（`if df is None: df = pd.DataFrame()`，契约对齐不是业务降级）；列名校验 `if not df.empty: check_akshare_cols(df, 常量, "描述")`。

**4 条铁律**：
1. 所有异常原样上抛，禁止 try/except 后 return None/降级
2. 空 df 原样返回，禁止空 df → None 转换
3. akshare 不守契约时对齐（少数接口对无数据返回 None → `pd.DataFrame()` 降级，不让 None 泄漏）
4. 列名校验带 empty 保护：`if not df.empty: check_akshare_cols(...)`

**调用方责任边界**（fetcher 不知道业务上下文，降级策略在调用方）：scheduler 盘中轮询 try/except + `spot_df.empty`→continue；hua_jing_sell.py/慌境.py 分钟行情大 try 包裹→返回"数据缺失"；updater 筹码 ThreadPoolExecutor `future.result(timeout=900)` 单条失败隔离。

proxy profile / 重试策略 ≠ 契约，调用方无需感知 profile。

## 📚 两层契约文件

`src/data/` 下两个契约文件：

| 文件 | 职责 | 列名风格 |
|------|------|---------|
| `akshare_contracts.py` | 上游 API 契约：Parquet 原始中文列 → 消费端英文列 | 磁盘存中文（保真快照），消费端 `apply_contract()` 翻译英文 |
| `internal_contracts.py` | 内部运行时契约：position_manager/engine 定义的 CSV 格式 | 中文（给人看 + 通达信风格） |

### akshare_contracts.py 关键约束

- **本地存储铁律**：raw/ 层 Parquet 严格保留上游原始列和数据，不 rename、不加工、不补列、不删列。**例外 1**：板块成分股两层落盘（ODS `board_cons_raw/` 保真 16 列，DWD `board_industry_cons.parquet` 是 4 列映射表）。**例外 2**：fetcher 统一 drop 东方财富 `序号` 列（分页行索引，无持久化价值）。
- **`apply_contract(df, column_map, expected_en_cols)` 是全项目唯一翻译入口**，读 Parquet 后必须调（`expected_en_cols` 必填，缺失抛 RuntimeError），禁止手动 `df.rename()` 或硬编码中文列消费。
- 当前维护 13 组 CN→EN schema + 6 组源头校验列集（set）：`STOCK_HIST_SCHEMA`/`ETF_HIST_SCHEMA`/`LOF_HIST_SCHEMA`/`FUND_FLOW_SCHEMA`/`MINUTE_SCHEMA`/`SPOT_SCHEMA`/`ETF_SPOT_SCHEMA`/`LOF_SPOT_SCHEMA`/`FUND_FLOW_RANK_SCHEMA`/`HOT_RANK_SCHEMA`/`BOARD_NAME_SCHEMA`/`BOARD_CONS_SCHEMA`/`CYQ_SCHEMA`；set 有 `BOARD_NAME_CN_COLS`/`BOARD_CONS_CN_COLS`/`LHB_CN_COLS`/`INDEX_HIST_EN_COLS`/`INDEX_INFO_EN_COLS`/`TRADE_CAL_COLS`。

### internal_contracts.py 关键约束

- 4 个 CSV 列定义为 dict 常量（单一真相源）：`ACCOUNT_SCHEMA`/`POSITION_SCHEMA`/`TRADE_LOG_SCHEMA`/`CHOSEN_STOCK_SCHEMA`。
- 所有向这 4 个 CSV 写 `atomic_write_csv(df, PATH)` 的位置，紧前面必须加 `assert set(df.columns) == set(对应_SCHEMA)`（position_manager.py 10 处 + engine.py 1 处已强制）。
- 账户类型列必须用抽象标识（`信达证券账户A`/`信达证券账户B`/`南京证券账户A`/`模拟炒股账户A`），禁止真实姓名缩写/券商全名（详见 account-mapping 规则）。

## 🔴 loader.py 统一契约

核心职责：本地数据读取 + 消费侧 Dtype 归一化的唯一边界，业务代码禁止直接 `pd.read_parquet`。

**只做四件事**：① 拼正确路径（从 `paths.py` 拿常量）；② `read_parquet_safe` 读；③ `apply_contract` 列名翻译；④ Dtype 归一化（`date` 强制 `pd.to_datetime`、代码列强制 `str`）——这是全项目唯一该做 dtype 归一化的地方。

**绝不做**：远程拉取；落盘写文件；业务推算（merge 资金流/补今日行归 pipeline/tools.py）；中间层反复 `pd.to_datetime`/`strftime`；try/except 后静默返回 None。

**为什么中间层不能做 dtype 归一化**：之前 `tools.append_today_row` 有 4 次日期格式转换（`datetime.now().strftime` → `pd.to_datetime(df['date'].iloc[-1]) >= pd.to_datetime(today_str)` → `pd.Timestamp(today_str)` 塞新行 → concat 完再整列 `pd.to_datetime`）。根因是不确定 `df['date']` 是 str 还是 Timestamp，每一步都防御性转换；但 Parquet 读出来本就是 `datetime64[ms]`，loader 已归一化，中间层防御全是冗余。正确做法：dtype 不确定的问题在 loader 边界层解决一次，下游全程放心用；未来某个 updater 把 date 写成 object dtype 时，loader 那行 `pd.to_datetime` 也能兜住，下游零感知。

输出契约：`date`=`datetime64[ns]` 升序无 NaT；`stock_code`=`str` 6 位；OHLCV 等数值 float64/int64。

## 🔴 updater.py 统一契约

核心职责：调 fetcher 拿远程数据 + `atomic_write_parquet` 落盘 + 缓存过期策略。

**只做四件事**：① 调 fetcher（不直接调 akshare）；② 列名对齐（转英文后存或保持中文让 loader 转）；③ Dtype 落盘规范（日期存 `datetime64[ms]`、代码存 `str`，不存 object dtype 日期字符串）；④ 缓存过期/增量策略。

**绝不做**：直接 `import akshare`；业务推算（算指标/merge 资金流）；`pd.to_datetime` 又 `strftime` 回去；异常静默吞掉。

**读写闭环契约**（fetcher → updater → Parquet → loader → pipeline → 策略，全链路 dtype 不退化）：

```
fetcher 返回 df（akshare 原始 dtype）
  → updater 用 atomic_write_parquet 落盘
    → Parquet 原生 datetime64[ms] 日期 / str 代码
      → loader 读入 + pd.to_datetime（边界层归一化，兜底）
        → 下游全程 Timestamp，不再转换
```

## 📚 Parquet 目录命名规则（强制）

`market_data/raw/` 下目录名反映业务语义，**不直接镜像上游依赖名**（akshare API 名不稳定，磁盘目录是稳定资产）。API → 业务目录映射隔离在 `fetcher.py` 层。

映射（API 名 → 业务目录名 → fetcher 函数）：

| akshare 接口函数 | 业务目录名 | fetcher.py 函数 |
|---|---|---|
| `ak.stock_zh_a_hist_em()` | `stock_daily_hist` | `fetch_daily_hist()` |
| `ak.stock_fund_flow_individual_hist_em()` | `stock_fund_flow` | `fetch_fund_flow()` |
| `ak.stock_cyq_em()` | `stock_cyq` | `fetch_stock_cyq()` |
| `ak.fund_etf_hist_em()` | `etf_daily_hist` | `fetch_etf_hist()` |
| `ak.fund_lof_hist_em()` | `lof_daily_hist` | `fetch_lof_hist()` |
| `ak.index_zh_daily_em()` | `index_daily_hist` | `fetch_index_daily()` |

要点：目录名小写 + 下划线，不带后缀；常量定义在 `paths.py`（如 `STOCK_DAILY_HIST_DIR`、`STOCK_FUND_FLOW_DIR`），常量名 = 目录名大写且不得有损缩写（目录 `stock_daily_hist` 对应 `STOCK_DAILY_HIST_DIR`，不准简写成 `STOCK_DAILY_DIR`）；上游改名时搜索范围仅限 fetcher.py 和本规则映射表。

## 📚 Parquet 元数据命名规则（强制）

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

## 📚 数据文件速查表

### A 股基础数据（Parquet，每只一个文件）

| 路径 | 写入方 | 读取方 | 内容 |
|------|--------|--------|------|
| `market_data/raw/stock_daily_hist/` | `updater.update_stock_daily()` | `loader.load_stock_data()`、回测引擎 | 日线行情（前复权） |
| `market_data/raw/stock_fund_flow/` | `updater.update_stock_fund_flow()` | `loader.load_stock_data(load_fund_flow=True)` | 资金流 |
| `market_data/raw/stock_indicator/` | `indicator_precompute.precompute_all()` | 回测引擎优先读此缓存，实盘不碰 | 预计算指标 + winner |

### 已关闭数据源（调度已注释，磁盘保留历史）

`stock_cyq/`（筹码）、`etf_daily_hist/`、`lof_daily_hist/`、`index_daily_hist/`、`board_cons_raw/`（板块成分 ODS 496 文件）。

### 元数据快照（Parquet，每类一个，活跃使用）

| 文件 | 写入方函数 | 触发方式 | 内容 |
|------|-----------|---------|------|
| `stock_spot.parquet` | `updater.update_stock_spot()` | ✅ 盘中每轮（scheduler 调） | 全市场 A 股实时行情快照（22 列） |
| `board_industry_cons.parquet` | `updater.update_board_industry_cons()` | ✅ 手动/盘后 | 行业板块成分股 DWD 层（4 列映射表） |
| `board_industry_names.parquet` | 同 ↑ | ✅ 手动/盘后 | 行业板块名称列表（13 列上游原样） |
| `hot_rank.parquet` | `updater.update_hot_rank()` | ✅ 手动/盘后 | 人气榜前 100 名（6 列） |
| `etf_spot.parquet` | `updater.update_etf_spot()` | ✅ 手动/盘后 | ETF 实时行情（37 列，限流较严） |
| `lof_spot.parquet` | `updater.update_lof_spot()` | ✅ 手动/盘后 | LOF 实时行情（14 列） |
| `fund_flow_rank.parquet` | `updater.update_fund_flow_rank()` | ⚠️ 手动/盘后（限流最严） | 个股资金流排名（14 列） |
| `index_stock_info.parquet` | `updater.update_index_stock_info()` | ✅ 手动/盘后 | 指数列表（3 列，相对静态） |

> 所有 `market_data/` 落盘逻辑全部归 `updater.py`；scheduler 只调 `updater.update_stock_spot()` 拿 df，不直接写 Parquet。ETF/LOF/资金流/指数不在盘中自动刷新。

### 指数成分股（每指数一个文件，无代码消费）

`index_cons/` 下 `hs300_df.parquet`/`zz500_df.parquet`/`zz1000_df.parquet`/`zz2000_df.parquet`，手动维护。

### 实盘运行时状态（CSV，进程间共享）

| 路径 | 内容 | 写入方 |
|------|------|--------|
| `market_data/runtime/account_data.csv` | 账户资金/可用余额 | `src/live/position_manager.py` |
| `market_data/runtime/position_data.csv` | 当前持仓明细 | ↑ |
| `market_data/runtime/trade_log.csv` | 买卖交易记录 | ↑ |
| `market_data/runtime/chosen_stock.csv` | 选股结果 | `src/live/engine.py` |

### 数据目录（不要删）

`market_data/raw/`（`stock_cyq`/`board_cons_raw`/`stock_fund_flow` 接口只返回近期数据，删了永久丢失）；`market_data/runtime/`（**绝对不要删**，实盘状态无接口可恢复）；`output/`（日志 + 回测报告）。

## updater.py 线程池配置

| 函数 | max_workers | 备注 |
|------|------------|------|
| `update_stock_daily` | 8 | 动态分流：今日除权股全量 + 新股全量 + 其余增量 |
| `update_stock_fund_flow` | 100 | 每只股票 1 次 |
| `update_etf_daily` / `update_lof_daily` | 100 | 每只 1 次 |
| `update_stock_cyq` | 3 | 每只 1 次 |
| `update_board_industry_cons` | 15 | 每板块 1 次 |

## 日线智能分流机制

除权日 == 今天（东方财富 datacenter-web `RPT_SHAREBONUS_DET` 识别）或本地无 parquet（新股）→ 全量重拉；否则 → 增量（读本地最后日期，只拉 `last_date+1~today`，`concat + drop_duplicates(keep='last')`）。正常盘后 ~99.7% 走增量。

## 📚 关键事实速查

| 问题 | 答案 |
|------|------|
| 有多少只股票？ | `market_data/raw/stock_daily_hist/` 下的 parquet 文件数（与 `STOCK_SPOT_PARQUET` 行数一致） |
| `src.data.updater` 从哪拿股票列表？ | `read_parquet_safe(STOCK_SPOT_PARQUET)` → `market_data/raw/stock_meta/stock_spot.parquet` |
| 代理池实际并行量？ | **单槽位设计（`ProxyManager` 始终只维护一个 `current_slot`），失效后异步 fetch 新槽位替换** |
| 盘后总请求量？ | 日线（动态分流：今日除权股 0~20 只全量 + 新股 + 其余 ~5900 只增量）+ 资金流（每只股票 1 次）+ 1 次 datacenter-web API 除权识别 |

## 数据源

- **akshare**：实时行情、历史日线、资金流、行业板块（主力）。
- **同花顺交易端本地数据**：通过 GUI 自动化获取（补充）。
