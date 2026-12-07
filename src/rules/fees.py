"""费率管理：佣金/印花税/过户费计算。"""

# ---------- 标准库 ----------
from typing import Tuple

# ============================================================
# 费率常量（A股标准，与原项目硬编码值完全一致）
# ============================================================
COMMISSION_RATE = 0.00025      # 佣金率：万2.5（双向，最低5元）
COMMISSION_MIN = 5.0           # 单笔佣金最低金额（元）
TRANSFER_FEE_RATE = 0.00001    # 过户费率：万1（双向，无最低）
STAMP_TAX_RATE = 0.0005        # 印花税率：万5（仅卖出单边）
MIN_TRADE_UNITS = 100          # 最小交易单位（A股1手=100股）


# ============================================================
# 费用计算基础函数
# ============================================================
def calc_buy_fees(trade_amount: float) -> Tuple[float, float, float]:
    """
    计算买入端费用。

    Args:
        trade_amount: 成交金额（买入价 × 数量）

    Returns:
        (commission, transfer_fee, total_fee)  三项费用金额
    """
    if trade_amount <= 0:
        return 0.0, 0.0, 0.0
    commission = max(trade_amount * COMMISSION_RATE, COMMISSION_MIN)
    transfer_fee = trade_amount * TRANSFER_FEE_RATE
    total_fee = commission + transfer_fee
    return commission, transfer_fee, total_fee


def calc_sell_fees(trade_amount: float) -> Tuple[float, float, float, float]:
    """
    计算卖出端费用（含印花税）。

    Args:
        trade_amount: 成交金额（卖出价 × 数量）

    Returns:
        (commission, transfer_fee, stamp_tax, total_fee)  四项费用金额
    """
    if trade_amount <= 0:
        return 0.0, 0.0, 0.0, 0.0
    commission = max(trade_amount * COMMISSION_RATE, COMMISSION_MIN)
    transfer_fee = trade_amount * TRANSFER_FEE_RATE
    stamp_tax = trade_amount * STAMP_TAX_RATE
    total_fee = commission + transfer_fee + stamp_tax
    return commission, transfer_fee, stamp_tax, total_fee


# ============================================================
# 买入成本计算（统一口径）
# ============================================================
def calc_buy_total_cost(buy_price: float, quantity: int) -> Tuple[float, float]:
    """
    计算买入总支出（含买入手续费）。

    与回测 PositionManager.execute_buy / calc_buy_units 的成本口径完全一致。

    Args:
        buy_price: 买入单价
        quantity:  买入数量（股）

    Returns:
        (trade_amount, total_cost)
        - trade_amount: 成交金额（buy_price × quantity）
        - total_cost:   总支出（成交金额 + 买入佣金 + 买入过户费）
    """
    if buy_price <= 0 or quantity <= 0:
        return 0.0, 0.0
    trade_amount = buy_price * quantity
    _, _, total_buy_fee = calc_buy_fees(trade_amount)
    total_cost = trade_amount + total_buy_fee
    return trade_amount, total_cost


# ============================================================
# 卖出净收入与盈亏计算（统一口径）
# ============================================================
def calc_sell_proceeds_and_profit(
    sell_price: float,
    sell_quantity: int,
    buy_total_cost_all: float,
    buy_quantity_all: int,
) -> Tuple[float, float, float, float]:
    """
    计算卖出净收入与实际盈亏（与回测口径100%对齐）。

    对应回测 PositionManager.execute_sell 的公式：
        sell_part_cost = buy_cost × (sell_quantity / buy_quantity_all)
        net_proceeds   = trade_amount - 卖出手续费总额
        profit         = net_proceeds - sell_part_cost

    Args:
        sell_price:         卖出单价
        sell_quantity:      本次卖出数量（股）
        buy_total_cost_all: 该持仓总买入成本（含买入手续费，与 calc_buy_total_cost 结果一致）
        buy_quantity_all:   该持仓总买入数量（股）

    Returns:
        (trade_amount, net_proceeds, sell_part_cost, actual_profit)
        - trade_amount:    卖出成交金额
        - net_proceeds:    卖出实际到手资金（成交金额 - 卖出手续费）
        - sell_part_cost:  卖出部分对应摊薄后的买入成本（含买入手续费）
        - actual_profit:   实际盈亏 = net_proceeds - sell_part_cost
    """
    if sell_price <= 0 or sell_quantity <= 0 or buy_quantity_all <= 0:
        return 0.0, 0.0, 0.0, 0.0

    trade_amount = sell_price * sell_quantity
    _, _, _, total_sell_fee = calc_sell_fees(trade_amount)
    net_proceeds = trade_amount - total_sell_fee

    # 按卖出比例分摊买入总成本（与回测完全一致的口径）
    sell_part_cost = buy_total_cost_all * (sell_quantity / buy_quantity_all)
    actual_profit = net_proceeds - sell_part_cost

    return trade_amount, net_proceeds, sell_part_cost, actual_profit


# ============================================================
# 买入数量精算（与回测 PositionManager.calc_buy_units 对齐）
# ============================================================
def calc_max_buy_units(available_cash: float, buy_price: float,
                       position_ratio: float = 1.0,
                       min_trade_units: int = MIN_TRADE_UNITS) -> Tuple[int, float]:
    """
    根据可用资金精算最大可买数量（考虑手续费后试算）。

    算法与回测 PositionManager.calc_buy_units 完全一致：
    1. 先粗略估算
    2. 再精确迭代试算（确保总支出 ≤ 可用资金）
    3. 应用仓位比例，最后取整

    Args:
        available_cash:  可用资金（元）
        buy_price:       买入单价
        position_ratio:  仓位比例（1.0 = 全仓）
        min_trade_units: 最小交易单位

    Returns:
        (max_units, total_cost)
        - max_units:  可买数量（min_trade_units 的整数倍，不足则返回 0）
        - total_cost: 对应数量下的总支出（含买入手续费）
    """
    if available_cash <= 0 or buy_price <= 0 or position_ratio <= 0:
        return 0, 0.0

    # 1. 粗略估算（假设手续费占比为佣金率，先估一把）
    rough_units = int(
        available_cash / (buy_price * (1 + COMMISSION_RATE)) // min_trade_units
    ) * min_trade_units
    if rough_units < min_trade_units:
        return 0, 0.0

    # 2. 精确试算（从估算值向下迭代，确保资金足够）
    max_units = rough_units
    while max_units >= min_trade_units:
        _, total_cost = calc_buy_total_cost(buy_price, max_units)
        if total_cost <= available_cash:
            break
        max_units -= min_trade_units

    if max_units < min_trade_units:
        return 0, 0.0

    # 3. 应用仓位比例（再做一次取整）
    max_units = int(max_units * position_ratio // min_trade_units) * min_trade_units
    if max_units < min_trade_units:
        return 0, 0.0

    # 重新精算最终成本
    _, total_cost = calc_buy_total_cost(buy_price, max_units)
    return max_units, total_cost
