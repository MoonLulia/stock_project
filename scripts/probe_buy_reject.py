"""真机探针：买入侧拒单是否被漏掉（_do_buy_order 无拒单检测的真实后果）。

背景：卖出侧 _do_sell_order 点完「卖出」后会调 _detect_order_rejected 轮询拒单弹窗，
而买入侧 _do_buy_order 点完「买入」**直接 return True**，两条路径不对称。
上一轮 probe_order_cancel_loop 里两笔买入都顺利成委托，没触发拒单，所以这个缺口
一直没被真机验证过。

要回答：
  1. 买入被拒时，客户端到底弹不弹窗、弹窗正文是什么
  2. _detect_order_rejected 能不能识别这种买入拒单（即补到买入路径能否修好）
  3. place_buy_order 被拒时返回什么 —— 若返回 True 则属「假成功」，持仓 CSV 会凭空多一只
  4. 被拒后委托列表是否真的没有新增（资金没冻结）

拒单场景（都物理安全，不可能产生委托）：
  A. 600519 点 1/1：可用 1 万 / 1568 元每股 → 可买 0 股，Edit3 空 → 点买入
  B. 600519 固定 100 股：需 15.68 万，可用仅 1 万 → 点买入（客户端必以资金不足拒单）

安全边界：模拟盘 + 非交易时段 + 每轮结束后全撤兜底（万一意外成委托也立即撤掉）。

用法：.venv\\Scripts\\python.exe -m scripts.probe_buy_reject
"""

import time

from scripts.probe_ratio_quantity import get_edit3_rect, ocr_int, ocr_price
from src.live.gui_automation import TradeAction

ACCOUNT = "模拟炒股账户A"
CODE = "600519"
ROUNDS = [
    {"name": "A 比例按钮买不起", "ratio": "1/1", "qty": 100, "use_ratio": True},
    {"name": "B 固定数量资金不足", "ratio": "1/1", "qty": 100, "use_ratio": False},
]


def dump_popups(ta):
    """枚举可见弹窗并 OCR 正文（自绘皮肤 GetWindowText 读不到，只能 OCR）。"""
    out = []
    try:
        for hwnd, rect, texts in ta._list_visible_popups():
            body = ta._ocr_popup_text(rect) or ""
            out.append({
                "title": (texts[0] if texts else ""),
                "texts": [t for t in texts if t][:4],
                "ocr": body[:160],
            })
    except Exception as e:  # noqa: BLE001
        out.append({"error": "%s: %s" % (type(e).__name__, e)})
    return out


def read_orders(ta):
    raw = ta._read_grid_clipboard(focus_key="{F3}")
    return ta._parse_clipboard_grid(raw)


def click_all(win, title, n=3):
    for _ in range(n):
        try:
            win[title].click_input()
        except Exception:
            pass


def manual_buy(ta, case):
    """逐步复刻 _do_buy_order，但在点「买入」前后插入观测点。"""
    obs = {}
    win = ta.app["网上股票交易系统5.0"]

    ta.detect_and_dismiss_blocking_popups()
    for _ in range(3):
        win.click_input()
    time.sleep(1)
    for _ in range(3):
        win.type_keys("{F1}")
    time.sleep(1)
    ta.detect_and_dismiss_blocking_popups()

    ta._input_stock_code(CODE)
    if not ta._wait_for_price_stable(CODE, timeout=8.0):
        time.sleep(5)

    edit3 = get_edit3_rect(ta)
    obs["price_ocr"] = ocr_price(ta, ta._get_edit2_rect())
    obs["qty_before"] = ocr_int(ta, edit3)

    if case["use_ratio"]:
        click_all(win, case["ratio"])
    else:
        win["Edit3"].click_input()
        for _ in range(10):
            win["Edit3"].type_keys("{BACKSPACE}")
        win.type_keys(str(case["qty"]))
    time.sleep(1)

    obs["qty_after"] = ocr_int(ta, edit3)
    obs["popups_before_click"] = dump_popups(ta)

    t0 = time.time()
    click_all(win, "买入")
    time.sleep(1.5)
    obs["popups_after_click"] = dump_popups(ta)

    obs["reject_text"] = ta._detect_order_rejected(timeout=12.0)
    obs["reject_sec"] = round(time.time() - t0, 1)
    obs["popups_after_detect"] = dump_popups(ta)
    return obs


def cancel_all(ta):
    w = ta.app["网上股票交易系统5.0"]
    for _ in range(3):
        try:
            w["全撤(Z /)"].click_input()
            time.sleep(0.6)
            return True
        except Exception:
            continue
    return False


def main():
    print("=" * 78)
    print("真机探针：买入侧拒单是否被漏掉")
    print("账户 %s（模拟盘）  标的 %s（每股约 1568 元，可用仅约 1 万元）" % (ACCOUNT, CODE))
    print("=" * 78)

    ta = TradeAction()
    print("\n[准备] 启动交易端 + 选账户")
    ta.start_trade_app()
    if not ta.select_account_action(ACCOUNT):
        print("  FAIL 选账户失败，中止")
        return 1
    ta._dismiss_non_captcha_popups()
    time.sleep(1)

    print("\n[基线] 委托列表 + 资金")
    base_orders = read_orders(ta)
    print("  委托列表行数=%d" % len(base_orders))
    if base_orders:
        print("  ABORT 委托列表非空，为避免误撤中止")
        return 2
    ta._read_grid_clipboard(focus_key="{F4}")
    base_funds = ta.read_funds() or {}
    print("  可用金额=%s" % base_funds.get("可用金额"))

    results = []
    for case in ROUNDS:
        print("\n" + "=" * 78)
        print("场景 %s" % case["name"])
        print("=" * 78)
        try:
            obs = manual_buy(ta, case)
        except Exception as e:  # noqa: BLE001
            print("  异常: %s: %s" % (type(e).__name__, e))
            results.append({"case": case["name"], "error": str(e)})
            continue

        print("  OCR 实时价=%s  点前数量=%s  点后数量=%s" % (
            obs["price_ocr"], obs["qty_before"], obs["qty_after"]))
        print("  点买入前弹窗=%d" % len(obs["popups_before_click"]))
        for p in obs["popups_before_click"][:2]:
            print("    %s" % p)
        print("  点买入后弹窗=%d" % len(obs["popups_after_click"]))
        for p in obs["popups_after_click"][:3]:
            print("    %s" % p)
        print("  _detect_order_rejected 返回=%r（%.1fs 内）" % (
            obs["reject_text"], obs["reject_sec"]))
        print("  检测后弹窗=%d" % len(obs["popups_after_detect"]))
        for p in obs["popups_after_detect"][:2]:
            print("    %s" % p)

        orders = read_orders(ta)
        mine = [o for o in orders if str(o.get("证券代码", "")).strip() == CODE]
        print("  委托列表行数=%d  本笔命中=%d" % (len(orders), len(mine)))
        for o in mine:
            print("    委托: 操作=%s 数量=%s 价格=%s 备注=%s" % (
                o.get("操作"), o.get("委托数量"), o.get("委托价格"), o.get("备注")))

        ta._read_grid_clipboard(focus_key="{F4}")
        f = ta.read_funds() or {}
        print("  可用金额=%s（基线 %s）" % (f.get("可用金额"), base_funds.get("可用金额")))

        obs["orders"] = len(orders)
        obs["mine"] = len(mine)
        obs["funds_avail"] = f.get("可用金额")
        obs["case"] = case["name"]
        results.append(obs)

        print("\n  [兜底] 全撤")
        ok = cancel_all(ta)
        time.sleep(2)
        left = read_orders(ta)
        print("  全撤点击=%s  撤后委托行数=%d %s" % (
            ok, len(left), "（⚠️ 有残留需人工处理）" if left else ""))

    print("\n" + "=" * 78)
    print("判定：买入侧拒单缺口是否成立")
    print("=" * 78)
    for r in results:
        if "error" in r:
            print("  %s → 异常 %s" % (r["case"], r["error"]))
            continue
        print("\n  %s" % r["case"])
        print("    点后数量=%s  委托命中=%d  可用金额=%s" % (
            r["qty_after"], r["mine"], r["funds_avail"]))
        print("    拒单弹窗被 _detect_order_rejected 捕获=%s" % (
            "是 → %r" % r["reject_text"] if r["reject_text"] else "否（返回空串）"))
        if r["mine"] == 0:
            print("    结果：没有产生任何委托（资金未冻结）")
            if r["reject_text"]:
                print("    结论：客户端确实拒单并弹窗，_detect_order_rejected 能识别；"
                      "买入路径没调它 → place_buy_order 仍返回 True = 假成功")
            else:
                print("    结论：客户端静默拒绝（无弹窗），_detect_order_rejected 也识别不到；"
                      "买入路径只能靠「委托列表无新增」来判定失败")
        else:
            print("    结果：意外产生了委托，已全撤")

    print("\n提示：模拟盘 + 非交易时段，所有场景均未产生成交，收尾已全撤。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
