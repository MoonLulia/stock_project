"""真机诊断：代码框输入有效性 + Edit2 价格 OCR。

目的：`_do_buy_order` / `_do_sell_order` 的「三击代码框 + type_keys」到底有没有把新代码写进去。
真机已证实：代码框里已有完整代码时，新输入会被交易端**静默忽略**（既不追加也不替换），
而 `_wait_for_price_stable` 会读到旧标的的价格并返回 True 假阳性 → 可能在错误标的上继续下单。
改任何下单相关代码后跑本工具复验，不要靠读代码推断。

风险：只输代码、只切页、只读价，**绝不点「买入」/「卖出」按钮**，零下单。

用法：.venv\\Scripts\\python.exe -m scripts.probe_code_box_input
"""

import ctypes
import time

import pyautogui as pg
import win32gui
from pywinauto import Application

from src.live.gui_automation import TradeAction
from src.utils.paths import SCRATCH_DIR

SEP = "=" * 78
CODE_BOX = (452, 199, 685, 247)
PRICE_BOX = (452, 307, 654, 355)
PANEL = (300, 100, 700, 560)
u32 = ctypes.windll.user32


def say(*a):
    print(*a, flush=True)


def section(title):
    say("\n" + SEP)
    say(title)
    say(SEP)


def find_trade_window():
    found = []

    def _cb(hwnd, _):
        try:
            if win32gui.IsWindowVisible(hwnd) and "网上股票交易系统" in win32gui.GetWindowText(hwnd):
                found.append(hwnd)
        except Exception:
            return

    win32gui.EnumWindows(_cb, None)
    return found[0] if found else None


def ocr_rect(ta, rect, pad=4):
    shot = pg.screenshot(region=(rect[0] - pad, rect[1] - pad,
                                 rect[2] - rect[0] + 2 * pad, rect[3] - rect[1] + 2 * pad))
    try:
        res, _ = ta._get_ocr_engine()(np_array(shot))
    except Exception as e:
        return f"<OCR异常 {type(e).__name__}>"
    if not res:
        return ""
    return "".join(item[1] for item in res).replace(" ", "")


def np_array(shot):
    import numpy as np
    return np.array(shot)


def shoot(name):
    shot = pg.screenshot(region=(PANEL[0], PANEL[1], PANEL[2] - PANEL[0], PANEL[3] - PANEL[1]))
    path = SCRATCH_DIR / f"{name}.png"
    shot.save(str(path))
    say(f"    截图 {path}")


def clear_with_pyautogui():
    cx = (CODE_BOX[0] + CODE_BOX[2]) // 2
    cy = (CODE_BOX[1] + CODE_BOX[3]) // 2
    pg.click(cx, cy)
    time.sleep(0.3)
    for _ in range(10):
        pg.press("backspace")
        time.sleep(0.06)
    time.sleep(0.4)


def type_code(code):
    for ch in code:
        pg.press(ch)
        time.sleep(0.1)


def main():
    hwnd = find_trade_window()
    if not hwnd:
        say("交易窗口不在，先跑 start_trade_app")
        return
    app = Application(backend="win32").connect(handle=hwnd)
    win = app.window(handle=hwnd)
    ta = TradeAction()

    u32.SetForegroundWindow(hwnd)
    time.sleep(0.6)
    for _ in range(3):
        win.type_keys("{F1}")
    time.sleep(1.5)

    section("1 代码框 / 价格框 rect（对照 gui-automation.md A.4）")
    say(f"    _get_edit2_rect() = {ta._get_edit2_rect()}")
    say(f"    代码框 rect 实测 = {CODE_BOX}   价格框 rect 实测 = {PRICE_BOX}")

    section("3 Ctrl+A 是否触发全选（预期无效，两种实现都试）")
    clear_with_pyautogui()
    type_code("600036")
    time.sleep(1.8)
    win["Edit"].click_input()
    win["Edit"].type_keys("^a")
    win["Edit"].type_keys("{DELETE}")
    time.sleep(0.6)
    say(f"    pywinauto type_keys('^a')+DELETE 后 OCR = {ocr_rect(ta, CODE_BOX)!r}")
    cx = (CODE_BOX[0] + CODE_BOX[2]) // 2
    cy = (CODE_BOX[1] + CODE_BOX[3]) // 2
    pg.click(cx, cy)
    time.sleep(0.3)
    pg.hotkey("ctrl", "a")
    time.sleep(0.2)
    pg.press("delete")
    time.sleep(0.5)
    say(f"    pyautogui hotkey(ctrl,a)+delete 后 OCR = {ocr_rect(ta, CODE_BOX)!r}"
        f"   （仍是 600036 = Ctrl+A 确实不触发全选）")
    shoot("probe_edit_ctrl_a")

    section("4 BACKSPACE ×10 是否有效清空（预期有效，这是唯一可行清空方式）")
    clear_with_pyautogui()
    time.sleep(0.5)
    say(f"    pg backspace×10 后 OCR = {ocr_rect(ta, CODE_BOX)!r}   （空串 = 清空成功）")
    shoot("probe_edit_backspace_clear")

    section("5 清空后输入新代码，价格是否跟着切换（预期切换）")
    for code in ("600519", "000001"):
        clear_with_pyautogui()
        type_code(code)
        time.sleep(1.8)
        say(f"    输入 {code} → 代码框 OCR = {ocr_rect(ta, CODE_BOX)!r}   "
            f"价格 OCR = {ta._ocr_price_from_rect(ta._get_edit2_rect())!r}")
    shoot("probe_edit_switch_ok")

    section("6 代码框已有完整代码时再输新代码（预期被静默忽略）")
    clear_with_pyautogui()
    type_code("600036")
    time.sleep(1.8)
    win["Edit"].click_input()
    win["Edit"].click_input()
    win["Edit"].click_input()
    win.type_keys("600519")
    time.sleep(2.0)
    say(f"    600036 状态下 type_keys('600519') 后 代码框 OCR = {ocr_rect(ta, CODE_BOX)!r}"
        f"   价格 OCR = {ta._ocr_price_from_rect(ta._get_edit2_rect())!r}")
    say("    若仍是 600036/44.86 = 新输入被丢弃，_wait_for_price_stable 会给假阳性 True")
    shoot("probe_edit_ignored")

    section("7 切页是否清空代码框（预期不清空）")
    for _ in range(3):
        win.type_keys("{F2}")
    time.sleep(2.0)
    for _ in range(3):
        win.type_keys("{F1}")
    time.sleep(2.0)
    say(f"    F2×3 → F1×3 后 代码框 OCR = {ocr_rect(ta, CODE_BOX)!r}"
        f"   （非空 = 切页不清空，每笔单的 F1×3 不能当清空手段）")
    shoot("probe_edit_page_switch")

    section("8 收尾：清空代码框")
    clear_with_pyautogui()
    say(f"    最终 OCR = {ocr_rect(ta, CODE_BOX)!r}")


if __name__ == "__main__":
    main()
