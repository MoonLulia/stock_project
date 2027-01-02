---
description: 回测引擎与实盘引擎工作流、多进程检测确定性/性能验证方法论、买入执行层 guard 链
alwaysApply: false
globs: "src/backtest/**/*.py, src/live/**/*.py, stock_backtest.py, stock_live.py"
---

# 引擎工作流规范

## 📚 回测引擎

### 宏观工作流

```
stock_backtest.py
  ├── BacktestConfig（import from src/backtest/config.py）
  ├── StockStrategyBacktester（src/backtest/engine.py）
  │   ├── indicator_pipeline.build_backtest_indicator_df()  ← 直接读 stock_indicator/ Parquet 缓存
  │   ├── StockPoolResolver                      ← 解析股票池
  │   ├── ProcessPoolExecutor(batch.py)          ← 并行调度
  │   └── StockBacktestWorker（src/backtest/worker.py）
  │       ├── 逐股回测
  │       ├── 每日卖出＝一字板不卖 → 化境卖出（日线跳过）→ 策略 sell_signal → 结束日强平；买入＝策略 buy_signal
  │       ├── 结束日强制平仓（跌停除外以收盘价卖出）
  │       ├── 涨跌停双层防护
  │       └── PositionManager 记录交易
  ├── PerformanceCalculator                      ← 绩效计算
  ├── Excel Report Generator                     ← 生成 .xlsx
  └── Dash Dashboard                             ← 启动可视化
```

### 函数级调用链路（微观）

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

### 关键设计

- **结束日强制平仓**：worker.py，跌停除外以收盘价卖出（回测没有盘中止盈概念）
- **涨跌停早拦截**：worker.py 在化境卖出判定之前，先检查 `is_limit_down_day(ind, i)` 和 `is_limit_up_day(ind, i)`，命中任一直接 `return`（全天封死的一字板，无流动性）
- **涨跌停价格触及检查**：`is_price_at_limit_up()` / `is_price_at_limit_down()` 作为第二层防护，买/卖价触及涨跌停价也拒绝成交
- **并行回测**：ProcessPoolExecutor，`executor.submit` 逐个提交股票任务，`as_completed` 收集结果；默认 max_workers = CPU核心数 - 1

## 📚 实盘引擎

### 宏观工作流

```
stock_live.py
  ├── ProxyManager() + install_patch()            ← 全局代理补丁生效
  └── scheduler.run()（src/live/scheduler.py）
      └── 盘中持续轮询（跑完立即下一轮），非盘中 5 秒轮询检查
          ├── should_run_trading()=True（09:30~14:57 盘中）
          │   ├── update_stock_spot()           ← 拉全量实时行情 → fetcher 剥序号列 → 落盘 STOCK_SPOT_PARQUET
          │   ├── sell_stock_action()             ← 先卖（一字板不卖 → 化境卖出30min）
          │   ├── choose_stock_action()           ← 选股（pool_resolver 白名单 + pre_filter 9步粗筛 → multiprocessing.Pool(28) → worker_pool 并行 detect_signal）
          │   ├── buy_stock_action()              ← 后买（should_buy 确认 → position_manager.execute_buy() → TradeAction.place_buy_order()）
          │   └── 无 sleep，立即启动下一轮
          └── is_close_of_day()=True（15:00 收盘后）
              ├── destroy_resident_pool()         ← 释放 4-5GB 内存
              ├── send_daily_trading_report()    ← 微信推送当日持仓截图与交易记录
              ├── daily_rollover()             ← 持仓天数+1，重置今日买入/卖出/加仓状态标记
              ├── update_stock_daily()             ← 智能分流日线更新
              ├── update_stock_fund_flow()         ← 全量资金流更新
              └── precompute_all()                ← 重算全量指标 Parquet
```

### 函数级调用链路（微观）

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

### 关键设计

- **detect_signal 在同一 scheduler 循环中被调用两次**（选股 pool + 买入确认），输入数据完全相同（spot_df 是同一个对象），结果必然一致。这是多进程架构分层的设计（pool 多进程不能把 ind 传回主进程），**不是二次确认**。

### 运行时参数

- **非盘中轮询间隔 5 秒**：`scheduler.py` 硬编码 `time.sleep(5)`（无对应常量），仅用于非盘中时间检查。**盘中不 sleep**，跑完一轮立即启动下一轮；行情获取跨点触发 `OutsideTradingWindowError` 时直接 `continue` 回循环顶部
- **进程池硬上限 28**：`engine.py` `PROC_POOL_HARD_CAP = 28`，28-31 进程占 4-5GB 内存
- **destroy_resident_pool 收盘后必调**：常驻进程池只在盘中有用，收盘后销毁释放内存

## 🔴 买入执行层 guard 与统计计数

**position_manager guard 链**（engine 的 `buy_stock_action` → position_manager `execute_buy`）：

| # | 跳过条件 |
|---|---------|
| ① | `buy_quantity <= 0`（没钱买） |
| ② | 同账户已持有同股票（持仓去重） |
| ③ | 模拟炒股余额 < 1w |
| ④ | 南京证券账户A不买0开头股票 |
| ⑤ | 策略 max_positions 超限 |

**guard 触发后 engine 侧表现**：任一层 guard 触发 → execute_buy 返回 False → 跳过 CSV 写入 → engine 外层 `if execute_buy(...) return True: success_count += 1` 条件不满足 → **position CSV 不写行、不打"执行买入"日志**；但 engine summary 里会计入 `position_manager_guard_skip_count`，确保 `total_checked = success + sum(所有拒绝项)` 数字闭合。debug 时如果发现"选股命中 N 只"但实际持仓没变，看是不是 guard 挡了（position_manager 内部每层 guard 都有自己的 logger.warning 记录具体跳过原因）。

## 🔴 多进程检测性能与确定性验证方法论

修改 `src/live/worker_pool.py` 或 `src/live/engine.py` 中涉及多进程选股（detect_signal 批量调用）的逻辑后，**必须用这套方法验证修改正确、无负优化**。禁止"改了就算"。完整步骤见技能 `multiprocess-verification`。
