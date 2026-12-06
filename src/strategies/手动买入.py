# ---------- 本地模块 ----------
from src.core.base_strategy import BaseStrategy
from src.core.registry import register_strategy_class

STRATEGY_NAME = "手动买入"

@register_strategy_class
class ShouDongMaiRuStrategy(BaseStrategy):

    # ==================== 实盘交易参数（子类按需重写） ====================
    allowed_accounts = []
    max_positions_per_account = 0
    default_buy_ratio = "1/1"
    default_sell_ratio = "1/1"

    # ==================== 回测属性 ====================
    excel_fields = []

    # ==================== 回测接口 ====================
    def buy_signal(self, ind, i):
        return False, None, None, {}

    def sell_signal(self, ind, i, current_trade):
        return False, None, None

    # ==================== 实盘接口 ====================
    def detect_signal(self, ind, i):
        return None

    def should_buy(self, ind, i, signal, current_time):
        return False, ""

    def should_sell(self, ind, i, position, current_time):
        return None
