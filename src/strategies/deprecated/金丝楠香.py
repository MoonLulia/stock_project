"""
@file: src/strategies/deprecated/金丝楠香.py
@description:
    金丝楠香策略(回测 + 实盘)
    - 统一类: JinSiNanXiangStrategy (BaseStrategy)
"""

# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class

STRATEGY_NAME = "金丝楠香"


@register_strategy_class
class JinSiNanXiangStrategy(BaseStrategy):
    excel_fields = []

    # ==================== 实盘交易参数 ====================
    allowed_accounts = ["信达证券账户A", "信达证券账户B", "南京证券账户A", "模拟炒股账户A"]
    max_positions_per_account = 0
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        if i < 2:
            return False, None, None, {}
        if not (ind.low_price[i - 2] > ind.low_price[i - 1] < ind.low_price[i] and
                ind.low_price[i - 2] < ind.low_price[i]):
            return False, None, None, {}
        if not ((ind.trade_volume[i] / ind.trade_volume[i - 1]) > 0.5):
            return False, None, None, {}
        if not (ind.close_price[i] > ind.open_price[i]):
            return False, None, None, {}
        if not (ind.ma5[i] > ind.ma60[i]):
            return False, None, None, {}
        try:
            if not ((ind.weekly_ma5.iloc[i] - ind.weekly_ma5.iloc[i - 1]) > 0):
                return False, None, None, {}
        except (AttributeError, IndexError):
            return False, None, None, {}
        if ind.open_price[i] == ind.high_price[i] == ind.low_price[i] == ind.close_price[i]:
            return False, None, None, {}
        return True, ind.close_price[i - 2], '金丝楠香: 盘中P=Pn-2买入', {}

    def sell_signal(self, ind, i, current_trade):
        buy_price = current_trade.get('buy_price', 0)
        if ind.high_price[i] > (buy_price * 1.15):
            return True, buy_price * 1.15, '累计上涨15%，P卖=P买*1.15'
        if (i > 0 and
            ind.high_price[i] > (ind.high_price[i - 1] * 0.98) and
            (ind.high_price[i - 1] * 0.98) > (buy_price * 1.02)):
            return True, ind.high_price[i - 1] * 0.98, '突破昨日最高价*0.98，且盈利≥2%'
        return False, None, None

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        ok, price, reason, extra = self.buy_signal(ind, i)
        if not ok:
            return None
        return {'buy_price': price, 'reason': reason, **extra}

    def should_buy(self, ind, i, signal, current_time):
        buy_ref_price = signal.get('buy_price', 0)
        if buy_ref_price <= 0:
            return False, ""
        if buy_ref_price * 0.97 <= ind.close_price[i] <= buy_ref_price:
            return True, "金丝楠香: 盘中P=Pn-2买入"
        return False, ""

    def should_sell(self, ind, i, position, current_time):
        ok, price, reason = self.sell_signal(ind, i, position)
        if ok:
            return {'sell_price': price, 'reason': reason}
        return None
