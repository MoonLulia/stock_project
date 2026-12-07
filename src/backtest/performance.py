"""业绩指标计算：收益率/夏普/最大回撤。"""

# ---------- 标准库 ----------
import math
from typing import List, Dict, Any, Optional

# ---------- 第三方库 ----------
import numpy as np
import pandas as pd


class PerformanceCalculator:
    """绩效计算器 - 纯函数式，不依赖引擎状态"""

    @staticmethod
    def calculate_single_stock(
            trades: List[Dict[str, Any]],
            initial_capital: float,
            value_history: List[Dict[str, Any]],
            total_days: int
    ) -> Dict[str, Any]:
        """计算单只股票的绩效（全部返回小数形式）"""
        if not value_history:
            return {
                'initial_capital': initial_capital,
                'final_capital': initial_capital,
                'total_return': 0.0,
                'annualized_return': 0.0,
                'max_drawdown': 0.0,
                'win_rate': 0.0,
                'avg_return': 0.0,
                'trades': 0,
            }

        value_df = pd.DataFrame(value_history).set_index('date')
        final_value = value_df['total_value'].iloc[-1]
        total_return = final_value / initial_capital - 1

        # 年化收益率（小数）
        annualized_return = ((final_value / initial_capital) ** (250 / total_days) - 1) if total_days > 0 else 0

        # 最大回撤（小数，负号表示回撤）
        cumulative_returns = value_df['total_value'] / initial_capital
        peak = cumulative_returns.cummax()
        drawdown = (cumulative_returns - peak) / peak
        max_drawdown = drawdown.min() if len(drawdown) > 0 else 0

        # 胜率 / 平均收益（小数）
        win_rate = avg_return = 0.0
        if trades:
            price_changes = [t['price_change'] for t in trades]
            win_count = len([pc for pc in price_changes if pc >= 0])
            win_rate = win_count / len(price_changes)
            avg_return = np.mean(price_changes) if price_changes else 0

        return {
            'initial_capital': initial_capital,
            'final_capital': final_value,
            'total_return': total_return,
            'annualized_return': annualized_return,
            'max_drawdown': max_drawdown,
            'win_rate': win_rate,
            'avg_return': avg_return,
            'trades': len(trades),
        }

    @staticmethod
    def calculate_overall(
            all_trades: List[Dict[str, Any]],
            stock_performance: Dict[str, Dict[str, Any]],
            initial_capital_per_stock: float
    ) -> Dict[str, Any]:
        """计算总体绩效（全部返回小数形式）"""
        total_stocks = len(stock_performance)
        total_initial = initial_capital_per_stock * total_stocks
        total_final = sum(p['final_capital'] for p in stock_performance.values())
        total_return = (total_final / total_initial - 1) if total_initial > 0 else 0.0
        total_profit = total_final - total_initial

        if all_trades:
            price_changes = [t['price_change'] for t in all_trades]
            position_days = [t['position_days'] for t in all_trades]

            win_trades = [pc for pc in price_changes if pc >= 0]
            loss_trades = [pc for pc in price_changes if pc < 0]

            win_rate = len(win_trades) / len(price_changes) if price_changes else 0
            avg_return = np.mean(price_changes) if price_changes else 0
            avg_profit = np.mean(win_trades) if win_trades else 0
            avg_loss = np.mean(loss_trades) if loss_trades else 0
            avg_position_days = np.mean(position_days) if position_days else 0
            max_profit = max(price_changes) if price_changes else 0.0
            max_loss = min(price_changes) if price_changes else 0.0
        else:
            win_rate = avg_return = avg_profit = avg_loss = avg_position_days = max_profit = max_loss = 0.0
            price_changes = []
            position_days = []

        # 复利计算：price_change 已是小数，直接 (1 + pc)
        final_result = initial_capital_per_stock
        for pc in price_changes:
            final_result = final_result * (1 + pc)

        sum_position_day = sum(position_days) if position_days else 0
        sum_price_change = sum(price_changes) if price_changes else 0

        if final_result <= 0 or sum_position_day <= 0:
            compound_interest = 0
        else:
            compound_interest = math.pow(
                math.pow((final_result / initial_capital_per_stock), (1 / sum_position_day)), 250
            )

        return {
            'total_stocks': total_stocks,
            'total_initial_capital': total_initial,
            'total_final_capital': total_final,
            'total_return': total_return,      # 小数
            'total_profit': total_profit,      # 金额(元)
            'win_rate': win_rate,              # 小数：0.5 = 50%
            'avg_return': avg_return,          # 小数
            'avg_profit': avg_profit,          # 小数
            'avg_loss': avg_loss,              # 小数
            'max_profit': max_profit,          # 小数
            'max_loss': max_loss,              # 小数
            'total_trades': len(all_trades),
            'avg_position_days': avg_position_days,
            'original_result': initial_capital_per_stock,
            'final_result': final_result,
            'sum_position_day': sum_position_day,
            'sum_price_change': sum_price_change,  # 小数累加
            'compound_interest': compound_interest,
        }
