"""统一策略基类：合并实盘接口 + 回测接口，所有策略的唯一基类。"""

# ---------- 标准库 ----------
from abc import ABC, abstractmethod
from typing import Tuple, Dict, Any, Optional, List

# ---------- 本地模块 ----------
from .field_def import FieldDef


class BaseStrategy(ABC):
    """统一策略基类 — 一个类同时实现实盘和回测接口

    子类必须显式实现:
      - detect_signal(ind, i) ← 实盘选股检测
      - should_buy(ind, i, signal, current_time) ← 实盘买入判定
      - should_sell(ind, i, position, current_time) ← 实盘卖出判定
      - buy_signal(ind, i)   ← 回测买入信号
      - sell_signal(ind, i, current_trade) ← 回测卖出信号

    🔴 卖出铁律（引擎层已强制执行，禁止绕过）

      P买 × 账户门槛 ≤ P实 < P高 × 0.98 → 立即卖出锁定利润

    「实盘交易参数」集中说明：
    以下类变量是每个实盘策略的全局配置，请在子类顶部显式声明和修改。
    """

    # ==================== 实盘交易参数（子类按需重写） ====================
    allowed_accounts: List[str] = []
    max_positions_per_account: int = 0
    default_buy_ratio: str = "1/1"
    default_sell_ratio: str = "1/1"

    # ==================== 回测属性 ====================
    excel_fields: List[FieldDef] = []

    # ==================== 实盘接口 ====================
    @abstractmethod
    def detect_signal(self, ind, i: int) -> Optional[Dict[str, Any]]:
        """选股检测：返回 dict 或 None。dict 里只放 should_buy 真正需要的字段（通常只有 buy_price）。

        ⚠️ 不要放 reason（pool.py 会丢弃整个 dict，reason 没人读）。
        ⚠️ 不要放买入日指标（should_sell 从 ind 反推，position 里没有）。
        """
        pass

    @abstractmethod
    def should_buy(self, ind, i: int, signal: dict, current_time) -> Tuple[bool, str]:
        """买入判定：返回 (是否买入, 买入理由)"""
        pass

    @abstractmethod
    def should_sell(self, ind, i: int, position: dict, current_time) -> Optional[Dict[str, Any]]:
        """卖出判定：返回 {'sell_price': float, 'reason': str} 或 None"""
        pass

    # ==================== 回测接口 ====================
    @abstractmethod
    def buy_signal(self, ind, i) -> Tuple[bool, Optional[float], Optional[str], Dict[str, Any]]:
        """买入信号检测：返回 (是否买入, 价格, 理由, trade_extra字典)

        trade_extra 的所有字段会展开进 Position.current_trade，供 sell_signal 读取。
        与类属性 excel_fields（Excel 展示用）是完全独立的两个东西，无自动关联。
        """
        pass

    @abstractmethod
    def sell_signal(self, ind, i, current_trade: Dict[str, Any]) -> Tuple[bool, Optional[float], Optional[str]]:
        """卖出信号检测：返回 (是否卖出, 价格, 理由)"""
        pass