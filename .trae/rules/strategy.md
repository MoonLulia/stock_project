---
description: 策略开发规范：BaseStrategy 类结构、CLIENT_RULES 模板、买卖信号接口、回测 vs 实盘分离、数据流、detect_signal/should_buy 职责
alwaysApply: false
globs: "src/strategies/**/*.py, src/core/*.py"
---

# 策略开发规范

## 🔴 统一策略类结构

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
```

### 类名命名规范（强制）

类名 = `STRATEGY_NAME` 的拼音转换（首字母大写，去掉非字母字符） + `Strategy` 后缀。**禁止自译或意译**。

| 策略名类型 | 转换规则 | 例子 |
|-----------|---------|------|
| 中文（纯汉字） | 每个汉字拼音首字母大写 + 连写 | "慌境" → `HuangJingStrategy` |
| 中文（含括号/标点） | 去掉括号和标点后按纯汉字处理 | "换斗移星（华锦版）" → `HuanDouYiXingHuaJinBanStrategy` |
| 纯英文/缩写 | 直接保留原样 + Strategy | "MW策略" → `MWStrategy` |
| 外来音译词 | **优先拼音**（不使用原外文） | "法拉利法" → `FaLaLiFaStrategy` |

### 策略注册机制（隐式，自动完成）

`@register_strategy_class` 装饰器执行时，注册表会自动：
1. 读取模块级 `STRATEGY_NAME` 作为策略唯一名称（**禁止手动设类属性 `name`**，除非故意覆盖）
2. 同时注册为回测和实盘策略类（因为继承同一个 `BaseStrategy`，两个接口都实现了）
3. 懒加载：首次查询策略列表时，registry 会 import `src.strategies` 包触发所有装饰器

**策略名冲突**：如果两个模块的 `STRATEGY_NAME` 相同，后加载的会覆盖前者的类引用（不报错）。开发新策略前先确认 `src/strategies/` 下没有同名策略。

### 必须声明的内容

| 声明项 | 位置 | 作用 |
|--------|------|------|
| `STRATEGY_NAME` | 模块级变量 | 注册表自动读取；文件名应与其保持一致（仅为可读性，注册不依赖文件名） |
| `CLIENT_RULES` | 模块级变量 | 客户规则说明（见模板） |
| `@register_strategy_class` | 类装饰器 | 注册为回测+实盘策略 |
| `allowed_accounts` | 类属性 | 实盘允许的账户类型 |
| `max_positions_per_account` | 类属性 | 单账户最大持仓数（0 = 禁止开仓） |
| `default_buy_ratio` | 类属性 | 默认买入仓位比例 |
| `default_sell_ratio` | 类属性 | 默认卖出仓位比例 |
| `excel_fields` | 类属性（回测，实盘参数之后） | 回测 Excel 报告扩展列声明（List[FieldDef]），纯展示，和 trade_extra 完全独立 |

### excel_fields 字段注册机制（隐式，自动批量注册）

回测引擎启动时会调用 `register_strategy_excel_fields`，自动扫注册表中所有策略类，把每个策略的 `excel_fields` 批量注册到 `field_registry`。注册时带 `owner=STRATEGY_NAME`：
- **多策略共享同名字段**：field_registry 里只会存一份，owners 集合包含多个策略名
- **单策略回测时只显示自己的扩展列**：`get_all_fields(enabled_strategies=[当前策略])` 会过滤 owners 不包含当前策略的字段
- **字段顺序**：策略声明的 `excel_fields` 列表顺序就是 Excel 列的顺序

**FieldDef 定义**（`src/core/field_def.py`）：`(field_name, display_name, width=10, number_format=None, align='center')`。`field_name` 是 trade dict 取值的 key，必须和 buy_signal trade_extra / sell_signal current_trade 里的 key 对齐，否则 Excel 列会全空。

## 🔴 CLIENT_RULES 模板（强制）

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
- **买入条件如有时间窗口也必须标注执行时间**；**卖出条件必须每条标注执行时间**（每条末尾用括号标注，禁止用一条约束型条目统说明）
- 标注价格（P买/P卖）；卖出条件编号延续本块买入条件，不从 1 重新开始；标注两边独有的条件和差异原因
- **回测 buy_signal reason 格式**：**只写 P买 来源公式**（如 `P买=收盘价`、`P买=涨停日(H+L)/2`），策略条件本身禁止写入（策略条件的精确数值已通过 excel_fields 独立列承载）。多策略同回测场景下，buy_reason 是区分不同策略买入价格模型的唯一标记
- **卖出条件说明**：引擎层三级卖出判定——① 一字板不卖（最高优先级）→ ② 化境卖出（30分钟K线全局统一择时信号）→ ③ 策略自定义卖出（各策略 `should_sell`，OR 关系，② 未触发时才查 ③）
- **实盘 should_buy reason 格式**：多信息点用中文分号 `；` 分隔。每条写**动作标签 + 判定关系 + 精确数值**，以 `【策略名+动作】` 开头
- **变量名必须对应用户原始条件**：reason 中写条件时，变量名、时间锚点必须和用户给的条件**逐字对应**。用户写 `J+L1` 就写 `J+L1`；用户写 `n-1日`/`n日`，reason 里就必须用 `n-1日`/`n日` 做锚点
- **日期必须完整**：reason 中所有日期锚点必须用完整日期字符串（`str(ind.date.iloc[idx])` → `2026-12-04`），不准截成年份/月日/时分数值
- **算式排版**：多分量求和/对比时，每个分量独立一段，结果在最右。例：`J=45.80 L1=58.60 J+L1=104.40`。不准 `J=45.80+L1=58.60=(104.40)`
- **禁止冗余基准声明**：不要起独立一行写 `基准日线=xxx`、`基准30分钟K线=xxx`。纯单时点条件（如 KDJ、RSI 值判断）默认基于当根K线，无需声明

## 🔴 策略条件实现铁律（强制）

**代码必须逐字对应用户写的条件，禁止任何形式的隐式推导或想当然替换**。

- 用户写 `J>K`，代码就写 `j_val > k_val`，**不准**因为知道 `J>K ≡ K>D` 就写成 `k_val > d_val`
- 用户写 `L1<L2`，代码就写 `lwr1_val < lwr2_val`，**不准**因为它和 `J>K` 数学等价就用后者代替
- 用户写了几条条件，代码就独立算几条，**不准**因为"它们现在等价"就只算一条
- 返回值中的条件结果（bool），**无论成败必须保留真实值**，禁止在失败出口统一 `return (False, None, ...)` 把已经算出的中间结果一并丢弃

**为什么**：① 数学等价依赖当前指标公式，公式一变等价就破了；② 维护者不应该需要手动推导才能确认"条件 A 到底在检查用户说的哪条"；③ 失败时丢 bool 值 → reason 打印误导。

**反例**（慌境策略之前的错误写法）：

```python
# 用户写: J>K
# 错误代码:
kd_golden = k_val > d_val     # 用 K>D 代替 J>K，隐式推导
if not kd_golden:
    return False, None, None, None, None   # 失败时 kd_golden 明明是 True 也被丢弃成 None
# 正确代码:
c1 = j_val > k_val            # 直接对应用户原话
return ok, c1, c2, c3, c4, c5, diff, s   # 每条条件无论成败都保留
```

## 🔴 回测 vs 实盘规则（强制）

### 运行模式术语约定（强制）

术语按**正交维度**区分，禁止混用——`live` 唯一承担"运行模式=实盘"语义，`trading` 还给"交易/交易日"中性语义：

| 术语 | 语义维度 | 正确用法 | 禁止 |
|------|---------|---------|------|
| `live` | 运行模式=实盘 | `src/live/`、`stock_live.py`、`LiveConfig`、`compute_live_indicators`、`build_live_indicator_df`、`live_dashboard.py` | 用 `trading`/`realtime` 兼指"实盘运行模式" |
| `backtest` | 运行模式=回测 | `src/backtest/`、`stock_backtest.py`、`BacktestConfig`、`build_backtest_indicator_df` | 与 `live` 混用 |
| `trading` | 中性=交易/交易日 | `TradeAction`、`trading_calendar`、`is_trading_day()`、`TRADE_LOG_*` | 用 `trading` 兼指"实盘" |
| `realtime` | 数据时态=实时 vs 历史 | `fetch_realtime_spot()` | 用 `realtime` 兼指"实盘运行模式" |

**判定铁律**：对立面是 `backtest` 的才改 `live`；对立面是"历史数据"的 `realtime` 保留；无回测对立的中性词（`TradeAction` / `trading_calendar`）保留。

### 信号逻辑必须分开写

回测接口（`buy_signal`、`sell_signal`）和实盘接口（`detect_signal`、`should_buy`、`should_sell`）**禁止互相调用**，即使两边逻辑暂时完全一样也要各自独立实现——数据粒度、交易价格模型天然不同，今天一致不代表明天不会分叉。

### 铁律：禁止用日线模拟分钟线

回测引擎只有日线数据，策略买入/卖出条件如果完全在30分钟K线（或其他分钟级），回测接口（buy_signal/sell_signal）直接返回 False，不准用日线硬算 A5/A60、KDJ、LWR、RSI 等指标"装"出结果。CLIENT_RULES 回测部分必须诚实标注"此条件无法回测验证"。

**坑：不要尝试在本地存分钟线数据**——这条路走不通：① akshare 分钟级接口历史数据**固定31天滑动窗口**；② 31天只够回测最近一个多月，深度回测没数据；③ 除权日一来，窗口内旧K线的前复权价格过期，全量覆盖只能拉31天；④ 实盘 should_buy 本来就是实时候选时才拉30分钟K线验证。如果未来确实需要分钟线回测，必须等有能提供"几年级分钟线历史"的数据源。

### 日线指标策略：强制 14:45 时间窗口（实盘）

**铁律：实盘接口 `should_buy` 和 `should_sell` 必须校验当前时间 ≥ 14:45**，禁止日线指标策略在 14:45 之前产生任何买卖动作。

**根因**：日线指标基于当日收盘价计算。14:45 之前收盘价尚未收敛，盘中价算出来的日线指标和收盘后可能差几个百分点，条件判断不可靠。

```python
@staticmethod
def _after_deadline(current_time, dead_hour=14, dead_minute=45):
    if current_time is None:
        return False
    try:
        return (current_time.hour, current_time.minute) >= (dead_hour, dead_minute)
    except Exception:
        return False

def should_buy(self, ind, i, signal, current_time):
    if not self._after_deadline(current_time):
        return False, f"未到时间窗口: 当前{current_time.hour}:{current_time.minute:02d}, 需要≥14:45"
```

**对回测的影响**：回测接口不受影响——回测以日线收盘价建模，天然是收盘后判定。CLIENT_RULES 必须诚实标注"时间窗口：≥ 14:45"。

**唯一例外**：策略完全不使用日线指标（纯分钟线，如慌境策略），时间窗口由策略自身需求决定，不受此铁律约束。

### 卖出信号：策略自定义 vs 引擎层化境卖出

引擎层卖出判定优先级（`src/live/engine.py` `sell_stock_action`，命中即截断）：
1. **一字板不卖**（最高优先级）：当日全天封死一字板涨停 → 拒绝一切卖出
2. **化境卖出**：KDJ J<K 且 LWR L1>L2（实盘拉 akshare 30分钟K线实时判定；回测跳过）。实盘 reason 前缀以 `【统一卖出：化境卖出】` 开头（禁止写成 `【化境卖出】`，否则会被误读成"名为化境的策略"在卖出）
3. **策略自定义卖出**：各策略 `should_sell(ind, i, position, current_time)`（回测是 `sell_signal(ind, i, current_trade)`，签名不同）。慌境等无自定义卖出的策略直接 `return None`

**已禁用**：自动止盈（见 `trading-rules.md`）。

**回测结束强制平仓**：回测区间最后一天，无论任何条件，以收盘价强制平仓（跌停除外）。

## 🔴 数据流规范

### 函数签名与数据流向

**回测接口（仅被 `src/backtest/worker.py` 调用）**：

| 函数 | 返回值 | 最终去向 |
|------|--------|----------|
| `buy_signal(ind, i)` | `(bool, buy_price, reason, trade_extra)` | bool→是否买入；price→成交价；reason→Excel buy_reason 列（**只写 P买 来源公式**）；trade_extra→展开进 Position.current_trade |
| `sell_signal(ind, i, current_trade)` | `(bool, sell_price, reason)` | 策略个性化卖出条件。多数策略返回 `(False, None, None)` 占位，可利融义已实现 |

`current_trade` 由回测引擎构建（`src/backtest/position.py`），包含 `buy_index` + buy_signal 的 trade_extra 所有字段。

**实盘接口（被 `src/live/` 调用）**：

| 函数 | 返回值 | 最终去向 |
|------|--------|----------|
| `detect_signal(ind, i)` | `dict 或 None` | worker_pool→dict 直接丢弃，只记 [code,strategy] 到 CSV；engine→dict 传给 should_buy |
| `should_buy(ind, i, signal, current_time)` | `(bool, reason)` | bool→是否下单；reason→控制台 logger + 交易日志 CSV + position CSV（`【策略名+买入】` 开头） |
| `should_sell(ind, i, position, current_time)` | `dict 或 None` | 策略个性化卖出，当前阶段用户要求统一用化境卖出，策略暂返回 `None` |

### detect_signal / should_buy 职责分离（强制）

实盘买入分两轮：`worker_pool.py` 批量选股 → `engine.py` 下单确认。两者之间的信号通道只有 detect_signal 的返回 dict（一次性用完即弃）：

| 职责 | detect_signal | should_buy |
|------|:---:|:---:|
| 策略核心条件判定 | ✅ 负责（用日线 ind 算；若条件全在分钟级则直接放行） | ❌ **不重复跑**（信任 detect_signal 已判过） |
| 实盘独有校验（时间窗口/现价 vs 目标价） | ❌ **不准跑**（worker_pool 时 current_time 还不存在） | ✅ 负责 |
| 返回中间值给对方用 | ✅ dict 装中间值（如 `buy_price`、`threshold`） | ✅ 读 detect_signal 的 dict |
| 组装完整 reason | ❌ 不负责（dict 无 reason 字段） | ✅ 负责 |

**具体规则**：
- **detect_signal 只跑"与回测 buy_signal 一一对应"的核心条件**，返回的 dict 是 should_buy 需要的中间值快照
- **detect_signal 里禁止出现时间相关校验**（如 `hour < 14:45`）
- **should_buy 里禁止重复跑核心条件**——说明 detect_signal 没把核心条件跑完
- **如果策略核心条件完全不在日线 ind 上（全分钟级），detect_signal 直接放行**（返回含 `buy_price` 和 `stock_code` 的 dict），should_buy 负责拉分钟级行情跑全部核心条件。**回测 buy_signal 直接返回 False**
- **detect_signal 与 buy_signal 的中间值字段必须对齐**——回测版有什么 key，实盘版就必须有什么 key，禁止字段漂移
- **should_buy 返回 (False, reason) 的 reason 语义**——空串 `""` = 静默拒绝不打日志；非空 = 有意义的拒绝原因。所有实盘启用策略已统一为拒绝必带 reason，禁止空串静默
- **should_buy 拒绝 reason 格式**——强制 `原因类型: 关键参数` 前缀（如 `未到买入时间: 当前9:58 < 要求14:30`、`现价超目标价: 5.67 > P买=5.54`）。前缀示例（不穷尽）：`未到买入时间`、`现价超目标价`、`数据缺失`、`现价不在当日范围`、`分钟行情`、`实时验证`、`买入验证`
- **should_buy 返回 True 时的 reason 必须完整列出 CLIENT_RULES 所有买入条件**——不是"走到这一步剩下什么"，而是"决策链全貌"，供复盘
- **穿越事件（金叉/死叉/HL穿越/阈值穿越）的 reason 必须可独立验证**——reason 里必须同时写出：① 穿越触发那根 K 线的完整时间戳；② 计算公式 + 分子分母原始数值；③ 基准 K 线时间。禁止只写最终结果。检测函数（如 `_find_a5_a60_cross`）返回值必须带穿越点在 series 中的位置索引（`cross_idx` 等），让上层能从原始 DataFrame 取到穿越点时间戳

### 数据流中的价格命名约定

策略内部局部变量**禁止裸用 `buy_price`/`sell_price`**：

| 语义 | 变量名 | 出现位置 |
|------|--------|----------|
| 策略理想目标价 | `target_price` | buy_signal/should_buy 内部 |
| position CSV 真实成交价 | `real_buy_price` | should_sell 从 position 取出后 |
| 跨层契约名（不可改） | `buy_price`/`sell_price` | 接口返回值、position CSV schema |

流转链（实盘）：`target_price`（策略内）→ detect_signal/should_buy 接口返回时叫 `buy_price` → **engine 硬编码丢弃，用下单时刻 `ind.close_price[i]` 覆盖为最终成交价** → position CSV → should_sell 读出时叫 `real_buy_price`。

> detect_signal 返回的 `buy_price` 不是最终成交价，只用于 should_buy 内部做"现价是否在目标价内"验证。position_manager 要求传入 execute_buy 的必须是下单时刻的实时市价。

### 实盘关键约束：三通道数据流

should_sell 拿不到 detect_signal 的返回值，也拿不到完整的买入日指标，只能走三通道：

**通道 A：detect_signal dict（一次性通道，用完即弃）**——只在同一次 buy_stock_action 里从 detect_signal → should_buy 传一次，不进 position CSV，也不透传到 should_sell。✅ 只放 should_buy 真正需要的字段；❌ 不放 reason；❌ 不放买入日指标。

**通道 B：position dict（engine 硬编码构建，只有 2 个 key）**：

```python
position_info = {'buy_price': buy_price, 'position_days': position_days}   # engine 写死的
```

- `buy_price`：实盘实际成交价，日线 ind 里没有，必须从 position 读
- `position_days`：买入日=0，每天收盘 +1
- ❌ 禁止 `position.get('任何其他字段')`——即使 detect_signal 返回过、position CSV 存了 13 个字段，engine 也不会塞进 position dict

**通道 C：ind 反推历史指标**（should_sell 的唯一信息来源）：

```python
buy_index = i - position['position_days']   # 通用公式
buy_rsi1 = ind.rsi1[buy_index]
buy_turnover_rate = ind.turnover_rate[buy_index]
```

ind 加载的是 Parquet 里存的全部历史日线（~4000 行），远大于最大持仓天数，不会越界。

### 策略开发流程

1. 在 `src/strategies/` 下创建新文件（中文命名，与 STRATEGY_NAME 保持一致）
2. 声明模块级 `STRATEGY_NAME` 和 `CLIENT_RULES`
3. 定义策略类，继承 `BaseStrategy`，加 `@register_strategy_class`
4. 声明类属性（交易参数 + `excel_fields`）
5. 实现 5 个抽象方法（回测 2 个 + 实盘 3 个，各自独立）
6. 在 `stock_backtest.py` 的 `enabled_strategies` 中启用，回测验证
7. 在 `stock_live.py` 的 `enabled_strategies` 中启用，实盘验证
8. 验证通过后提交

### 股票池模式

**批量回测三种模式**（`src/backtest/pool_resolver.py`，根据策略配置 `stock_pool` 字段）：

| `stock_pool` 值 | 含义 | 数据源 |
|---|---|---|
| `'全市场'`（默认） | 全市场 | 已清洗（ST/前缀过滤）的行情快照 DataFrame |
| 字符串（如 `'贵金属'`） | 指定板块 | `BOARD_INDUSTRY_PARQUET` 中 `board_name` 匹配的成分股 |
| 列表（如 `['600001','000002']`） | 自定义代码 | 直接使用，**不做 ST/前缀过滤** |

**实盘四种模式**（`src/live/pool_resolver.py`，独立 resolver，不 import 回测层，多一个动态模式）：

| `stock_pool` 值 | 含义 | 数据源 | 实盘独有 |
|---|---|---|---|
| `'全市场'`（默认） | 全市场 | 直接返回 `spot_df` 全部代码 | ❌ |
| `'人气榜前100'` | 东方财富人气榜前 100 | `ak.stock_hot_rank_em()` 实时拉取（剥 SZ/SH/BJ 前缀） | ✅ |
| 字符串（如 `'贵金属'`） | 指定板块 | 同回测侧静态解析 | ❌ |
| 列表 | 自定义代码 | 直接 list → zfill(6) → 去重 | ❌ |

**白名单内连接时机**：`pre_filter.py` `apply_pre_filter_funnel` 的 **Step 1**（非 `'全市场'` 模式才执行）。

**边界铁律（不静默放宽）**：用户明确选择非 `'全市场'` 模式 = 明确指定选股边界。解析失败时**绝不 fallback 全市场**：`'人气榜前100'` 拉取失败 → 白名单为空 → 本轮不买任何新股票（卖出照常）；板块名找不到 / 自定义 list 为空 → 同上。**仅当 `stock_pool_config` 本身是完全未知类型（防御性兜底）时，才 fallback 全市场**。

**不省掉全市场行情获取**：`'人气榜前100'` 模式下 scheduler 仍然要拉全市场行情——卖出轮次需要全量持仓匹配，白名单只缩选股范围。

### 🔴 策略相关日志必须带策略名（强制）

engine 打 should_buy 拒绝/买入日志时，`strategy_name` 变量就在作用域里，**必须拼进 f-string**。禁止出现"同一股票被多策略分别拒绝，但日志无法区分是哪个策略拒绝的"场景。
