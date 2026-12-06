"""
@file: src/strategies/隔夜盘（收阴）.py
@description:
    隔夜盘（收阴）策略(回测 + 实盘)
    - 统一类: OvernightShouYinStrategy (BaseStrategy)
    - 卖出依赖引擎层通用自动止盈
"""

import logging
from datetime import datetime

# ---------- 第三方库 ----------
import akshare as ak
import pandas as pd

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class

logger = logging.getLogger(__name__)
STRATEGY_NAME = "隔夜盘（收阴）"

CLIENT_RULES = """
【隔夜盘（收阴）】

买入条件（全部满足）：
1）n日收阴且幅度在2%以内
2）n日 RSI1 > 50
3）收盘前买入，P买=P收

卖出条件：
依赖引擎层通用自动止盈机制
"""


@register_strategy_class
class OvernightShouYinStrategy(BaseStrategy):
    client_rules = CLIENT_RULES
    excel_fields = []

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["模拟炒股账户A"]
    max_positions_per_account = 1
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    MAX_DECLINE_PCT = 2.0
    RSI1_THRESHOLD = 50.0

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        if i < 1:
            return False, None, None, {}
        cur_close = ind.close_price[i]
        cur_open = ind.open_price[i]
        prev_close = ind.close_price[i - 1]
        if cur_close is None or cur_open is None or prev_close is None or prev_close <= 0:
            return False, None, None, {}
        if not (cur_close < cur_open):
            return False, None, None, {}
        decline_pct = (cur_close - prev_close) / prev_close * 100
        if decline_pct < -self.MAX_DECLINE_PCT:
            return False, None, None, {}
        try:
            rsi1_val = ind.rsi1[i]
            if rsi1_val is None or rsi1_val <= self.RSI1_THRESHOLD:
                return False, None, None, {}
        except Exception:
            return False, None, None, {}
        return True, cur_close, f'收阴{decline_pct:.2f}% RSI1={rsi1_val:.1f}', {}

    def sell_signal(self, ind, i, current_trade):
        return False, None, None

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        if i < 1:
            return None
        cur_close = ind.close_price[i]
        cur_open = ind.open_price[i]
        prev_close = ind.close_price[i - 1]
        if cur_close is None or cur_open is None or prev_close is None or prev_close <= 0:
            return None
        if not (cur_close < cur_open):
            return None
        decline_pct = (cur_close - prev_close) / prev_close * 100
        if decline_pct < -self.MAX_DECLINE_PCT:
            return None
        try:
            rsi1_val = ind.rsi1[i]
            if rsi1_val is None or rsi1_val <= self.RSI1_THRESHOLD:
                return None
        except Exception:
            return None
        return {
            'buy_price': cur_close,
        }

    def should_buy(self, ind, i, signal, current_time):
        stock_code = ind.stock_code.iloc[i] if hasattr(ind, 'stock_code') else None
        if not stock_code:
            return False, ""
        hour, minute = current_time.hour, current_time.minute
        if not (hour == 14 and minute >= 50):
            return False, ""
        return True, f"隔夜盘（收阴）: 尾盘{hour}:{minute}买入 P买={signal.get('buy_price', 0)}"

    def should_sell(self, ind, i, position, current_time):
        return None
