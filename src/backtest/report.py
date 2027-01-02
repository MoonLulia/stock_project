"""回测报告生成：汇总交易记录，生成 Excel 报告。"""

# ---------- 标准库 ----------
import logging
import time
from pathlib import Path
from typing import List, Dict, Any, Optional

# ---------- 第三方库 ----------
import pyautogui as pg
import pythoncom
import win32com.client

# ---------- 本地模块 ----------
from .excel_generator import generate_excel_report
from src.utils.paths import BACKTEST_REPORT_DIR, ASSETS_GUI_BACKTEST_DIR

logger = logging.getLogger(__name__)


def generate_backtest_report(
        trades: List[Dict[str, Any]],
        performance: Dict[str, Any],
        strategy_names: List[str],
        output_dir: Optional[Path] = None,
        enable_screenshot: bool = True,
        start_date: str = None,
        end_date: str = None,
) -> Path:
    """
    生成回测报告（Excel + 截图）

    参数:
        trades: 所有交易记录
        performance: 总体绩效
        strategy_names: 启用的策略中文名列表
        output_dir: 输出目录，默认使用 BACKTEST_REPORT_DIR
        enable_screenshot: 是否截图

    返回:
        生成的 Excel 文件路径
    """
    if output_dir is None:
        output_dir = BACKTEST_REPORT_DIR

    # 生成策略标签
    if len(strategy_names) == 1:
        strategy_label = strategy_names[0]
    elif len(strategy_names) <= 3:
        strategy_label = "+".join(strategy_names)
    else:
        strategy_label = f"{'+'.join(strategy_names[:2])}等{len(strategy_names)}个策略"

    # 生成 Excel 报告
    excel_path = generate_excel_report(
        trades=trades,
        performance=performance,
        output_dir=output_dir,
        strategy_label=strategy_label,
        enabled_strategies=strategy_names,
        start_date=start_date,
        end_date=end_date,
    )

    logger.info(f"Excel交易记录已保存: {excel_path}")

    # 截图
    if enable_screenshot and trades:
        screenshot_results(excel_path)

    return excel_path


def screenshot_results(excel_file_name: Path) -> None:
    """
    对 Excel 报告进行截图（保留原逻辑）
    """
    # 确保COM初始化
    pythoncom.CoInitialize()

    # 启动Excel应用程序
    excel = win32com.client.Dispatch('Excel.Application')
    excel.Visible = True  # 设置为可见以便截图
    excel.ScreenUpdating = True  # 设置屏幕更新

    # Excel文件完整目录
    full_excel_file_name = excel_file_name  # 直接使用，因为已经是绝对路径

    # 打开工作簿
    workbook = excel.Workbooks.Open(str(full_excel_file_name))

    # 激活窗口（确保在前台显示）
    excel.ActiveWindow.Activate()

    # 设置全屏显示
    excel.WindowState = -4137  # xlMaximized
    excel.ActiveWindow.WindowState = 2  # xlMaximized

    while True:
        try:
            # 寻找Excel图标
            time.sleep(0.5)
            pg.locateCenterOnScreen(str(ASSETS_GUI_BACKTEST_DIR / "excel_open.png"), confidence=0.8)
            break
        except Exception as e:
            logger.warning(f"寻找左上角Excel图标错误,正在重试... {e}")

            try:
                # 点击Excel图标
                time.sleep(0.5)
                pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_BACKTEST_DIR / "excel_icon.png"), confidence=0.8))
            except Exception as e:
                logger.warning(f"点击任务栏中Excel图标错误,正在重试... {e}")

    # 打开特定名称的工作表
    worksheet = workbook.Worksheets("交易记录")  # 替换为实际的工作表名
    worksheet.Activate()  # 激活该工作表
    # 等待Excel完全加载和渲染
    time.sleep(1)
    # 定义截图区域: (x, y, width, height)
    screenshot = pg.screenshot(region=(39, 354, 1844, 1093))
    screenshot.save(str(BACKTEST_REPORT_DIR / "股票回测交易记录截图.png"))

    # 打开特定名称的工作表
    worksheet = workbook.Worksheets("绩效摘要")  # 替换为实际的工作表名
    worksheet.Activate()  # 激活该工作表
    # 等待Excel完全加载和渲染
    time.sleep(1)
    # 定义截图区域: (x, y, width, height)
    screenshot = pg.screenshot(region=(39, 354, 661, 694))
    screenshot.save(str(BACKTEST_REPORT_DIR / "股票回测绩效摘要截图.png"))

    # 关闭工作簿和Excel
    workbook.Close(SaveChanges=False)
    excel.Quit()

    # 清理资源
    pythoncom.CoUninitialize()
