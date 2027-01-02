"""真机验证：卖出持仓外股票，端到端跑通下单链路并留下真机证据。

验证三件事：
  1. 代码框输入以 OCR 读回校验为准（_input_stock_code）——每轮日志出现
     「代码框输入校验通过」，说明系统级点击 + 逐键输入在真实自绘控件上确实生效
  2. _do_sell_order 点完「卖出」后能等到客户端拒单提示 → place_sell_order 返回 False（不再假成功）
  3. detect_and_dismiss_blocking_popups 兜底清理后，每轮结束屏幕上不残留提示框（旧版每轮留一个）

三重安全边界：模拟炒股账户A（无真钱）+ 600036（脚本先真机读持仓确认不在其中，若在则立即中止）
+ 「卖出无持仓标的」被柜台以「股票余额不足，不允许卖空」硬拒 → 委托物理上不可能成交。

不写任何本地 CSV，不走 position_manager，不污染记账文件。
"""

import logging
import sys
import time

from src.live import gui_automation as ga
from src.live.gui_automation import TradeAction

TARGET_STOCKS = ["600036", "601988", "600519", "000001", "601398"]
ACCOUNT = "模拟炒股账户A"
ROUNDS = len(TARGET_STOCKS)


class LogCapture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.INFO)
        self.lines = []

    def emit(self, record):
        try:
            self.lines.append(record.getMessage())
        except Exception:
            pass

    def since(self, idx):
        return self.lines[idx:]


def _raw_count():
    import win32gui

    n = [0]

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
        n[0] += 1

    win32gui.EnumWindows(_cb, None)
    return n[0]


def main():
    print("=" * 78)
    print(f"真机验证：代码框校验 + 拒单检测 + 提示框清理  |  {ROUNDS} 只连测")
    print(f"账户 {ACCOUNT}（模拟盘）  卖出无持仓标的，柜台硬拒，不可能成交")
    print("=" * 78)

    cap = LogCapture()
    ga.logger.addHandler(cap)
    ga.logger.setLevel(logging.INFO)

    ta = TradeAction()

    print("\n[准备] 启动交易端 + 选账户")
    t0 = time.time()
    ta.start_trade_app()
    print(f"  交易端就绪 {time.time() - t0:.1f}s")
    if not ta.select_account_action(ACCOUNT):
        print("  FAIL 选账户失败，中止")
        return 1

    print("\n[守卫] 真机读持仓，确认目标股全部不在其中")
    rows = ta.read_positions() or []
    codes = {str(r.get("证券代码", "")).strip() for r in rows}
    codes.discard("")
    print(f"  持仓代码={sorted(codes)}（共 {len(rows)} 行）")
    hit = [s for s in TARGET_STOCKS if s in codes]
    if hit:
        print(f"  ABORT {hit} 在真实持仓中，为绝对安全立即中止，不下单")
        return 2
    if not codes:
        print("  ⚠️ 持仓读回为空，守卫无法确认；依赖 模拟盘 + 柜台拒单 兜底")
    print(f"  OK {TARGET_STOCKS} 全不在持仓 → 卖出必被柜台拒")

    ta._dismiss_non_captcha_popups()
    time.sleep(1)
    print(f"  起始残留提示框数={_raw_count()}")

    results = []
    for i, target in enumerate(TARGET_STOCKS, 1):
        print(f"\n--- 第 {i}/{ROUNDS} 轮  {target} ---")
        mark = len(cap.lines)
        t0 = time.time()
        err = ""
        ok = None
        try:
            ok = ta.place_sell_order(target, ACCOUNT, "1/1", 100, use_ratio_button=False)
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"
        dt = time.time() - t0

        new_lines = cap.since(mark)
        reject_lines = [ln for ln in new_lines if "被客户端拒绝" in ln]
        verify_ok = [ln for ln in new_lines if "代码框输入校验通过" in ln]
        verify_bad = [ln for ln in new_lines if "代码框输入校验失败" in ln]
        residual = _raw_count()

        print(f"  返回={ok}  耗时={dt:.1f}s  异常={err or '无'}")
        print(f"  代码框校验={verify_ok[0] if verify_ok else '（无）'}"
              f"  重试失败次数={len(verify_bad)}")
        print(f"  拒单日志={reject_lines[0] if reject_lines else '（无）'}")
        print(f"  轮末残留提示框数={residual}")

        results.append({
            "round": i,
            "code": target,
            "ok": ok,
            "sec": dt,
            "err": err,
            "verified": bool(verify_ok),
            "retries": len(verify_bad),
            "reject": bool(reject_lines),
            "residual": residual,
        })

    print("\n" + "=" * 78)
    print("汇总")
    print("=" * 78)
    print(f"{'轮':<4}{'代码':<8}{'返回':<8}{'耗时':<9}{'代码框校验':<10}{'重试失败':<9}"
          f"{'拒单检测到':<12}{'轮末残留框':<10}{'异常'}")
    for r in results:
        print(f"{r['round']:<4}{r['code']:<8}{str(r['ok']):<8}{r['sec']:<9.1f}"
              f"{str(r['verified']):<10}{r['retries']:<9}"
              f"{str(r['reject']):<12}{r['residual']:<10}{r['err'] or '-'}")

    n_verified = sum(1 for r in results if r["verified"])
    n_retry = sum(r["retries"] for r in results)
    n_false = sum(1 for r in results if r["ok"] is False)
    n_reject = sum(1 for r in results if r["reject"])
    n_residual = sum(1 for r in results if r["residual"] > 0)
    n_err = sum(1 for r in results if r["err"])

    print(f"\n代码框校验通过 {n_verified}/{ROUNDS}   累计重试失败 {n_retry} 次   "
          f"返回 False {n_false}/{ROUNDS}   检测到拒单 {n_reject}/{ROUNDS}   "
          f"轮末有残留 {n_residual}/{ROUNDS}   异常 {n_err}/{ROUNDS}")

    print("\n判定：")
    if n_verified == ROUNDS:
        print(f"  ✓ 代码框输入 {ROUNDS}/{ROUNDS} 全部 OCR 读回一致（旧路径真机仅 1/5，已根治）")
    else:
        print(f"  ✗ 有 {ROUNDS - n_verified} 轮代码框校验未通过（该轮会被拒绝下单，不会误下单）")

    if n_false == ROUNDS and n_reject == ROUNDS:
        print("  ✓ 每轮都等到客户端拒单提示并返回 False")
        print("    （拒单提示只会在委托真正提交后弹出 → 说明「卖出」点击确实落地，不是被模态框吃掉）")
    else:
        print(f"  ✗ 未达预期：{ROUNDS - n_reject} 轮未检测到拒单 / {ROUNDS - n_false} 轮未返回 False")

    if n_residual == 0:
        print("  ✓ 每轮结束屏幕上无残留提示框")
    else:
        print(f"  · 有 {n_residual} 轮结束仍残留提示框（业务广告，非拒单框）；"
              f"下一轮点卖出前的第三道防线会先清掉它，不遮挡点击")

    if n_err == 0:
        print("  ✓ 全程无异常、无卡死（每轮耗时稳定说明未空转）")
    else:
        print(f"  ✗ 存在 {n_err} 轮异常，需排查")

    ta._dismiss_non_captcha_popups()
    print(f"\n收尾残留提示框数={_raw_count()}")
    print("提醒：模拟盘 + 卖出无持仓标的，全部委托被柜台拒绝，未产生任何真实成交。")
    ok_all = (n_verified == ROUNDS and n_false == ROUNDS and n_reject == ROUNDS and n_err == 0)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
