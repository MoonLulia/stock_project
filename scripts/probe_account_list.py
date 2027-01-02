"""探针：摸清「登录弹窗 → 添加按钮 → 账户下拉列表」的控件结构。

目的：判断能否用「读控件文字」替代「账户截图模板匹配」选账户。
当前选账户靠 account_xxx.png 模板匹配（confidence=0.95），而截图里含真实姓名/券商名，
导致整个 assets/ 无法入库 → 换机 clone 后 GUI 自动化一行都跑不了。
若能直接读到下拉列表项的文字，则账户截图全部可删，assets/ 可入库。

只读探针，全程**不点登录、不下单、不填密码**，无资金风险：
  1. start_trade_app 拉起并进主界面
  2. 点 login_account.png 打开登录弹窗（实测只打开切账户对话框，不退出当前登录）
  3. 枚举登录弹窗全部控件（已实测：「添加」/「添加账号」均为 vis=0 隐藏控件，被左侧广告轮播压住）
  4. 读全部 ComboBox 条目（证券公司 / 资金帐户 / 站点列表都能直接读文字，无需 OCR）
  5. 点 (8) 账户图标（= select_account.png 的实际命中位置）→ 枚举弹出的账户列表 + OCR 对照
  6. 点右上角 X 关掉登录弹窗（实测 Esc 关不掉）

产物全部落 scratch/（探索垃圾不写 output/）。

用法（项目根目录）：
    .venv\\Scripts\\python.exe -m scripts.probe_account_list
"""

import ctypes
import time

import numpy as np
import pyautogui as pg
import win32gui

from src.live.gui_automation import TradeAction
from src.utils.paths import ASSETS_GUI_TRADE_DIR, SCRATCH_DIR

ACCOUNT = "模拟炒股账户A"

_report = []


def log(msg=""):
    print(msg)
    _report.append(str(msg))


def _kids(hwnd):
    kids = []
    try:
        win32gui.EnumChildWindows(hwnd, lambda c, _: kids.append(c), None)
    except Exception:
        pass
    return kids


def dump_tree(hwnd, limit=200):
    """递归枚举子孙控件：class / 可见性 / rect / 文本。自绘控件文本为空是正常现象。"""
    lines = []

    def walk(h, d):
        if len(lines) >= limit:
            return
        for c in _kids(h):
            if len(lines) >= limit:
                return
            try:
                cls = win32gui.GetClassName(c)
                txt = win32gui.GetWindowText(c) or ""
                rect = win32gui.GetWindowRect(c)
                vis = win32gui.IsWindowVisible(c)
            except Exception:
                continue
            lines.append(f"{'  ' * d}- class={cls!r} vis={vis} rect={rect} text={txt!r} hwnd={c}")
            walk(c, d + 1)

    walk(hwnd, 0)
    return lines


def visible_top_windows(min_w=120, min_h=60):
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
        if w < min_w or h < min_h:
            return
        rows.append((hwnd, cls, title, rect))

    win32gui.EnumWindows(_cb, None)
    return rows


def find_controls(root_hwnd, keywords):
    """在 root 的子孙里按控件文字找（子串匹配），返回 (hwnd, class, text, rect, visible)。"""
    hits = []
    for c in _kids(root_hwnd):
        try:
            cls = win32gui.GetClassName(c)
            txt = (win32gui.GetWindowText(c) or "").strip()
            rect = win32gui.GetWindowRect(c)
            vis = win32gui.IsWindowVisible(c)
        except Exception:
            continue
        if any(k in txt for k in keywords):
            hits.append((c, cls, txt, rect, vis))
    return hits


def combo_items(hwnd):
    """ComboBox 条目文字：CB_GETCOUNT / CB_GETLBTEXT，同进程/跨进程都可读（系统消息）。"""
    n = ctypes.windll.user32.SendMessageW(hwnd, 0x0146, 0, 0)
    if n <= 0 or n > 1000:
        return []
    buf = ctypes.create_unicode_buffer(512)
    out = []
    for i in range(n):
        r = ctypes.windll.user32.SendMessageW(hwnd, 0x0148, i, ctypes.byref(buf))
        out.append(buf.value if r >= 0 else "")
    return out


def listview_items(hwnd, max_cols=4):
    """SysListView32 条目文字：LVM_GETITEMTEXTW 要求跨进程内存，用 VirtualAllocEx 在目标进程开缓冲。

    pywinauto 当前版本没有 ListViewWrapper（实测 ImportError），所以自己走 Win32 消息。
    """
    import ctypes
    from ctypes import wintypes

    u = ctypes.windll.user32
    k = ctypes.windll.kernel32

    class LVITEMW(ctypes.Structure):
        _fields_ = [
            ("mask", wintypes.UINT), ("iItem", ctypes.c_int), ("iSubItem", ctypes.c_int),
            ("state", wintypes.UINT), ("stateMask", wintypes.UINT),
            ("pszText", ctypes.c_void_p), ("cchTextMax", ctypes.c_int),
            ("iImage", ctypes.c_int), ("lParam", ctypes.c_void_p), ("iIndent", ctypes.c_int),
        ]

    n = u.SendMessageW(hwnd, 0x1004, 0, 0)  # LVM_GETITEMCOUNT
    if n <= 0 or n > 200:
        return []

    hdr = u.SendMessageW(hwnd, 0x101F, 0, 0)  # LVM_GETHEADER
    cols = u.SendMessageW(hdr, 0x1200, 0, 0) if hdr else 1  # HDM_GETITEMCOUNT
    cols = max(1, min(cols, max_cols))

    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    hproc = k.OpenProcess(0x0008 | 0x0010 | 0x0020 | 0x0400, False, pid.value)  # VM_OP|VM_RD|VM_WR|QUERY
    if not hproc:
        return [f"<OpenProcess 失败 pid={pid.value}>"]
    try:
        buf = k.VirtualAllocEx(hproc, None, 4096, 0x1000 | 0x2000, 0x04)  # COMMIT|RESERVE, PAGE_RW
        item = k.VirtualAllocEx(hproc, None, ctypes.sizeof(LVITEMW), 0x1000 | 0x2000, 0x04)
        if not buf or not item:
            return ["<VirtualAllocEx 失败>"]
        out = []
        for row in range(n):
            cells = []
            for col in range(cols):
                lvi = LVITEMW()
                lvi.mask = 0x0001  # LVIF_TEXT
                lvi.iItem = row
                lvi.iSubItem = col
                lvi.pszText = buf
                lvi.cchTextMax = 512
                k.WriteProcessMemory(hproc, item, ctypes.byref(lvi), ctypes.sizeof(lvi), None)
                ok = u.SendMessageW(hwnd, 0x1073, row, item)  # LVM_GETITEMTEXTW
                if not ok:
                    break
                txt = ctypes.create_unicode_buffer(512)
                k.ReadProcessMemory(hproc, buf, txt, 512 * 2, None)
                cells.append(txt.value)
            out.append(" | ".join(cells))
        return out
    finally:
        k.CloseHandle(hproc)


def probe_list_controls(root_hwnd):
    """遍历子孙，凡是类名像列表/下拉的控件都尝试读条目文字——这是本次探针的核心判据。"""
    out = []
    stack = [(root_hwnd, 0)]
    while stack:
        h, d = stack.pop()
        for c in _kids(h):
            try:
                cls = win32gui.GetClassName(c)
                rect = win32gui.GetWindowRect(c)
                txt = win32gui.GetWindowText(c) or ""
            except Exception:
                continue
            low = cls.lower()
            if "combo" in low or "list" in low:
                out.append(f"{'  ' * d}[{cls}] hwnd={c} rect={rect} text={txt!r}")
                if "combo" in low:
                    out.append(f"{'  ' * d}  ComboBox 条目: {combo_items(c)}")
                if "listview" in low:
                    out.append(f"{'  ' * d}  ListView 条目: {listview_items(c)}")
            stack.append((c, d + 1))
    return out


def shot(name):
    p = SCRATCH_DIR / name
    pg.screenshot(str(p))
    log(f"  截图 → {p.name}")
    return p


def click_screen_template(ta, template_name, label):
    """点屏幕上的模板图，返回匹配到的 Box（有 left/top/width/height）；找不到返回 None。"""
    try:
        box = pg.locateOnScreen(str(ASSETS_GUI_TRADE_DIR / template_name), confidence=0.8)
    except Exception as e:
        log(f"  ✗ {label} 模板匹配异常: {type(e).__name__}: {e}")
        return None
    if box is None:
        log(f"  ✗ {label} 模板 {template_name} 未匹配到")
        return None
    cx, cy = box.left + box.width // 2, box.top + box.height // 2
    log(f"  {label} 命中 {template_name} box={box} center=({cx},{cy})")
    pg.click(cx, cy)
    return box


def find_menu_popup(login_hwnd):
    """(8) 点开后弹出的账户列表弹层：独立顶层 #32770，title='Menu'。"""
    lr = win32gui.GetWindowRect(login_hwnd)
    for h, cls, title, rect in visible_top_windows(100, 100):
        if cls == "#32770" and title == "Menu" and rect[0] >= lr[0]:
            return h, rect
    return None, None


def menu_rows(popup_hwnd):
    """弹层每行账户 = 一个 CPanel（window_text 全空，自绘），只能靠 rect 几何区分。"""
    rows = []
    for c in _kids(popup_hwnd):
        try:
            if win32gui.GetClassName(c) != "CPanel":
                continue
            r = win32gui.GetWindowRect(c)
            if r[2] - r[0] <= 1 or r[3] - r[1] <= 1:
                continue
            if not win32gui.IsWindowVisible(c):
                continue
            rows.append((c, r))
        except Exception:
            continue
    rows.sort(key=lambda x: x[1][1])
    return rows


def ocr_rows(ta, rect):
    """OCR 指定区域，按 y 中心归并成行：[(y_center, text)]。"""
    left, top, right, bottom = rect
    img = np.array(pg.screenshot(region=(left, top, right - left, bottom - top)))
    res, _ = ta._get_ocr_engine()(img)
    items = []
    for item in (res or []):
        b, t = item[0], item[1]
        ys = [p[1] for p in b]
        items.append((sum(ys) / len(ys) + top, min(p[0] for p in b) + left, t))
    items.sort(key=lambda x: x[0])
    lines = []
    for y, x, t in items:
        if lines and abs(lines[-1][0] - y) <= 12:
            lines[-1][2] += t
        else:
            lines.append([y, x, t])
    return [(y, t) for y, x, t in lines]


def main():
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    ta = TradeAction()
    log(f"[环境] 屏幕={pg.size()}  SCRATCH={SCRATCH_DIR}")

    log("\n[1] start_trade_app（拉起并进主界面）")
    ta.start_trade_app()
    ta._activate_trade_window()
    ta._dismiss_non_captcha_popups()
    shot("probe_account_00_main.png")

    log("\n[2] 点 login_account.png 打开登录弹窗")
    if not click_screen_template(ta, "login_account.png", "login_account"):
        log("  ✗ 进不去登录弹窗，探针中止")
        return 1
    time.sleep(3)
    shot("probe_account_01_login.png")

    log("\n[3] 定位登录弹窗")
    login = ta._find_login_dialog()
    log(f"  _find_login_dialog() → {login}")
    if login:
        login_hwnd = login[0]
    else:
        log("  ⚠️ 官方定位函数未命中，改为枚举全部顶层 #32770 兜底")
        login_hwnd = None
        for h, cls, title, rect in visible_top_windows(300, 200):
            if cls == "#32770":
                log(f"    候选 hwnd={h} title={title!r} rect={rect}")
                if login_hwnd is None:
                    login_hwnd = h
    if login_hwnd is None:
        log("  ✗ 找不到登录弹窗，中止（截图已存）")
        return 2

    log(f"  登录弹窗 hwnd={login_hwnd} rect={win32gui.GetWindowRect(login_hwnd)}")
    tree = dump_tree(login_hwnd, limit=300)
    (SCRATCH_DIR / "probe_account_02_login_tree.txt").write_text("\n".join(tree), encoding="utf-8")
    log(f"  控件树 {len(tree)} 行 → probe_account_02_login_tree.txt")
    for ln in tree[:70]:
        log("    " + ln)

    log("\n[4] 找「添加」按钮，并确认「登录」按钮相对位置")
    add_hits = find_controls(login_hwnd, ["添加", "新增"])
    login_hits = find_controls(login_hwnd, ["登录"])
    log(f"  含「添加/新增」的控件: {add_hits}")
    log(f"  含「登录」的控件: {login_hits}")
    if not add_hits:
        log("  ⚠️ 登录弹窗内未找到含「添加」文字的控件（可能是自绘，文字读不到）")

    log("\n[5] 读登录弹窗里所有 ComboBox 的条目（不开下拉也能读：CB_GETCOUNT / CB_GETLBTEXT）")
    log("  注：上一版点过隐藏的「添加」(vis=0)，没有任何新窗口出现——它被左侧广告轮播压住，点了等于点空")
    combos = []
    for c in _kids(login_hwnd):
        try:
            if win32gui.GetClassName(c) != "ComboBox":
                continue
            combos.append((c, win32gui.GetWindowRect(c)))
        except Exception:
            continue
    for c, r in combos:
        items = combo_items(c)
        log(f"  ComboBox hwnd={c} rect={r} 条目({len(items)}): {items}")

    log("\n[6] 点右上角 (8) 账户图标（= 生产代码 select_account.png 的实际命中位置），扒开账户切换列表")
    list_lines = []
    box = click_screen_template(ta, "select_account.png", "select_account")
    if box is None:
        log("  ✗ select_account.png 未匹配到，跳过")
    else:
        pg.moveTo(box.left - 60, box.top + box.height // 2)  # 铁律3：移开鼠标避免遮挡模板
        time.sleep(2)
        shot("probe_account_05_dropdown.png")
        tops = visible_top_windows(min_w=60, min_h=24)
        log(f"  可见顶层窗口 {len(tops)} 个，逐个枚举控件 + 列表条目：")
        for h, c2, t2, r2 in tops:
            list_lines.append(f"== hwnd={h} class={c2!r} title={t2!r} rect={r2}")
            for ln in dump_tree(h, limit=40):
                list_lines.append("   " + ln)
            for ln in probe_list_controls(h):
                list_lines.append("   " + ln)
        (SCRATCH_DIR / "probe_account_06_dropdown_tree.txt").write_text(
            "\n".join(list_lines), encoding="utf-8"
        )
        log(f"  枚举 {len(list_lines)} 行 → probe_account_06_dropdown_tree.txt")

        log("\n  [6b] OCR 全屏，看账户列表里到底显示什么文字")
        img = np.array(pg.screenshot())
        res, _ = ta._get_ocr_engine()(img)
        ocr_lines = []
        for item in (res or []):
            b, t = item[0], item[1]
            xs = [p[0] for p in b]
            ys = [p[1] for p in b]
            ocr_lines.append(f"    ({min(xs)},{min(ys)},{max(xs)},{max(ys)}) {t!r}")
        (SCRATCH_DIR / "probe_account_07_ocr.txt").write_text("\n".join(ocr_lines), encoding="utf-8")
        log(f"  OCR 识别 {len(ocr_lines)} 段 → probe_account_07_ocr.txt")
        for ln in ocr_lines[:60]:
            log(ln)

        log("\n  [6c] 弹层本身是独立顶层 #32770 title='Menu'，行 = 每行一个 CPanel（window_text 全空）")
        popup, prect = find_menu_popup(login_hwnd)
        log(f"    弹层 hwnd={popup} rect={prect}")
        if popup:
            rows = menu_rows(popup)
            log(f"    可见 CPanel 行 {len(rows)} 个（高 {rows[0][1][3]-rows[0][1][1] if rows else 0}px，等距）:")
            for i, (rh, rr) in enumerate(rows):
                log(f"      row[{i}] hwnd={rh} rect={rr}")
            ocr = ocr_rows(ta, prect)
            log(f"    弹层区域 OCR {len(ocr)} 行，与 CPanel 几何对齐：")
            aligned = []
            for y, t in ocr:
                idx = min(range(len(rows)), key=lambda i: abs((rows[i][1][1] + rows[i][1][3]) / 2 - y)) if rows else -1
                aligned.append((idx, t))
                log(f"      row[{idx}] {t!r}")
            (SCRATCH_DIR / "probe_account_08_aligned.txt").write_text(
                "\n".join(f"row[{i}] {t}" for i, t in aligned), encoding="utf-8"
            )

            cur = next((i for i, t in aligned if "8300" in t), None)
            if cur is None:
                log("    ⚠️ OCR 未认出当前账户（含 8300 的那行），跳过点击测试")
            else:
                rr = rows[cur][1]
                cx, cy = (rr[0] + rr[2]) // 2, (rr[1] + rr[3]) // 2
                log(f"\n    [6d] 幂等点击测试：点「当前账户自己那一行」row[{cur}] center=({cx},{cy})")
                log("         选自己 = 账户不变，最坏只是重登同一账户，零状态风险")
                pg.click(cx, cy)
                time.sleep(4)
                log(f"    点击后 弹层可见={bool(win32gui.IsWindowVisible(popup))}"
                    f"  登录弹窗可见={bool(win32gui.IsWindowVisible(login_hwnd))}")
                shot("probe_account_09_after_row_click.png")

    log("\n[7] 收尾：Esc 关下拉；登录弹窗还在才点右上角 X（实测 Esc 关不掉登录弹窗）")
    pg.press("esc")
    time.sleep(1)
    if win32gui.IsWindowVisible(login_hwnd):
        try:
            win32gui.SetForegroundWindow(login_hwnd)
        except Exception:
            pass
        pg.click(1708, 491)
        time.sleep(1.5)
    log(f"  登录弹窗仍可见？{bool(win32gui.IsWindowVisible(login_hwnd))}")
    ta._dismiss_non_captcha_popups()

    log("\n[结论] 已实测：登录弹窗内 ComboBox（证券公司/站点列表/资金帐户）条目文字可直接读，")
    log("       账户切换弹层是独立 #32770 'Menu'，行 = CPanel 自绘（window_text 空），账户名只能 OCR 拿")
    readable = [
        ln for ln in list_lines
        if "ComboBox 条目:" in ln and "[]" not in ln
    ]
    for ln in readable:
        log("    " + ln.strip())

    (SCRATCH_DIR / "probe_account_report.txt").write_text("\n".join(_report), encoding="utf-8")
    log(f"\n报告 → {SCRATCH_DIR / 'probe_account_report.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
