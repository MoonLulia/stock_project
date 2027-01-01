"""用 OCR 全屏定位「提交失败」文字坐标 → 反查它所属的窗口 hwnd / class / rect / 子孙控件树。

目的：GetWindowText 读不出这个自绘提示框的文字，必须靠 OCR；确认窗口身份后才能写可靠的检测+关闭。
只读 + 1 轮卖出（模拟盘 + 600036 不在持仓 + 非交易日，不可能成交）。
"""

import time

import numpy as np
import pyautogui as pg
import win32gui

from src.live.gui_automation import TradeAction
from src.utils.paths import SCRATCH_DIR

TARGET_STOCK = "600036"
ACCOUNT = "模拟炒股账户A"
KEYWORD = "提交失败"


def ocr_fullscreen(ta):
    img = np.array(pg.screenshot())
    res, _ = ta._get_ocr_engine()(img)
    return res or [], img


def find_kw_boxes(res, kw):
    out = []
    for item in res:
        box, text = item[0], item[1]
        if kw in text.replace(" ", ""):
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            out.append((min(xs), min(ys), max(xs), max(ys), text))
    return out


def top_windows():
    rows = []

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        try:
            cls = win32gui.GetClassName(hwnd)
            title = win32gui.GetWindowText(hwnd)
            rect = win32gui.GetWindowRect(hwnd)
        except Exception:
            return
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        if w < 150 or h < 80:
            return
        rows.append((hwnd, cls, title, rect))

    win32gui.EnumWindows(_cb, None)
    return rows


def tree(hwnd, depth=0, limit=60):
    lines = []

    def walk(h, d):
        if len(lines) >= limit:
            return
        kids = []
        try:
            win32gui.EnumChildWindows(h, lambda c, _: kids.append(c), None)
        except Exception:
            return
        for c in kids:
            try:
                cls = win32gui.GetClassName(c)
                txt = win32gui.GetWindowText(c) or ""
                rect = win32gui.GetWindowRect(c)
            except Exception:
                continue
            vis = win32gui.IsWindowVisible(c)
            lines.append(f"{'  ' * d}- hwnd={c} class={cls!r} vis={vis} rect={rect} text={txt!r}")
            walk(c, d + 1)

    walk(hwnd, depth)
    return lines


def main():
    ta = TradeAction()
    print("[准备] 启动 + 选账户 + 守卫")
    ta.start_trade_app()
    if not ta.select_account_action(ACCOUNT):
        print("FAIL 选账户失败")
        return 1
    rows_pos = ta.read_positions() or []
    codes = {str(r.get("证券代码", "")).strip() for r in rows_pos}
    codes.discard("")
    if TARGET_STOCK in codes:
        print(f"ABORT {TARGET_STOCK} 在持仓中")
        return 2
    print(f"  持仓={sorted(codes)}  屏幕={pg.size()}")
    ta._dismiss_non_captcha_popups()

    print("\n[执行] _do_sell_order")
    ok = ta._do_sell_order(TARGET_STOCK, ACCOUNT, "1/1", 100, False)
    print(f"  返回 {ok}")

    print("\n[OCR 定位] 点完卖出后最多轮询 10s，用 OCR 找「提交失败」")
    boxes = []
    for i in range(10):
        res, img = ocr_fullscreen(ta)
        boxes = find_kw_boxes(res, KEYWORD)
        if boxes:
            print(f"  第 {i} 次 OCR（t≈{i + 1}s）命中：{boxes}")
            break
        print(f"  第 {i} 次 OCR 未命中（识别到 {len(res)} 段文字）")
        time.sleep(1)

    if not boxes:
        pg.screenshot(str(SCRATCH_DIR / "identity_no_hit.png"))
        print("  ✗ 10s 内 OCR 未找到「提交失败」，截图存 identity_no_hit.png")
        ta._dismiss_non_captcha_popups()
        return 3

    x0, y0, x1, y1, text = boxes[0]
    cx, cy = int((x0 + x1) / 2), int((y0 + y1) / 2)
    print(f"\n[反查窗口] 命中文字中心点=({cx},{cy}) text={text!r}")
    for hwnd, cls, title, rect in top_windows():
        if rect[0] <= cx <= rect[2] and rect[1] <= cy <= rect[3]:
            w, h = rect[2] - rect[0], rect[3] - rect[1]
            print(f"  ★ 命中窗口 hwnd={hwnd} class={cls!r} title={title!r} size=({w},{h}) rect={rect}")
            print("    子孙树：")
            for line in tree(hwnd):
                print("    " + line)

    print("\n[全部可见顶层窗口]")
    for hwnd, cls, title, rect in top_windows():
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        print(f"  hwnd={hwnd} class={cls!r} title={title!r} size=({w},{h}) rect={rect}")

    pg.screenshot(str(SCRATCH_DIR / "identity_hit.png"))
    print(f"\n截图：{SCRATCH_DIR / 'identity_hit.png'}")

    ta._dismiss_non_captcha_popups()
    print("提醒：模拟盘 + 非交易日，委托被拒，未产生任何真实成交。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
