"""Excel 报表生成器：交易记录/业绩报表导出。"""

# ---------- 标准库 ----------
from datetime import datetime
from typing import List, Dict, Any, Optional

# ---------- 第三方库 ----------
import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import (
    NamedStyle, Font, PatternFill, Alignment, Border, Side
)
from openpyxl.utils import get_column_letter

# ---------- 本地模块 ----------
from .field_registry import (
    get_all_fields,
    SUMMARY_META,
    COLOR_HEADER, COLOR_SUMMARY_TITLE, COLOR_SUMMARY_HEADER,
    COLOR_TIME_BG, COLOR_POSITIVE, COLOR_NEGATIVE,
    COLOR_ROW_EVEN, COLOR_ROW_ODD,
)


def _create_styles(wb: Workbook) -> dict:
    border = Border(
        left=Side(style='thin'), right=Side(style='thin'),
        top=Side(style='thin'), bottom=Side(style='thin')
    )

    header = NamedStyle('_header')
    header.font = Font(bold=True, color='FFFFFF', size=11)
    header.fill = PatternFill('solid', fgColor=COLOR_HEADER)
    header.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    header.border = border
    wb.add_named_style(header)

    pos_even = NamedStyle('_pos_even')
    pos_even.font = Font(color=COLOR_POSITIVE, bold=True)
    pos_even.fill = PatternFill('solid', fgColor=COLOR_ROW_EVEN)
    pos_even.border = border
    pos_even.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    wb.add_named_style(pos_even)

    pos_odd = NamedStyle('_pos_odd')
    pos_odd.font = Font(color=COLOR_POSITIVE, bold=True)
    pos_odd.fill = PatternFill('solid', fgColor=COLOR_ROW_ODD)
    pos_odd.border = border
    pos_odd.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    wb.add_named_style(pos_odd)

    neg_even = NamedStyle('_neg_even')
    neg_even.font = Font(color=COLOR_NEGATIVE, bold=True)
    neg_even.fill = PatternFill('solid', fgColor=COLOR_ROW_EVEN)
    neg_even.border = border
    neg_even.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    wb.add_named_style(neg_even)

    neg_odd = NamedStyle('_neg_odd')
    neg_odd.font = Font(color=COLOR_NEGATIVE, bold=True)
    neg_odd.fill = PatternFill('solid', fgColor=COLOR_ROW_ODD)
    neg_odd.border = border
    neg_odd.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    wb.add_named_style(neg_odd)

    row_even_center = NamedStyle('_row_even_center')
    row_even_center.fill = PatternFill('solid', fgColor=COLOR_ROW_EVEN)
    row_even_center.border = border
    row_even_center.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    wb.add_named_style(row_even_center)

    row_odd_center = NamedStyle('_row_odd_center')
    row_odd_center.fill = PatternFill('solid', fgColor=COLOR_ROW_ODD)
    row_odd_center.border = border
    row_odd_center.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    wb.add_named_style(row_odd_center)

    row_even_left = NamedStyle('_row_even_left')
    row_even_left.fill = PatternFill('solid', fgColor=COLOR_ROW_EVEN)
    row_even_left.border = border
    row_even_left.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
    wb.add_named_style(row_even_left)

    row_odd_left = NamedStyle('_row_odd_left')
    row_odd_left.fill = PatternFill('solid', fgColor=COLOR_ROW_ODD)
    row_odd_left.border = border
    row_odd_left.alignment = Alignment(horizontal='left', vertical='center', wrap_text=True)
    wb.add_named_style(row_odd_left)

    return {
        'header': header,
        'pos_even': pos_even,
        'pos_odd': pos_odd,
        'neg_even': neg_even,
        'neg_odd': neg_odd,
        'row_even_center': row_even_center,
        'row_odd_center': row_odd_center,
        'row_even_left': row_even_left,
        'row_odd_left': row_odd_left,
    }


def generate_excel_report(trades, performance, output_dir,
                          strategy_label="回测",
                          enabled_strategies: List[str] = None,
                          start_date: str = None,
                          end_date: str = None):
    """生成回测报告 Excel 文件（动态列）"""
    wb = Workbook()
    styles = _create_styles(wb)

    # ====== 1. 交易记录表 ======
    ws = wb.active
    ws.title = "交易记录"

    all_fields = get_all_fields(enabled_strategies)  # 传入启用策略列表
    headers = [f.display_name for f in all_fields]
    ws.append(headers)

    for col_idx, field in enumerate(all_fields, start=1):
        cell = ws.cell(1, col_idx)
        cell.style = styles['header']
        ws.column_dimensions[get_column_letter(col_idx)].width = field.width

    for row_idx, trade in enumerate(trades, start=2):
        row_data = []
        for field in all_fields:
            value = trade.get(field.field_name)

            # 统一处理日期类型
            if isinstance(value, (pd.Timestamp, np.datetime64)):
                value = pd.to_datetime(value).strftime('%Y-%m-%d')
            elif hasattr(value, 'strftime'):
                value = value.strftime('%Y-%m-%d')

            row_data.append(value)
        ws.append(row_data)

        even = (row_idx % 2 == 0)
        for col_idx, value in enumerate(row_data, start=1):
            cell = ws.cell(row_idx, col_idx)
            field = all_fields[col_idx - 1]
            align = field.align
            fmt = field.number_format

            # 根据对齐方式选择基础样式
            if align == 'left':
                base_style = styles['row_even_left'] if even else styles['row_odd_left']
            else:
                base_style = styles['row_even_center'] if even else styles['row_odd_center']

            # 盈亏比例列（'price_change'）特殊着色
            if field.field_name == 'price_change' and isinstance(value, (int, float)):
                # ★ 内部已是小数形式(0~1)，Excel 的 '0.00%' 格式可直接正确显示
                cell.value = value
                if value > 0:
                    cell.style = styles['pos_even'] if even else styles['pos_odd']
                elif value < 0:
                    cell.style = styles['neg_even'] if even else styles['neg_odd']
                else:
                    cell.style = base_style
                if fmt:
                    cell.number_format = fmt
            else:
                cell.style = base_style
                if fmt and value is not None:
                    cell.number_format = fmt

    ws.freeze_panes = 'B2'
    ws.auto_filter.ref = ws.dimensions

    # ====== 2. 绩效摘要表 ======
    ws_sum = wb.create_sheet("绩效摘要")

    info_border = Border(
        left=Side(style='thin'),
        right=Side(style='thin'),
        top=Side(style='thin'),
        bottom=Side(style='thin')
    )

    ws_sum.merge_cells('A1:B1')
    title = ws_sum.cell(1, 1, "股票回测策略总体绩效摘要")
    title.font = Font(size=16, bold=True, color='FFFFFF')
    title.fill = PatternFill('solid', fgColor=COLOR_SUMMARY_TITLE)
    title.alignment = Alignment(horizontal='center', vertical='center')
    title.border = info_border
    ws_sum.cell(1, 2).border = info_border

    ws_sum.merge_cells('A2:B2')
    strategy_cell = ws_sum.cell(2, 1, f"使用策略: {strategy_label}")
    strategy_cell.font = Font(size=12, bold=True, color='0D47A1')
    strategy_cell.alignment = Alignment(horizontal='center', vertical='center')
    strategy_cell.fill = PatternFill('solid', fgColor='E3F2FD')
    strategy_cell.border = info_border
    ws_sum.cell(2, 2).border = info_border

    ws_sum.merge_cells('A3:B3')
    if start_date and end_date:
        range_cell = ws_sum.cell(3, 1, f"回测范围: {start_date} 至 {end_date}")
    else:
        range_cell = ws_sum.cell(3, 1, "回测范围: 未指定")
    range_cell.font = Font(size=12, color='1565C0')
    range_cell.alignment = Alignment(horizontal='center', vertical='center')
    range_cell.fill = PatternFill('solid', fgColor='F5F5F5')
    range_cell.border = info_border
    ws_sum.cell(3, 2).border = info_border

    ws_sum.merge_cells('A4:B4')
    time_cell = ws_sum.cell(4, 1, f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    time_cell.font = Font(size=12, color='666666')
    time_cell.alignment = Alignment(horizontal='center', vertical='center')
    time_cell.fill = PatternFill('solid', fgColor=COLOR_TIME_BG)
    time_cell.border = info_border
    ws_sum.cell(4, 2).border = info_border

    ws_sum.append([])
    ws_sum.append(["指标", "数值"])

    for cell_ref in ['A6', 'B6']:
        cell = ws_sum[cell_ref]
        cell.font = Font(bold=True, color='FFFFFF', size=12)
        cell.fill = PatternFill('solid', fgColor=COLOR_SUMMARY_HEADER)
        cell.alignment = Alignment(horizontal='center', vertical='center')
        cell.border = Border(left=Side('thin'), right=Side('thin'), top=Side('thin'), bottom=Side('thin'))

    for idx, (label, key, fmt) in enumerate(SUMMARY_META, start=7):
        value = performance.get(key, 0)
        even = (idx % 2 == 0)

        display_value = value
        if key in ('total_return', 'win_rate', 'avg_return', 'avg_profit', 'avg_loss',
                   'max_profit', 'max_loss', 'sum_price_change'):
            if isinstance(value, (int, float)):
                # ★ 内部已是小数形式(0~1)，Excel 的 '0.00%' 格式可直接正确显示
                display_value = value

        ws_sum.append([label, display_value])

        for col in (1, 2):
            cell = ws_sum.cell(idx, col)
            cell.border = Border(left=Side('thin'), right=Side('thin'), top=Side('thin'), bottom=Side('thin'))
            cell.fill = PatternFill('solid', fgColor=COLOR_ROW_EVEN if even else COLOR_ROW_ODD)

            if col == 1:
                cell.font = Font(bold=True)
                cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            else:
                cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
                if fmt:
                    cell.number_format = fmt

                color_fields = ('总收益率', '总盈亏金额(元)', '平均交易收益率',
                                '平均盈利', '平均亏损', '最大单笔盈利', '最大单笔亏损',
                                '汇总价格变化')
                if label in color_fields and isinstance(display_value, (int, float)):
                    if display_value > 0:
                        cell.font = Font(color=COLOR_POSITIVE, bold=True)
                    elif display_value < 0:
                        cell.font = Font(color=COLOR_NEGATIVE, bold=True)

    ws_sum.column_dimensions['A'].width = 30
    ws_sum.column_dimensions['B'].width = 30

    # ====== 3. 保存 ======
    timestamp = datetime.now().strftime("%Y年%m月%d日_%H时%M分%S秒")
    file_path = output_dir / f"{strategy_label}_回测交易记录报告_{timestamp}.xlsx"
    wb.save(file_path)
    return file_path
