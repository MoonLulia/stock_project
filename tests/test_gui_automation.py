"""验证弹窗清理函数的返回值语义与循环上限兜底（纯控制流验证，不碰实盘）。

用 unittest.mock 隔离所有真实 GUI 操作（模板匹配 / 点击 / 截屏 / sleep），
只让控制流和异常处理真实执行——对齐 .trae/rules/gui-automation.md 第 13 节
「压力测试验证手段」。不截屏、不点击、不下单、不启动交易端。

覆盖用例：
  A  屏幕无弹窗                        exit_* 返回 False（调用方继续正常流程）
  B  Begin failed 弹窗 + 模板全命中    exit_* 返回 True + 3 次空白区点击 + 1 次确认
  C  Begin failed 弹窗 + 确认模板未命中 exit_* 仍返回 True（不许误报成"无弹窗"）
  D  Begin failed 弹窗 + 空白区锚点未命中 exit_* 仍返回 True
  E  一键打新弹窗 + 模板全命中          exit_* 返回 True + 1 次点击
  F  一键打新弹窗 + 退出模板未命中      exit_* 仍返回 True
  G  _do_buy_order 弹窗常驻关不掉       在上限内 return False，不无限空转
  H  _do_sell_order 弹窗常驻关不掉      同上
  I  偶发弹窗（首次出现、次轮消失）     不误被上限放弃，正常下单 return True
  J  take_stock_screenshots 弹窗常驻     正常返回，不 RecursionError
  K  take_stock_screenshots 无弹窗       正常走完，两次 save 都被调用
  L  _do_sell_order 点完卖出被拒单       检测到拒单提示 → return False（不许假成功）
"""

import logging
import sys
from unittest.mock import MagicMock, patch

logging.basicConfig(level=logging.WARNING, format="[%(levelname)s] %(message)s")

import pyautogui  # noqa: E402

from src.live import gui_automation as ga  # noqa: E402
from src.live.gui_automation import TradeAction  # noqa: E402

RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + ("   " + detail if detail else ""))


class Abort(BaseException):
    """死循环守卫：BaseException 不会被业务代码的 except Exception 吞掉。"""


def _basename(image_path):
    return str(image_path).replace("\\", "/").rsplit("/", 1)[-1]


class FakeScreen:
    """模拟 locateCenterOnScreen：present 里的文件名返回坐标，其余抛 ImageNotFoundException。

    这正是 pyautogui 0.9.54 + pyscreeze 1.0.1 的真实行为（USE_IMAGE_NOT_FOUND_EXCEPTION
    默认为 True），不是返回 None。
    """

    def __init__(self, present=()):
        self.present = set(present)
        self.lookups = []

    def locate(self, image_path, confidence=0.8, **kwargs):
        name = _basename(image_path)
        self.lookups.append(name)
        if name in self.present:
            return (100, 200)
        raise pyautogui.ImageNotFoundException("not found: " + name)


class ClickLog:
    def __init__(self):
        self.calls = []

    def click(self, *args, **kwargs):
        self.calls.append(args)


class FakeWin:
    def __init__(self):
        self.calls = []

    def click_input(self, *args, **kwargs):
        self.calls.append("click_input")

    def type_keys(self, *args, **kwargs):
        self.calls.append("type_keys")

    def __getitem__(self, key):
        return self


class FakeApp:
    def __init__(self):
        self.win = FakeWin()

    def __getitem__(self, key):
        return self.win


def make_ta():
    """跳过 __init__（那里会初始化真实 GUI 对象），只拿裸实例跑方法逻辑。"""
    return TradeAction.__new__(TradeAction)


def run_popup_helper_cases():
    # ---------- A 无弹窗 ----------
    screen = FakeScreen()
    clicks = ClickLog()
    dismiss = MagicMock()
    ta = make_ta()
    with patch.object(ga.pg, "locateCenterOnScreen", screen.locate), \
            patch.object(ga.pg, "click", clicks.click), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", dismiss):
        r_begin = ta.detect_and_dismiss_begin_failed_popup()
        r_ipo = ta.detect_and_dismiss_ipo_subscription_popup()
    check("A no-popup -> False/False", r_begin is False and r_ipo is False,
          "begin=%r ipo=%r" % (r_begin, r_ipo))
    check("A no-popup -> dismiss not called", dismiss.call_count == 0,
          "dismiss=%d" % dismiss.call_count)

    # ---------- B Begin failed 弹窗 + 模板全命中 ----------
    screen = FakeScreen({"begin_failed.png", "login_account.png", "begin_failed_confirm.png"})
    clicks = ClickLog()
    dismiss = MagicMock()
    ta = make_ta()
    with patch.object(ga.pg, "locateCenterOnScreen", screen.locate), \
            patch.object(ga.pg, "click", clicks.click), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", dismiss):
        r = ta.detect_and_dismiss_begin_failed_popup()
    check("B popup + all templates -> True", r is True, "got=%r" % r)
    check("B 3 whitespace clicks + 1 confirm click", len(clicks.calls) == 4,
          "clicks=%d" % len(clicks.calls))
    check("B dismiss not called when confirm hit", dismiss.call_count == 0,
          "dismiss=%d" % dismiss.call_count)

    # ---------- C Begin failed 弹窗 + 确认模板未命中（核心 bug 场景）----------
    screen = FakeScreen({"begin_failed.png", "login_account.png"})
    clicks = ClickLog()
    dismiss = MagicMock()
    ta = make_ta()
    with patch.object(ga.pg, "locateCenterOnScreen", screen.locate), \
            patch.object(ga.pg, "click", clicks.click), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", dismiss):
        r = ta.detect_and_dismiss_begin_failed_popup()
    check("C confirm-template miss -> True (must not be False)", r is True, "got=%r" % r)
    check("C falls back to widget-level dismiss", dismiss.call_count == 1,
          "dismiss=%d" % dismiss.call_count)

    # ---------- D Begin failed 弹窗 + 空白区锚点未命中 ----------
    screen = FakeScreen({"begin_failed.png", "begin_failed_confirm.png"})
    clicks = ClickLog()
    dismiss = MagicMock()
    ta = make_ta()
    with patch.object(ga.pg, "locateCenterOnScreen", screen.locate), \
            patch.object(ga.pg, "click", clicks.click), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", dismiss):
        r = ta.detect_and_dismiss_begin_failed_popup()
    check("D login-anchor miss -> True (must not be False)", r is True, "got=%r" % r)
    check("D confirm still clicked", len(clicks.calls) == 1,
          "clicks=%d" % len(clicks.calls))

    # ---------- E 一键打新弹窗 + 模板全命中 ----------
    screen = FakeScreen({"ipo_subscription.png", "ipo_subscription_exit.png"})
    clicks = ClickLog()
    dismiss = MagicMock()
    ta = make_ta()
    with patch.object(ga.pg, "locateCenterOnScreen", screen.locate), \
            patch.object(ga.pg, "click", clicks.click), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", dismiss):
        r = ta.detect_and_dismiss_ipo_subscription_popup()
    check("E ipo popup + templates -> True", r is True, "got=%r" % r)
    check("E 1 exit click", len(clicks.calls) == 1, "clicks=%d" % len(clicks.calls))

    # ---------- F 一键打新弹窗 + 退出模板未命中 ----------
    screen = FakeScreen({"ipo_subscription.png"})
    clicks = ClickLog()
    dismiss = MagicMock()
    ta = make_ta()
    with patch.object(ga.pg, "locateCenterOnScreen", screen.locate), \
            patch.object(ga.pg, "click", clicks.click), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", dismiss):
        r = ta.detect_and_dismiss_ipo_subscription_popup()
    check("F ipo-exit-template miss -> True (must not be False)", r is True, "got=%r" % r)
    check("F falls back to widget-level dismiss", dismiss.call_count == 1,
          "dismiss=%d" % dismiss.call_count)


def run_order_loop_cases():
    for fn_name in ("_do_buy_order", "_do_sell_order"):
        # ---------- G/H 弹窗常驻关不掉 ----------
        ta = make_ta()
        state = {"n": 0}

        def stuck_popup(self):
            state["n"] += 1
            if state["n"] > 200:
                raise Abort()
            return True

        def never(self):
            return False

        ok = False
        detail = ""
        with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", stuck_popup), \
                patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", never), \
                patch.object(TradeAction, "_dismiss_non_captcha_popups", MagicMock()), \
                patch.object(TradeAction, "_detect_order_rejected", lambda self, **k: ""), \
                patch.object(ga.time, "sleep", lambda *a, **k: None):
            try:
                r = getattr(ta, fn_name)("600036", "模拟炒股账户A", "1/1", 100, True)
                ok = r is False
                detail = "rounds=%d result=%r" % (state["n"], r)
            except Abort:
                ok = False
                detail = "INFINITE LOOP, rounds>200"
        label = "G" if fn_name == "_do_buy_order" else "H"
        check("%s %s stuck popup -> bounded return False" % (label, fn_name), ok, detail)

        # ---------- I 偶发弹窗：首轮出现、次轮消失 ----------
        ta = make_ta()
        ta.app = FakeApp()
        seq = [True] + [False] * 20

        def transient_popup(self):
            return seq.pop(0) if seq else False

        ok = False
        detail = ""
        with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", transient_popup), \
                patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", never), \
                patch.object(TradeAction, "_dismiss_non_captcha_popups", MagicMock()), \
                patch.object(TradeAction, "_detect_order_rejected", lambda self, **k: ""), \
                patch.object(TradeAction, "_wait_for_price_stable", lambda self, *a, **k: True), \
                patch.object(TradeAction, "_input_stock_code", lambda self, code: True), \
                patch.object(TradeAction, "_confirm_order_quantity_filled", lambda self, rect=None: True), \
                patch.object(ga.time, "sleep", lambda *a, **k: None):
            try:
                r = getattr(ta, fn_name)("600036", "模拟炒股账户A", "1/1", 100, True)
                ok = r is True
                detail = "result=%r order-clicks=%d" % (r, len(ta.app.win.calls))
            except Abort:
                ok = False
                detail = "INFINITE LOOP"
        label = "I" if fn_name == "_do_buy_order" else "I"
        check("%s %s transient popup -> order proceeds True" % (label, fn_name), ok, detail)

    # ---------- L 卖出点完后客户端拒单 ----------
    ta = make_ta()
    ta.app = FakeApp()
    calls = {"n": 0}

    def reject_after_click(self, timeout=4.0, interval=0.25):
        calls["n"] += 1
        return "提交失败|股票余额不足，不允许卖空"

    def never_local(self):
        return False

    ok = False
    detail = ""
    with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", never_local), \
            patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", never_local), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", MagicMock()), \
            patch.object(TradeAction, "_wait_for_price_stable", lambda self, *a, **k: True), \
            patch.object(TradeAction, "_input_stock_code", lambda self, code: True), \
            patch.object(TradeAction, "_detect_order_rejected", reject_after_click), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            r = ta._do_sell_order("600036", "模拟炒股账户A", "1/1", 100, True)
            ok = r is False
            detail = "result=%r reject-check-calls=%d" % (r, calls["n"])
        except Abort:
            ok = False
            detail = "INFINITE LOOP"
    check("L _do_sell_order client reject -> return False", ok, detail)


def run_code_box_cases():
    """代码框输入校验（_input_stock_code）的失败契约。

    真机背景（2027-01-01）：旧实现 win["Edit"].click_input()×3 + win.type_keys() 不能可靠
    聚焦自绘代码框，5 只连测成功率仅 1/5；失败时代码框停在上一只标的、Edit2 价格也是上一只
    的价，_wait_for_price_stable 读到旧价连续两次相同 → 返回 True 假阳性 → 在错误标的上继续
    下单。新实现以「OCR 读回与目标逐字符一致」为唯一判据，不一致就重试，超限抛 RuntimeError。

    M 是最关键的一条：校验始终不通过时，必须一次「买入/卖出」按钮点击都不发生。
    """
    for fn_name in ("_do_buy_order", "_do_sell_order"):
        # ---------- M OCR 始终读回旧标的 → 重试耗尽 → return False，绝不点下单按钮 ----------
        ta = make_ta()
        ta.app = FakeApp()
        ta.trade_window = MagicMock()

        def wrong_code(self, rect, pad=6):
            return "600036"  # 永远读回上一只标的，模拟「输入没生效」

        ok = False
        detail = ""
        with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", lambda self: False), \
                patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", lambda self: False), \
                patch.object(TradeAction, "_dismiss_non_captcha_popups", lambda self: False), \
                patch.object(TradeAction, "_get_code_box_rect", lambda self: (452, 199, 685, 247)), \
                patch.object(TradeAction, "_ocr_stock_code", wrong_code), \
                patch.object(TradeAction, "start_trade_app", MagicMock()), \
                patch.object(TradeAction, "select_account_action", MagicMock(return_value=True)), \
                patch.object(TradeAction, "_wait_for_price_stable", lambda self, *a, **k: True), \
                patch.object(ga.pg, "click", MagicMock()), \
                patch.object(ga.pg, "press", MagicMock()), \
                patch.object(ga.win32gui, "GetForegroundWindow", lambda: 1), \
                patch.object(ga.time, "sleep", lambda *a, **k: None):
            try:
                r = getattr(ta, fn_name)("600519", "模拟炒股账户A", "1/1", 100, True)
                # 每轮只有「连点主窗口 3 次」，校验失败在比例按钮/下单按钮之前抛异常，
                # 故 click_input 总数必须恰为 3×重试上限，多出来就说明点了比例按钮或下单按钮
                clicks = ta.app.win.calls.count("click_input")
                ok = r is False and clicks == 3 * ga.MAX_ORDER_RETRIES
                detail = "result=%r click_input=%d (期望 %d=仅主窗口连点)" % (
                    r, clicks, 3 * ga.MAX_ORDER_RETRIES)
            except Abort:
                ok = False
                detail = "INFINITE LOOP"
        check("M %s code-verify always wrong -> no order click" % fn_name, ok, detail)

    # ---------- N 第 2 次重试才读到正确代码 → 正常下单 return True ----------
    ta = make_ta()
    ta.app = FakeApp()
    ta.trade_window = MagicMock()
    seen = {"n": 0}

    def second_time_right(self, rect, pad=6):
        seen["n"] += 1
        return "600036" if seen["n"] == 1 else "600519"

    ok = False
    detail = ""
    with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", lambda self: False), \
            patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", lambda self: False), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", lambda self: False), \
            patch.object(TradeAction, "_get_code_box_rect", lambda self: (452, 199, 685, 247)), \
            patch.object(TradeAction, "_ocr_stock_code", second_time_right), \
            patch.object(TradeAction, "_wait_for_price_stable", lambda self, *a, **k: True), \
            patch.object(TradeAction, "_confirm_order_quantity_filled", lambda self, rect=None: True), \
            patch.object(ga.pg, "click", MagicMock()), \
            patch.object(ga.pg, "press", MagicMock()), \
            patch.object(ga.win32gui, "GetForegroundWindow", lambda: 1), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            r = ta._do_buy_order("600519", "模拟炒股账户A", "1/1", 100, True)
            ok = r is True and seen["n"] == 2
            detail = "result=%r ocr-calls=%d" % (r, seen["n"])
        except Abort:
            ok = False
            detail = "INFINITE LOOP"
    check("N retry-then-correct -> order proceeds True", ok, detail)

    # ---------- O 代码框 rect 拿不到 → 直接抛 RuntimeError（不允许盲下单）----------
    ta = make_ta()
    ta.trade_window = MagicMock()
    ok = False
    detail = ""
    with patch.object(TradeAction, "_get_code_box_rect", lambda self: None), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            ta._input_stock_code("600519")
            ok = False
            detail = "未抛异常（危险：会在未知标的上继续下单）"
        except RuntimeError as e:
            ok = True
            detail = str(e)[:40]
    check("O code-box rect missing -> RuntimeError", ok, detail)


def run_screenshot_cases():
    # ---------- J 弹窗常驻关不掉（原实现会无限递归）----------
    ta = make_ta()
    ta.app = FakeApp()
    state = {"n": 0}

    def stuck_popup(self):
        state["n"] += 1
        if state["n"] > 200:
            raise Abort()
        return True

    def never(self):
        return False

    ok = False
    detail = ""
    with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", stuck_popup), \
            patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", never), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            ta.take_stock_screenshots()
            ok = True
            detail = "returned, rounds=%d" % state["n"]
        except Abort:
            ok = False
            detail = "INFINITE RECURSION/LOOP, rounds>200"
        except RecursionError:
            ok = False
            detail = "RecursionError"
    check("J take_stock_screenshots stuck popup -> returns without RecursionError", ok, detail)

    # ---------- K 无弹窗正常走完 ----------
    ta = make_ta()
    ta.app = FakeApp()
    screen = FakeScreen({"today_trade_log_button.png"})
    img = MagicMock()
    dismiss = MagicMock()
    with patch.object(ga.pg, "locateCenterOnScreen", screen.locate), \
            patch.object(ga.pg, "click", ClickLog().click), \
            patch.object(ga.pg, "screenshot", lambda **kw: img), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", dismiss), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            ta.take_stock_screenshots()
            ok = img.save.call_count == 2
            detail = "saves=%d" % img.save.call_count
        except Exception as e:  # noqa: BLE001
            ok = False
            detail = "%s: %s" % (type(e).__name__, e)
    check("K take_stock_screenshots happy path -> 2 saves", ok, detail)


def run_buy_guard_cases():
    """买入侧两道新增防线的失败契约（2027-01-01 真机实测两个假成功形态）。

    真机背景：
    - 卖出侧点完「卖出」会调 _detect_order_rejected，买入侧此前**直接 return True**。
      实测 600519 固定买 100 股（需 15.68 万、可用仅 1 万）→ 客户端 5.8s 后弹
      「提示提交失败：柜台：可用余额不够。还差:146713.2」，检测器能识别，
      但买入路径没调它 → place_buy_order 返回 True = 假成功。
    - 比例按钮算出 0 股（买不起 1 手）时数量框为空，点「买入」客户端**静默无反应、
      连弹窗都不弹**，_detect_order_rejected 完全失效，唯一能发现异常的途径是数量框本身。

    P 拒单必须判失败；Q 数量框读不出正整数时必须一次「买入」都不点；S/T 是 fail-open 契约。
    """
    # ---------- P 买入点完后客户端拒单 → return False ----------
    ta = make_ta()
    ta.app = FakeApp()
    calls = {"n": 0}

    def reject_after_click(self, timeout=8.0, interval=0.3):
        calls["n"] += 1
        return "提示提交失败：柜台：可用余额不够。还差:146713.2"

    ok = False
    detail = ""
    with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", lambda self: False), \
            patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", lambda self: False), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", lambda self: False), \
            patch.object(TradeAction, "_input_stock_code", lambda self, code: True), \
            patch.object(TradeAction, "_wait_for_price_stable", lambda self, *a, **k: True), \
            patch.object(TradeAction, "_confirm_order_quantity_filled", lambda self, rect=None: True), \
            patch.object(TradeAction, "_detect_order_rejected", reject_after_click), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            r = ta._do_buy_order("600519", "模拟炒股账户A", "1/1", 100, False)
            ok = r is False and calls["n"] == 1
            detail = "result=%r reject-check-calls=%d" % (r, calls["n"])
        except Abort:
            ok = False
            detail = "INFINITE LOOP"
    check("P _do_buy_order client reject -> return False", ok, detail)

    # ---------- Q 数量框始终读不到正整数 → return False，绝不点「买入」 ----------
    ta = make_ta()
    ta.app = FakeApp()
    ok = False
    detail = ""
    with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", lambda self: False), \
            patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", lambda self: False), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", lambda self: False), \
            patch.object(TradeAction, "_input_stock_code", lambda self, code: True), \
            patch.object(TradeAction, "_wait_for_price_stable", lambda self, *a, **k: True), \
            patch.object(TradeAction, "_get_edit3_rect", lambda self: (452, 478, 654, 526)), \
            patch.object(TradeAction, "_ocr_order_quantity", lambda self, rect, pad=6: None), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            r = ta._do_buy_order("600519", "模拟炒股账户A", "1/1", 100, True)
            clicks = ta.app.win.calls.count("click_input")
            # 主窗口连点 3 次 + 比例按钮 3 次 = 6；若点了「买入」会多 3 次
            ok = r is False and clicks == 6
            detail = "result=%r click_input=%d (期望 6=主窗口3+比例按钮3，不含买入)" % (r, clicks)
        except Abort:
            ok = False
            detail = "INFINITE LOOP"
    check("Q quantity-box empty -> return False, no buy click", ok, detail)

    # ---------- R 数量框读到正整数 → 正常下单 return True ----------
    ta = make_ta()
    ta.app = FakeApp()
    seen = {"n": 0}

    def qty_second_round(self, rect, pad=6):
        seen["n"] += 1
        return None if seen["n"] == 1 else 200

    ok = False
    detail = ""
    with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", lambda self: False), \
            patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", lambda self: False), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", lambda self: False), \
            patch.object(TradeAction, "_input_stock_code", lambda self, code: True), \
            patch.object(TradeAction, "_wait_for_price_stable", lambda self, *a, **k: True), \
            patch.object(TradeAction, "_get_edit3_rect", lambda self: (452, 478, 654, 526)), \
            patch.object(TradeAction, "_ocr_order_quantity", qty_second_round), \
            patch.object(TradeAction, "_detect_order_rejected", lambda self, **k: ""), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            r = ta._do_buy_order("600036", "模拟炒股账户A", "1/1", 100, True)
            ok = r is True and seen["n"] == 2
            detail = "result=%r qty-ocr-calls=%d" % (r, seen["n"])
        except Abort:
            ok = False
            detail = "INFINITE LOOP"
    check("R quantity-box filled on 2nd round -> order proceeds True", ok, detail)

    # ---------- S 数量框 rect 拿不到 → fail-open 放行（不因定位失败阻断交易）----------
    ta = make_ta()
    with patch.object(TradeAction, "_get_edit3_rect", lambda self: None):
        r = ta._confirm_order_quantity_filled()
    check("S edit3 rect missing -> fail-open True", r is True, "got=%r" % r)

    # ---------- T OCR 引擎抛异常 → fail-open 放行 ----------
    ta = make_ta()

    def broken_engine(self):
        raise ImportError("rapidocr_onnxruntime 未安装")

    with patch.object(TradeAction, "_get_ocr_engine", broken_engine), \
            patch.object(TradeAction, "_get_edit3_rect", lambda self: (452, 478, 654, 526)):
        r = ta._confirm_order_quantity_filled()
    check("T ocr engine broken -> fail-open True", r is True, "got=%r" % r)

    # ---------- U 卖出点完后客户端拒单 → return False ----------
    # 2027-01-01 真机实测「提交失败：股票余额不足，不允许卖空」在点完卖出约 4.2s 才弹。
    ta = make_ta()
    ta.app = FakeApp()
    calls = {"n": 0}

    def reject_sell(self, timeout=8.0, interval=0.3):
        calls["n"] += 1
        return "提示提交失败：股票余额不足，不允许卖空。"

    ok = False
    detail = ""
    with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", lambda self: False), \
            patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", lambda self: False), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", lambda self: False), \
            patch.object(TradeAction, "_input_stock_code", lambda self, code: True), \
            patch.object(TradeAction, "_wait_for_price_stable", lambda self, *a, **k: True), \
            patch.object(TradeAction, "_confirm_order_quantity_filled", lambda self, rect=None: True), \
            patch.object(TradeAction, "_detect_order_rejected", reject_sell), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            r = ta._do_sell_order("600519", "模拟炒股账户A", "1/1", 100, True)
            ok = r is False and calls["n"] == 1
            detail = "result=%r reject-check-calls=%d" % (r, calls["n"])
        except Abort:
            ok = False
            detail = "INFINITE LOOP"
    check("U _do_sell_order client reject -> return False", ok, detail)

    # ---------- V 卖出数量框为空（可卖 0 股）→ return False，绝不点「卖出」 ----------
    # 真机实测（probe_sell_zero_ratio.py）：比例按钮在可卖 0 股时不填数量、点卖出静默无弹窗，
    # 修复前 place_sell_order 返回 True 但委托列表 0 行 = 与买入侧同构的假成功。
    ta = make_ta()
    ta.app = FakeApp()
    ok = False
    detail = ""
    with patch.object(TradeAction, "detect_and_dismiss_begin_failed_popup", lambda self: False), \
            patch.object(TradeAction, "detect_and_dismiss_ipo_subscription_popup", lambda self: False), \
            patch.object(TradeAction, "_dismiss_non_captcha_popups", lambda self: False), \
            patch.object(TradeAction, "_input_stock_code", lambda self, code: True), \
            patch.object(TradeAction, "_wait_for_price_stable", lambda self, *a, **k: True), \
            patch.object(TradeAction, "_get_edit3_rect", lambda self: (452, 478, 654, 526)), \
            patch.object(TradeAction, "_ocr_order_quantity", lambda self, rect, pad=6: None), \
            patch.object(ga.time, "sleep", lambda *a, **k: None):
        try:
            r = ta._do_sell_order("600519", "模拟炒股账户A", "1/1", 100, True)
            clicks = ta.app.win.calls.count("click_input")
            ok = r is False and clicks == 6
            detail = "result=%r click_input=%d (期望 6=主窗口3+比例按钮3，不含卖出)" % (r, clicks)
        except Abort:
            ok = False
            detail = "INFINITE LOOP"
    check("V sell quantity-box empty -> return False, no sell click", ok, detail)


def run_read_cases():
    # ---------- W read_orders 走 F3 撤单页并解析出委托状态列 ----------
    # 真实 F3 剪贴板格式（实测采集，见 rules A.6）：13 个表头字段，行尾多一个制表符。
    raw = (
        "委托时间\t证券代码\t证券名称\t操作\t备注\t委托数量\t成交数量\t委托价格"
        "\t成交均价\t撤消数量\t合同编号\t交易市场\t\n"
        "10:00:00\t600036\t招商银行\t买入\t全部成交\t200\t200\t44.860"
        "\t44.860\t0\t123456\t上海\t\n"
    )
    seen = {}

    def fake_read(self, focus_key=None, click_button=None):
        seen["focus_key"] = focus_key
        seen["click_button"] = click_button
        return raw

    ta = make_ta()
    with patch.object(TradeAction, "_read_grid_clipboard", fake_read):
        rows = ta.read_orders()
    row = rows[0] if rows else {}
    ok = (
        len(rows) == 1
        and seen.get("focus_key") == "{F3}"
        and seen.get("click_button") is None
        and row.get("备注") == "全部成交"
        and row.get("委托数量") == "200"
        and row.get("成交数量") == "200"
        and row.get("撤消数量") == "0"
        and row.get("合同编号") == "123456"
    )
    detail = "rows=%d focus_key=%r 备注=%r 委托=%r 成交=%r 撤消=%r" % (
        len(rows), seen.get("focus_key"), row.get("备注"), row.get("委托数量"),
        row.get("成交数量"), row.get("撤消数量"))
    check("W read_orders uses F3 and parses 备注/委托数量/成交数量/撤消数量", ok, detail)

    # ---------- X read_orders 空剪贴板 → 返回空列表（无委托是正常态，不是异常） ----------
    ta = make_ta()
    with patch.object(TradeAction, "_read_grid_clipboard", lambda self, **k: ""):
        rows = ta.read_orders()
    check("X read_orders empty clipboard -> []", rows == [], "rows=%r" % (rows,))


def _run_all():
    """跑全部用例组，返回失败用例名列表。

    每次都清空 RESULTS：pytest 同一进程内可能多次调用本函数，残留结果会把
    上一次的 PASS/FAIL 带进这一次的判定。
    """
    RESULTS.clear()
    run_popup_helper_cases()
    run_order_loop_cases()
    run_code_box_cases()
    run_buy_guard_cases()
    run_screenshot_cases()
    run_read_cases()
    return [n for n, ok, _ in RESULTS if not ok]


def test_gui_automation_contract():
    """pytest 入口：GUI 自动化控制流契约全量回归（不碰真实屏幕 / 不点击 / 不下单）。"""
    failed = _run_all()
    assert not failed, "失败用例: " + ", ".join(failed)


def main():
    failed = _run_all()

    print("")
    print("-" * 70)
    print("TOTAL %d, PASS %d, FAIL %d" % (len(RESULTS), len(RESULTS) - len(failed), len(failed)))
    if failed:
        for n in failed:
            print("  FAILED: " + n)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
