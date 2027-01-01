"""真机探针：买入 → 产生委托 → 撤单 → 再买入 的完整闭环（多笔连测的真实做法）。

背景：非交易时段下单只会变成委托、不会成交，所以「下单 → 撤单 → 再下单」
可以在模拟盘上反复跑，物理上不产生任何成交。这条闭环是「一个轮次里有多笔
买入/卖出」时真正的操作形态，此前从未实测过。

要回答（全部是真机事实，不靠纸面推断）：
  1. 非交易时段点「买入」后，客户端是接受成委托，还是直接拒单
  2. 买入路径有没有拒单检测 —— _do_buy_order 点完「买入」**直接 return True**，
     与卖出侧有 _detect_order_rejected 不对称。若被拒，程序会静默假成功
  3. 委托是否真的出现在 F3 撤单页的委托列表里（读回方式是否可用）
  4. 撤单是否成功、冻结资金是否释放（资金层面铁证，不只看列表文字）
  5. 撤单后再下第二笔，是否受第一笔残留影响

安全边界：模拟炒股账户A（无真钱）+ 非交易时段（不成交）+ 下单前要求委托列表为空
（避免误撤人工挂单，若基线非空立即中止）。

用法：.venv\\Scripts\\python.exe -m scripts.probe_order_cancel_loop
"""

import logging
import time

import win32gui

from src.live import gui_automation as ga
from src.live.gui_automation import TradeAction

ACCOUNT = "模拟炒股账户A"
CASES = ["600036", "601398"]
RATIO = "1/1"


class LogCapture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.INFO)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:
            pass


def popup_texts():
    """枚举当前可见的非验证码 #32770 弹窗，返回其子控件文字列表。"""
    out = []

    def _cb(hwnd, _):
        if not win32gui.IsWindowVisible(hwnd):
            return
        if win32gui.GetClassName(hwnd) != "#32770":
            return
        try:
            rect = win32gui.GetWindowRect(hwnd)
        except Exception:
            return
        w, h = rect[2] - rect[0], rect[3] - rect[1]
        if not (200 < w < 1400 and 100 < h < 800):
            return
        kids = []
        try:
            win32gui.EnumChildWindows(hwnd, lambda c, _: kids.append(c), None)
        except Exception:
            return
        texts = [win32gui.GetWindowText(c) or "" for c in kids]
        if any("验证码" in t for t in texts):
            return
        joined = " | ".join(t for t in texts if t.strip())
        out.append(joined)

    win32gui.EnumWindows(_cb, None)
    return out


def read_orders(ta):
    """读 F3 撤单页委托列表（剪贴板网格）。"""
    raw = ta._read_grid_clipboard(focus_key="{F3}")
    return ta._parse_clipboard_grid(raw)


def click_button(ta, title):
    """点按钮：优先 pywinauto 按 title，失败降级为 pg 点控件矩形中心。"""
    w = ta.app["网上股票交易系统5.0"]
    for _ in range(3):
        try:
            w[title].click_input()
            time.sleep(0.6)
            return True
        except Exception:
            continue
    try:
        import pyautogui as pg

        ctrl = w[title]
        r = ctrl.rectangle()
        pg.click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        time.sleep(0.6)
        return True
    except Exception:
        return False


def funds_brief(ta):
    f = ta.read_funds() or {}
    return {k: f.get(k) for k in ("可用金额", "冻结金额", "股票市值", "总资产")}


def main():
    print("=" * 78)
    print("真机探针：买入 → 委托 → 撤单 → 再买入 闭环")
    print("账户 %s（模拟盘）  非交易时段：只挂委托、不成交" % ACCOUNT)
    print("=" * 78)

    cap = LogCapture()
    ga.logger.addHandler(cap)
    ga.logger.setLevel(logging.INFO)

    ta = TradeAction()
    print("\n[准备] 启动交易端 + 选账户")
    ta.start_trade_app()
    if not ta.select_account_action(ACCOUNT):
        print("  FAIL 选账户失败，中止")
        return 1
    ta._dismiss_non_captcha_popups()
    time.sleep(1)

    print("\n[基线] 资金 / 持仓 / 委托列表")
    base_funds = funds_brief(ta)
    print("  资金: %s" % base_funds)
    base_orders = read_orders(ta)
    print("  委托列表行数=%d" % len(base_orders))
    for o in base_orders[:5]:
        print("    %s" % {k: v for k, v in list(o.items())[:6]})
    if base_orders:
        print("  ABORT 委托列表非空（可能是人工挂单），为避免误撤立即中止")
        return 2
    print("  OK 委托列表为空，后续「全撤」只会撤掉本探针下的单")

    results = []
    for i, code in enumerate(CASES, 1):
        print("\n" + "=" * 78)
        print("第 %d/%d 笔：买入 %s %s" % (i, len(CASES), code, RATIO))
        print("=" * 78)

        mark = len(cap.lines)
        t0 = time.time()
        ret = None
        err = ""
        try:
            ret = ta.place_buy_order(code, ACCOUNT, RATIO, 100, use_ratio_button=True)
        except Exception as e:  # noqa: BLE001
            err = "%s: %s" % (type(e).__name__, e)
        dt = time.time() - t0
        print("  place_buy_order 返回=%s 耗时=%.1fs 异常=%s" % (ret, dt, err or "无"))

        new_lines = cap.lines[mark:]
        buy_logs = [ln for ln in new_lines if "买入" in ln and ("校验" in ln or "拒绝" in ln)]
        for ln in buy_logs[-3:]:
            print("  日志: %s" % ln)

        time.sleep(2)
        pops = popup_texts()
        print("  点完买入后的弹窗数=%d" % len(pops))
        for p in pops[:3]:
            print("    弹窗: %s" % p[:100])

        print("\n  [读回] F3 委托列表")
        orders = read_orders(ta)
        print("  委托列表行数=%d" % len(orders))
        mine = [o for o in orders if str(o.get("证券代码", "")).strip() == code]
        for o in orders[:5]:
            print("    %s" % {k: v for k, v in list(o.items())[:8]})
        print("  本笔命中行数=%d" % len(mine))

        print("\n  [读回] 资金")
        f1 = funds_brief(ta)
        print("  资金: %s" % f1)

        print("\n  [撤单] F3 点「全撤」")
        ok_click = click_button(ta, "全撤(Z /)")
        print("  点击成功=%s" % ok_click)
        time.sleep(2)
        pops_after = popup_texts()
        print("  撤单后弹窗数=%d" % len(pops_after))
        for p in pops_after[:3]:
            print("    弹窗: %s" % p[:100])

        print("\n  [验证] 撤单后委托列表 + 资金")
        orders2 = read_orders(ta)
        still = [o for o in orders2 if str(o.get("证券代码", "")).strip() == code]
        print("  委托列表行数=%d  本笔仍存在行数=%d" % (len(orders2), len(still)))
        for o in orders2[:5]:
            print("    %s" % {k: v for k, v in list(o.items())[:8]})
        f2 = funds_brief(ta)
        print("  资金: %s" % f2)

        results.append({
            "code": code, "ret": ret, "sec": dt, "err": err,
            "popups": pops, "orders": len(orders), "mine": len(mine),
            "funds_after_buy": f1, "funds_after_cancel": f2,
            "still_after_cancel": len(still), "cancel_click": ok_click,
        })

    print("\n" + "=" * 78)
    print("汇总")
    print("=" * 78)
    print("基线资金: %s" % base_funds)
    for r in results:
        print("\n%s:" % r["code"])
        print("  返回=%s 耗时=%.1fs 异常=%s" % (r["ret"], r["sec"], r["err"] or "无"))
        print("  下单后弹窗=%d  委托列表行数=%d  本笔命中=%d" % (
            len(r["popups"]), r["orders"], r["mine"]))
        print("  买入后资金=%s" % r["funds_after_buy"])
        print("  撤单后资金=%s" % r["funds_after_cancel"])
        print("  撤单后本笔仍存在=%d" % r["still_after_cancel"])

    print("\n" + "=" * 78)
    print("判定")
    print("=" * 78)
    n_ret_true = sum(1 for r in results if r["ret"] is True)
    n_orders = sum(1 for r in results if r["mine"] > 0)
    n_left = sum(1 for r in results if r["still_after_cancel"] > 0)
    print("  place_buy_order 返回 True: %d/%d" % (n_ret_true, len(results)))
    print("  委托确实出现在列表: %d/%d" % (n_orders, len(results)))
    print("  撤单后仍有残留委托: %d/%d %s" % (
        n_left, len(results), "（⚠️ 需人工处理）" if n_left else ""))
    if n_left:
        print("  ⚠️ 有委托未撤掉，请立刻人工到 F3 页面确认！")

    print("\n收尾弹窗数=%d" % len(popup_texts()))
    print("提示：模拟盘 + 非交易时段，委托未成交，且已撤单。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
