"""真机探针：仓位比例按钮到底按谁的价格算数量（零下单）。

背景：生产默认 use_ratio_button=True，数量由交易端 UI 自己算，程序传的
buy_quantity / sell_quantity 完全不参与。而 _wait_for_price_stable 按设计
**不校验标的**（只认「Edit2 有 >0 的价且连续两次相同」）。所以「比例按钮
是不是拿上一只标的的残留价在算」是生产链路上没人验证过的关键假设。

零下单：只切页、输代码、点比例按钮、OCR 读 Edit3，**绝不点「买入」「卖出」**。

要回答：
  1. 买入 1/1 的数量是否 = floor(可用金额 / 该股实时价 / 100) * 100
     —— 用三只价差极大的股票做判别（44 / 1568 / 7 元），若用了残留价，
     三只的数量不会各自吻合自己的价
  2. 买入 1/4 是否约为 1/1 的 1/4
  3. 卖出 1/1 是否 = 该股可用余额（全仓含碎股），1/2 是否约为一半
  4. 点比例按钮后 Edit3 是否立刻填入（生产只 sleep 1s，够不够）

用法：.venv\\Scripts\\python.exe -m scripts.probe_ratio_quantity
"""

import re
import time

import numpy as np
import pyautogui as pg

from src.live.gui_automation import TradeAction

ACCOUNT = "模拟炒股账户A"
# 价差极大，专用于判别「比例按钮用的是哪只股票的价」
BUY_CASES = ["600036", "600519", "601398"]

_NUM_RE = re.compile(r"\d+")


def ocr_int(ta, rect, pad=6):
    """OCR 读整数（数量框用）。多变体投票，读不到返回 None。"""
    if not rect:
        return None
    l, t, r, b = rect
    try:
        shot = pg.screenshot(region=(l - pad, t - pad, r - l + 2 * pad, b - t + 2 * pad))
    except Exception:
        return None
    ocr = ta._get_ocr_engine()
    variants = [
        shot,
        shot.convert("L").resize((shot.width * 2, shot.height * 2), 1),
        shot.convert("L").resize((shot.width * 3, shot.height * 3), 1),
    ]
    cands = []
    for im in variants:
        try:
            res, _ = ocr(np.array(im))
        except Exception:
            continue
        if not res:
            continue
        ordered = sorted(res, key=lambda item: item[0][0][0])
        text = "".join(item[1] for item in ordered)
        m = _NUM_RE.search(text)
        if m:
            cands.append(int(m.group()))
    if not cands:
        return None
    return max(set(cands), key=cands.count)


def ocr_price(ta, rect, pad=6):
    """OCR 读价格（Edit2 用）。返回 float 或 None。"""
    if not rect:
        return None
    l, t, r, b = rect
    try:
        shot = pg.screenshot(region=(l - pad, t - pad, r - l + 2 * pad, b - t + 2 * pad))
    except Exception:
        return None
    ocr = ta._get_ocr_engine()
    variants = [
        shot,
        shot.convert("L").resize((shot.width * 2, shot.height * 2), 1),
        shot.convert("L").resize((shot.width * 3, shot.height * 3), 1),
    ]
    cands = []
    for im in variants:
        try:
            res, _ = ocr(np.array(im))
        except Exception:
            continue
        if not res:
            continue
        ordered = sorted(res, key=lambda item: item[0][0][0])
        text = "".join(item[1] for item in ordered).replace(" ", "")
        m = re.search(r"\d+\.\d+", text)
        if m:
            cands.append(float(m.group()))
    if not cands:
        return None
    return max(set(cands), key=cands.count)


def get_edit3_rect(ta):
    """数量框 rect：快路径 Edit3，兜底枚举可见 Edit 纵向排序取第 3 个。"""
    win = ta._ensure_trade_window()
    try:
        r = win["Edit3"].rectangle()
        return (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    try:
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
        if len(edits) >= 3:
            r = edits[2][2]
            return (r.left, r.top, r.right, r.bottom)
    except Exception:
        pass
    return None


def goto_page(ta, key):
    w = ta.app["网上股票交易系统5.0"]
    w.click_input()
    w.click_input()
    w.click_input()
    time.sleep(1)
    w.type_keys("{%s}" % key)
    w.type_keys("{%s}" % key)
    w.type_keys("{%s}" % key)
    time.sleep(1)
    ta.detect_and_dismiss_blocking_popups()


def click_ratio(ta, ratio):
    w = ta.app["网上股票交易系统5.0"]
    w[ratio].click_input()
    w[ratio].click_input()
    w[ratio].click_input()
    time.sleep(1.5)
    ta._dismiss_non_captcha_popups()


def main():
    print("=" * 78)
    print("真机探针：比例按钮数量算术（零下单，绝不点买入/卖出）")
    print("账户 %s" % ACCOUNT)
    print("=" * 78)

    ta = TradeAction()
    print("\n[准备] 启动交易端 + 选账户")
    ta.start_trade_app()
    if not ta.select_account_action(ACCOUNT):
        print("  FAIL 选账户失败，中止")
        return 1
    ta._dismiss_non_captcha_popups()
    time.sleep(1)

    print("\n[基线] 读真实资金 / 持仓（F4）")
    funds = ta.read_funds() or {}
    print("  可用金额=%s  股票市值=%s  总资产=%s" % (
        funds.get("可用金额"), funds.get("股票市值"), funds.get("总资产")))
    rows = ta.read_positions() or []
    holdings = {}
    for r in rows:
        code = str(r.get("证券代码", "")).strip()
        if not code:
            continue
        holdings[code] = {
            "可用余额": str(r.get("可用余额", "")).strip(),
            "股票余额": str(r.get("股票余额", "")).strip(),
            "市价": str(r.get("市价", "")).strip(),
        }
    for code, h in holdings.items():
        print("  %s 可用余额=%s 股票余额=%s 市价=%s" % (
            code, h["可用余额"], h["股票余额"], h["市价"]))

    try:
        avail_cash = float(str(funds.get("可用金额", "")).replace(",", ""))
    except Exception:
        avail_cash = None

    edit3 = None

    print("\n" + "=" * 78)
    print("第一部分：买入比例按钮（F1 页）—— 只读 Edit3，不点「买入」")
    print("=" * 78)
    buy_results = []
    for code in BUY_CASES:
        print("\n--- %s ---" % code)
        try:
            goto_page(ta, "F1")
            ta._input_stock_code(code)
            if not ta._wait_for_price_stable(code, timeout=8.0):
                print("  ⚠️ 价格未稳定（继续，仅记录）")
            if edit3 is None:
                edit3 = get_edit3_rect(ta)
            print("  Edit3 rect=%s" % (edit3,))
            price = ocr_price(ta, ta._get_edit2_rect())
            print("  OCR 实时价=%s" % price)

            q_before = ocr_int(ta, edit3)
            print("  点比例前 Edit3=%s" % q_before)

            click_ratio(ta, "1/1")
            q_11 = ocr_int(ta, edit3)
            print("  点 1/1 后 Edit3=%s" % q_11)

            click_ratio(ta, "1/4")
            q_14 = ocr_int(ta, edit3)
            print("  点 1/4 后 Edit3=%s" % q_14)

            exp = None
            if avail_cash and price and price > 0:
                exp = int(avail_cash / price / 100) * 100
            print("  预期 1/1 ≈ floor(%s / %s / 100)*100 = %s" % (avail_cash, price, exp))
            ok = (exp is not None and q_11 is not None and abs(q_11 - exp) <= 100)
            print("  判定 1/1 吻合: %s" % ok)
            buy_results.append({
                "code": code, "price": price, "q11": q_11, "q14": q_14,
                "exp": exp, "ok": ok,
            })
        except Exception as e:
            print("  异常 %s: %s" % (type(e).__name__, e))
            ta._dismiss_non_captcha_popups()

    print("\n" + "=" * 78)
    print("第二部分：卖出比例按钮（F2 页）—— 只读 Edit3，不点「卖出」")
    print("=" * 78)
    sell_results = []
    for code in list(holdings.keys())[:2]:
        print("\n--- %s (可用余额=%s) ---" % (code, holdings[code]["可用余额"]))
        try:
            goto_page(ta, "F2")
            ta._input_stock_code(code)
            if not ta._wait_for_price_stable(code, timeout=8.0):
                print("  ⚠️ 价格未稳定（继续，仅记录）")
            if edit3 is None:
                edit3 = get_edit3_rect(ta)
            price = ocr_price(ta, ta._get_edit2_rect())
            print("  OCR 实时价=%s" % price)

            click_ratio(ta, "1/1")
            q_11 = ocr_int(ta, edit3)
            print("  点 1/1 后 Edit3=%s" % q_11)

            click_ratio(ta, "1/2")
            q_12 = ocr_int(ta, edit3)
            print("  点 1/2 后 Edit3=%s" % q_12)

            try:
                avail = int(float(holdings[code]["可用余额"]))
            except Exception:
                avail = None
            print("  预期 1/1 = 可用余额 = %s ；1/2 ≈ %s" % (
                avail, (avail // 200 * 100) if avail else None))
            ok = (avail is not None and q_11 is not None and abs(q_11 - avail) <= 100)
            print("  判定 1/1 吻合: %s" % ok)
            sell_results.append({"code": code, "q11": q_11, "q12": q_12,
                                 "avail": avail, "ok": ok})
        except Exception as e:
            print("  异常 %s: %s" % (type(e).__name__, e))
            ta._dismiss_non_captcha_popups()

    print("\n" + "=" * 78)
    print("汇总")
    print("=" * 78)
    print("买入 1/1 数量 vs 该股自身实时价推算：")
    for r in buy_results:
        print("  %s 价=%-8s 1/1=%-6s 1/4=%-6s 预期=%-6s %s" % (
            r["code"], r["price"], r["q11"], r["q14"], r["exp"],
            "OK" if r["ok"] else "MISMATCH"))
    print("卖出 1/1 数量 vs 该股可用余额：")
    for r in sell_results:
        print("  %s 可用余额=%-6s 1/1=%-6s 1/2=%-6s %s" % (
            r["code"], r["avail"], r["q11"], r["q12"],
            "OK" if r["ok"] else "MISMATCH"))

    n_ok = sum(1 for r in buy_results + sell_results if r["ok"])
    n_all = len(buy_results) + len(sell_results)
    print("\n吻合 %d/%d" % (n_ok, n_all))
    print("提示：本探针未点任何下单按钮，未产生任何委托。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
