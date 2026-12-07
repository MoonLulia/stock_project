"""字段定义 dataclass：替代裸 tuple，提供类型安全 + 自文档化的字段声明，用于 BaseStrategy.excel_fields 和 BASE_FIELDS。"""

# ---------- 标准库 ----------
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class FieldDef:
    """字段定义 — 描述一个 Excel 列的元信息

    属性:
        field_name:     字段标识符（键名，用于 trade dict 取值）
        display_name:   Excel 表头显示名
        width:          列宽
        number_format:  Excel 数字格式字符串（None = 自动）
        align:          对齐方式 ('left' | 'center' | 'right')

    用法:
        # 策略中声明 Excel 扩展字段
        excel_fields = [
            FieldDef('buy_turnover_rate', '买入日换手率', 14, '0.00', 'center'),
            FieldDef('buy_rsi1',         '买入日RSI1',    14, '0.00', 'center'),
        ]

        # 回测引擎中取值
        value = trade.get(field.field_name)
        ws.column_dimensions[col].width = field.width
        cell.number_format = field.number_format
    """
    field_name: str
    display_name: str
    width: int = 10
    number_format: Optional[str] = None
    align: str = 'center'

    def __iter__(self):
        """解包为元组（兼容旧代码: f[0], f[1], f[2], f[3], f[4]）"""
        return iter((self.field_name, self.display_name, self.width,
                     self.number_format, self.align))
