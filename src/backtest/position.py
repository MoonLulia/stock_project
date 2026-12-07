"""持仓管理：开仓/平仓/盈亏计算。"""

# ---------- 标准库 ----------
from typing import Dict, Any, List, Optional

# ---------- 本地模块 ----------
from src.rules.fees import (
    calc_buy_total_cost,
    calc_sell_proceeds_and_profit,
    calc_max_buy_units,
)


class PositionManager:
    """
    仓位管理器

    职责：
    - 管理现金、持仓数量、当前持仓信息
    - 计算可买数量
    - 执行买入/卖出（含费用计算，统一使用 src.rules.fees 费率常量）
    - 记录账户价值历史
    - 管理交易记录

    比例约定（方案1）：
      price_change 一律使用「小数形式(0~1)」存储，如 0.012 = +1.2%。
      展示层再转为百分比字符串。
    """

    def __init__(self, initial_capital: float, position_ratio: float = 1.0):
        """
        参数:
            initial_capital: 初始资金
            position_ratio:  仓位比例（1.0 = 全仓）

        说明:
            手续费率（佣金万2.5、过户万1、印花万5）统一由 src.rules.fees 管理，
            本类不再提供自定义入口，确保实盘 ↔ 回测口径100%一致。
        """
        self.initial_capital = initial_capital
        self.position_ratio = position_ratio

        # 当前状态
        self.cash = initial_capital
        self.position = 0.0
        self.current_trade: Optional[Dict[str, Any]] = None

        # 历史记录
        self.value_history: List[Dict[str, Any]] = []
        self.trades: List[Dict[str, Any]] = []

        # 当前价格（用于计算持仓市值）
        self.current_price = 0.0

    def has_position(self) -> bool:
        result = self.position > 0 and self.current_trade is not None
        return result

    def get_position_value(self, price: float) -> float:
        """获取持仓市值"""
        return self.position * price

    def get_total_value(self, price: float) -> float:
        """获取总资产（现金 + 持仓市值）"""
        return self.cash + self.get_position_value(price)

    def calc_buy_units(self, price: float) -> tuple:
        """
        计算最大可买数量（统一精算，与实盘 calc_max_buy_units 完全一致）

        返回: (可买数量, 总成本)
        如果无法买入，返回 (0, 0)
        """
        if price <= 0:
            return 0, 0
        return calc_max_buy_units(self.cash, price, self.position_ratio)

    def execute_buy(self, price: float, quantity: int, trade_info: Dict[str, Any]) -> bool:
        """
        执行买入（使用统一成本计算，实盘 ↔ 回测100%对齐）
        返回: 是否成功
        """
        if quantity <= 0 or price <= 0:
            return False

        _, total_cost = calc_buy_total_cost(price, quantity)
        if total_cost > self.cash:
            return False

        # 扣减现金
        self.cash -= total_cost
        self.position = quantity

        # 构建 current_trade，显式包含所有字段（保留 extra）
        self.current_trade = {
            **trade_info,  # 包含 extra 字段（如 band_a, peak1_date 等）
            'buy_index': trade_info.get('buy_index'),
            'buy_date': trade_info.get('buy_date'),
            'buy_price': price,
            'buy_reason': trade_info.get('buy_reason'),
            'buy_cost': total_cost,  # 含买入手续费（统一口径，实盘已对齐）
            'buy_turnover_rate': trade_info.get('buy_turnover_rate'),
        }
        return True

    def execute_sell(self, price: float, quantity: Optional[int] = None,
                     reason: str = "") -> Optional[Dict[str, Any]]:
        """
        执行卖出（使用统一盈亏计算，实盘 ↔ 回测100%对齐）

        参数:
            price: 卖出价格
            quantity: 卖出数量（None = 全仓）
            reason: 卖出理由

        返回: 交易记录（如果成功），否则 None
        """
        if not self.has_position():
            return None

        if quantity is None:
            quantity = int(self.position)

        if quantity <= 0 or quantity > self.position:
            return None

        # 统一函数：卖出净收入与盈亏（含买入手续费成本基准）
        buy_total_cost_all = self.current_trade.get('buy_cost', 0.0)
        _, net_proceeds, sell_part_cost, _ = calc_sell_proceeds_and_profit(
            price, quantity, buy_total_cost_all, int(self.position)
        )

        # 盈亏比例：小数形式（0~1），展示层才 *100 并加 %
        profit_ratio_decimal = (net_proceeds / sell_part_cost - 1.0) if sell_part_cost > 0 else 0.0

        # 构建交易记录
        trade_record = {
            'buy_index': self.current_trade.get('buy_index'),
            'buy_date': self.current_trade.get('buy_date'),
            'buy_price': self.current_trade.get('buy_price'),
            'buy_reason': self.current_trade.get('buy_reason'),
            'sell_index': None,  # 由引擎填充
            'sell_date': None,  # 由引擎填充
            'sell_price': price,
            'sell_reason': reason,
            'position_days': None,  # 由引擎填充
            'price_change': profit_ratio_decimal,  # ★ 小数形式 0~1，如 0.012 = +1.2%
            **{k: v for k, v in self.current_trade.items()
               if k not in ['buy_index', 'buy_date', 'buy_price', 'buy_reason', 'buy_cost']}
        }

        # 更新现金和持仓
        self.cash += net_proceeds

        if quantity >= self.position:
            # 全仓卖出
            self.position = 0
            self.current_trade = None
        else:
            # 部分卖出（A股暂不支持，但保留逻辑）
            self.position -= quantity
            # 更新剩余持仓成本（保持原有算法）
            remaining_ratio = self.position / (self.position + quantity)
            self.current_trade['buy_cost'] = self.current_trade['buy_cost'] * remaining_ratio

        return trade_record

    def record_value(self, date, price: float):
        """记录账户价值"""
        total_value = self.get_total_value(price)
        self.value_history.append({
            'date': date,
            'position_value': self.get_position_value(price),
            'cash': self.cash,
            'total_value': total_value,
        })

    def get_current_trade(self) -> Optional[Dict[str, Any]]:
        """获取当前持仓信息"""
        return self.current_trade

    def get_results(self) -> Dict[str, Any]:
        """获取最终结果"""
        return {
            'trades': self.trades,
            'value_history': self.value_history,
            'final_cash': self.cash,
            'final_position': self.position,
        }

    def add_trade(self, trade_record: Dict[str, Any]):
        """添加交易记录（由引擎调用）"""
        self.trades.append(trade_record)

    def has_trades(self) -> bool:
        """是否有交易记录"""
        return len(self.trades) > 0
