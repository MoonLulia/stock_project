"""项目内部运行时数据格式契约。

====================================================================
  与 akshare_contracts.py 的关系
====================================================================
这两个文件是**两类完全不同的契约**，不要混淆：

  akshare_contracts.py  —  上游 API 契约（外部输入 → 中文列 → apply_contract → 英文消费）
  internal_contracts.py —  内部运行时契约（项目自己定义的 CSV 格式 → 列名稳定，无上游风险）

为什么这里保持中文列名？
  - 这些是 executor.py / engine.py 自己读写的中间格式，不依赖任何第三方 API
  - 没有"源头变更"风险——列名就是代码里 dict 的 key，不会突然改变
  - 用中文是因为这几个运行时 CSV 同时也是给**人看的**（market_data/runtime/ 下的 CSV），
    通达信导出的数据也是中文列名，保持一致方便排查

什么时候改英文？
  - 如果你觉得项目内部也应该全英文，把下面的列名字符串换成英文，然后 executor.py / engine.py
    里引用常量替换硬编码字符串即可——只影响这一个文件 + executor.py / engine.py 两个文件。

为什么每个 CSV 只用一个 list？
  - 同一个 list 同时承担：①完整性校验（assert set(df.columns) == set(ORDER)）
                          ②写入顺序约束（pd.DataFrame(..., columns=ORDER) 或 df[ORDER]）
  - 双写 frozenset + 顺序 list 是过度设计，改列时容易漏改第二个常量
====================================================================
"""

# ==================== 4 个运行时 CSV 的列定义 ====================
# 每个常量是一个 list，顺序即 CSV 列顺序；完整性校验时用 set() 转集合比较

# account_data.csv — 账户资金快照（通达信导出格式，手动维护）
ACCOUNT_ORDER = [
    '账户类型',
    '可用余额',
    '总资产',
]
ACCOUNT_DTYPE = {
    '账户类型': str,
    '可用余额': float,
    '总资产': float,
}

# position_data.csv — 当前持仓明细
POSITION_ORDER = [
    '股票代码',
    '股票名称',
    '账户类型',
    '策略名称',
    '买入日期',
    '买入价格',
    '买入理由',
    '买入数量',
    '持仓天数',
    '今日买入状态',
    '今日卖出状态',
    '今日加仓状态',
    '预期卖出价格',
]
POSITION_DTYPE = {
    '股票代码': str,
    '股票名称': str,
    '账户类型': str,
    '策略名称': str,
    '买入日期': str,
    '买入价格': float,
    '买入理由': str,
    '买入数量': int,
    '持仓天数': int,
    '今日买入状态': int,
    '今日卖出状态': int,
    '今日加仓状态': int,
    '预期卖出价格': float,
}

# trade_log.csv — 完整交易流水（买入/卖出/加仓 三种动作共用一个表）
TRADE_LOG_ORDER = [
    '股票代码',
    '股票名称',
    '账户类型',
    '策略名称',
    '交易类型',
    '交易日期',
    '交易时间',
    '交易价格',
    '交易数量',
    '交易理由',
]
TRADE_LOG_DTYPE = {
    '股票代码': str,
    '股票名称': str,
    '账户类型': str,
    '策略名称': str,
    '交易类型': str,
    '交易日期': str,
    '交易时间': str,
    '交易价格': float,
    '交易数量': int,
    '交易理由': str,
}

# chosen_stock.csv — 本轮选股结果（engine.py worker 进程池输出，executor.py 消费）
CHOSEN_STOCK_ORDER = [
    '股票代码',
    '股票名称',
    '策略名称',
]
CHOSEN_STOCK_DTYPE = {
    '股票代码': str,
    '股票名称': str,
    '策略名称': str,
}