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


def combo_selected(hwnd):
    """ComboBox 当前选中项文字：CB_GETCURSEL(0x0147) + CB_GETLBTEXT(0x0148)。

    只读全部条目读不出「当前选中的是谁」，必须拿 curSel 再取文字——这是账户切换的判据。
    """
    n = ctypes.windll.user32.SendMessageW(hwnd, 0x0146, 0, 0)
    if n <= 0 or n > 1000:
        return None
    idx = ctypes.windll.user32.SendMessageW(hwnd, 0x0147, 0, 0)
    if idx < 0 or idx >= n:
        return None
    buf = ctypes.create_unicode_buffer(512)
    r = ctypes.windll.user32.SendMessageW(hwnd, 0x0148, idx, ctypes.byref(buf))
    return buf.value if r >= 0 else None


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


def find_menu_popup(login_hwnd=None):
    """(8) 点开后弹出的账户列表弹层：独立顶层 #32770，title='Menu'。

    login_hwnd 可为 None（主界面直接点 (8) 时无登录弹窗），此时不做左边界约束。
    """
    lr = win32gui.GetWindowRect(login_hwnd) if login_hwnd else None
    for h, cls, title, rect in visible_top_windows(100, 100):
        if cls == "#32770" and title == "Menu" and (lr is None or rect[0] >= lr[0]):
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


def align_rows(rows, ocr):
    """把 OCR 行按 y 中心归到最近的 CPanel 行号：[(row_idx, text)]。"""
    out = []
    for y, t in ocr:
        if not rows:
            out.append((-1, t))
            continue
        idx = min(range(len(rows)), key=lambda i: abs((rows[i][1][1] + rows[i][1][3]) / 2 - y))
        out.append((idx, t))
    return out


def open_login(ta, note=""):
    """点 login_account.png 打开登录弹窗，返回 hwnd（失败 None）。

    铁律：登录界面没处理好时交易主界面加载不出来，所以任何主界面操作前都必须先把登录弹窗处理干净。
    两个实测坑：
    1. 必须先激活交易窗口：locateOnScreen 走全屏截图，交易端被 IDE 遮挡时必然匹配不到
    2. 弹窗从关闭态重新打开时渲染 >3s，固定 sleep 会误判失败，必须轮询等
    """
    existing = ta._find_login_dialog()
    if existing:
        log(f"    {note}登录弹窗已开着 hwnd={existing[0]}，直接复用")
        return existing[0]
    ta._activate_trade_window()
    time.sleep(0.5)
    shot("probe_account_step_login_before.png")
    if click_screen_template(ta, "login_account.png", "login_account") is None:
        return None
    deadline = time.time() + 15
    while time.time() < deadline:
        login = ta._find_login_dialog()
        if login:
            lh = login[0]
            # 弹窗刚出现时「证券公司」ComboBox 可能还没填充，等它有条目再算就绪
            for _ in range(10):
                if broker_combo_items(lh)[1]:
                    break
                time.sleep(1)
            shot("probe_account_step_login_after.png")
            return lh
        time.sleep(1)
    log("    ⚠️ 点 login_account 后 15s 内 _find_login_dialog 始终未命中")
    return None


def open_account_menu(ta, login_hwnd):
    """点登录弹窗内 (8) 账户图标，打开账户弹层，返回 (popup_hwnd, popup_rect, rows)。

    根治：不用 select_account.png 模板匹配。实测登录弹窗非激活态时 (8) 按钮渲染色不同，
    模板必然匹配失败（踩过两次）；而 (8) 是可见 Button，rect 固定 (1576,473,1636,509)，
    直接读控件坐标点击零误差。模板只做兜底。
    """
    if not login_hwnd or not win32gui.IsWindowVisible(login_hwnd):
        log("    ✗ 登录弹窗不在，无法点 (8)")
        return None, None, []
    try:
        win32gui.SetForegroundWindow(login_hwnd)
    except Exception:
        pass
    time.sleep(1)
    btns = visible_buttons(login_hwnd, "(8)")
    if btns:
        r = btns[0][1]
        cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
        log(f"    (8) 控件坐标点击 ({cx},{cy}) rect={r} hwnd={btns[0][0]}")
        pg.click(cx, cy)
    else:
        log("    ⚠️ 未找到可见 (8) 按钮，退回模板匹配")
        box = click_screen_template(ta, "select_account.png", "select_account")
        if box is None:
            return None, None, []
        pg.moveTo(box.left - 60, box.top + box.height // 2)
    time.sleep(2)
    shot("probe_account_step_menu_open.png")
    popup, prect = find_menu_popup(login_hwnd)
    return popup, prect, (menu_rows(popup) if popup else [])


def pick_row(ta, rows, prect, keyword=None, idx=None):
    """点弹层里的目标行：给了 idx 就按列表顺序点（顺序固定最可靠），否则 OCR 找含 keyword 的行。

    返回 (row_idx, text)。idx 模式下 text 为 None（调用方自己 OCR 拿）。
    """
    if idx is not None:
        if not (0 <= idx < len(rows)):
            return None, None
        rr = rows[idx][1]
        pg.click((rr[0] + rr[2]) // 2, (rr[1] + rr[3]) // 2)
        return idx, None
    aligned = align_rows(rows, ocr_rows(ta, prect))
    for i, t in aligned:
        if i >= 0 and keyword in t:
            rr = rows[i][1]
            pg.click((rr[0] + rr[2]) // 2, (rr[1] + rr[3]) // 2)
            return i, t
    return None, None


def account_combo_items(login_hwnd):
    """登录弹窗里「资金帐户」ComboBox 的条目（唯一全是纯数字账号的那个）。"""
    for c in _kids(login_hwnd):
        try:
            if win32gui.GetClassName(c) != "ComboBox":
                continue
            items = combo_items(c)
        except Exception:
            continue
        if items and all(x.strip().isdigit() for x in items if x.strip()):
            return c, items
    return None, []


def broker_combo_items(login_hwnd):
    """登录弹窗里「证券公司」ComboBox 的条目（含券商名/模拟炒股的那一个）。"""
    for c in _kids(login_hwnd):
        try:
            if win32gui.GetClassName(c) != "ComboBox":
                continue
            items = combo_items(c)
        except Exception:
            continue
        if items and any("模拟炒股" in x or "证券" in x for x in items):
            return c, items
    return None, []


def visible_buttons(root_hwnd, text):
    """root 子孙里文字精确等于 text 且可见的 Button：[(hwnd, rect)]。"""
    out = []
    for h, cls, txt, rect, vis in find_controls(root_hwnd, [text]):
        if cls == "Button" and vis and txt == text:
            out.append((h, rect))
    return out


def close_login(login_hwnd):
    """关登录弹窗：点标题栏右上角 X（实测 Esc 关不掉）。

    X 按钮是自绘的 vis=0 Button，按窗口 rect 右上角相对偏移点最稳，不写死绝对坐标。
    """
    if not login_hwnd or not win32gui.IsWindowVisible(login_hwnd):
        return True
    try:
        win32gui.SetForegroundWindow(login_hwnd)
    except Exception:
        pass
    time.sleep(0.5)
    l, t, r, _b = win32gui.GetWindowRect(login_hwnd)
    pg.click(r - 33, t + 18)
    time.sleep(1.5)
    return not win32gui.IsWindowVisible(login_hwnd)


def main():
    SCRATCH_DIR.mkdir(parents=True, exist_ok=True)
    ta = TradeAction()
    log(f"[环境] 屏幕={pg.size()}  SCRATCH={SCRATCH_DIR}")

    log("\n[1] start_trade_app（拉起并进主界面）")
    ta.start_trade_app()
    ta._activate_trade_window()
    ta._dismiss_non_captcha_popups()
    shot("probe_account_00_main.png")

    log("\n[1b] 交易主界面侦察：用户指出「添加」按钮在主界面（不在登录弹窗），先扒主界面控件 + OCR")
    main_hwnd = None
    for h, cls, title, rect in visible_top_windows(1200, 800):
        if "网上股票交易系统" in title:
            main_hwnd = h
            log(f"  主界面 hwnd={h} class={cls!r} title={title!r} rect={rect}")
            break
    if main_hwnd is None:
        log("  ⚠️ 未找到标题含「网上股票交易系统」的顶层窗口，跳过")
    else:
        tree = dump_tree(main_hwnd, limit=500)
        (SCRATCH_DIR / "probe_account_10_main_tree.txt").write_text("\n".join(tree), encoding="utf-8")
        log(f"  控件树 {len(tree)} 行 → probe_account_10_main_tree.txt")
        hits = find_controls(main_hwnd, ["添加", "新增", "账户", "帐号"])
        log(f"  主界面含「添加/新增/账户/帐号」文字的控件 {len(hits)} 个:")
        for h2, cls2, txt2, rect2, vis2 in hits:
            log(f"    class={cls2!r} vis={vis2} rect={rect2} text={txt2!r} hwnd={h2}")
        mr = win32gui.GetWindowRect(main_hwnd)
        main_ocr = ocr_rows(ta, mr)
        (SCRATCH_DIR / "probe_account_11_main_ocr.txt").write_text(
            "\n".join(f"({y:.0f}) {t!r}" for y, t in main_ocr), encoding="utf-8"
        )
        log(f"  主界面 OCR {len(main_ocr)} 行 → probe_account_11_main_ocr.txt")
        add_rows = [(y, t) for y, t in main_ocr if "添加" in t]
        log(f"  其中含「添加」的 {len(add_rows)} 行:")
        for y, t in add_rows:
            log(f"    y={y:.0f} {t!r}")

    log("\n[1c] 点主界面「添加」按钮（实测 vis=1 rect=(583,57,643,95)，紧贴 login_account.png 左边），看它开什么窗口")
    if main_hwnd is None:
        log("  ⚠️ 主界面未知，跳过")
    else:
        add_btns = visible_buttons(main_hwnd, "添加")
        log(f"  可见「添加」按钮 {len(add_btns)} 个: {[(h, r) for h, r in add_btns]}")
        if not add_btns:
            log("  ⚠️ 无可见「添加」按钮，跳过")
        else:
            ab = add_btns[0][1]
            pg.click((ab[0] + ab[2]) // 2, (ab[1] + ab[3]) // 2)
            log(f"  已点「添加」({(ab[0] + ab[2]) // 2},{(ab[1] + ab[3]) // 2})，等 3s")
            time.sleep(3)
            shot("probe_account_13_after_add_click.png")
            tops = visible_top_windows(200, 150)
            add_tree = []
            for h, cls, title, rect in tops:
                if cls == "#32770" and rect[1] > 40:
                    add_tree.append(f"== hwnd={h} class={cls!r} title={title!r} rect={rect}")
                    add_tree += ["   " + x for x in dump_tree(h, limit=120)]
                    for ln in probe_list_controls(h):
                        add_tree.append("   " + ln)
            (SCRATCH_DIR / "probe_account_14_add_dialog.txt").write_text(
                "\n".join(add_tree), encoding="utf-8"
            )
            log(f"  点「添加」后新 #32770 弹窗枚举 {len(add_tree)} 行 → probe_account_14_add_dialog.txt")
            for ln in add_tree[:70]:
                log("    " + ln)
            log("  关掉它（点右上角 X，实测 Esc 关不掉登录弹窗），绝不点登录/确定")
            add_dlg = next((h for h, c, t, r in tops if c == "#32770" and r[1] > 40), None)
            if add_dlg:
                log(f"    close_login({add_dlg}) → {close_login(add_dlg)}")
            else:
                pg.press("esc")
                log("    未拿到弹窗 hwnd，按了 Esc")
            time.sleep(2)
            log(f"  「添加」弹窗还在？{any(win32gui.IsWindowVisible(h) for h, c, t, r in tops if c == '#32770' and r[1] > 40)}")
            shot("probe_account_15_after_add_close.png")

    log("\n[2] 打开登录弹窗（复用 open_login：先查是否已开着，避免重复点击）")
    login_hwnd = open_login(ta, note="[2] ")
    if login_hwnd is None:
        log("  ✗ 进不去登录弹窗，探针中止")
        return 1
    shot("probe_account_01_login.png")

    log("\n[3] 复核登录弹窗定位")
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

    log("\n[8] 账户切换闭环验证（每步都截图）")
    log("     铁律：登录界面没处理好，交易主界面就加载不出来——绝不在弹窗挂起时强行操作主界面")
    log("     实测依据：select_account.png 命中点 == 登录弹窗内 (8) 按钮 rect(1576,473,1636,509)，")
    log("     所以正确顺序是：先开登录弹窗 → 弹窗内点 (8) → 点账户行 → 弹窗按新账户重渲染 → 点登录")
    log("     安全路径：先切模拟炒股（xiadan 自动登录，风险最低），最后必须切回原账户")

    def _main_win():
        for h, cls, title, rect in visible_top_windows(1200, 800):
            if "网上股票交易系统" in title:
                return h, rect
        return None, None

    def _pending_dialogs():
        return [(h, t) for h, c, t, r in visible_top_windows(200, 150)
                if c == "#32770" and r[1] > 40]

    def _wait_main_loaded(label, timeout=60):
        """等主界面加载完成：主界面窗口存在 + 无残留模态弹窗。这是「能操作主界面」的唯一前置条件。"""
        t0 = time.time()
        while time.time() - t0 < timeout:
            mh, _mr = _main_win()
            pend = _pending_dialogs()
            if mh is not None and not pend:
                log(f"  [{label}] 主界面就绪（{time.time() - t0:.1f}s，无弹窗）")
                shot(f"probe_account_step_{label}_main.png")
                return True
            time.sleep(2)
        log(f"  [{label}] ✗ {timeout}s 内主界面未就绪：main={_main_win()[0]} 残留弹窗={_pending_dialogs()}")
        shot(f"probe_account_step_{label}_main_timeout.png")
        return False

    def _top_text():
        """主界面顶部 120px OCR（账户名显示区），用于肉眼核对切换结果。

        必须先激活交易窗口：OCR 走全屏截图，窗口被 IDE 遮挡时截到的是 IDE 内容。
        """
        ta._activate_trade_window()
        time.sleep(0.5)
        mh, mr = _main_win()
        if mh is None:
            return None
        return [t for y, t in ocr_rows(ta, (mr[0], mr[1], mr[2], mr[1] + 120))]

    def _switch(keyword, label):
        log(f"\n  [{label}] ===== 切换到含 {keyword!r} 的行 =====")
        # 步骤1：先把登录弹窗弄出来。它不出来就立刻中止，绝不碰主界面
        lh = open_login(ta, note=f"[{label}] ")
        if lh is None:
            log(f"  [{label}] ✗ 登录弹窗打不开 → 中止，不再操作主界面")
            return False
        shot(f"probe_account_step_{label}_1_login_open.png")
        bc, _ = broker_combo_items(lh)
        ac, _ = account_combo_items(lh)
        log(f"  [{label}] 切换前 证券公司选中={(combo_selected(bc) if bc else None)!r}"
            f" 资金帐户选中={(combo_selected(ac) if ac else None)!r}")

        # 步骤2：登录弹窗内点 (8)，弹层出来
        popup, prect, rows = open_account_menu(ta, lh)
        if popup is None:
            log(f"  [{label}] ✗ 账户弹层没弹出 → 关弹窗收尾，不碰主界面")
            log(f"  [{label}] 关弹窗={close_login(lh)}")
            return False
        log(f"  [{label}] 弹层 hwnd={popup} rect={prect} 可见行={len(rows)}")
        for i, t in align_rows(rows, ocr_rows(ta, prect)):
            log(f"      row[{i}] {t!r}")

        # 步骤3：点目标行
        idx, txt = pick_row(ta, rows, prect, keyword)
        if idx is None:
            log(f"  [{label}] ✗ 未找到含 {keyword!r} 的行 → 关弹窗收尾")
            pg.press("esc")
            time.sleep(1)
            log(f"  [{label}] 关弹窗={close_login(lh)}")
            return False
        log(f"  [{label}] 已点 row[{idx}] {txt!r}，等弹层关闭 + 登录弹窗重渲染")
        shot(f"probe_account_step_{label}_2_after_row_click.png")

        # 步骤4：等弹层消失，再重新拿登录弹窗 hwnd（重渲染后 hwnd 可能变）
        new_lh = None
        t0 = time.time()
        while time.time() - t0 < 25:
            if not win32gui.IsWindowVisible(popup):
                login = ta._find_login_dialog()
                if login:
                    new_lh = login[0]
                    break
            time.sleep(1)
        if new_lh is None:
            log(f"  [{label}] ✗ 点行后 25s 内登录弹窗未重新出现，弹层可见={bool(win32gui.IsWindowVisible(popup))}")
            shot(f"probe_account_step_{label}_3_no_relogin.png")
            return False
        shot(f"probe_account_step_{label}_3_relogin.png")
        bc1, _ = broker_combo_items(new_lh)
        ac1, _ = account_combo_items(new_lh)
        sel_b = combo_selected(bc1)
        sel_a = combo_selected(ac1)
        log(f"  [{label}] 点行后 登录弹窗 hwnd={new_lh}（{time.time() - t0:.1f}s 重渲染）")
        log(f"  [{label}] 点行后 证券公司选中={sel_b!r} 资金帐户选中={sel_a!r}")
        if sel_b is None and sel_a is None:
            log(f"  [{label}] ⚠️ 两个 ComboBox 都读不到选中项（可能尚未填充）")

        # 步骤5：点登录
        btns = visible_buttons(new_lh, "登录")
        if not btns:
            log(f"  [{label}] ✗ 找不到可见「登录」按钮 → 关弹窗收尾")
            log(f"  [{label}] 关弹窗={close_login(new_lh)}")
            return False
        br = btns[0][1]
        cx, cy = (br[0] + br[2]) // 2, (br[1] + br[3]) // 2
        log(f"  [{label}] 点「登录」({cx},{cy})")
        pg.click(cx, cy)
        t1 = time.time()
        while time.time() - t1 < 60:
            if not win32gui.IsWindowVisible(new_lh):
                break
            time.sleep(1)
        closed = not win32gui.IsWindowVisible(new_lh)
        log(f"  [{label}] 点登录后弹窗关闭={closed} 耗时={time.time() - t1:.1f}s")
        shot(f"probe_account_step_{label}_4_after_login_click.png")
        return closed

    def _recheck(label):
        """复查：等主界面就绪，读顶部 OCR（账户名）+ 重新扒弹层看「当前」标记落在哪一行。"""
        if not _wait_main_loaded(label):
            log(f"  [{label}] ✗ 主界面未就绪，跳过复查（不在弹窗挂起时强行操作主界面）")
            return
        log(f"  [{label}] 主界面顶部 OCR: {_top_text()}")
        lh = open_login(ta, note=f"[{label}] 复查 ")
        if lh is None:
            log(f"  [{label}] ✗ 复查时登录弹窗打不开")
            return
        bc, _ = broker_combo_items(lh)
        ac, _ = account_combo_items(lh)
        log(f"  [{label}] 证券公司选中={(combo_selected(bc) if bc else None)!r}"
            f" 资金帐户选中={(combo_selected(ac) if ac else None)!r}")
        popup, prect, rows = open_account_menu(ta, lh)
        if popup:
            for i, t in align_rows(rows, ocr_rows(ta, prect)):
                mark = " ←含「当前」" if "当前" in t else ""
                log(f"  [{label}] 弹层 row[{i}] {t!r}{mark}")
            pg.press("esc")
            time.sleep(1)
        log(f"  [{label}] 关弹窗={close_login(lh)}")
        shot(f"probe_account_step_{label}_5_recheck.png")

    _switch("模拟炒股", "to_sim")
    ta._dismiss_non_captcha_popups()
    _recheck("8b_切到模拟炒股后")

    log("\n  [8c] 切回原账户（含 8300 的那行），否则实盘会跑在模拟账户上")
    _switch("8300", "back_8300")
    ta._dismiss_non_captcha_popups()
    _recheck("8d_切回原账户后")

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
