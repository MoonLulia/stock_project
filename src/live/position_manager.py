"""实盘持仓管理器：GUI 下单执行 + 费用精算 + CSV 三表（持仓/账户/日志）维护。"""

# ---------- 标准库 ----------
import logging
from datetime import datetime

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.paths import (
    RUNTIME_ACCOUNT_DATA_CSV, RUNTIME_POSITION_DATA_CSV, RUNTIME_TRADE_LOG_CSV,
)
from src.rules.fees import (
    calc_max_buy_units,
    calc_buy_total_cost,
    calc_sell_proceeds_and_profit,
    calc_buy_fees,
    calc_sell_fees,
)
from src.utils.storage import atomic_write_csv, read_csv_safe
from src.strategies import get_strategy_class
from src.data.internal_contracts import POSITION_SCHEMA, TRADE_LOG_SCHEMA, ACCOUNT_SCHEMA
from .gui_automation import TradeAction

logger = logging.getLogger(__name__)


def execute_buy(
        stock_code, stock_name, strategy_name, account_types,
        buy_price, buy_reason, buy_ratio, position_days,
        today_buy_status, today_sell_status, today_add_position_status, expect_sell_price
):
    """执行买入并更新持仓/账户/日志

    【实盘强制规则】
    ``buy_price`` 必须是**下单时刻的实时市场价格**（``ind.close_price[i]``），
    严禁传入策略计算的理论/历史参考价（如秦安P买、昨日收盘价等）。
    通达信交易软件只会以实时价成交，记录价格必须与实际成交价保持一致，
    否则后续卖出时的盈亏判断将全部失真，客户也会看到不符的交易记录。
    """
    trade_action = TradeAction()

    actually_bought = False

    for account_type in account_types:

        trade_type = "买入"

        if '/' in buy_ratio:
            numerator, denominator = map(int, buy_ratio.split('/'))
            ratio = numerator / denominator
        else:
            ratio = 1.0

        account_df = read_csv_safe(RUNTIME_ACCOUNT_DATA_CSV, dtype=ACCOUNT_SCHEMA)
        account_row = account_df[account_df['账户类型'] == account_type].iloc[0]
        total_assets, available_funds = account_row['总资产'], account_row['可用余额']

        position_df = read_csv_safe(RUNTIME_POSITION_DATA_CSV, dtype=POSITION_SCHEMA)
        filtered_df = position_df[position_df['账户类型'] == account_type]

        buy_available_funds = available_funds * ratio
        buy_quantity, actual_cost = calc_max_buy_units(buy_available_funds, buy_price, position_ratio=1.0)

        trade_amount, _ = calc_buy_total_cost(buy_price, buy_quantity)
        commission, transfer_fee, total_buy_fee = calc_buy_fees(trade_amount)

        if buy_quantity <= 0:
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"可用资金不足（买入数量={buy_quantity}）"
            )
            continue
        if not filtered_df[filtered_df['股票代码'] == stock_code].empty:
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"已持有该股票"
            )
            continue
        if (account_type == "模拟炒股账户A") and (available_funds < 10000):
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"可用余额不足10000（当前={available_funds:.2f}）"
            )
            continue
        if (account_type == "南京证券账户A") and (stock_code[0] == "0"):
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"券商限制：南京证券不允许买入0开头股票"
            )
            continue
        strategy_count = len(filtered_df[filtered_df['策略名称'] == strategy_name])
        cls = get_strategy_class(strategy_name)
        max_allowed = getattr(cls, 'max_positions_per_account', 0) if cls is not None else 0
        if max_allowed == 0:
            logger.warning(
                f"跳过买入：策略[{strategy_name}]的 max_positions_per_account=0，"
                f"该策略被全局禁止开新仓。若需启用，请在策略类中将此值改为≥1。"
            )
            continue
        if strategy_count >= max_allowed:
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"该策略已持仓 {strategy_count} 只，已达上限 {max_allowed}"
            )
            continue

        logger.info(
            f"💵 买入提示:程序进行以下操作\n"
            f"股票代码:{stock_code}\n股票名称:{stock_name}\n账户类型:{account_type}\n"
            f"策略名称:{strategy_name}\n交易类型:{trade_type}\n买入理由:{buy_reason}\n"
            f"买入价格:{buy_price}\n买入数量:{buy_quantity}\n"
        )

        if not trade_action.place_buy_order(stock_code, account_type, buy_ratio, buy_quantity):
            logger.error(
                f"下单未执行（账户选择失败），跳过记账：[{stock_code} {stock_name}] "
                f"策略[{strategy_name}] 账户[{account_type}]"
            )
            continue

        buy_date = datetime.now().strftime('%Y-%m-%d')
        buy_time = datetime.now().strftime('%H:%M:%S')

        trade_log_df = read_csv_safe(RUNTIME_TRADE_LOG_CSV, dtype=TRADE_LOG_SCHEMA)
        new_log = pd.DataFrame([{
            '股票代码': stock_code, '股票名称': stock_name, '账户类型': account_type,
            '策略名称': strategy_name, '交易类型': trade_type,
            '交易日期': buy_date, '交易时间': buy_time,
            '交易价格': buy_price, '交易理由': buy_reason, '交易数量': buy_quantity,
        }])
        trade_log_df = trade_log_df.dropna(axis=1, how='all')
        updated_trade_log = pd.concat([trade_log_df, new_log], ignore_index=True)
        assert set(updated_trade_log.columns) == set(TRADE_LOG_SCHEMA), f"RUNTIME_TRADE_LOG_CSV 列不匹配: 缺少 {set(TRADE_LOG_SCHEMA) - set(updated_trade_log.columns)}, 多余 {set(updated_trade_log.columns) - set(TRADE_LOG_SCHEMA)}"
        atomic_write_csv(updated_trade_log, RUNTIME_TRADE_LOG_CSV)

        new_position = pd.DataFrame([{
            '股票代码': stock_code, '股票名称': stock_name, '账户类型': account_type,
            '策略名称': strategy_name,
            '买入日期': buy_date, '买入价格': buy_price, '买入理由': buy_reason,
            '买入数量': buy_quantity, '持仓天数': position_days,
            '今日买入状态': today_buy_status, '今日卖出状态': today_sell_status,
            '今日加仓状态': today_add_position_status, '预期卖出价格': expect_sell_price,
        }])
        position_df = position_df.dropna(axis=1, how='all')
        updated_positions = pd.concat([position_df, new_position], ignore_index=True)
        assert set(updated_positions.columns) == set(POSITION_SCHEMA), f"RUNTIME_POSITION_DATA_CSV 列不匹配: 缺少 {set(POSITION_SCHEMA) - set(updated_positions.columns)}, 多余 {set(updated_positions.columns) - set(POSITION_SCHEMA)}"
        atomic_write_csv(updated_positions, RUNTIME_POSITION_DATA_CSV)

        account_df.loc[account_df['账户类型'] == account_type, '可用余额'] = round(available_funds - actual_cost, 2)
        account_df.loc[account_df['账户类型'] == account_type, '总资产'] = round(total_assets - total_buy_fee, 2)
        assert set(account_df.columns) == set(ACCOUNT_SCHEMA), f"RUNTIME_ACCOUNT_DATA_CSV 列不匹配: 缺少 {set(ACCOUNT_SCHEMA) - set(account_df.columns)}, 多余 {set(account_df.columns) - set(ACCOUNT_SCHEMA)}"
        atomic_write_csv(account_df, RUNTIME_ACCOUNT_DATA_CSV)

        actually_bought = True

    return actually_bought


def execute_sell(
        stock_code, stock_name, strategy_name, account_type,
        buy_price, buy_quantity, sell_price, sell_reason, sell_ratio, expect_sell_price
):
    """执行卖出并更新持仓/账户/日志

    【实盘强制规则】
    ``sell_price`` 必须是**下单时刻的实时市场价格**（``ind.close_price[i]``），
    严禁传入策略计算的理论参考价（如 ``buy_price * 1.15``、昨日最高价*0.98 等）。
    通达信交易软件只会以实时价成交，记录价格必须与实际成交价保持一致，
    否则账户盈亏计算将全部失真，客户也会看到不符的交易记录。
    """
    trade_action = TradeAction()

    trade_type = "卖出"

    if '/' in sell_ratio:
        numerator, denominator = map(int, sell_ratio.split('/'))
        ratio = numerator / denominator
    else:
        try:
            ratio = float(sell_ratio)
        except Exception:
            ratio = 1.0

    _, buy_total_cost_all = calc_buy_total_cost(buy_price, buy_quantity)

    sell_quantity = int(buy_quantity * ratio)
    if ratio < 1.0:
        sell_quantity = (sell_quantity // 100) * 100
    else:
        sell_quantity = buy_quantity

    trade_amount, actual_proceeds, sell_part_cost, actual_profit = calc_sell_proceeds_and_profit(
        sell_price, sell_quantity, buy_total_cost_all, buy_quantity
    )

    commission, transfer_fee, stamp_tax, total_sell_fee = calc_sell_fees(trade_amount)

    if (sell_quantity <= 0):
        return

    logger.info(
        f"💴 卖出提示:程序进行以下操作\n"
        f"股票代码:{stock_code}\n股票名称:{stock_name}\n账户类型:{account_type}\n"
        f"策略名称:{strategy_name}\n交易类型:{trade_type}\n卖出理由:{sell_reason}\n"
        f"卖出价格:{sell_price}\n卖出数量:{sell_quantity}\n"
    )

    if not trade_action.place_sell_order(stock_code, account_type, sell_ratio, sell_quantity):
        logger.error(
            f"卖出下单未执行（账户选择失败），跳过记账：[{stock_code} {stock_name}] 账户[{account_type}]"
        )
        return

    sell_date = datetime.now().strftime('%Y-%m-%d')
    sell_time = datetime.now().strftime('%H:%M:%S')

    trade_log_df = read_csv_safe(RUNTIME_TRADE_LOG_CSV, dtype=TRADE_LOG_SCHEMA)
    new_log = pd.DataFrame([{
        '股票代码': stock_code, '股票名称': stock_name, '账户类型': account_type,
        '策略名称': strategy_name, '交易类型': trade_type,
        '交易日期': sell_date, '交易时间': sell_time,
        '交易价格': sell_price, '交易理由': sell_reason, '交易数量': sell_quantity,
    }])
    trade_log_df = trade_log_df.dropna(axis=1, how='all')
    updated_trade_log = pd.concat([trade_log_df, new_log], ignore_index=True)
    assert set(updated_trade_log.columns) == set(TRADE_LOG_SCHEMA), f"RUNTIME_TRADE_LOG_CSV 列不匹配: 缺少 {set(TRADE_LOG_SCHEMA) - set(updated_trade_log.columns)}, 多余 {set(updated_trade_log.columns) - set(TRADE_LOG_SCHEMA)}"
    atomic_write_csv(updated_trade_log, RUNTIME_TRADE_LOG_CSV)

    position_df = read_csv_safe(RUNTIME_POSITION_DATA_CSV, dtype=POSITION_SCHEMA)
    account_df = read_csv_safe(RUNTIME_ACCOUNT_DATA_CSV, dtype=ACCOUNT_SCHEMA)
    account_mask = (account_df['账户类型'] == account_type)

    stock_code_mask = ((position_df['股票代码'] == stock_code) &
                       (position_df['账户类型'] == account_type))

    if sell_quantity >= buy_quantity:
        position_df = position_df[~stock_code_mask]
    else:
        remaining_quantity = buy_quantity - sell_quantity
        position_df.loc[stock_code_mask, '买入数量'] = remaining_quantity
        position_df.loc[stock_code_mask, '今日卖出状态'] = 1

    account_df.loc[account_mask, '总资产'] = round(account_df.loc[account_mask, '总资产'] + actual_profit, 2)
    account_df.loc[account_mask, '可用余额'] = round(account_df.loc[account_mask, '可用余额'] + actual_proceeds, 2)

    assert set(position_df.columns) == set(POSITION_SCHEMA), f"RUNTIME_POSITION_DATA_CSV 列不匹配: 缺少 {set(POSITION_SCHEMA) - set(position_df.columns)}, 多余 {set(position_df.columns) - set(POSITION_SCHEMA)}"
    atomic_write_csv(position_df, RUNTIME_POSITION_DATA_CSV)
    assert set(account_df.columns) == set(ACCOUNT_SCHEMA), f"RUNTIME_ACCOUNT_DATA_CSV 列不匹配: 缺少 {set(ACCOUNT_SCHEMA) - set(account_df.columns)}, 多余 {set(account_df.columns) - set(ACCOUNT_SCHEMA)}"
    atomic_write_csv(account_df, RUNTIME_ACCOUNT_DATA_CSV)


def add_position(
        stock_code, stock_name, account_type, strategy_name,
        orig_buy_price, orig_buy_quantity, new_buy_price
):
    """执行加仓操作

    【实盘强制规则】
    ``new_buy_price`` 必须是**下单时刻的实时市场价格**（``ind.close_price[i]``），
    严禁传入策略计算的理论/历史参考价。通达信交易软件只会以实时价成交，
    记录价格必须与实际成交价保持一致，否则后续盈亏判断将全部失真。
    """
    trade_action = TradeAction()

    trade_type = "加仓"
    add_position_reason = f"趋势向好，KDJ回钩+OBV拐点，亏损超过3%加仓"

    position_df = read_csv_safe(RUNTIME_POSITION_DATA_CSV, dtype=POSITION_SCHEMA)
    mask = (position_df['股票代码'] == stock_code) & (position_df['账户类型'] == account_type)
    if mask.sum() == 0:
        return

    account_df = read_csv_safe(RUNTIME_ACCOUNT_DATA_CSV, dtype=ACCOUNT_SCHEMA)
    account_row = account_df[account_df['账户类型'] == account_type].iloc[0]
    total_assets, available_funds = account_row['总资产'], account_row['可用余额']
    if available_funds < 1000:
        return

    add_position_quantity = int(orig_buy_quantity * 0.5)
    add_position_quantity = (add_position_quantity // 100) * 100
    if add_position_quantity <= 0:
        return

    buy_price = new_buy_price
    trade_amount, total_cost = calc_buy_total_cost(buy_price, add_position_quantity)
    commission, transfer_fee, total_buy_fee = calc_buy_fees(trade_amount)
    if total_cost > available_funds:
        return

    logger.info(
        f"📥 加仓提示:程序进行以下操作\n"
        f"股票代码:{stock_code}\n股票名称:{stock_name}\n账户类型:{account_type}\n"
        f"策略名称:{strategy_name}\n交易类型:{trade_type}\n加仓理由:{add_position_reason}\n"
        f"加仓价格:{new_buy_price}\n加仓数量:{add_position_quantity}\n"
    )

    buy_ratio = "1/1"
    if not trade_action.place_buy_order(stock_code, account_type, buy_ratio, add_position_quantity):
        logger.error(
            f"加仓下单未执行（账户选择失败），跳过记账：[{stock_code} {stock_name}] 账户[{account_type}]"
        )
        return

    add_position_date = datetime.now().strftime('%Y-%m-%d')
    add_position_time = datetime.now().strftime('%H:%M:%S')

    new_total_quantity = orig_buy_quantity + add_position_quantity
    new_avg_price = (orig_buy_price * orig_buy_quantity + buy_price * add_position_quantity) / new_total_quantity
    position_df.loc[mask, '买入数量'] = new_total_quantity
    position_df.loc[mask, '买入价格'] = round(new_avg_price, 2)
    position_df.loc[mask, '今日加仓状态'] = 1
    assert set(position_df.columns) == set(POSITION_SCHEMA), f"RUNTIME_POSITION_DATA_CSV 列不匹配: 缺少 {set(POSITION_SCHEMA) - set(position_df.columns)}, 多余 {set(position_df.columns) - set(POSITION_SCHEMA)}"
    atomic_write_csv(position_df, RUNTIME_POSITION_DATA_CSV)

    account_df.loc[account_df['账户类型'] == account_type, '可用余额'] = round(available_funds - total_cost, 2)
    account_df.loc[account_df['账户类型'] == account_type, '总资产'] = round(total_assets - total_buy_fee, 2)
    assert set(account_df.columns) == set(ACCOUNT_SCHEMA), f"RUNTIME_ACCOUNT_DATA_CSV 列不匹配: 缺少 {set(ACCOUNT_SCHEMA) - set(account_df.columns)}, 多余 {set(account_df.columns) - set(ACCOUNT_SCHEMA)}"
    atomic_write_csv(account_df, RUNTIME_ACCOUNT_DATA_CSV)

    trade_log_df = read_csv_safe(RUNTIME_TRADE_LOG_CSV, dtype=TRADE_LOG_SCHEMA)
    new_log = pd.DataFrame([{
        '股票代码': stock_code, '股票名称': stock_name, '账户类型': account_type,
        '策略名称': strategy_name, '交易类型': trade_type,
        '交易日期': add_position_date, '交易时间': add_position_time,
        '交易价格': buy_price, '交易理由': add_position_reason, '交易数量': add_position_quantity
    }])
    updated_log = pd.concat([trade_log_df, new_log], ignore_index=True)
    assert set(updated_log.columns) == set(TRADE_LOG_SCHEMA), f"RUNTIME_TRADE_LOG_CSV 列不匹配: 缺少 {set(TRADE_LOG_SCHEMA) - set(updated_log.columns)}, 多余 {set(updated_log.columns) - set(TRADE_LOG_SCHEMA)}"
    atomic_write_csv(updated_log, RUNTIME_TRADE_LOG_CSV)


def daily_rollover():
    """收盘后更新持仓数据（持仓天数+1，重置今日状态）"""
    position_df = read_csv_safe(RUNTIME_POSITION_DATA_CSV, dtype=POSITION_SCHEMA)
    position_df['持仓天数'] = position_df['持仓天数'] + 1
    position_df['今日买入状态'] = 0
    position_df['今日卖出状态'] = 0
    position_df['今日加仓状态'] = 0
    assert set(position_df.columns) == set(POSITION_SCHEMA), f"RUNTIME_POSITION_DATA_CSV 列不匹配: 缺少 {set(POSITION_SCHEMA) - set(position_df.columns)}, 多余 {set(position_df.columns) - set(POSITION_SCHEMA)}"
    atomic_write_csv(position_df, RUNTIME_POSITION_DATA_CSV)

    logger.info(f"💼 股票持仓数据的盘后处理程序，执行完毕")
