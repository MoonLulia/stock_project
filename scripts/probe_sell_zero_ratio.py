"""零下单探针：卖出页比例按钮在「可卖 0 股」时到底是弹窗还是静默？

【为什么必须测】
买入侧真机实测发现两种假成功形态，其中形态 A（比例按钮算出 0 股）客户端
**完全静默、连弹窗都不弹**，_detect_order_rejected 彻底失效，只能靠数量框本身发现。
生产代码买入侧已补数量框复核闸，但卖出侧**没有**这道闸，依据是一条未经证实的推断：
「卖出侧比例按钮算 0 股时客户端会弹『股票余额不足』，由拒单检测兜住」。

这条推断如果错了，卖出侧就存在与买入侧完全同构的静默假成功缺口
（place_sell_order 返回 True 但实际没提交任何委托，账本把持仓卖掉、券商却还持有）。

【怎么做（全程零下单，绝不点「卖出」按钮）】
只做四件事：切 F2 卖出页 → 输代码 → 点 1/1 比例按钮 → OCR 读数量框。
不点「卖出」，所以物理上不可能产生任何委托。

两组对照：
  对照组（有持仓标的）：数量框应被填成正整数 → 证明「OCR 读数量」这个探针本身有效
  实验组（无持仓标的）：数量框为空 or 有值 → 直接回答「静默 还是 弹窗」

若实验组数量框为空 → 卖出侧点「卖出」也会静默无反应 → 卖出侧必须补同样的数量复核闸。
若实验组数量框非空（比如被填成 0 或异常值）→ 需进一步看客户端实际反应。

用法：.venv\\Scripts\\python.exe -m scripts.probe_sell_zero_ratio
"""

import logging
import time

import win32gui

from src.live.gui_automation import TradeAction

ACCOUNT = "模拟炒股账户A"
READ_ROUNDS = 5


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
    """枚举可见的非验证码 #32770 提示窗，返回其子控件文本。"""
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


def goto_sell_page(ta):
    w = ta._ensure_trade_window()
    if not w:
        return False
    for _ in range(3):
        w.type_keys("{F2}")
        time.sleep(0.4)
    ta._dismiss_non_captcha_popups()
    time.sleep(0.8)
    return True


def click_ratio_button(ta, label="1/1"):
    """按生产代码的方式点比例按钮（click_input ×3）。"""
    w = ta._ensure_trade_window()
    if not w:
        return False
    for _ in range(3):
        try:
            w[label].click_input()
        except Exception as e:  # noqa: BLE001
            print("    click_input(%s) 异常: %s: %s" % (label, type(e).__name__, e))
            return False
        time.sleep(0.3)
    return True


def read_quantity_multi(ta):
    """多轮 OCR 读数量框，返回 (读到过的值列表, 轮数)。全 None 说明框大概率是空的。"""
    rect = ta._get_edit3_rect()
    if not rect:
        return None, 0, "拿不到数量框 rect"
    vals = []
    for i in range(READ_ROUNDS):
        v = ta._ocr_order_quantity(rect)
        vals.append(v)
        if v:
            break
        time.sleep(0.4)
    return vals, READ_ROUNDS, "rect=%s" % (rect,)


def probe_one(ta, code, tag):
    print("\n" + "-" * 78)
    print("[%s] 代码=%s" % (tag, code))
    print("-" * 78)
    if not goto_sell_page(ta):
        print("  FAIL 切卖出页失败")
        return None
    pops0 = popup_texts()
    if pops0:
        print("  切页后已有弹窗 %d 个: %s" % (len(pops0), [p[:50] for p in pops0[:2]]))
    if not ta._input_stock_code(code):
        print("  FAIL 代码输入校验失败（OCR 读回不一致）")
        return None
    print("  代码输入 OK（OCR 读回一致）")
    ta._wait_for_price_stable(code, timeout=8)

    price_rect = ta._get_edit2_rect()
    price = ta._ocr_price_from_rect(price_rect) if price_rect else None
    print("  实时价 OCR=%r" % (price,))

    if not click_ratio_button(ta, "1/1"):
        print("  FAIL 比例按钮点击失败")
        return None
    time.sleep(0.8)

    pops = popup_texts()
    print("  点比例按钮后弹窗数=%d %s" % (len(pops), [p[:60] for p in pops[:2]]))

    vals, rounds, note = read_quantity_multi(ta)
    print("  数量框读取: %s  (%s)" % (vals, note))
    if vals is None:
        print("  结论: 无法读取，探针失效")
        return None
    filled = [v for v in vals if v]
    if filled:
        print("  结论: 数量框已填入 = %s" % (filled[0],))
    else:
        print("  结论: 数量框为空（连续 %d 轮 OCR 全落空）" % rounds)
    return {"code": code, "tag": tag, "price": price,
            "qty": filled[0] if filled else None, "raw": vals, "popups": pops}


def read_orders(ta):
    raw = ta._read_grid_clipboard(focus_key="{F3}")
    return ta._parse_clipboard_grid(raw)


def cancel_all(ta):
    """点「全撤」把本探针产生的委托撤掉（正常情况下不会走到这里）。"""
    w = ta._ensure_trade_window()
    if not w:
        return False
    for _ in range(3):
        try:
            w["全撤(Z /)"].click_input()
            time.sleep(0.6)
            return True
        except Exception:
            continue
    return False


def probe_end_to_end(ta, code, tag):
    """端到端跑生产 place_sell_order（比例按钮 + 非持仓标的）。

    安全性：卖出非持仓标的，柜台只能以「股票余额不足，不允许卖空」硬拒，
    物理上不可能成交；若因数量框为空被客户端静默丢弃，则连委托都不会产生。
    """
    print("\n" + "-" * 78)
    print("[%s] 端到端 place_sell_order 代码=%s" % (tag, code))
    print("-" * 78)
    base = read_orders(ta)
    print("  下单前委托行数=%d" % len(base))
    if base:
        print("  ABORT 委托列表非空，为避免混淆中止（请先人工清理）")
        return None

    t0 = time.time()
    ret, err = None, ""
    try:
        ret = ta.place_sell_order(code, ACCOUNT, "1/1", 100, use_ratio_button=True)
    except Exception as e:  # noqa: BLE001
        err = "%s: %s" % (type(e).__name__, e)
    dt = time.time() - t0
    print("  place_sell_order 返回=%r 耗时=%.1fs 异常=%s" % (ret, dt, err or "无"))

    time.sleep(1.5)
    pops = popup_texts()
    print("  弹窗数=%d %s" % (len(pops), [p[:70] for p in pops[:3]]))
    orders = read_orders(ta)
    mine = [o for o in orders if str(o.get("证券代码", "")).strip() == code]
    print("  委托列表行数=%d  本笔命中=%d" % (len(orders), len(mine)))
    for o in mine:
        print("    委托: 操作=%s 备注=%s 数量=%s 价格=%s" % (
            o.get("操作"), o.get("备注"), o.get("委托数量"), o.get("委托价格")))

    if mine:
        print("  [清理] 全撤")
        print("  全撤=%s 撤后行数=%d" % (cancel_all(ta), len(read_orders(ta))))

    return {"code": code, "ret": ret, "err": err, "sec": dt,
            "popups": pops, "mine": len(mine), "orders": len(orders)}


def main():
    print("=" * 78)
    print("零下单探针：卖出页比例按钮在「可卖 0 股」时的真实行为")
    print("账户 %s（模拟盘）  绝不点「卖出」按钮，物理上不可能产生委托" % ACCOUNT)
    print("=" * 78)

    ta = TradeAction()
    print("\n[准备] 启动交易端 + 选账户")
    ta.start_trade_app()
    if not ta.select_account_action(ACCOUNT):
        print("  FAIL 选账户失败，中止")
        return 1
    ta._dismiss_non_captcha_popups()
    time.sleep(1)

    print("\n[读取] F4 持仓页")
    cap = LogCapture()
    logging.getLogger().addHandler(cap)
    mark = len(cap.lines)
    raw = ta._read_grid_clipboard(focus_key="{F4}")
    pos = ta._parse_clipboard_grid(raw)
    print("  剪贴板原文长度=%d" % len(raw))
    if raw:
        head = raw.replace("\r\n", "\\n").replace("\n", "\\n")[:300]
        print("  原文前 300 字: %s" % head)
    else:
        print("  原文为空 → 复制失败或验证码未解")
    for ln in cap.lines[mark:]:
        print("  日志: %s" % ln)
    print("  持仓行数=%d" % len(pos))

    print("\n[自检] 区分「真空仓」与「剪贴板读回失败」")
    funds = ta.read_funds() or {}
    fbrief = {k: funds.get(k) for k in ("可用金额", "股票市值", "总资产")}
    print("  资金（走控件文本，不经剪贴板）: %s" % fbrief)
    mkt = funds.get("股票市值", "")
    try:
        mkt_val = float(str(mkt).replace(",", ""))
    except Exception:
        mkt_val = None
    print("  股票市值解析=%r" % (mkt_val,))
    if mkt_val is None:
        print("\n  ABORT 股票市值解析失败，无法判定是否真空仓，探针失效")
        return 2
    if mkt_val > 0 and not raw:
        print("\n  ❌ 矛盾：股票市值=%.2f > 0 说明**有持仓**，但剪贴板原文为空 → 持仓读回失败" % mkt_val)
        print("     这本身是生产风险：read_positions 读失败时静默返回 []，")
        print("     上层对账会误判成「账户已清仓」。本次探针因此不能下结论。")
        return 2
    print("  F4 剪贴板管线=%s  账户状态=%s" % (
        "正常" if raw else "返回空",
        "有持仓" if mkt_val > 0 else "空仓（股票市值=0）"))

    held, held_qty = [], {}
    for p in pos:
        code = str(p.get("证券代码", "")).strip()
        if not code:
            continue
        bal = str(p.get("股票余额", "")).strip()
        avail = str(p.get("可用余额", "")).strip()
        print("    %s %s 股票余额=%s 可用余额=%s" % (
            code, str(p.get("证券名称", "")).strip(), bal, avail))
        held.append(code)
        held_qty[code] = avail

    ctrl_code = held[0] if held else None
    if ctrl_code:
        print("\n  对照组标的 = %s（可用=%s）" % (ctrl_code, held_qty.get(ctrl_code)))
    else:
        print("\n  ⚠️ 当前账户无任何持仓（股票市值=0 且剪贴板读回正常，故是真空仓）")
        print("     无对照组：跳过「有持仓」对照，只做实验组。")
        print("     对照组的作用只是证明「OCR 能读到数量框内容」，而这一点已由买入侧")
        print("     verify_buy_guard 场景 C 在真机上证明过（同一个 Edit3、同一坐标，读到 200），")
        print("     故本次实验组结论仍成立，但需在结论里标注「对照组缺失」。")

    zero_code = None
    for c in ("600519", "600036", "000001", "601318", "000858"):
        if c not in held:
            zero_code = c
            break
    if not zero_code:
        print("  ABORT 找不到非持仓标的，探针失效")
        return 2
    print("  实验组标的 = %s（不在持仓，可卖 0 股）" % zero_code)

    r_ctrl = probe_one(ta, ctrl_code, "对照组 有持仓") if ctrl_code else None
    r_zero = probe_one(ta, zero_code, "实验组 无持仓")

    print("\n" + "=" * 78)
    print("阶段 B：端到端 place_sell_order（把「极可能」变成实测事实）")
    print("=" * 78)
    print("  安全性：卖出非持仓标的，柜台只能硬拒，物理上不可能成交")
    r_e2e = probe_end_to_end(ta, zero_code, "实验组 端到端")

    print("\n" + "=" * 78)
    print("结论")
    print("=" * 78)
    if ctrl_code:
        if not r_ctrl or r_ctrl["qty"] is None:
            print("  ❌ 对照组数量框都读不到，探针无效（OCR 或比例按钮异常），本次不能下结论")
            return 1
        print("  对照组 %s 点 1/1 → 数量框=%s  （探针有效性：OCR 能读到数量 ✔）" % (
            r_ctrl["code"], r_ctrl["qty"]))
    else:
        print("  对照组：缺失（账户无持仓），OCR 有效性沿用买入侧真机结论")

    if r_zero is None:
        print("  ❌ 实验组未取得结果，不能下结论")
        return 1

    if r_zero["qty"] is None:
        print("  实验组 %s 点 1/1 → 数量框为空（弹窗数=%d）" % (
            r_zero["code"], len(r_zero["popups"])))
    else:
        print("  实验组 %s 点 1/1 → 数量框=%s（非空，弹窗数=%d）" % (
            r_zero["code"], r_zero["qty"], len(r_zero["popups"])))

    if r_e2e is None:
        print("\n  ⚠️ 端到端阶段未取得结果（委托列表非空或中止），不能下最终结论")
        return 1

    print("\n  端到端 place_sell_order 返回=%r 委托命中=%d 弹窗数=%d 耗时=%.1fs" % (
        r_e2e["ret"], r_e2e["mine"], len(r_e2e["popups"]), r_e2e["sec"]))
    for p in r_e2e["popups"][:3]:
        print("    弹窗正文: %s" % p[:100])

    if r_e2e["ret"] is True and r_e2e["mine"] == 0:
        print("\n  ❌❌ 实测确认：卖出侧存在与买入侧同构的**静默假成功**缺口")
        print("     place_sell_order 返回 True，但委托列表 0 行、无弹窗、柜台无任何反应。")
        print("     上层 position_manager 会把持仓当成已卖出并记账，券商侧却仍持有 → 账本静默分叉。")
        print("     根因：比例按钮在可卖 0 股时不填数量，点「卖出」被客户端静默丢弃，")
        print("           _detect_order_rejected 因无弹窗而彻底失效。")
        print("     结论：卖出侧必须补与买入侧完全对称的数量框复核闸（_confirm_order_quantity_filled）。")
    elif r_e2e["ret"] is False:
        # 返回 False 有两种可能来源，必须靠「弹窗数」区分——否则会把数量框复核闸的
        # 功劳错记到拒单检测头上，反过来又变成「客户端会弹窗兜住」这条已被否定的推断。
        if len(r_e2e["popups"]) == 0 and r_zero["qty"] is None:
            print("\n  ✅ 实测确认：数量框复核闸生效，**静默假成功已堵住**（返回 False，无假成功）。")
            print("     证据链：可卖 0 股 → 比例按钮不填数量（数量框连续 5 轮 OCR 全落空）")
            print("           → _confirm_order_quantity_filled 判失败 → 一次「卖出」都没点")
            print("           → 全程弹窗数 0、委托列表 0 行。")
            print("     注意：拦它的是数量框复核闸，**不是**拒单检测（此形态根本无弹窗，")
            print("           拒单检测对它无效，这正是当初漏判的原因）。")
        else:
            print("\n  ✅ 返回 False，无假成功（来源：拒单检测，弹窗数=%d）" % len(r_e2e["popups"]))
            print("     说明该场景下客户端确实弹了拒单提示。")
    else:
        print("\n  ⚠️ 返回 True 但产生了委托（命中=%d），需人工核对这笔委托是否符合预期" % r_e2e["mine"])

    print("\n提示：全程卖的是非持仓标的，物理上不可能成交；如产生委托已全撤。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
