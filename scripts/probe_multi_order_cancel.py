"""真机探针：多笔委托并存 → 一次全撤 → 资金释放 + 卖出闭环。

上一轮 probe_order_cancel_loop 已证明单笔「买入→委托→全撤」可行，但留下三个未验证点：
  1. 撤单是否**真的释放冻结资金**（上轮读资金时界面停在 F1/F3，read_funds 返回 None，
     没拿到资金级铁证）——本轮每笔下单后都先切回 F4 再读
  2. **多笔委托同时挂起**时「全撤」能否一次撤干净（生产一轮可能有多笔信号）
  3. **卖出路径**是否同样闭环（上轮只测买入）
  4. 买入委托未成交时，持仓是否纹丝不动（非交易时段的物理事实）

设计要点：三笔买入都用生产默认路径 use_ratio_button=True，比例用 1/4 保证三笔都
买得起；每笔下单后立刻读 F3 委托列表核对**实际委托数量**，再切 F4 读资金，
从而顺带验证「已冻结部分资金后，比例按钮是否按剩余可用金额重算」。

安全边界：模拟盘 + 非交易时段（只挂单不成交）+ 下单前要求委托列表为空
（避免误撤人工挂单）。全程每笔都撤，收尾再核对一次委托列表为 0。

用法：.venv\\Scripts\\python.exe -m scripts.probe_multi_order_cancel
"""

import logging
import time

import win32gui

from src.live import gui_automation as ga
from src.live.gui_automation import TradeAction

ACCOUNT = "模拟炒股账户A"
BUY_CASES = ["601398", "002583", "000066"]
BUY_RATIO = "1/4"
SELL_CODE = "000066"
SELL_RATIO = "1/1"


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
        out.append(" | ".join(t for t in texts if t.strip()))

    win32gui.EnumWindows(_cb, None)
    return out


def read_orders(ta):
    raw = ta._read_grid_clipboard(focus_key="{F3}")
    return ta._parse_clipboard_grid(raw)


def goto_f4_and_read(ta):
    """切到 F4 页后读资金（read_funds 必须在 F4 页调用，否则整片标签隐藏返回 None）。"""
    ta._read_grid_clipboard(focus_key="{F4}")
    return ta.read_funds() or {}


def brief(f):
    return {k: f.get(k) for k in ("可用金额", "股票市值", "总资产")}


def click_button(ta, title):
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

        r = w[title].rectangle()
        pg.click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        time.sleep(0.6)
        return True
    except Exception:
        return False


def order_rows(orders, code):
    return [o for o in orders if str(o.get("证券代码", "")).strip() == code]


def main():
    print("=" * 78)
    print("真机探针：多笔委托并存 → 一次全撤 → 资金释放 + 卖出闭环")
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

    print("\n[基线] 持仓 + 资金 + 委托")
    base_pos = ta.read_positions()
    base_pos_map = {p.get("证券代码", "").strip(): p for p in base_pos}
    print("  持仓 %d 行: %s" % (len(base_pos), [
        (c, base_pos_map[c].get("可用余额")) for c in sorted(base_pos_map)]))
    base_funds = brief(goto_f4_and_read(ta))
    print("  资金: %s" % base_funds)
    base_orders = read_orders(ta)
    print("  委托列表行数=%d" % len(base_orders))
    if base_orders:
        print("  ABORT 委托列表非空（可能是人工挂单），为避免误撤立即中止")
        return 2
    print("  OK 委托列表为空")

    print("\n" + "=" * 78)
    print("阶段 A：连续下 %d 笔买入（%s 比例，不撤），验证多笔并存" % (len(BUY_CASES), BUY_RATIO))
    print("=" * 78)

    placed = []
    for i, code in enumerate(BUY_CASES, 1):
        print("\n--- 第 %d 笔：买入 %s %s ---" % (i, code, BUY_RATIO))
        mark = len(cap.lines)
        t0 = time.time()
        ret, err = None, ""
        try:
            ret = ta.place_buy_order(code, ACCOUNT, BUY_RATIO, 100, use_ratio_button=True)
        except Exception as e:  # noqa: BLE001
            err = "%s: %s" % (type(e).__name__, e)
        dt = time.time() - t0
        print("  返回=%s 耗时=%.1fs 异常=%s" % (ret, dt, err or "无"))
        for ln in [x for x in cap.lines[mark:] if "买入" in x][-2:]:
            print("  日志: %s" % ln)

        time.sleep(1.5)
        pops = popup_texts()
        print("  弹窗数=%d %s" % (len(pops), [p[:60] for p in pops[:2]]))

        orders = read_orders(ta)
        mine = order_rows(orders, code)
        print("  委托列表行数=%d  本笔命中=%d" % (len(orders), len(mine)))
        for o in mine:
            print("    委托: 时间=%s 代码=%s 名称=%s 操作=%s 备注=%s 数量=%s 成交=%s 价格=%s" % (
                o.get("委托时间"), o.get("证券代码"), o.get("证券名称"), o.get("操作"),
                o.get("备注"), o.get("委托数量"), o.get("成交数量"), o.get("委托价格")))

        f = brief(goto_f4_and_read(ta))
        print("  资金: %s" % f)
        placed.append({"code": code, "ret": ret, "err": err, "sec": dt,
                       "orders": len(orders), "mine": len(mine),
                       "qty": mine[0].get("委托数量") if mine else None,
                       "px": mine[0].get("委托价格") if mine else None,
                       "funds": f, "popups": pops})

    print("\n" + "=" * 78)
    print("阶段 A 汇总：多笔并存")
    print("=" * 78)
    print("基线资金: %s" % base_funds)
    for r in placed:
        print("  %s 返回=%s 委托数量=%s 委托价=%s 累计委托行数=%d 可用金额=%s" % (
            r["code"], r["ret"], r["qty"], r["px"], r["orders"], r["funds"].get("可用金额")))

    final_orders = read_orders(ta)
    print("\n  撤单前委托列表共 %d 行:" % len(final_orders))
    for o in final_orders:
        print("    %s %s %s 数量=%s 价格=%s 备注=%s" % (
            o.get("委托时间"), o.get("证券代码"), o.get("操作"),
            o.get("委托数量"), o.get("委托价格"), o.get("备注")))

    print("\n[全撤] F3 点「全撤(Z /)」")
    ok = click_button(ta, "全撤(Z /)")
    print("  点击成功=%s" % ok)
    time.sleep(2.5)
    after = read_orders(ta)
    print("  撤单后委托列表行数=%d" % len(after))
    for o in after:
        print("    残留: %s %s %s" % (o.get("委托时间"), o.get("证券代码"), o.get("备注")))
    f_after = brief(goto_f4_and_read(ta))
    print("  撤单后资金: %s" % f_after)
    released = None
    try:
        released = round(float(f_after["可用金额"]) - float(base_funds["可用金额"]), 2)
    except Exception:
        pass
    print("  可用金额相对基线差额=%s（0 表示冻结已全部释放）" % released)

    print("\n" + "=" * 78)
    print("阶段 B：卖出闭环（%s %s）" % (SELL_CODE, SELL_RATIO))
    print("=" * 78)
    avail = base_pos_map.get(SELL_CODE, {}).get("可用余额")
    print("  基线可用余额=%s" % avail)
    mark = len(cap.lines)
    t0 = time.time()
    ret2, err2 = None, ""
    try:
        ret2 = ta.place_sell_order(SELL_CODE, ACCOUNT, SELL_RATIO, 100, use_ratio_button=True)
    except Exception as e:  # noqa: BLE001
        err2 = "%s: %s" % (type(e).__name__, e)
    print("  返回=%s 耗时=%.1fs 异常=%s" % (ret2, time.time() - t0, err2 or "无"))
    for ln in [x for x in cap.lines[mark:] if "卖出" in x][-3:]:
        print("  日志: %s" % ln)
    time.sleep(1.5)
    pops2 = popup_texts()
    print("  弹窗数=%d %s" % (len(pops2), [p[:60] for p in pops2[:2]]))
    orders2 = read_orders(ta)
    mine2 = order_rows(orders2, SELL_CODE)
    print("  委托列表行数=%d  本笔命中=%d" % (len(orders2), len(mine2)))
    for o in mine2:
        print("    委托: 时间=%s 代码=%s 操作=%s 备注=%s 数量=%s 成交=%s 价格=%s" % (
            o.get("委托时间"), o.get("证券代码"), o.get("操作"),
            o.get("备注"), o.get("委托数量"), o.get("成交数量"), o.get("委托价格")))

    print("\n[全撤] 撤掉卖出委托")
    ok2 = click_button(ta, "全撤(Z /)")
    time.sleep(2.5)
    after2 = read_orders(ta)
    print("  点击成功=%s  撤单后委托列表行数=%d" % (ok2, len(after2)))

    print("\n[验证] 撤单后持仓是否纹丝不动")
    post_pos = ta.read_positions()
    post_map = {p.get("证券代码", "").strip(): p for p in post_pos}
    diffs = []
    for c in sorted(set(base_pos_map) | set(post_map)):
        b = base_pos_map.get(c, {}).get("股票余额")
        a = post_map.get(c, {}).get("股票余额")
        if b != a:
            diffs.append((c, b, a))
    print("  持仓行数 基线=%d 撤单后=%d  余额差异=%s" % (
        len(base_pos_map), len(post_map), diffs or "无（完全一致）"))

    print("\n" + "=" * 78)
    print("判定")
    print("=" * 78)
    n_ok = sum(1 for r in placed if r["mine"] > 0)
    print("  三笔买入全部成为委托: %d/%d" % (n_ok, len(placed)))
    print("  撤单前委托列表行数=%d（应=3）" % len(final_orders))
    print("  一次全撤后残留=%d %s" % (len(after), "（⚠️ 需人工处理）" if after else ""))
    print("  可用金额差额=%s %s" % (
        released, "（已全部释放）" if released == 0 else "（⚠️ 与基线不一致）"))
    print("  卖出闭环: 返回=%s 委托命中=%d 撤后残留=%d" % (ret2, len(mine2), len(after2)))
    print("  持仓差异=%s" % (diffs or "无"))
    if after or after2:
        print("  ⚠️ 有委托未撤掉，请立刻人工到 F3 页面确认！")
    print("\n提示：模拟盘 + 非交易时段，委托均未成交且已撤单。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
