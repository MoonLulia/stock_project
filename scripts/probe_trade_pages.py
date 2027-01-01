"""真机探针：清点交易主界面各页面控件，定位「撤单 / 当日委托」入口与仓位比例按钮名。

零下单：全程只按功能键切页 + 枚举控件，**绝不点「买入」「卖出」按钮**。

要回答的问题（改下单链路、做多笔连测前必须确认）：
  1. F1~F6 各自对应哪个页面（生产代码只用到 F1 买入 / F2 卖出 / F4 资金股票，
     撤单页在哪、键位是什么，代码里没有任何依据）
  2. 撤单 / 当日委托 的入口是功能键还是按钮，控件名是什么
     （要做「买入→产生委托→撤单→再测」的循环，必须先有可靠撤单能力）
  3. 买入页 / 卖出页的仓位比例按钮真实控件名（生产只传了 "1/1"、"1/2"）
  4. 各页 Edit 控件 rect（Edit3 数量框坐标，供 OCR 读回可买/可卖数量）

用法：.venv\\Scripts\\python.exe -m scripts.probe_trade_pages
"""

import time

from src.live.gui_automation import TradeAction

ACCOUNT = "模拟炒股账户A"
PAGES = ["F1", "F2", "F3", "F4", "F5", "F6"]


def dump_page(ta, key):
    win = ta._ensure_trade_window()
    win.type_keys("{%s}" % key)
    win.type_keys("{%s}" % key)
    win.type_keys("{%s}" % key)
    time.sleep(2.5)

    rows = []
    for ctrl in win.descendants():
        try:
            cls = ctrl.class_name()
            txt = (ctrl.window_text() or "").strip()
            if not ctrl.is_visible():
                continue
            r = ctrl.rectangle()
            rows.append((cls, txt, r.left, r.top, r.right, r.bottom))
        except Exception:
            continue

    print("\n" + "=" * 78)
    print("【%s】控件总数(可见)=%d" % (key, len(rows)))
    print("=" * 78)

    edits = [x for x in rows if x[0] == "Edit"]
    edits.sort(key=lambda x: (x[3], x[2]))
    print("-- Edit 控件（纵向排序，Edit1=代码框 / Edit2=价格 / Edit3=数量）--")
    for i, (cls, txt, l, t, r, b) in enumerate(edits, 1):
        print("  Edit%-2d rect=(%d,%d,%d,%d) text=%r" % (i, l, t, r, b, txt))

    print("-- 带文字的按钮 / 可点击控件（找撤单、当日委托、比例按钮）--")
    seen = set()
    for cls, txt, l, t, r, b in sorted(rows, key=lambda x: (x[3], x[2])):
        if not txt or txt in seen:
            continue
        seen.add(txt)
        if len(txt) > 40:
            txt = txt[:40] + "..."
        print("  %-18s %-40r (%d,%d)" % (cls[:18], txt, l, t))


def main():
    print("=" * 78)
    print("真机探针：交易主界面各页面控件清点（零下单，只切页 + 枚举）")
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

    win = ta._ensure_trade_window()
    if not win:
        print("  FAIL 交易窗口未就绪，中止")
        return 1

    for key in PAGES:
        try:
            dump_page(ta, key)
        except Exception as e:
            print("  %s 清点异常: %s: %s" % (key, type(e).__name__, e))
            ta._dismiss_non_captcha_popups()

    print("\n提示：本探针未点任何下单按钮，未产生任何委托。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
