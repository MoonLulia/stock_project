"""Excel 字段元数据 + 动态注册：颜色常量、SUMMARY_META、BASE_FIELDS、策略扩展字段注册，支持多 owner。"""

# ---------- 标准库 ----------
from dataclasses import dataclass, field
from typing import List, Optional, Set, Dict, Tuple

# ---------- 本地模块 ----------
from src.core.field_def import FieldDef


# ==================== Excel 颜色常量 ====================
COLOR_HEADER = '0D47A1'          # 表头深海蓝
COLOR_SUMMARY_TITLE = '1565C0'   # 摘要标题深海蓝（加深加粗）
COLOR_SUMMARY_HEADER = '1976D2'  # 摘要表头亮蓝
COLOR_TIME_BG = 'E8EAF6'         # 时间背景淡蓝灰
COLOR_POSITIVE = 'F44336'        # 盈利鲜红（A股红涨）
COLOR_NEGATIVE = '4CAF50'        # 亏损鲜绿（A股绿跌）
COLOR_ROW_EVEN = 'E3F2FD'        # 交替行极淡蓝
COLOR_ROW_ODD = 'FFFFFF'         # 交替行纯白


# ==================== 摘要指标列表 ====================
SUMMARY_META: List[Tuple[str, str, str]] = [
    ('回测股票数量', 'total_stocks', '0'),
    ('总初始资金(元)', 'total_initial_capital', '#,##0.00'),
    ('总最终资金(元)', 'total_final_capital', '#,##0.00'),
    ('总收益率', 'total_return', '0.00%'),
    ('总盈亏金额(元)', 'total_profit', '#,##0.00'),
    ('胜率', 'win_rate', '0.00%'),
    ('平均交易收益率', 'avg_return', '0.00%'),
    ('总交易次数', 'total_trades', '0'),
    ('平均持仓天数', 'avg_position_days', '0.0'),
    ('平均盈利', 'avg_profit', '0.00%'),
    ('平均亏损', 'avg_loss', '0.00%'),
    ('最大单笔盈利', 'max_profit', '0.00%'),
    ('最大单笔亏损', 'max_loss', '0.00%'),
    ('回测初始资金(元)', 'original_result', '#,##0.00'),
    ('回测最终资金(元)', 'final_result', '#,##0.00'),
    ('汇总持仓天数(天)', 'sum_position_day', '0'),
    ('汇总价格变化', 'sum_price_change', '0.00%'),
    ('复利回报率', 'compound_interest', 'General'),
]


# ==================== 交易记录基础字段 ====================
# 与策略无关的固定字段（策略名称放在最后）
BASE_FIELDS: List[FieldDef] = [
    # 1. 股票标识
    FieldDef('stock_code', '股票代码', 7, None, 'center'),
    FieldDef('stock_name', '股票名称', 9, None, 'center'),

    # 2. 买入端
    FieldDef('buy_date', '买入日期', 11, 'yyyy-mm-dd', 'center'),
    FieldDef('buy_price', '买入价格', 9, '#,##0.00', 'center'),
    FieldDef('buy_reason', '买入理由', 40, None, 'left'),

    # 3. 卖出端
    FieldDef('sell_date', '卖出日期', 11, 'yyyy-mm-dd', 'center'),
    FieldDef('sell_price', '卖出价格', 9, '#,##0.00', 'center'),
    FieldDef('sell_reason', '卖出理由', 55, None, 'left'),

    # 4. 绩效指标
    FieldDef('position_days', '持仓天数', 7, '0', 'center'),
    FieldDef('price_change', '盈亏比例', 10, '0.00%', 'center'),

    # 5. 策略归属（放在最后）
    FieldDef('strategy', '策略名称', 22, None, 'center'),
]


@dataclass
class _ExtraFieldEntry:
    """内部扩展字段条目：FieldDef + owners 集合"""
    field_def: FieldDef
    owners: Set[str] = field(default_factory=set)


# 额外字段列表（策略动态注册）
_EXTRA_FIELDS: List[_ExtraFieldEntry] = []

# 每个策略的字段期望顺序 {strategy_name: [field_name1, field_name2, ...]}
_STRATEGY_FIELD_ORDERS: Dict[str, List[str]] = {}


def register_field(field_name: str, display_name: str, width: int = 10,
                   number_format: str = None, align: str = 'center',
                   owner: str = None):
    """注册额外字段，可指定归属策略。同名字段：累积 owners，不覆盖。"""
    fd = FieldDef(field_name, display_name, width, number_format, align)
    for entry in _EXTRA_FIELDS:
        if entry.field_def.field_name == field_name:
            if owner:
                entry.owners.add(owner)
            return
    _EXTRA_FIELDS.append(_ExtraFieldEntry(
        field_def=fd,
        owners={owner} if owner else set(),
    ))


def set_strategy_field_order(strategy_name: str, field_names: List[str]):
    """记录策略的字段期望顺序"""
    _STRATEGY_FIELD_ORDERS[strategy_name] = list(field_names)


def get_all_fields(enabled_strategies: List[str]) -> List[FieldDef]:
    """获取字段：BASE_FIELDS + 传入策略的额外字段。

    空列表表示空集——只返回 BASE_FIELDS，不加任何策略专属字段。
    调用方必须显式传入策略列表。
    """
    if not enabled_strategies:
        return list(BASE_FIELDS)

    extra_for_strategy: List[FieldDef] = []
    seen_names: Set[str] = set()

    if len(enabled_strategies) == 1 and enabled_strategies[0] in _STRATEGY_FIELD_ORDERS:
        strategy_name = enabled_strategies[0]
        desired_order = _STRATEGY_FIELD_ORDERS[strategy_name]
        name_to_entry = {e.field_def.field_name: e for e in _EXTRA_FIELDS}
        for fname in desired_order:
            if fname in name_to_entry:
                entry = name_to_entry[fname]
                if not entry.owners or strategy_name in entry.owners:
                    extra_for_strategy.append(entry.field_def)
                    seen_names.add(fname)
        for entry in _EXTRA_FIELDS:
            fn = entry.field_def.field_name
            if fn not in seen_names and (not entry.owners or strategy_name in entry.owners):
                extra_for_strategy.append(entry.field_def)
    else:
        for entry in _EXTRA_FIELDS:
            if not entry.owners or any(o in enabled_strategies for o in entry.owners):
                extra_for_strategy.append(entry.field_def)

    return list(BASE_FIELDS) + extra_for_strategy


def register_strategy_excel_fields(register_field_fn):
    """把已发现回测策略的 excel_fields 批量注册到 fields 注册表。

    参数:
        register_field_fn: 回测入口传入的 register_field(field_name, display_name, width,
                           number_format, align, owner=?) 函数
    """
    from src.strategies import _ensure_all_discovered
    from src.core.registry import iter_registry_entries

    _ensure_all_discovered()

    for name, entry in iter_registry_entries():
        cls = entry.strategy_class
        if cls is None:
            continue
        excel_fields = getattr(cls, "excel_fields", []) or []
        field_names = []
        for fd in excel_fields:
            try:
                register_field_fn(
                    fd.field_name, fd.display_name, fd.width,
                    fd.number_format, fd.align, owner=name,
                )
                field_names.append(fd.field_name)
            except Exception:
                pass
        if field_names:
            set_strategy_field_order(name, field_names)