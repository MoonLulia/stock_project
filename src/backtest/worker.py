"""单股回测 Worker：封装单只股票的完整回测逻辑（数据加载→日循环→绩效计算），可作为 callable 传入 ProcessPoolExecutor 并行执行。"""

# ---------- 标准库 ----------
import logging
from typing import Any, Dict, List, Optional, Tuple

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.indicators.indicator_core import get_indicator_namespace
from src.rules.limit import (
    is_limit_up_day, is_limit_down_day,
    is_price_at_limit_up, is_price_at_limit_down,
)
from src.indicators.indicator_pipeline import build_backtest_indicator_df
from .position import PositionManager
from .performance import PerformanceCalculator

logger = logging.getLogger(__name__)


def _clamp_price_to_range(price: float, high: float, low: float) -> Tuple[float, bool]:
    """将委托价格限制在当日最高/最低价范围内，确保撮合有效。

    策略可能返回超出当日价格区间的委托价（如昨收价、限价单），
    引擎需将其修正为当日可成交的价格。

    参数:
        price: 策略返回的委托价
        high: 当日最高价
        low: 当日最低价

    返回:
        (调整后的价格, 是否触发了 clamp)
    """
    if price > high:
        return high, True
    elif price < low:
        return low, True
    return price, False


class StockBacktestWorker:
    """单股回测 Worker

    封装单只股票的完整回测流程，可作为 callable 传入并行执行器。

    职责：
    1. 加载单只股票的行情+指标数据
    2. 逐日执行策略信号（买入/卖出），含涨跌停防护
    3. 回测结束后强制平仓
    4. 计算单股绩效，返回结构化结果

    设计要点：
    - 与引擎解耦：Worker 自包含所有必要信息（策略列表、配置、资金）
    - 无副作用：不修改任何全局状态，纯函数风格
    - 可序列化：所有成员均为可 pickling 的对象（支持多进程）
    """

    def __init__(
        self,
        strategies: list,
        strategy_config: dict,
        initial_capital_per_stock: float,
        start_date: str,
        end_date: str,
    ):
        """初始化 Worker

        参数:
            strategies: Strategy 对象列表
            strategy_config: 策略配置字典（含 position_ratio 等）
            initial_capital_per_stock: 单股初始资金
            start_date: 回测开始日期
            end_date: 回测结束日期
        """
        self._strategies = strategies
        self._strategy_map = {s.name: s for s in strategies}
        self._config = strategy_config
        self._initial_capital = initial_capital_per_stock
        self._start_date = start_date
        self._end_date = end_date

        self._position_ratio = strategy_config.get('position_ratio', 1.0)

    def __call__(
        self,
        stock_code: str,
        spot_df: pd.DataFrame,
    ) -> Tuple[str, bool, Optional[Dict], Optional[List], Optional[pd.DataFrame], Optional[List]]:
        """执行单只股票回测（供 ProcessPoolExecutor 调用）

        参数:
            stock_code: 6 位股票代码
            spot_df: 已清洗的行情快照 DataFrame

        返回:
            Tuple[str, bool, dict|None, list|None, DataFrame|None, list|None]:
            (股票代码, 是否成功, 绩效字典, 交易列表, 原始行情数据, 账户价值历史)
        """
        return self.backtest_single_stock(stock_code, spot_df)

    def backtest_single_stock(
        self,
        stock_code: str,
        spot_df: pd.DataFrame,
    ) -> Tuple[str, bool, Optional[Dict], Optional[List], Optional[pd.DataFrame], Optional[List]]:
        """执行单只股票的完整回测

        参数:
            stock_code: 6 位股票代码
            spot_df: 行情快照 DataFrame

        返回:
            与 __call__ 相同的元组格式
        """
        # ----- 1. 加载数据 -----
        stock_data = build_backtest_indicator_df(
            stock_code,
            spot_df,
        )
        if stock_data is None:
            return stock_code, False, None, None, None, None

        # ----- 2. 初始化 -----
        pos_mgr = PositionManager(
            initial_capital=self._initial_capital,
            position_ratio=self._position_ratio,
        )

        start_date = pd.to_datetime(self._start_date)
        end_date = pd.to_datetime(self._end_date)

        # 数据范围校验
        if stock_data['date'].min() > start_date:
            logger.warning(f"股票 {stock_code} 数据不足，跳过")
            return stock_code, False, None, None, None, None

        history_days = (stock_data['date'] < start_date).sum()
        min_history = 100
        if history_days < min_history:
            logger.warning(f"股票 {stock_code} 历史数据不足{min_history}天，跳过")
            return stock_code, False, None, None, None, None

        mask = (stock_data['date'] >= start_date) & (stock_data['date'] <= end_date)
        date_range_data = stock_data.loc[mask]
        if date_range_data.empty:
            return stock_code, False, None, None, None, None

        start_index = date_range_data.index[0]
        end_index = date_range_data.index[-1]

        # ----- 3. 提取指标命名空间 -----
        ind = get_indicator_namespace(stock_data)
        stock_value = ind.stock_value[1]
        stock_name = ind.stock_name[1]

        # ----- 4. 逐日回测循环 -----
        for i in range(start_index, end_index + 1):
            pos_mgr.record_value(ind.date[i], ind.close_price[i])

            if pos_mgr.has_position():
                self._check_sell(
                    pos_mgr, ind, i, stock_code, stock_name, stock_value, stock_data
                )

            if not pos_mgr.has_position():
                self._check_buy(
                    pos_mgr, ind, i, stock_code
                )

        # ----- 5. 强制平仓 -----
        self._force_close(
            pos_mgr, ind, end_index, stock_code, stock_name, stock_value, stock_data
        )

        # ----- 6. 计算绩效 -----
        trades = pos_mgr.trades
        value_history = pos_mgr.value_history

        perf = PerformanceCalculator.calculate_single_stock(
            trades=trades,
            initial_capital=self._initial_capital,
            value_history=value_history,
            total_days=len(stock_data),
        )

        return stock_code, True, perf, trades, stock_data, value_history

    def _check_sell(
        self,
        pos_mgr: PositionManager,
        ind,
        i: int,
        stock_code: str,
        stock_name: str,
        stock_value: Any,
        stock_data: pd.DataFrame,
    ) -> None:
        """检查并执行卖出信号。

        卖出判定优先级（与实盘 engine.py 对称）：
        1. 一字板不卖：涨停/跌停全天封死，无流动性，直接 return。
        2. 化境卖出：check_hua_jing_sell_daily() 因回测只有日线数据、
           化境条件（30分钟K线 KDJ/LWR）无法模拟，固定返回 False 跳过。
        3. 策略自定义卖出：sell_signal(ind, i, current_trade)，由买入该持仓的
           策略判定。多数策略返回 (False, None, None) 占位；已实现真实逻辑的
           策略（如可利融义）接线后直接生效，无需再改 worker.py。
        """
        if is_limit_down_day(ind, i):
            return

        if is_limit_up_day(ind, i):
            return

        current_trade = pos_mgr.get_current_trade()
        strategy_name = current_trade.get('strategy_name')

        from src.rules.hua_jing_sell import check_hua_jing_sell_daily
        sell_signal, sell_price, sell_reason = check_hua_jing_sell_daily(ind, i)

        # 化境卖出未触发时，交给买入该持仓的策略自定义卖出（预留接线）
        if not sell_signal:
            strategy = self._strategy_map.get(strategy_name)
            if strategy is not None:
                sell_signal, sell_price, sell_reason = strategy.sell_signal(ind, i, current_trade)

        if not sell_signal:
            return

        # 策略可能不指定卖出价/理由：价格取当日收盘价，理由给默认文案
        if sell_price is None:
            sell_price = ind.close_price[i]
        if sell_reason is None:
            sell_reason = "策略自定义卖出"

        orig_sell_price = sell_price
        sell_price, clamped = _clamp_price_to_range(sell_price, ind.high_price[i], ind.low_price[i])
        if clamped:
            logger.warning(
                f"[卖出] {strategy_name} {stock_code} {stock_name} "
                f"{ind.date[i]}: 委托价 {orig_sell_price:.2f} 超出当日 "
                f"[{ind.low_price[i]:.2f}, {ind.high_price[i]:.2f}], clamp 到 {sell_price:.2f}"
            )

        if is_price_at_limit_down(ind, i, sell_price):
            return

        trade_record = pos_mgr.execute_sell(
            price=sell_price,
            quantity=None,
            reason=sell_reason,
        )
        if trade_record:
            trade_record.update({
                'stock_code': stock_code,
                'stock_name': stock_name,
                'sell_index': i,
                'sell_date': ind.date[i],
                'position_days': i - trade_record.get('buy_index', 0),
                'stock_value': stock_value,
                'stock_data': stock_data,
            })
            pos_mgr.add_trade(trade_record)

    def _check_buy(
        self,
        pos_mgr: PositionManager,
        ind,
        i: int,
        stock_code: str,
    ) -> None:
        """检查并执行买入信号"""
        if is_limit_up_day(ind, i):
            return

        if is_limit_down_day(ind, i):
            return

        for strategy in self._strategies:
            buy_signal, buy_price, buy_reason, trade_extra = strategy.buy_signal(ind, i)
            if not buy_signal:
                continue

            orig_buy_price = buy_price
            buy_price, clamped = _clamp_price_to_range(buy_price, ind.high_price[i], ind.low_price[i])
            if clamped:
                logger.warning(
                    f"[买入] {strategy.name} {stock_code} {ind.date[i]}: "
                    f"委托价 {orig_buy_price:.2f} 超出当日 "
                    f"[{ind.low_price[i]:.2f}, {ind.high_price[i]:.2f}], clamp 到 {buy_price:.2f}"
                )

            if is_price_at_limit_up(ind, i, buy_price):
                continue

            if is_price_at_limit_down(ind, i, buy_price):
                continue

            trade_info = {
                'strategy_name': strategy.name,
                'strategy': strategy.name,
                'buy_index': i,
                'buy_date': ind.date[i],
                'buy_reason': buy_reason,
                'buy_turnover_rate': ind.turnover_rate[i],
                **trade_extra,
            }

            quantity, cost = pos_mgr.calc_buy_units(buy_price)
            if quantity > 0:
                success = pos_mgr.execute_buy(buy_price, quantity, trade_info)
                if success:
                    break

    def _force_close(
        self,
        pos_mgr: PositionManager,
        ind,
        end_index: int,
        stock_code: str,
        stock_name: str,
        stock_value: Any,
        stock_data: pd.DataFrame,
    ) -> None:
        """回测结束后强制平仓"""
        if not pos_mgr.has_position():
            return

        current_trade = pos_mgr.get_current_trade()
        sell_price = ind.close_price[end_index]
        forced_reason = "回测结束强制平仓"

        strategy_name = current_trade.get('strategy_name', '?')
        force_executed = False
        if is_limit_down_day(ind, end_index):
            logger.warning(
                f"[{stock_code}] 回测结束日一字板跌停，强制平仓无法执行，"
                f"策略={strategy_name}"
            )
        elif is_price_at_limit_down(ind, end_index, sell_price):
            logger.warning(
                f"[{stock_code}] 回测结束日收盘价 {sell_price:.2f} 触及跌停价，"
                f"强制平仓无法执行，策略={strategy_name}"
            )
        else:
            trade_record = pos_mgr.execute_sell(
                price=sell_price,
                quantity=None,
                reason=forced_reason,
            )
            if trade_record:
                trade_record['forced_close'] = True
                trade_record.update({
                    'stock_code': stock_code,
                    'stock_name': stock_name,
                    'sell_index': end_index,
                    'sell_date': ind.date[end_index],
                    'position_days': end_index - trade_record.get('buy_index', 0),
                    'stock_value': stock_value,
                    'stock_data': stock_data,
                })
                pos_mgr.add_trade(trade_record)
                force_executed = True
