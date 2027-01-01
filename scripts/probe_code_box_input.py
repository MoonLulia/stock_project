"""真机诊断：判定「代码框输入该用哪条路径」+「Layer 3 下单前复核是否必要」。

回答三个问题，全部靠实测，不靠推断：
  Q1 `set_edit_text()`（发 WM_SETTEXT）能否直接写进自绘代码框？
     能则不必移动鼠标，是最干净的路；不能则退回 pg.click 系统级真实点击。
  Q2 焦点到位后 `type_keys(code)` 是替换还是追加旧内容？
  Q3 输入代码后到点「买入/卖出」之间，代码框会不会自己变？
     若会变，则下单前必须再做一次 OCR 复核（Layer 3 必要）；
     若不变，则 Layer 3 是多余开销（不必要）。

零下单安全边界：只输代码、只点仓位比例按钮、只切页、只读价，
**绝不点「买入」/「卖出」**，因此物理上不可能产生任何委托。

用法：.venv\\Scripts\\python.exe -m scripts.probe_code_box_input
"""

import ctypes
import time

import numpy as np
import pyautogui as pg
import win32gui
from pywinauto import Application

from src.live.gui_automation import TradeAction
from src.utils.paths import SCRATCH_DIR

SEP = "=" * 78
PANEL = (300, 100, 720, 620)
STOCKS = ("600036", "600519", "000001", "601318", "600000")
RATIO_BTN = "1/1"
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


def ocr_digits(ta, rect, pad=6):
    """多变体 OCR 只取数字，返回 6 位代码或空串。代码框背景干净，不需要反色二值化。"""
    if not rect:
        return ""
    from PIL import Image
    l, t, r, b = rect
    shot = pg.screenshot(region=(l - pad, t - pad, r - l + 2 * pad, b - t + 2 * pad))
    ocr = ta._get_ocr_engine()
    variants = [
        shot,
        shot.convert("L").resize((shot.width * 2, shot.height * 2), Image.LANCZOS),
        shot.convert("L").resize((shot.width * 3, shot.height * 3), Image.LANCZOS),
    ]
    cands = []
    for im in variants:
        try:
            res, _ = ocr(np.array(im))
        except Exception:
            continue
        if not res:
            continue
        ordered = sorted(res, key=lambda it: it[0][0][0])
        text = "".join(it[1] for it in ordered)
        digits = "".join(ch for ch in text if ch.isdigit())
        if digits:
            cands.append(digits)
    if not cands:
        return ""
    return max(set(cands), key=cands.count)


def code_rect(win):
    """代码框 rect：快路径 win["Edit"]，兜底枚举可见 Edit 按 top 排序取第 1 个。"""
    try:
        r = win["Edit"].rectangle()
        return (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    edits = []
    for ctrl in win.descendants():
        try:
            if ctrl.class_name() != "Edit" or not ctrl.is_visible():
                continue
            r = ctrl.rectangle()
            edits.append((r.top, r.left, r))
        except Exception:
            continue
    edits.sort()
    if edits:
        r = edits[0][2]
        return (r.left, r.top, r.right, r.bottom)
    return None


def center(rect):
    return ((rect[0] + rect[2]) // 2, (rect[1] + rect[3]) // 2)


def focus_by_pg(rect):
    cx, cy = center(rect)
    pg.click(cx, cy)
    time.sleep(0.35)


def clear_by_backspace(n=10):
    for _ in range(n):
        pg.press("backspace")
        time.sleep(0.06)
    time.sleep(0.3)


def type_by_pg(code):
    for ch in code:
        pg.press(ch)
        time.sleep(0.09)


def shoot(name):
    shot = pg.screenshot(region=(PANEL[0], PANEL[1], PANEL[2] - PANEL[0], PANEL[3] - PANEL[1]))
    path = SCRATCH_DIR / f"{name}.png"
    shot.save(str(path))
    say(f"    截图 {path}")


def goto_buy_page(win):
    for _ in range(3):
        win.type_keys("{F1}")
    time.sleep(1.5)


def main():
    hwnd = find_trade_window()
    if not hwnd:
        say("交易窗口不在，先跑 start_trade_app")
        return
    app = Application(backend="win32").connect(handle=hwnd)
    win = app.window(handle=hwnd)
    ta = TradeAction()

    u32.SetForegroundWindow(hwnd)
    time.sleep(0.8)
    goto_buy_page(win)

    rect = code_rect(win)
    if not rect:
        say("定位代码框失败，中止")
        return

    section("0 代码框 rect（对照 gui-automation.md A.4）")
    say(f"    代码框 rect = {rect}")
    say(f"    价格框 rect = {ta._get_edit2_rect()}")

    section("Q1 set_edit_text（WM_SETTEXT）能否直接写入自绘代码框")
    focus_by_pg(rect)
    clear_by_backspace()
    say(f"    清空后 OCR = {ocr_digits(ta, rect)!r}")
    for code in ("600519", "000001"):
        try:
            win["Edit"].set_edit_text(code)
            time.sleep(1.6)
            got = ocr_digits(ta, rect)
            price = ta._ocr_price_from_rect(ta._get_edit2_rect())
            say(f"    set_edit_text({code}) → 代码框 OCR = {got!r}  价格 = {price!r}")
        except Exception as e:
            say(f"    set_edit_text({code}) 抛异常 {type(e).__name__}: {e}")
    shoot("q1_set_edit_text")

    section("Q2 焦点到位后 type_keys 是替换还是追加")
    focus_by_pg(rect)
    clear_by_backspace()
    type_by_pg("600036")
    time.sleep(1.6)
    say(f"    pg 输入 600036 → OCR = {ocr_digits(ta, rect)!r}  价格 = {ta._ocr_price_from_rect(ta._get_edit2_rect())!r}")
    win["Edit"].click_input()
    win["Edit"].click_input()
    win["Edit"].click_input()
    win.type_keys("600519")
    time.sleep(1.8)
    got = ocr_digits(ta, rect)
    price = ta._ocr_price_from_rect(ta._get_edit2_rect())
    say(f"    三击后 type_keys('600519') → OCR = {got!r}  价格 = {price!r}")
    say(f"    {'替换' if got == '600519' else ('追加' if got and len(got) > 6 else '整串丢失')}（原 600036）")
    shoot("q2_replace_or_append")

    section("Q3-a 输入后点仓位比例按钮 + 等待，代码框是否自己变（判断 Layer 3 必要性）")
    focus_by_pg(rect)
    clear_by_backspace()
    type_by_pg("600036")
    time.sleep(1.6)
    before = ocr_digits(ta, rect)
    say(f"    点比例按钮前 代码框 OCR = {before!r}  价格 = {ta._ocr_price_from_rect(ta._get_edit2_rect())!r}")
    for _ in range(3):
        try:
            win[RATIO_BTN].click_input()
        except Exception as e:
            say(f"    点比例按钮异常 {type(e).__name__}: {e}")
            break
        time.sleep(0.2)
    time.sleep(1.2)
    after_ratio = ocr_digits(ta, rect)
    say(f"    点 {RATIO_BTN} ×3 后  代码框 OCR = {after_ratio!r}  "
        f"{'未变' if after_ratio == before else '已变 ← Layer 3 必要'}")
    time.sleep(3.0)
    after_wait = ocr_digits(ta, rect)
    say(f"    再等 3s         代码框 OCR = {after_wait!r}  "
        f"{'未变' if after_wait == before else '已变 ← Layer 3 必要'}")
    shoot("q3_after_ratio")

    section("Q3-b 比例按钮点击后，键盘输入还落在代码框吗（焦点是否被抢走）")
    focus_by_pg(rect)
    clear_by_backspace()
    type_by_pg("000001")
    time.sleep(1.5)
    say(f"    输入 000001 后 OCR = {ocr_digits(ta, rect)!r}")
    for _ in range(3):
        win[RATIO_BTN].click_input()
        time.sleep(0.2)
    time.sleep(1.0)
    win.type_keys("600000")
    time.sleep(1.6)
    got = ocr_digits(ta, rect)
    say(f"    点比例按钮后直接 type_keys('600000') → OCR = {got!r}  "
        f"{'焦点仍在代码框' if got == '600000' else '焦点已丢失 ← 必须在输入前重新聚焦'}")
    shoot("q3_focus_after_ratio")

    section("Q3-c 切页后再回来，代码框是否保留（切页能否当清空手段）")
    focus_by_pg(rect)
    clear_by_backspace()
    type_by_pg("601318")
    time.sleep(1.5)
    say(f"    输入 601318 后 OCR = {ocr_digits(ta, rect)!r}")
    for _ in range(3):
        win.type_keys("{F2}")
    time.sleep(1.8)
    for _ in range(3):
        win.type_keys("{F1}")
    time.sleep(1.8)
    got = ocr_digits(ta, rect)
    say(f"    F2×3 → F1×3 后 OCR = {got!r}  "
        f"{'保留 ← 切页不能当清空手段' if got == '601318' else '已被重置'}")
    shoot("q3_page_switch")

    section("Q4 use_ratio_button=False 分支：Edit3 输数量会不会污染代码框（决定 Layer 3 必要性）")
    for label, clear_edit3 in (("原样（不清 Edit3）", False), ("退格清 Edit3 ×10", True)):
        goto_buy_page(win)
        focus_by_pg(rect)
        clear_by_backspace()
        type_by_pg("600036")
        time.sleep(1.6)
        before = ocr_digits(ta, rect)
        say(f"    [{label}] 起点 代码框 OCR = {before!r}")
        try:
            win["Edit3"].click_input()
            if clear_edit3:
                for _ in range(10):
                    win["Edit3"].type_keys("{BACKSPACE}")
                    time.sleep(0.05)
            win.type_keys("100")
            time.sleep(1.6)
            after = ocr_digits(ta, rect)
            price = ta._ocr_price_from_rect(ta._get_edit2_rect())
            say(f"    [{label}] Edit3 输数量后 代码框 OCR = {after!r}  价格 = {price!r}  "
                f"{'代码框被污染 ← Layer 3 必要' if after != before else '代码框未变'}")
        except Exception as e:
            say(f"    [{label}] 异常 {type(e).__name__}: {e}")
        shoot(f"q4_edit3_{'clear' if clear_edit3 else 'raw'}")

    section("Q4-b Edit3 里实际写进了什么（确认数量框自身是否可靠）")
    focus_by_pg(rect)
    clear_by_backspace()
    type_by_pg("600036")
    time.sleep(1.6)
    try:
        r3 = win["Edit3"].rectangle()
        e3 = (r3.left, r3.top, r3.right, r3.bottom)
    except Exception as e:
        e3 = None
        say(f"    Edit3 rect 取不到 {type(e).__name__}: {e}")
    if e3:
        say(f"    Edit3 rect = {e3}")
        win["Edit3"].click_input()
        for _ in range(10):
            win["Edit3"].type_keys("{BACKSPACE}")
            time.sleep(0.05)
        win.type_keys("100")
        time.sleep(1.4)
        say(f"    Edit3 内 OCR = {ocr_digits(ta, e3)!r}   （预期 '100'，空 = 数量输入也失效）")
        shoot("q4b_edit3_content")

    section("A/B 基线：旧路径 click_input×3 + type_keys 连跑 5 只的成功率")
    old_ok = 0
    for i, code in enumerate(STOCKS, 1):
        goto_buy_page(win)
        win["Edit"].click_input()
        win["Edit"].click_input()
        win["Edit"].click_input()
        win.type_keys(code)
        time.sleep(1.8)
        got = ocr_digits(ta, rect)
        hit = got == code
        old_ok += int(hit)
        say(f"    [{i}/5] 旧路径 {code} → OCR = {got!r}  {'OK' if hit else 'FAIL'}")
    say(f"    旧路径成功率 {old_ok}/5")

    section("A/B 对照：pg.click 聚焦 + backspace 清空 + 逐键输入 连跑 5 只的成功率")
    new_ok = 0
    prices = []
    for i, code in enumerate(STOCKS, 1):
        goto_buy_page(win)
        focus_by_pg(rect)
        clear_by_backspace()
        type_by_pg(code)
        time.sleep(1.8)
        got = ocr_digits(ta, rect)
        price = ta._ocr_price_from_rect(ta._get_edit2_rect())
        prices.append(price)
        hit = got == code
        new_ok += int(hit)
        say(f"    [{i}/5] 新路径 {code} → OCR = {got!r}  价格 = {price!r}  {'OK' if hit else 'FAIL'}")
    say(f"    新路径成功率 {new_ok}/5   价格集合={set(prices)}"
        f"  {'（全不同，价格确实跟着切换）' if len(set(prices)) >= 4 else '（有重复，价格可能未刷新）'}")

    section("收尾：清空代码框")
    focus_by_pg(rect)
    clear_by_backspace()
    say(f"    最终 OCR = {ocr_digits(ta, rect)!r}")


if __name__ == "__main__":
    main()
