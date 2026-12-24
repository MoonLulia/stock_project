---
name: multiprocess-verification
description: 修改 src/live/worker_pool.py 或 src/live/engine.py 中涉及多进程选股（detect_signal 批量调用）的逻辑后，用确定性验证 + A/B 性能对比验证修改正确、无负优化。触发场景：改了多进程选股逻辑、进程池配置、detect_signal 相关代码，或怀疑选股结果波动/变慢。
---

# 多进程选股确定性 + 性能验证

修改 `src/live/worker_pool.py` 或 `src/live/engine.py` 中涉及多进程选股（detect_signal 批量调用）的逻辑后，**必须用这套方法验证修改正确、无负优化**。禁止"改了就算"。

## 一、确定性验证（最高优先级）

目标：同一轮内所有 worker 对同一只股票 + 同一策略的 detect_signal 结果完全一致，跨轮次结果完全可重现（确定性排序已保证，核心逻辑禁止任何随机源）。

**已知两个独立随机源，必须全部消除**：

| 随机源 | 表现 | 根因 | 修复位置 |
|--------|------|------|----------|
| DataFrame 行顺序波动 | 同样 N 行但 `stock_code, strategy` 排列每轮不同 | `apply_async` 异步收集完成顺序不固定 | `engine.py` 已加 `chosen_df.sort_values(by=['股票代码','策略名称']).reset_index(drop=True)` — **已消除** |
| 核心检测逻辑波动 | 命中数每轮不同 | 策略 detect_signal 里有 `random` / `datetime.now()` / 读实时数据 | 检查所有策略 `detect_signal` 方法，禁止出现上述调用 |

> `检测时间` 字段跨 worker 波动——已消除。该字段已从返回值中彻底移除（返回列 = `['股票代码','股票名称','策略名称']`）。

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

## 二、性能验证（A/B 对比，必须在真实数据上跑）

**严禁用 mock 数据、严禁只看一轮、严禁 destroy_resident_pool 后每轮重建进程池**。

**A/B 对比步骤**：

1. **跑原始版**：`git stash` 存当前改动 → `git checkout <目标commit> -- src/live/` 恢复原始版 → 跑完原始版测量 → `git checkout HEAD -- src/live/` 恢复当前版
2. **冷启动 vs 热状态分开测**：先 `destroy_resident_pool()`，第一轮是冷启动（进程 spawn + parquet 首次从磁盘加载，14-20s），第二轮起是热状态（进程已常驻 + parquet 被 OS page cache 命中，7-8s）。**实盘永远是热状态，以热状态为准**
3. **先 warmup 再测量**：`choose_stock_action()` 先跑 1 轮 warmup（让进程池常驻 + OS 页缓存填充），然后测 5 轮取 median/mean
4. **必须记录三个指标**：热状态 median 时间、命中股票数量、不含时间戳的结果 hash

**实测数据参考**（28 进程 + 5931 只股票 + 3 策略 + 本地 5926 parquet 缓存）：

| 版本 | 冷启动首轮 | 热状态 median | 命中数 | hash |
|------|-----------|--------------|--------|------|
| 原始版 aa06a3f | 14.34s | 7.99s | 2131 | 08efbd0ddf63974e |
| 确定性修复 bfbc63f | 14.69s | 7.41s | 2131 | 08efbd0ddf63974e |

**判定标准**：
- ❌ 负优化：热状态 median 变慢超过 **0.5s**
- ❌ 命中数变化（排除策略本身修改的情况）
- ❌ 不含时间戳的 hash 变化
- ✅ 可接受：热状态差异 < 0.5s、命中数不变、hash 不变

## 三、常见陷阱

1. **测试脚本每轮 destroy_resident_pool()**：把实盘当冷启动测。正确做法是只在最开始 destroy 一次，后面复用
2. **Windows spawn 无限递归**：测试脚本忘了 `if __name__ == '__main__'` 保护 → 子进程重复 import 脚本 → 重复创建进程池 → RuntimeError。**任何涉及 multiprocessing 的测试脚本必须加此保护**
3. **git checkout 恢复旧文件名**：`git checkout <旧commit> -- src/live/` 会把历史上的旧文件名恢复出来。跑完 A/B 对比后要检查 `Get-ChildItem src\live\*.py`，旧文件名必须手动删掉
4. **异步完成顺序 = 行顺序不稳定**：`pool.map()` 返回顺序固定，`apply_async()` 收集顺序不固定。worker_pool 用 `apply_async`，主进程收集后**必须按业务主键排序**才能稳定
5. **pickle payload 膨胀**：ctx 广播时 `pickle.dumps` 的 payload 大小影响 IPC 开销。不要塞大对象（DataFrame、numpy 数组）进 payload，只塞配置常量
