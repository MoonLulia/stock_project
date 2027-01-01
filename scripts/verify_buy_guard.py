"""真机验证：买入侧新增两道防线是否真的堵住了假成功（跑生产 place_buy_order 全流程）。

修复内容（对照 probe_buy_reject.py 发现的缺口）：
  1. 数量复核闸：点「买入」前 OCR 确认数量框已填入正整数，否则放弃本笔
  2. 拒单检测：点完「买入」后轮询客户端拒单弹窗，命中即判失败
  3. 点「买入」前清一次模态提示框（与卖出侧对称）

三个场景（都物理安全，不可能产生成交）：
  A 比例按钮买不起（600519 1/1 → 0 股）：修复前 return True（假成功，无弹窗）
    → 修复后应 return False（数量框复核拦下，一次「买入」都不点）
  B 固定数量资金不足（600519 100 股需 15.68 万，可用约 1 万）：修复前 return True
    → 修复后应 return False（拒单弹窗被识别）
  C 正常可买（600036 1/1 → 200 股）：修复后仍应 return True（不能误伤正常单）
    → 会产生真实委托，收尾立即全撤

判定：A/B 必须 False（堵住假成功），C 必须 True（无误伤）。

用法：.venv\\Scripts\\python.exe -m scripts.verify_buy_guard
"""

import time

from src.live.gui_automation import TradeAction

ACCOUNT = "模拟炒股账户A"
CASES = [
    {"name": "A 比例按钮买不起（0 股）", "code": "600519", "ratio": "1/1",
     "qty": 100, "use_ratio": True, "expect": False},
    {"name": "B 固定数量资金不足", "code": "600519", "ratio": "1/1",
     "qty": 100, "use_ratio": False, "expect": False},
    {"name": "C 正常可买（无误伤）", "code": "600036", "ratio": "1/1",
     "qty": 100, "use_ratio": True, "expect": True},
]


def read_orders(ta):
    raw = ta._read_grid_clipboard(focus_key="{F3}")
    return ta._parse_clipboard_grid(raw)


def cancel_all(ta):
    w = ta.app["网上股票交易系统5.0"]
    for _ in range(3):
        try:
            w["全撤(Z /)"].click_input()
            time.sleep(0.6)
            return True
        except Exception:
            continue
    try:
        import pyautogui as pg

        r = w["全撤(Z /)"].rectangle()
        pg.click((r.left + r.right) // 2, (r.top + r.bottom) // 2)
        time.sleep(0.6)
        return True
    except Exception:
        return False


def main():
    print("=" * 78)
    print("真机验证：买入侧两道防线是否堵住假成功")
    print("账户 %s（模拟盘）  非交易时段：只挂委托、不成交" % ACCOUNT)
    print("=" * 78)

    ta = TradeAction()
    print("\n[准备] 启动交易端 + 选账户")
    ta.start_trade_app()
    if not ta.select_account_action(ACCOUNT):
        print("  FAIL 选账户失败，中止")
        return 1
    ta._dismiss_non_captcha_popups()
    time.sleep(1)

    print("\n[基线] 委托列表")
    base = read_orders(ta)
    print("  委托列表行数=%d" % len(base))
    if base:
        print("  ABORT 委托列表非空（可能是人工挂单），为避免误撤中止")
        return 2

    results = []
    for case in CASES:
        print("\n" + "=" * 78)
        print("场景 %s" % case["name"])
        print("  代码=%s 比例=%s 数量=%s 方式=%s" % (
            case["code"], case["ratio"], case["qty"],
            "比例按钮" if case["use_ratio"] else "固定数量"))
        print("=" * 78)
        t0 = time.time()
        ret, err = None, ""
        try:
            ret = ta.place_buy_order(case["code"], ACCOUNT, case["ratio"],
                                     case["qty"], use_ratio_button=case["use_ratio"])
        except Exception as e:  # noqa: BLE001
            err = "%s: %s" % (type(e).__name__, e)
        dt = time.time() - t0
        print("  place_buy_order 返回=%r 耗时=%.1fs 异常=%s" % (ret, dt, err or "无"))
        print("  期望=%r  判定=%s" % (case["expect"],
                                  "OK" if ret is case["expect"] else "MISMATCH"))

        orders = read_orders(ta)
        mine = [o for o in orders if str(o.get("证券代码", "")).strip() == case["code"]]
        print("  委托列表行数=%d  本笔命中=%d" % (len(orders), len(mine)))
        for o in mine:
            print("    委托: 操作=%s 数量=%s 价格=%s 备注=%s" % (
                o.get("操作"), o.get("委托数量"), o.get("委托价格"), o.get("备注")))

        if case["expect"] is False and mine:
            print("  ⚠️ 判失败却产生了委托，需人工确认")

        results.append({"case": case["name"], "ret": ret, "expect": case["expect"],
                        "sec": dt, "err": err, "mine": len(mine), "orders": len(orders)})

        if mine:
            print("\n  [清理] 全撤")
            ok = cancel_all(ta)
            time.sleep(2)
            left = read_orders(ta)
            print("  全撤点击=%s  撤后委托行数=%d %s" % (
                ok, len(left), "（⚠️ 有残留需人工处理）" if left else ""))

    print("\n" + "=" * 78)
    print("汇总")
    print("=" * 78)
    all_ok = True
    for r in results:
        good = r["ret"] is r["expect"]
        all_ok = all_ok and good
        print("  %s" % r["case"])
        print("    返回=%r 期望=%r %s  委托命中=%d 耗时=%.1fs 异常=%s" % (
            r["ret"], r["expect"], "OK" if good else "MISMATCH",
            r["mine"], r["sec"], r["err"] or "无"))

    final = read_orders(ta)
    print("\n  收尾委托列表行数=%d %s" % (
        len(final), "（⚠️ 需人工确认）" if final else "（干净）"))

    print("\n" + "=" * 78)
    print("结论")
    print("=" * 78)
    if all_ok:
        print("  ✅ 三个场景全部符合预期：假成功已堵住，正常单未误伤")
    else:
        print("  ❌ 有场景不符合预期，见上表 MISMATCH")
    print("\n提示：模拟盘 + 非交易时段，所有委托均未成交且已撤单。")
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
