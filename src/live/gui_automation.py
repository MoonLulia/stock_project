"""实盘执行器：GUI 自动化 + 券商接口对接（同花顺交易端 pyautogui/pywinauto）。"""

# ---------- 标准库 ----------
import re
import time
import logging
import subprocess
from io import BytesIO
from collections import Counter
from datetime import datetime

# ---------- 第三方库 ----------
import numpy as np
import pyautogui as pg
import pyperclip
import win32clipboard
import win32con
import win32gui
from PIL import Image
from pywinauto import Application

# ---------- 本地模块 ----------
from src.indicators.indicator_core import get_indicator_namespace
from src.utils.paths import (
    RUNTIME_TRADE_LOG_CSV,
    ASSETS_GUI_TRADE_DIR, ASSETS_GUI_WECHAT_DIR, WECHAT_REPORT_SCREENSHOT_DIR
)
from src.utils.storage import read_csv_safe
from src.utils.account_mapping import get_account_screenshot, get_account_password, get_valid_account_keys
from src.utils.wechat_config import (
    TARGET_MODE_FILE_TRANSFER_HELPER,
    get_wechat_target, get_wechat_target_mode
)
from src.indicators.indicator_pipeline import build_live_indicator_df
from src.data.loader import load_stock_spot_snapshot
from src.data.internal_contracts import TRADE_LOG_SCHEMA
from src.utils.code_normalize import coerce_code

logger = logging.getLogger(__name__)


# ==================== 交易执行器类 ====================
# 下单失败重试上限：_do_buy_order/_do_sell_order 连续触发 MatchError 等异常时，
# 每轮会完整重启交易端并重选账户。超过此次数仍失败 → 判定为环境/配置级问题，
# 放弃本笔单返回 False，避免无限卡死主循环堵死后续所有信号。
MAX_ORDER_RETRIES = 3
# 第三段账户截图匹配连续失败上限：匹配不到时原实现只重开列表不重启，超过此次数 →
# 重启交易端重走（与一二段 30s 超时行为一致），消除无超时静默死循环。
MAX_MATCH_RETRIES = 10
# select_account_action 外层总重启轮次上限：四段中任何一步超时重启累计超过此次数
# → 放弃选账户返回 False，消除"重启后第三段仍失败 → 无限重启"的残余风险。
MAX_ACCOUNT_RESTART_ROUNDS = 3
# 弹窗清理轮次上限：detect_and_dismiss_begin_failed_popup / detect_and_dismiss_ipo_subscription_popup
# 返回 True 表示"检测到弹窗、已尽力关闭"，调用方据此 continue 重走流程。弹窗关不掉时这条路径
# 既不抛异常、也不进 except 分支，不计数就会无限空转（下单循环）或无限递归（截图流程），
# 两者都会卡死主循环，故设上限后止损放弃。
MAX_POPUP_CLEAR_RETRIES = 10
# 客户端拒单提示文案关键词：点「卖出」后客户端异步弹出的拒单提示框含这些词
# （2027-01-01 真机实测「提交失败：股票余额不足，不允许卖空」）。只认明确拒单文案，
# 正常受理 / 「委托已提交」类提示不含这些词，不会把成功误判成失败。
_ORDER_REJECT_KEYWORDS = ("提交失败", "不允许卖空", "股票余额不足", "可用余额不足", "资金余额不足")
# 行情价格 OCR 提取：Edit2 自绘画布读不到 window_text，截图 OCR 后用此正则抓首个浮点数。
# 小数点前用 \d*（允许 0 位）：低价股 0.50 会被 OCR 丢掉前导零识别成 .50，需能匹配；
# 提取后统一补前导零归一化，保证多变体投票一致。
_PRICE_RE = re.compile(r'\d*\.\d+')
# 代码框 OCR 提取股票代码：代码框内是纯 6 位数字（实测 rect (452,199,685,247)）。
# 单独用 \d{6} 而非复用 _PRICE_RE：代码没有小数点，价格正则会完全匹配不到。
_STOCK_CODE_RE = re.compile(r'\d{6}')
# 数量框 OCR 提取委托数量：数量框内是纯整数（实测 rect (452,478,654,526)），无小数点无千分位。
_QUANTITY_RE = re.compile(r'\d+')
# 数量框读回投票轮次：点比例按钮后必须确认数量框已填入正整数才允许点「买入」。
# 2027-01-01 真机实测：资金买不起 1 手时（600519 每股 1568 元、可用 1 万元），点 1/1 后
# 数量框**为空**，此时点「买入」客户端**静默什么都不做、连弹窗都不弹**，而旧实现照样
# return True → 假成功（记账凭空多一只，券商端无委托）。OCR 读不到时无法区分「框真空」
# 与「OCR 偶发失败」，故多轮投票：任意一轮读到正整数即放行，全部落空才判失败。
# 方向性取舍：宁可漏买（fail-safe，可人工补单）也绝不允许假成功（记账与券商静默分叉）。
QUANTITY_READ_ROUNDS = 3
# 代码框输入重试上限：每轮都重新聚焦 + 清空 + 逐键输入 + OCR 读回校验，全不一致则抛异常，
# 由 _do_buy_order/_do_sell_order 已有的 except 契约（重启 + 重选账户 + MAX_ORDER_RETRIES）
# 收口，故此处不再自建计数器，避免两套上限互相覆盖。
MAX_CODE_INPUT_RETRIES = 3
# 资金汇总数值形态：普通金额 74493.98 / 负数 -274.68 / 百分比 0.21% / 千分位 74,493.98。
# read_funds 几何配对时用它优先取数值控件，避免标签右侧紧邻单位文字时取错。
_FUND_VALUE_RE = re.compile(r'^-?\d[\d,]*\.?\d*%?$')


class TradeAction:
    """交易软件自动化操作类"""

    # ── 工具层 ── 最底层工具函数，被所有人调用，自身不依赖任何其他 TradeAction 方法
    #    主线归属：全阶段共用；失败契约：自身不吞异常、不阻塞，只返回事实或 None

    def detect_and_dismiss_begin_failed_popup(self):
        """检测意外跳出的Begin failed!弹窗，并在检测到时顺带尽力关闭。

        返回 True = 屏幕上确实存在该弹窗（已尽力关闭，关不掉时降级给控件级关闭器），
        调用方据此决定是否重走流程；返回 False = 没有该弹窗，可继续正常流程。
        返回值只表达"弹窗在不在"，**不表达"关掉没关掉"**：存在时顺带清理只是尽力而为，
        清理成功与否不参与返回值；重走也不保证有效，由调用方的 MAX_POPUP_CLEAR_RETRIES 止损。

        ⚠️ 不能用"关窗动作抛没抛异常"来判断有没有弹窗：pyscreeze 1.0 起 locateCenterOnScreen
        找不到图是抛 ImageNotFoundException 而非返回 None，一旦确认按钮模板匹配失败，异常会让
        本方法返回 False，把"弹窗在但关不掉"误报成"没有弹窗"。调用方拿到 False 就不重走，
        继续在模态弹窗遮挡下点控件/按 F1/点买入——这些动作全被弹窗吃掉却不抛异常，
        最终下单流程假成功，持仓 CSV 与券商实际持仓静默分叉。故"弹窗存在"与"弹窗已关闭"
        必须分开判定：存在与否只由首张弹窗模板决定，后续关闭动作失败只影响能否关掉。
        """

        # 第一步：只判定弹窗是否存在。截屏/匹配失败一律按"没有弹窗"处理（无从补救）
        try:
            begin_failed_pos = pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "begin_failed.png"), confidence=0.8)
        except Exception:
            return False
        if begin_failed_pos is None:
            return False

        # 第二步：尽力关闭。确认按钮初始是灰的（disabled），靠点登录按钮右侧空白区使其变白，
        # 这一步失败不影响后续点确认，各自独立兜底
        try:
            login_account_pos = pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "login_account.png"), confidence=0.8)
            if login_account_pos is not None:
                pg.click(login_account_pos[0] + 100, login_account_pos[1])
                pg.click(login_account_pos[0] + 100, login_account_pos[1])
                pg.click(login_account_pos[0] + 100, login_account_pos[1])
        except Exception:
            logger.warning("Begin failed!窗口空白区锚点(login_account.png)未匹配到，跳过'点空白区激活确认按钮'这步")

        confirm_clicked = False
        try:
            confirm_pos = pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "begin_failed_confirm.png"), confidence=0.8)
            if confirm_pos is not None:
                pg.click(confirm_pos)
                confirm_clicked = True
        except Exception:
            pass

        if not confirm_clicked:
            # 模板关不掉 → 降级用控件级关闭器（枚举 #32770 按控件文字点"确定"，不依赖截图）
            logger.warning("Begin failed!窗口确认按钮模板匹配失败，降级用控件级关闭器兜底")
            try:
                self._dismiss_non_captcha_popups()
            except Exception:
                pass

        # 弹窗确实存在 → 返回 True 让调用方重走；关没关掉由下一轮重新检测决定
        return True

    def detect_and_dismiss_ipo_subscription_popup(self):
        """检测意外跳出的一键打新弹窗，并在检测到时顺带尽力关闭。

        返回值语义与 detect_and_dismiss_begin_failed_popup 完全一致：True = 弹窗存在（已尽力关闭），
        False = 没有该弹窗；返回值只表达"弹窗在不在"，不表达"关掉没关掉"，重走不保证有效。
        "存在"与"关闭成功"必须分开判定，否则退出按钮模板匹配失败时
        会把"弹窗在但关不掉"误报成"没有弹窗"，调用方不重走 → 在弹窗遮挡下继续操作 → 假成功。
        """

        # 第一步：只判定弹窗是否存在
        try:
            ipo_subscription_pos = pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "ipo_subscription.png"), confidence=0.8)
        except Exception:
            return False
        if ipo_subscription_pos is None:
            return False

        # 第二步：尽力关闭，关不掉就降级给控件级关闭器
        exit_clicked = False
        try:
            exit_pos = pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "ipo_subscription_exit.png"), confidence=0.8)
            if exit_pos is not None:
                pg.click(exit_pos)
                exit_clicked = True
        except Exception:
            pass

        if not exit_clicked:
            logger.warning("一键打新窗口退出按钮模板匹配失败，降级用控件级关闭器兜底")
            try:
                self._dismiss_non_captcha_popups()
            except Exception:
                pass

        return True

    def detect_and_dismiss_blocking_popups(self):
        """检测会遮挡主窗口的模态弹窗（Begin failed! / 一键打新），检测到就顺带尽力关闭。

        返回 True = 存在弹窗（已尽力关闭，关不关得掉不保证）；False = 没有弹窗。
        返回值只表达"弹窗在不在"，"要不要重走"由调用方决定（下单循环据此 continue）。
        下单循环和截图流程统一走这里，避免两处各写一遍 `or` 判断后行为分叉。

        ⚠️ 内部是两个定点检测的短路 `or`：Begin failed! 命中时一键打新不再检测。这是刻意保留的
        原行为（拆分需等交易时段真机证据：验证两弹窗同时在场时都清理是否安全）。两个定点函数
        各自「探测 + 清理」合体也是刻意的性能优化——全屏 locateCenterOnScreen 是下单链路最贵的
        操作，探测与清理共用一次匹配结果，不要为了"职责单一"把它拆成探测/清理两步各匹配一遍。

        ⚠️ 这里**只**做定点弹窗判定，禁止在此处顺手调 `_dismiss_non_captcha_popups()`：
        该函数按"空标题 #32770 + 无「验证码」字样"判定通用提示框，而同花顺**登录窗口**恰好
        也满足这两条（title=''、其文案是带空格的「验 证 码:」匹配不到「验证码」），
        2027-01-01 真机时间线实测确认。下单循环顶部调用时登录窗口可能刚关闭/尚未关闭，
        误点它的「确定」会触发「请校验手机号」短信校验，把登录流程搞坏。
        通用提示框清理只放在"登录早已完成"的中后段（点卖出前的第三道防线）。
        """

        return self.detect_and_dismiss_begin_failed_popup() or self.detect_and_dismiss_ipo_subscription_popup()

    # ── 验证码风控（工具层）── 剪贴板复制持仓/成交必触发，检测 + OCR + 解题 ──
    #    主线归属：阶段②登录验证码、阶段④读回验证码；失败契约：解题 3 次不成功即放弃本次读回

    def _get_ocr_engine(self):
        """懒加载 RapidOCR 引擎（首次调用才加载 onnx 模型，避免模块导入变慢）。"""
        if not getattr(self, "_ocr_engine", None):
            from rapidocr_onnxruntime import RapidOCR
            self._ocr_engine = RapidOCR()
        return self._ocr_engine

    @staticmethod
    def _wait_until(predicate, timeout, interval=0.5, desc=""):
        """通用有判据等待：predicate 返回真值即提前结束并返回该值；超时打 warning 返回 None。

        收敛散落各处的「while + sleep + 计时 + 超时」模式，每个等待都有明确的在等什么，
        排查时日志一眼看清卡在哪一步。predicate 内部异常按"未就绪"处理，不抛出。
        """
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                result = predicate()
                if result:
                    return result
            except Exception:
                pass
            time.sleep(interval)
        if desc:
            logger.warning(f"等待{desc}超时({timeout}s)，降级继续")
        return None

    def _click_and_move_away(self, box, dx=-90, dy=0):
        """点击 box 中心后立即把鼠标移开，避免光标色块干扰后续 locateOnScreen。

        所有「点完马上要截图匹配」的位置都应走此方法，替代零散的 pg.click + pg.moveTo，
        靠 API 强制而非人肉记忆，杜绝遗漏导致的匹配失败重试。
        """
        cx = (box.left + box.right) // 2
        cy = (box.top + box.bottom) // 2
        pg.click(cx, cy)
        pg.moveTo(cx + dx, cy + dy)

    def _ensure_trade_window(self):
        """确保 self.app / self.trade_window 已连接（轻量 connect+focus，不杀进程不重启）。
        读数据方法用这个，不用 start_trade_app——后者找不到就绪图标会杀进程重启，
        验证码弹窗挡着图标时会误杀。"""
        if not getattr(self, "trade_window", None):
            self._activate_trade_window()
        return getattr(self, "trade_window", None)  # 激活失败时安全返回 None，不抛 AttributeError

    def _find_captcha_dialog(self):
        """定位验证码风控对话框：顶层 #32770 空标题窗口，子控件文本含'验证码'。
        返回 (hwnd, rect) 或 None。必须枚举所有顶层窗口，不能限定 xiadan.exe 进程。"""
        found = []

        def _cb(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return
            if win32gui.GetClassName(hwnd) != "#32770":
                return
            if win32gui.GetWindowText(hwnd):
                return
            try:
                rect = win32gui.GetWindowRect(hwnd)
            except Exception:
                return
            w, h = rect[2] - rect[0], rect[3] - rect[1]
            if not (800 <= w <= 1300 and 400 <= h <= 700):
                return
            kids = []
            try:
                win32gui.EnumChildWindows(hwnd, lambda c, _: kids.append(c), None)
            except Exception:
                return
            texts = [win32gui.GetWindowText(c) for c in kids]
            if any("验证码" in (t or "") for t in texts):
                found.append((hwnd, rect))

        win32gui.EnumWindows(_cb, None)
        return found[0] if found else None

    def _find_captcha_image_rect(self, dlg_hwnd):
        """定位验证码图片控件：可见的空文字 Static。
        复制场景约 185×73，登录场景约 129×39，故范围放宽到 100~230 × 30~95。
        返回绝对屏幕 rect 或 None。"""
        best = None

        def _cb(hwnd, _):
            nonlocal best
            try:
                if win32gui.GetClassName(hwnd) != "Static":
                    return
                if not win32gui.IsWindowVisible(hwnd):
                    return
                txt = (win32gui.GetWindowText(hwnd) or "").strip()
                if txt:
                    return
                cr = win32gui.GetWindowRect(hwnd)
                w, h = cr[2] - cr[0], cr[3] - cr[1]
                if 100 <= w <= 230 and 30 <= h <= 95:
                    best = cr
            except Exception:
                pass

        win32gui.EnumChildWindows(dlg_hwnd, _cb, None)
        return best

    def _is_captcha_error_visible(self, dlg_hwnd):
        """检测 '验证码错误!!' Static 是否可见（识别失败提交后的信号）。"""
        vis = []

        def _cb(hwnd, _):
            try:
                if win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == "Static":
                    t = win32gui.GetWindowText(hwnd) or ""
                    if "验证码错误" in t:
                        vis.append(t)
            except Exception:
                pass

        try:
            win32gui.EnumChildWindows(dlg_hwnd, _cb, None)
        except Exception:
            pass
        return bool(vis)

    def _ocr_captcha_code(self, img_rect):
        """裁剪验证码图片 + 多变体预处理分别 OCR，返回纯码（字母数字，大写）或 None。

        预处理变体（实测反色二值化放大 3x 最稳）：原图、放大 3x、灰度、反色二值化放大 3x。
        单靠原图/放大对带干扰线的验证码会完全识别不出或漏字符（背景非白像素占比约 67%）。
        每个变体若检出多个文本框，按框左上角 x 排序后合并（验证码可能被切成多段，不能只取第一段）。
        候选优先取长度恰为 4 的（验证码固定 4 位），其次取最长，同长取置信度高的。
        """
        ocr = self._get_ocr_engine()
        pad = 25
        l, t, r, b = img_rect
        w, h = r - l + 2 * pad, b - t + 2 * pad
        shot = pg.screenshot(region=(l - pad, t - pad, w, h))

        gray = shot.convert("L")
        threshold = int(np.array(gray).mean())
        inv = gray.point(lambda x: 255 if x <= threshold else 0)
        variants = [
            shot,
            shot.resize((shot.width * 3, shot.height * 3), Image.LANCZOS),
            gray,
            inv.resize((inv.width * 3, inv.height * 3), Image.LANCZOS),
        ]

        candidates = []  # (clean_text, avg_conf)
        for img in variants:
            try:
                res, _ = ocr(np.array(img))
            except Exception as e:
                logger.warning(f"验证码 OCR 识别异常: {e}")
                continue
            if not res:
                continue
            res_sorted = sorted(res, key=lambda item: item[0][0][0])
            merged = "".join(item[1] for item in res_sorted)
            confs = []
            for item in res_sorted:
                try:
                    confs.append(float(item[2]))
                except (TypeError, ValueError):
                    pass
            conf = sum(confs) / len(confs) if confs else 0.0
            clean = re.sub(r"[^0-9A-Za-z]", "", merged).upper()
            if clean:
                candidates.append((clean, conf))

        if not candidates:
            return None
        candidates.sort(key=lambda x: (len(x[0]) != 4, -len(x[0]), -x[1]))
        return candidates[0][0]

    def _ocr_price_from_rect(self, rect, pad=5):
        """多变体 OCR 提取 Edit2 区域价格，返回价格字符串（如 '12.34'）或 None。

        截图一次后生成 3 个变体分别识别：原图 / 灰度放大2x / 灰度放大3x，每个变体
        按 box 左上角 x 排序后 join 再正则抓价格，最后多数投票（平票取置信度高）。
        反色二值化对纯数字价格实测完全失效（返回空），故不采用——与验证码预处理不同。
        单变体在真实 Edit2 字体/背景下可能偶发失败，多变体投票大幅降低漏读概率。
        """
        ocr = self._get_ocr_engine()
        l, t, r, b = rect
        try:
            shot = pg.screenshot(region=(l - pad, t - pad, r - l + 2 * pad, b - t + 2 * pad))
        except Exception:
            return None
        variants = [
            shot,
            shot.convert("L").resize((shot.width * 2, shot.height * 2), Image.LANCZOS),
            shot.convert("L").resize((shot.width * 3, shot.height * 3), Image.LANCZOS),
        ]
        candidates = []  # (price_str, conf_sum)
        for im in variants:
            try:
                res, _ = ocr(np.array(im))
            except Exception:
                continue
            if not res:
                continue
            ordered = sorted(res, key=lambda item: item[0][0][0])
            text = "".join(item[1] for item in ordered)
            m = _PRICE_RE.search(text)
            if m:
                price = m.group()
                if price.startswith('.'):
                    price = '0' + price  # OCR 偶发丢前导零（0.50 → .50），补回保证投票一致
                try:
                    conf = sum(float(item[2]) for item in ordered) / len(ordered)
                except (TypeError, ValueError):
                    conf = 0.0
                candidates.append((price, conf))
        if not candidates:
            return None
        cnt = Counter(p for p, _ in candidates)
        # 多数优先，平票取置信度和最高
        return max(cnt, key=lambda p: (cnt[p], sum(c for pp, c in candidates if pp == p)))

    def _get_edit2_rect(self):
        """定位 Edit2 价格显示框的屏幕 rect。自绘控件读不到文本，但 rect 可信。
        拿不到返回 None，调用方降级为 sleep 兜底（绝不阻断下单）。"""
        win = self._ensure_trade_window()
        # 快路径：pywinauto 按序号取第 2 个 Edit
        try:
            r = win["Edit2"].rectangle()
            return (r.left, r.top, r.right, r.bottom)
        except Exception:
            pass
        # 兜底：枚举可见 Edit 控件，按纵向排序取第 2 个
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
            if len(edits) >= 2:
                r = edits[1][2]
                return (r.left, r.top, r.right, r.bottom)
        except Exception:
            pass
        return None

    def _get_code_box_rect(self):
        """定位股票代码输入框的屏幕 rect。自绘 Edit 读不到文本，但 rect 可信。
        与 _get_edit2_rect 同构：快路径 win["Edit"]，兜底枚举可见 Edit 按纵向排序取第 1 个
        （代码框是三个可见 Edit 里最靠上的，实测 top=199，价格框 307，数量框 478）。
        拿不到返回 None，调用方据此判定「无法校验标的」→ 拒绝下单。"""
        win = self._ensure_trade_window()
        if not win:
            return None
        try:
            r = win["Edit"].rectangle()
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
            if edits:
                r = edits[0][2]
                return (r.left, r.top, r.right, r.bottom)
        except Exception:
            pass
        return None

    def _ocr_stock_code(self, rect, pad=6):
        """OCR 读代码框内容，返回 6 位代码字符串或 None。

        代码框背景干净、纯数字，故变体只用 原图 / 灰度放大2x / 灰度放大3x，
        **不做**反色二值化——反色对纯数字实测完全失效（与价格 OCR 同因）。
        每个变体按 box 左上角 x 排序后拼接再抓 6 位数字，多候选取出现次数最多者。
        """
        if not rect:
            return None
        ocr = self._get_ocr_engine()
        l, t, r, b = rect
        try:
            shot = pg.screenshot(region=(l - pad, t - pad, r - l + 2 * pad, b - t + 2 * pad))
        except Exception:
            return None
        variants = [
            shot,
            shot.convert("L").resize((shot.width * 2, shot.height * 2), Image.LANCZOS),
            shot.convert("L").resize((shot.width * 3, shot.height * 3), Image.LANCZOS),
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
            m = _STOCK_CODE_RE.search(text)
            if m:
                cands.append(m.group())
        if not cands:
            return None
        return max(set(cands), key=cands.count)

    def _get_edit3_rect(self):
        """定位数量输入框（Edit3）的屏幕 rect。自绘控件读不到文本，但 rect 可信。

        与 _get_edit2_rect / _get_code_box_rect 同构：快路径 win["Edit3"]，兜底枚举可见
        Edit 按纵向排序取第 3 个（2027-01-01 真机实测三个可见 Edit 的 top：代码框 199、
        价格框 307、数量框 478，且买入页与卖出页坐标完全一致）。
        拿不到返回 None，调用方据此跳过数量校验（绝不因定位失败而阻断下单）。
        """
        win = self._ensure_trade_window()
        if not win:
            return None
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

    def _ocr_order_quantity(self, rect, pad=6):
        """OCR 读数量框内容，返回正整数或 None（读不到/为空均返回 None）。

        与 _ocr_stock_code 同构：原图 / 灰度放大 2x / 灰度放大 3x 三变体投票，按 box
        左上角 x 排序拼接后抓首个整数，多候选取出现次数最多者。
        不做反色二值化——实测对纯数字完全失效（与代码框/价格 OCR 同因）。
        返回 None 时调用方**不能**断定「框真空」：OCR 偶发失败也是 None，
        故只用于「多轮全落空才判失败」的 fail-safe 判据（见 QUANTITY_READ_ROUNDS）。
        """
        if not rect:
            return None
        try:
            shot = pg.screenshot(region=(rect[0] - pad, rect[1] - pad,
                                         rect[2] - rect[0] + 2 * pad, rect[3] - rect[1] + 2 * pad))
        except Exception:
            return None
        try:
            ocr = self._get_ocr_engine()
        except Exception as e:
            logger.warning(f"OCR 引擎加载失败（{type(e).__name__}: {e}），数量框读回降级为 None")
            return None
        if ocr is None:
            return None
        variants = [
            shot,
            shot.convert("L").resize((shot.width * 2, shot.height * 2), Image.LANCZOS),
            shot.convert("L").resize((shot.width * 3, shot.height * 3), Image.LANCZOS),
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
            m = _QUANTITY_RE.search(text)
            if m:
                try:
                    cands.append(int(m.group()))
                except Exception:
                    continue
        if not cands:
            return None
        return max(set(cands), key=cands.count)

    def _confirm_order_quantity_filled(self, rect=None):
        """点「买入/卖出」前的最后一道闸：确认数量框已填入正整数，否则返回 False。

        【为什么必须有这道闸（2027-01-01 真机实测，买入与卖出各两种假成功形态）】
        1. 比例按钮算出 0 股（买入侧：可用资金买不起 1 手；卖出侧：可卖 0 股，如非持仓
           标的）：数量框为空，点「买入/卖出」后客户端**静默什么都不做、连弹窗都不弹**，
           委托列表无新增、资金/持仓不变。此时唯一能发现异常的途径就是数量框本身——
           _detect_order_rejected 完全失效（无弹窗可 OCR）。
           卖出侧实测（原 scripts/probe_sell_zero_ratio.py，该脚本已删除，结论保留）：对照组
           （有持仓 2700 股）比例按钮正常填 2700，实验组（非持仓标的）框为空；端到端
           place_sell_order 返回 True 但委托列表 0 行、无弹窗 → 与买入侧完全同构的假成功。
        2. 方式B 自己填数量时焦点丢失导致 type_keys 整串落空：同样得到空数量框，
           同样静默无委托。
        上层 position_manager 虽有 buy_quantity<=0 / sell_quantity<=0 前置校验，但它用的是
        **本地 CSV 的可用余额与信号价**，而比例按钮用的是**券商实时可用余额/实际持仓与
        实时价**——两者一旦分叉（CSV 落后于券商实际、或实时价上跳），Python 算出正数量
        通过校验、UI 却算出 0 股，假成功就此发生。故必须在 UI 侧独立复核。

        返回 True = 读到正整数（或定位失败/OCR 引擎缺失，按 fail-open 放行，避免因
        读不到框而全线阻断交易）；返回 False = 多轮全落空，调用方放弃本笔。
        """
        if rect is None:
            rect = self._get_edit3_rect()
        if not rect:
            logger.warning("未定位到数量框，跳过数量复核（fail-open，不阻断下单）")
            return True
        # OCR 引擎不可用 → fail-open：读不到框的原因在工具链而非「框真空」，
        # 若在此判失败会把「OCR 依赖装不上」放大成「所有买入全线失败」，方向错误。
        try:
            ocr = self._get_ocr_engine()
        except Exception as e:
            logger.warning(f"OCR 引擎不可用（{type(e).__name__}: {e}），跳过数量复核（fail-open）")
            return True
        if ocr is None:
            logger.warning("OCR 引擎不可用，跳过数量复核（fail-open）")
            return True
        for i in range(QUANTITY_READ_ROUNDS):
            qty = self._ocr_order_quantity(rect)
            if qty is not None and qty > 0:
                logger.info(f"数量框复核通过：读到委托数量 {qty}（第{i + 1}轮）")
                return True
            if i < QUANTITY_READ_ROUNDS - 1:
                time.sleep(0.4)  # 等 UI 把数量真正刷进框（比例按钮点击后可能略有延迟）
        logger.error(f"数量框复核失败：连续{QUANTITY_READ_ROUNDS}轮均未读到正整数"
                     f"（比例按钮算出 0 股或数量输入未生效），放弃本笔，避免假成功")
        return False

    def _input_stock_code(self, stock_code):
        """把目标代码写进代码框，并以「OCR 读回与目标逐字符一致」作为唯一成功判据。

        失败抛 RuntimeError，由 _do_buy_order/_do_sell_order 的 except 契约重启重走，
        绝不带着「不确定是哪只标的」的状态去点买入/卖出。

        【为什么必须这样写（2027-01-01 真机实测，逐帧截图 + OCR 复核）】
        - `win["Edit"].click_input()` ×3 **不能**让自绘代码框获得焦点：点击后 type_keys
          整串丢失。连跑 5 只实测旧路径成功率仅 1/5；失败时代码框停在上一只标的，
          Edit2 价格也停在上一只的价，_wait_for_price_stable 读到旧价连续两次相同
          → 返回 True 假阳性 → 在错误标的上继续下单。这是本方法存在的唯一原因。
        - `set_edit_text()`（发 WM_SETTEXT）同样无效，代码框内容纹丝不动。
        - `pg.click(代码框中心)` 是唯一实测可靠的聚焦方式（系统级真实鼠标事件走命中测试）。
        - **Ctrl+A 两种实现都不触发全选**：控件级 `type_keys("^a")+{DELETE}` 与系统级
          `pg.hotkey("ctrl","a")+pg.press("delete")` 实测代码框内容均不变，
          清空只能靠 `pg.press("backspace")` 逐字删除。改代码时别顺手换成 ctrl+a。
        - 焦点到位后逐键输入会**替换**原有内容（实测 600036 → 600519），不是追加。
        """
        rect = self._get_code_box_rect()
        if not rect:
            raise RuntimeError("未定位到代码输入框，无法校验标的，拒绝下单")
        win = self._ensure_trade_window()
        if not win:
            raise RuntimeError("交易窗口未就绪，无法输入标的代码")

        # pg.click 依赖窗口在前台：被其他窗口遮挡时坐标会点到遮挡窗口上。
        # 循环顶部已清过弹窗，这里只做一次轻量前台保障；失败不抛，交给下方 OCR 校验兜底。
        try:
            if win32gui.GetForegroundWindow() != win.handle:
                win.set_focus()
                time.sleep(0.5)
        except Exception:
            pass

        cx = (rect[0] + rect[2]) // 2
        cy = (rect[1] + rect[3]) // 2
        last = None
        for attempt in range(1, MAX_CODE_INPUT_RETRIES + 1):
            try:
                pg.click(cx, cy)  # 系统级真实点击，唯一可靠的聚焦方式
                time.sleep(0.35)
                for _ in range(10):  # Ctrl+A 实测不触发全选，只能逐字退格清空
                    pg.press("backspace")
                    time.sleep(0.06)
                time.sleep(0.3)
                for ch in stock_code:  # 逐键输入：不依赖 win.type_keys 的焦点假设
                    pg.press(ch)
                    time.sleep(0.09)
            except Exception as e:
                last = f"输入动作异常({type(e).__name__}: {e})"
                logger.warning(f"代码框输入动作异常(第{attempt}/{MAX_CODE_INPUT_RETRIES}次): {e}")
                continue

            time.sleep(1.2)  # 等交易端按新代码刷新行情，OCR 才读得到新价
            got = self._ocr_stock_code(rect)
            if got == stock_code:
                logger.info(f"代码框输入校验通过: {stock_code}（第{attempt}次）")
                return True
            last = got
            logger.warning(f"代码框输入校验失败(第{attempt}/{MAX_CODE_INPUT_RETRIES}次): "
                           f"期望 {stock_code} 实际读到 {got!r}，重试")

        raise RuntimeError(f"代码框输入{MAX_CODE_INPUT_RETRIES}次仍无法确认标的"
                           f"（期望 {stock_code}，最后一次读到 {last!r}），拒绝下单")

    def _wait_for_price_stable(self, stock_code, timeout=8.0):
        """等 Edit2 实时价刷新并稳定：OCR 读到合法价格(>0)且连续 2 次相同即提前返回 True。
        OCR 失败/超时返回 False，调用方走原 sleep(5) 兜底——判据失败绝不阻断下单。

        ⚠️ 本方法**不校验标的**：它只认「Edit2 有个 >0 的价格且连续两次相同」，
        上一只标的残留的旧价天然满足这两个条件。标的正确性由 _input_stock_code 的
        OCR 读回校验负责（2027-01-01 真机实测：旧路径 5 只连测成功率仅 1/5，失败时
        本方法会读到旧标的价并返回 True 假阳性）。日志里不打印「{stock_code}=价格」
        这种会被误读成「已校验该标的」的措辞。"""
        rect = self._get_edit2_rect()
        if not rect:
            logger.warning("未定位到 Edit2 价格框，降级为 sleep 等待行情")
            return False

        def _read_price():
            price_str = self._ocr_price_from_rect(rect)
            if not price_str:
                return None
            try:
                p = float(price_str)
            except (TypeError, ValueError):
                return None
            return p if p > 0 else None

        prev = None
        stable = 0
        t0 = time.time()
        while time.time() - t0 < timeout:
            price = _read_price()
            if price is not None:
                if prev is not None and abs(price - prev) < 1e-6:
                    stable += 1
                    if stable >= 1:  # 本次与上一次相同 = 连续 2 次稳定
                        logger.info(f"行情价格已稳定: {price} (耗时 {time.time() - t0:.1f}s；"
                                    f"标的 {stock_code} 的正确性已由代码框 OCR 校验)")
                        return True
                else:
                    stable = 0
                    prev = price
            time.sleep(0.5)
        logger.warning(f"行情价格 {timeout}s 内未稳定(最后读到 {prev})，降级继续")
        return False

    def solve_captcha(self, max_retries=3):
        """若存在验证码对话框则自动 OCR 解题。返回 (was_present, solved)。

        流程：检测对话框 → 定位验证码图片 → OCR → 填入 → 点确定 → 校验主窗口恢复。
        识别为空/失败则点击验证码图片刷新换码重试，最多 max_retries 次（避免暴力刷锁账户）。
        成功标志：主窗口 is_enabled()==True；失败标志：'验证码错误!!' Static 变可见。
        """
        win = self._ensure_trade_window()
        dlg_info = self._find_captcha_dialog()
        if not dlg_info:
            return False, True
        hwnd, _ = dlg_info
        dlg = self.app.window(handle=hwnd)
        for attempt in range(1, max_retries + 1):
            try:
                edit = dlg.child_window(class_name="Edit")
                edit.set_edit_text("")
                time.sleep(0.2)
            except Exception as e:
                logger.warning(f"验证码清输入框失败: {e}")

            img_rect = self._find_captcha_image_rect(hwnd)
            if not img_rect:
                logger.warning(f"验证码第{attempt}次：未定位到图片控件，等1s")
                time.sleep(1)
                continue

            code = self._ocr_captcha_code(img_rect)
            if not code or len(code) < 3:
                logger.info(f"验证码第{attempt}次：OCR 无有效码({code!r})，点击刷新换码")
                pg.click((img_rect[0] + img_rect[2]) // 2, (img_rect[1] + img_rect[3]) // 2)
                time.sleep(1.5)
                continue

            try:
                edit.set_edit_text("")
                time.sleep(0.15)
                edit.type_keys(code, with_spaces=False)
            except Exception as e:
                logger.warning(f"验证码输入失败: {e}")
                time.sleep(1)
                continue
            time.sleep(0.4)
            try:
                dlg.child_window(title="确定", class_name="Button").click_input()
            except Exception as e:
                logger.warning(f"验证码点确定失败: {e}")
                continue
            time.sleep(2.5)

            try:
                if win.is_enabled():
                    logger.info(f"✅ 验证码第{attempt}次解题成功 code={code!r}")
                    return True, True
            except Exception:
                pass
            if self._is_captcha_error_visible(hwnd):
                logger.info(f"验证码第{attempt}次 code={code!r} 错误，点击刷新换码重试")
                pg.click((img_rect[0] + img_rect[2]) // 2, (img_rect[1] + img_rect[3]) // 2)
                time.sleep(1.5)
                continue
            logger.info(f"验证码第{attempt}次：未恢复也未报错，等1.5s复查")
            time.sleep(1.5)

        logger.warning(f"验证码达到最大重试 {max_retries} 次，停止")
        return True, False


    # ── 基础设施层 ── 启动/重启交易主界面窗口，被导航层和动作层依赖
    #    主线归属：阶段①拉起交易端；失败契约：三层策略逐级降级，最重一层杀进程重拉同花顺

    def _is_xiadan_running(self):
        """检测 xiadan.exe 进程是否存在（通过 tasklist）"""
        try:
            result = subprocess.run(
                ['tasklist', '/FI', 'IMAGENAME eq xiadan.exe'],
                capture_output=True, text=True, timeout=3
            )
            return 'xiadan.exe' in result.stdout
        except Exception:
            return False

    def _activate_trade_window(self):
        """connect + set_focus + maximize + ShowWindow，确保交易窗口全屏置顶。
        所有路径最终都会调这个，保证截图/点击坐标基于全屏。
        失败安全：connect/window/wait 抛异常时只打 warning 返回 False，不抛出——
        外层调完都有就绪检测兜底，这里是加速而非唯一判据。返回 True 表示成功。"""
        try:
            self.app = Application(backend='win32').connect(path='xiadan.exe')
            self.trade_window = self.app.window(title=u"网上股票交易系统5.0")
            self.trade_window.wait('exists', timeout=10)
            try: self.trade_window.set_focus()
            except Exception: pass
            time.sleep(0.3)
            self._maximize_and_verify()
            try: win32gui.ShowWindow(self.trade_window.handle, win32con.SW_SHOW)
            except Exception: pass
            time.sleep(1)
            return True
        except Exception as e:
            logger.warning(f"激活交易主界面窗口失败: {e}")
            return False

    def _is_trade_window_fullscreen(self):
        """窗口矩形是否占满屏幕（宽高均 ≥ 屏幕 90%）。
        用 rect 比对而非 is_maximized()：交易主界面窗口为自绘窗口，maximize 状态可能不准确，
        rect 是最直接的事实。任务栏占去部分高度，故阈值取 0.9 而非 1.0。"""
        try:
            left, top, right, bottom = win32gui.GetWindowRect(self.trade_window.handle)
            screen_w, screen_h = pg.size()
            return (right - left) >= screen_w * 0.9 and (bottom - top) >= screen_h * 0.9
        except Exception:
            return False

    def _maximize_and_verify(self):
        """最大化交易窗口并验证确实全屏，未达标则重试一次。
        背景：交易主界面窗口为自绘窗口，maximize 消息可能被静默吞掉而窗口仍是还原态——
        此时 trade_window_ready_icon 仍可见（路径①会误判就绪），但固定坐标的
        截图/点击会错位。验证失败只打日志不阻断：大部分 locateOnScreen 操作对
        非全屏鲁棒，阻断反而可能让本可成功的交易失败；真正依赖全屏坐标的
        take_stock_screenshots 会在日志里看到这条 error 提醒。"""
        for attempt in range(2):
            try:
                self.trade_window.maximize()
            except Exception:
                pass
            time.sleep(0.4)
            if self._is_trade_window_fullscreen():
                return True
            logger.warning(f"交易窗口未全屏(第{attempt + 1}次)，重试 maximize")
        logger.error("交易窗口 maximize 后仍未全屏，固定坐标操作可能错位")
        return False

    def _kill_xiadan(self):
        """直接 taskkill 杀掉 xiadan.exe，确保进程完全消失才返回。
        用 taskkill 而非托盘退出：托盘图标经常在交易主界面窗口不在前台时找不到。
        数据安全由「同花顺主程序间接启动交易端」保证，xiadan 只承载交易界面。"""
        subprocess.run(['taskkill', '/F', '/IM', 'xiadan.exe'], capture_output=True)

        # 等进程真的退干净（否则下次启动可能写坏账户配置）
        start = time.time()
        while time.time() - start < 20:
            if not self._is_xiadan_running():
                logger.info(f"交易主界面窗口进程已退出,耗时 {time.time() - start:.1f}s")
                return
            time.sleep(1)
        logger.warning("等待交易主界面窗口进程退出超时，继续尝试启动")

    def _is_main_window_ready(self):
        """主界面就绪检测：trade_window_ready_icon.png 出现。失败安全返回 False。"""
        try:
            return bool(pg.locateOnScreen(
                str(ASSETS_GUI_TRADE_DIR / "trade_window_ready_icon.png"), confidence=0.8))
        except Exception:
            return False

    def start_trade_app(self):
        """启动交易主界面窗口并确保进入主交易界面。

        三层逻辑，从轻到重（触发场景互斥，按顺序尝试，命中即返回）：
        ①【最轻·99%常态】就绪图标已在屏幕 → 窗口已可见，激活即返回，不碰进程
        ②【中间·进程活着但窗口不可见】进程在跑但图标不见了 → 先激活 + 再测图标验证，
           救不活才杀进程（处理被最小化 / 被主程序盖住 / 句柄失效等情况）
        ③【最重·进程挂了或没跑】杀 xiadan 重拉同花顺 → 点任务栏图标启动 →
           等 order_button → 点进交易界面 → 等就绪图标

        用同花顺主程序间接打开交易端，避免直接启动 xiadan.exe 导致账号数据丢失。
        失败则杀掉 xiadan 重头再来，没有次数上限。
        无论哪条路径，返回前交易窗口都保证全屏置顶。
        """
        while True:
            try:
                # ── ①【最轻·99%常态】就绪图标已在屏幕 → 窗口已可见，激活即返回，不碰进程 ──
                if self._is_main_window_ready():
                    logger.info("交易主界面窗口已就绪，激活窗口")
                    self._activate_trade_window()
                    return

                # ── ②【中间·进程活着但窗口不可见】先激活 + 再测图标验证，救不活才杀进程 ──
                if self._is_xiadan_running():
                    logger.info("xiadan 进程存在，尝试激活交易窗口到前台")
                    self._activate_trade_window()

                    # 拉到前台后再测 trade_window_ready_icon
                    if self._is_main_window_ready():
                        logger.info("激活后交易主界面窗口就绪")
                        return

                    # 拉到前台还是找不到？这个进程有问题，杀了重来
                    logger.warning("激活后主界面仍不可见，杀掉重来")
                    self._kill_xiadan()

                # ── ③【最重·进程挂了或没跑】杀进程重拉同花顺，从任务栏图标启动 → 等就绪图标 ──
                ths_box = pg.locateOnScreen(
                    str(ASSETS_GUI_TRADE_DIR / "ths_icon.png"), confidence=0.8
                )
                pg.click(ths_box)
                # 鼠标移开任务栏图标，避免下次循环 locateOnScreen 被自己挡住
                pg.moveTo(ths_box.left - 30, ths_box.top + ths_box.height // 2)
                logger.info("已点击同花顺任务栏图标，等待主程序窗口激活...")

                # connect 同花顺主程序，确保窗口最大化在前台（order_button 才会出现在屏幕上）
                try:
                    ths_app = Application(backend='win32').connect(path='hexin.exe')
                    # 按标题定位主窗口：hexin 同时存在 60+ 顶层窗口（解盘/tip/覆盖层等），
                    # top_window() 按 Z-order 取最顶，弹窗抢占时会拿错 → 改用标题过滤，确定性命中
                    ths_win = None
                    for w in ths_app.windows():
                        if "同花顺" in (w.window_text() or ""):
                            ths_win = w
                            break
                    if ths_win is None:
                        raise RuntimeError("未找到标题含「同花顺」的主窗口")
                    try: ths_win.set_focus()
                    except Exception: pass
                    time.sleep(0.3)
                    try: ths_win.maximize()
                    except Exception: pass
                    logger.info("同花顺主程序窗口已激活")
                except Exception as e:
                    logger.warning(f"连接同花顺主程序失败（可能尚未启动）: {e}")

                # 等同花顺主程序加载出 order_button（委托按钮）
                start = time.time()
                order_btn = None
                while time.time() - start < 30:
                    time.sleep(1)
                    try:
                        order_btn = pg.locateOnScreen(
                            str(ASSETS_GUI_TRADE_DIR / "order_button.png"), confidence=0.8
                        )
                        break
                    except pg.ImageNotFoundException:
                        pass
                if not order_btn:
                    raise RuntimeError("等待同花顺主程序登录超时，order_button.png 未出现")
                logger.info(f"同花顺主程序登录成功，耗时 {time.time() - start:.1f}s")

                # 点击「委托」按钮 → 直接进入交易界面
                pg.click(order_btn)
                # 鼠标移开委托按钮，避免交易界面加载期间被挡
                pg.moveTo(order_btn.left - 30, order_btn.top + order_btn.height // 2)
                logger.info("已点击委托按钮，等待交易界面加载...")

                # 等交易界面的 trade_window_ready_icon.png 出现
                start = time.time()
                while time.time() - start < 30:
                    time.sleep(1)
                    if self._is_main_window_ready():
                        logger.info(f"交易主界面窗口就绪，耗时 {time.time() - start:.1f}s")
                        # 激活新窗口到全屏最前
                        self._activate_trade_window()
                        return
                raise RuntimeError("等待交易界面加载超时")

            except Exception as e:
                logger.warning(f"启动交易主界面窗口失败，杀掉重来... ({type(e).__name__}: {e})")
                self._kill_xiadan()


    # ── 导航层 ── 账户切换，依赖基础设施层，被动作层和编排层依赖
    #    主线归属：阶段②选账户+登录；失败契约：非法账户标识立即停手，重启累计 3 轮放弃

    def _find_login_dialog(self):
        """定位登录弹窗：顶层 #32770 空标题、宽 800~1000 高 500~650，且子控件含可见 Button「登录」。
        返回 (hwnd, rect) 或 None。靠「含可见登录按钮」与复制验证码弹窗（只含确定/取消）区分。"""
        found = []

        def _cb(hwnd, _):
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return
                if win32gui.GetClassName(hwnd) != "#32770":
                    return
                if win32gui.GetWindowText(hwnd):
                    return
                rect = win32gui.GetWindowRect(hwnd)
            except Exception:
                return
            w, h = rect[2] - rect[0], rect[3] - rect[1]
            if not (800 <= w <= 1000 and 500 <= h <= 650):
                return
            kids = []
            try:
                win32gui.EnumChildWindows(hwnd, lambda c, _: kids.append(c), None)
            except Exception:
                return
            for c in kids:
                try:
                    if win32gui.GetClassName(c) == "Button" and win32gui.IsWindowVisible(c) \
                            and (win32gui.GetWindowText(c) or "") == "登录":
                        found.append((hwnd, rect))
                        return
                except Exception:
                    pass

        try:
            win32gui.EnumWindows(_cb, None)
        except Exception:
            pass
        return found[0] if found else None

    def _is_login_captcha_visible(self, login_hwnd):
        """检测登录弹窗内图形登录验证码是否已触发：可见控件文本（去空格去冒号）精确等于「验证码」。
        必须精确匹配而非包含——「短信验证码」也含「验证码」三字，一旦误判会去解不存在的图形码。
        登录弹窗默认含两个隐藏的图形验证码控件（top>800），必须判 is_visible 过滤。"""
        vis = []

        def _cb(hwnd, _):
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return
                cls = win32gui.GetClassName(hwnd)
                if cls not in ("Static", "ComboBox"):
                    return
                t = (win32gui.GetWindowText(hwnd) or "").replace(" ", "").rstrip(":：")
                if t == "验证码":
                    vis.append(t)
            except Exception:
                pass

        try:
            win32gui.EnumChildWindows(login_hwnd, _cb, None)
        except Exception:
            pass
        return bool(vis)

    def _is_sms_captcha_visible(self, login_hwnd):
        """检测登录弹窗内短信验证码是否已触发：可见控件文本含「短信验证码」。
        触发后必须人工收短信，自动化无法处理，按安全边界立即停手恢复，绝不尝试解题。"""
        vis = []

        def _cb(hwnd, _):
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return
                t = (win32gui.GetWindowText(hwnd) or "").replace(" ", "")
                if "短信验证码" in t:
                    vis.append(t)
            except Exception:
                pass

        try:
            win32gui.EnumChildWindows(login_hwnd, _cb, None)
        except Exception:
            pass
        return bool(vis)

    def _find_login_captcha_edit(self, login_hwnd):
        """定位登录验证码输入框：登录弹窗内 top 最大的可见 Edit（账号/密码框在其上方）。"""
        try:
            dlg = Application(backend="win32").connect(handle=login_hwnd).window(handle=login_hwnd)
        except Exception:
            return None
        candidates = []
        for ctrl in dlg.descendants():
            try:
                if ctrl.class_name() == "Edit" and ctrl.is_visible():
                    candidates.append((ctrl.rectangle().top, ctrl))
            except Exception:
                pass
        if not candidates:
            return None
        candidates.sort(key=lambda x: x[0])
        return candidates[-1][1]

    def _find_login_password_edit(self, login_hwnd):
        """定位登录密码框：可见 Edit 按 top 升序的第 2 个
        （[0]=账号框 top 最小、[1]=密码框、[2]=验证码框若可见）。排序稳定，不依赖验证码是否可见。"""
        try:
            dlg = Application(backend="win32").connect(handle=login_hwnd).window(handle=login_hwnd)
        except Exception:
            return None
        candidates = []
        for ctrl in dlg.descendants():
            try:
                if ctrl.class_name() == "Edit" and ctrl.is_visible():
                    candidates.append((ctrl.rectangle().top, ctrl))
            except Exception:
                pass
        candidates.sort(key=lambda x: x[0])
        return candidates[1][1] if len(candidates) >= 2 else None

    def _fill_login_password(self, login_hwnd, account_type):
        """填入交易密码到登录密码框。仅当密码框为空时才填——xiadan 通常会记住并自动填入
        交易密码（实测：常态选完账户即自动登录，第四段整段跳过），只有被验证码/风控卡住
        且密码框为空时才需要我们兜底。若 xiadan 已填，绝不重填，避免用 CSV 里可能过期的
        密码覆盖掉正确密码。密码仅在内存流转，绝不打日志/写文件/落盘。"""
        edit = self._find_login_password_edit(login_hwnd)
        if edit is None:
            logger.warning("未定位到登录密码输入框，跳过填密码")
            return
        # 先看密码框是否已有内容：xiadan 已自动填就跳过；读文本异常也保守跳过，不破坏已有内容
        try:
            existing = (win32gui.GetWindowText(edit.handle) or "").strip()
        except Exception:
            existing = ""
        if existing:
            logger.info(f"账户 {account_type} 密码框已有内容（xiadan 已填），跳过重填")
            return
        password = get_account_password(account_type)
        if not password:
            logger.warning(f"未取到账户 {account_type} 的交易密码，跳过填密码（登录可能失败）")
            return
        try:
            win32gui.ShowWindow(login_hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(login_hwnd)
            time.sleep(0.3)
            er = edit.rectangle()
            pg.click((er.left + er.right) // 2, (er.top + er.bottom) // 2)
            time.sleep(0.25)
            pg.hotkey("ctrl", "a")
            time.sleep(0.1)
            pg.press("delete")
            time.sleep(0.1)
            pg.write(password, interval=0.05)
            time.sleep(0.3)
            logger.info(f"已填入账户 {account_type} 的交易密码（密码不记录）")
        except Exception as e:
            logger.warning(f"填入交易密码失败: {e}")

    def _solve_login_captcha(self, login_hwnd, max_retries=3):
        """登录验证码解题：定位图片 → OCR 多变体 → 填入 → 点登录 → 校验主界面，最多 max_retries 次。
        每次未成功主动点图刷新换码，避免同图反复 OCR 死循环。返回 True=主界面就绪。"""
        try:
            dlg = Application(backend="win32").connect(handle=login_hwnd).window(handle=login_hwnd)
        except Exception as e:
            logger.warning(f"连接登录弹窗失败: {e}")
            return False
        for attempt in range(1, max_retries + 1):
            # pg.click 不会自动激活窗口，必须先把登录弹窗拉到前台，否则点击落不到输入框
            try:
                win32gui.ShowWindow(login_hwnd, win32con.SW_RESTORE)
                win32gui.SetForegroundWindow(login_hwnd)
                time.sleep(0.3)
            except Exception:
                pass
            img_rect = self._find_captcha_image_rect(login_hwnd)
            if not img_rect:
                logger.info(f"登录验证码第{attempt}次：未定位到图片，等1s")
                time.sleep(1)
                continue
            code = self._ocr_captcha_code(img_rect)
            if not code or len(code) < 3:
                logger.info(f"登录验证码第{attempt}次：OCR 无有效码({code!r})，刷新换码")
                try:
                    pg.click((img_rect[0] + img_rect[2]) // 2, (img_rect[1] + img_rect[3]) // 2)
                except Exception:
                    pass
                time.sleep(1.5)
                continue
            edit = self._find_login_captcha_edit(login_hwnd)
            if edit is None:
                logger.warning(f"登录验证码第{attempt}次：未定位到输入框")
                time.sleep(1)
                continue
            try:
                er = edit.rectangle()
                pg.click((er.left + er.right) // 2, (er.top + er.bottom) // 2)
                time.sleep(0.25)
                pg.hotkey("ctrl", "a")
                time.sleep(0.1)
                pg.press("delete")
                time.sleep(0.1)
                pg.write(code, interval=0.05)
                time.sleep(0.3)
            except Exception as e:
                logger.warning(f"登录验证码输入失败: {e}")
                time.sleep(1)
                continue
            time.sleep(0.4)
            try:
                dlg.child_window(title="登录", class_name="Button").click_input()
            except Exception as e:
                logger.warning(f"点登录按钮失败: {e}")
                continue
            time.sleep(3)
            if self._is_main_window_ready():
                logger.info(f"✅ 登录验证码第{attempt}次解题成功 code={code!r}")
                return True
            logger.info(f"登录验证码第{attempt}次 code={code!r} 未成功，刷新换码重试")
            try:
                pg.click((img_rect[0] + img_rect[2]) // 2, (img_rect[1] + img_rect[3]) // 2)
            except Exception:
                pass
            time.sleep(1.5)
        logger.warning(f"登录验证码达到最大重试 {max_retries} 次，停止")
        return False

    def select_account_action(self, account_type):
        """切换股票账户（start_trade_app 已保证交易主界面窗口在主界面）

        四段流程：
        第一段：主界面 → 点 login_account.png 进入登录界面
        第二段：登录界面 → 点 select_account.png 打开账户下拉列表
        第三段：账户列表 → 专属截图模板匹配选目标账户（confidence=0.95，见下方说明）并点击
        第四段：选完账户 → 先等自动登录宽限（所有账户勾了记忆密码+自动登录都会自动登录，
                快则 <2s 慢则 20s+）；宽限到仍未就绪才走手动兜底：触发图形验证码自动解题、
                短信验证码安全停手、无验证码则填密码+点「登录」提交

        超时重启策略：任何一步等 30s 还找不到图片
        → start_trade_app 重启（杀干净 + 拉全新实例 + 等自动登录完成）
        → 重走大循环。
        第三段是二级菜单（列表可能意外关了），只需重开列表，不重启交易主界面窗口。
        """

        # 入口校验：非法 account_type（拼写错 / 漏配 / 大小写不符）立刻拦下，
        # 绝不让它走到第三段"截图缺失还静默继续"——那会在当前已登录的错误账户下单。
        if account_type not in get_valid_account_keys():
            logger.error(
                f"非法账户标识 [{account_type}]，合法值: {get_valid_account_keys()}，"
                f"放弃选账户，避免静默错账户下单"
            )
            return False

        # ── 大循环：任何一步超时重启后，回这里重走完整三段流程 ──
        restart_rounds = 0
        while True:
            # ── 第一段：主界面 → 登录界面 ──
            # start_trade_app 刚验证过 login_account.png 存在，正常情况下这里立刻能找到
            first_fail = None
            while True:
                try:
                    time.sleep(1)
                    pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "login_account.png"), confidence=0.8))
                    # 登录弹窗渲染有延迟：点完 login_account 后 select_account.png 不是
                    # 立即可见，实测需 ~2s 才出现。在此静默轮询等它出现（最多 5s），避免
                    # 第二段第一次必扑空、打 "打开账户列表失败" 警告并浪费 ~2-3s 重试。
                    # 等不到不抛异常、不打日志，由第二段原有的 30s 重试循环保底，行为不变。
                    _render_t0 = time.time()
                    while time.time() - _render_t0 < 5:
                        try:
                            if pg.locateOnScreen(str(ASSETS_GUI_TRADE_DIR / "select_account.png"), confidence=0.8) is not None:
                                break
                        except Exception:
                            pass
                        time.sleep(0.5)
                    break
                except Exception as e:
                    if first_fail is None:
                        first_fail = time.time()
                    elapsed = time.time() - first_fail
                    if elapsed > 30:
                        logger.warning(f"等待登录按钮超时({elapsed:.1f}s),重启交易主界面窗口...")
                        first_fail = None
                        self.start_trade_app()
                        restart_rounds += 1
                        if restart_rounds >= MAX_ACCOUNT_RESTART_ROUNDS:
                            logger.error(f"切换账户连续重启{restart_rounds}次仍未就绪，放弃选账户({account_type})，避免卡死主循环")
                            return False
                    else:
                        logger.warning(f"点击重新登录按钮失败,重试中... ({elapsed:.1f}s)")

            # ── 第二段：登录界面 → 打开账户列表 ──
            first_fail = None
            need_restart = False
            while True:
                try:
                    time.sleep(1)
                    box = pg.locateOnScreen(str(ASSETS_GUI_TRADE_DIR / "select_account.png"), confidence=0.8)
                    pg.click(box)
                    pg.moveTo(box.left - 50, box.top + box.height // 2)
                    break
                except Exception as e:
                    if first_fail is None:
                        first_fail = time.time()
                    elapsed = time.time() - first_fail
                    if elapsed > 30:
                        logger.warning(f"等待账户下拉按钮超时({elapsed:.1f}s),重启交易主界面窗口重走流程...")
                        self.start_trade_app()
                        restart_rounds += 1
                        if restart_rounds >= MAX_ACCOUNT_RESTART_ROUNDS:
                            logger.error(f"切换账户连续重启{restart_rounds}次仍未就绪，放弃选账户({account_type})，避免卡死主循环")
                            return False
                        need_restart = True
                        break
                    else:
                        logger.warning(f"打开账户列表失败,等待加载... ({elapsed:.1f}s)")

            if need_restart:
                continue

            # ── 第三段：账户列表 → 截图模板匹配选目标账户 ──
            # 每个账户一张专属截图（account_xxx.png），模板匹配不会错选同券商其他账户——
            # 但前提是 confidence 必须设得足够高。实测信达A/B两张截图 NCC 相似度 0.92，
            # 阈值若 ≤0.92，信达B的模板会同时命中上方的信达A那行，locateCenterOnScreen
            # 返回第一个(上方)=信达A → 静默错选账户。故固定 0.95：正确匹配≈0.98(抖动后仍>0.95)，
            # 误匹配相邻行≈0.92(<0.95 被过滤)。二级菜单意外关了就重开列表，不重启交易主界面窗口。
            match_attempts = 0
            match_restart = False
            while True:
                try:
                    time.sleep(1)
                    screenshot_name = get_account_screenshot(account_type)
                    if screenshot_name is None:
                        # 截图缺失 = 映射表漏配该账户，绝不能假装选成功继续下单
                        # （否则会在当前已登录的错误账户交易）。直接阻断，让编排层放弃这笔单。
                        logger.error(f"本地映射表缺少账户 {account_type} 的截图配置，放弃选账户")
                        return False
                    else:
                        pt = pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / screenshot_name), confidence=0.95)
                        pg.click(pt)
                        logger.info(f"账户选择命中截图: {screenshot_name}")
                    break
                except Exception as e:
                    match_attempts += 1
                    logger.warning(f"选择股票账户失败,重试中(第{match_attempts}次)... ({type(e).__name__}: {e})")
                    if match_attempts >= MAX_MATCH_RETRIES:
                        # 连续匹配不到：截图模板过期/DPI变化/列表滚动，重开列表已无效，
                        # 重启交易端重走（与一二段超时策略一致）。外层 restart_rounds 兜底防无限重启。
                        logger.warning(f"账户截图匹配连续{match_attempts}次失败，重启交易主界面窗口重走...")
                        self.start_trade_app()
                        restart_rounds += 1
                        if restart_rounds >= MAX_ACCOUNT_RESTART_ROUNDS:
                            logger.error(f"切换账户连续重启{restart_rounds}次仍未就绪，放弃选账户({account_type})，避免卡死主循环")
                            return False
                        match_restart = True
                        break
                    time.sleep(1)
                    try:
                        box = pg.locateOnScreen(str(ASSETS_GUI_TRADE_DIR / "select_account.png"), confidence=0.8)
                        pg.click(box)
                        pg.moveTo(box.left - 50, box.top + box.height // 2)
                        time.sleep(1)
                    except Exception:
                        pass
            if match_restart:
                continue  # 第三段连续失败已重启，回外层大循环重走第一段

            # ── 第四段：选完账户后处理登录（自动登录宽限 / 验证码解题 / 点登录）──
            # 所有账户只要在登录界面勾了「记忆密码 + 自动登录」，xiadan 都会自动登录，
            # 但耗时不固定（实测快则 <2s，慢则 20s+）。先给足宽限等自动登录完成：
            #   宽限内就绪 = 登录成功，直接跳过所有手动操作；
            #   宽限到仍未就绪 = 自动登录真失败（网络异常 / 风控触发验证码），才走手动兜底。
            # 原实现只 sleep(2) 后单次检测，慢登录(>2s)会被误判为"登录失败"，提前闯进
            # 手动路径，制造"未取到密码 + 点登录按钮失败"的假性告警，甚至拖到 MatchError
            # 重启重走（浪费 ~2min）。用宽限循环等够时间，避免把"还没登录完"当"登录失败"。
            auto_login_grace = 20
            auto_login_done = False
            _t0 = time.time()
            while time.time() - _t0 < auto_login_grace:
                if self._is_main_window_ready():
                    auto_login_done = True
                    break
                time.sleep(1)
            if not auto_login_done:
                login = self._find_login_dialog()
                if login:
                    login_hwnd, _ = login
                    # 安全边界：短信验证码需人工收短信，自动化无法处理，立即停手恢复模拟账户
                    if self._is_sms_captcha_visible(login_hwnd):
                        logger.warning("⚠️ 登录触发短信验证码，按安全边界立即停手，恢复模拟账户")
                        self.start_trade_app()
                        return False
                    # 填入交易密码：仅当密码框为空时兜底填（xiadan 已自动填则跳过重填，见 _fill_login_password）
                    self._fill_login_password(login_hwnd, account_type)
                    if self._is_login_captcha_visible(login_hwnd):
                        logger.info("登录触发图形验证码，自动解题")
                        self._solve_login_captcha(login_hwnd)
                    else:
                        try:
                            dlg = Application(backend="win32").connect(handle=login_hwnd).window(handle=login_hwnd)
                            dlg.child_window(title="登录", class_name="Button").click_input()
                            logger.info("已点击登录按钮")
                        except Exception as e:
                            logger.warning(f"点登录按钮失败: {e}")

            # 四段全部成功 → 等交易主界面完全渲染好再往下走
            first_fail = None
            confirm_ok = False
            while True:
                if self._is_main_window_ready():
                    self._activate_trade_window()
                    confirm_ok = True
                    break
                if first_fail is None:
                    first_fail = time.time()
                elapsed = time.time() - first_fail
                if elapsed > 30:
                    logger.warning(f"等待交易主界面就绪超时({elapsed:.1f}s),重启交易主界面窗口重走流程...")
                    first_fail = None
                    confirm_ok = False
                    self.start_trade_app()
                    restart_rounds += 1
                    if restart_rounds >= MAX_ACCOUNT_RESTART_ROUNDS:
                        logger.error(f"切换账户连续重启{restart_rounds}次仍未就绪，放弃选账户({account_type})，避免卡死主循环")
                        return False
                    need_restart = True
                    break
                else:
                    logger.warning(f"等待交易主界面就绪中... ({elapsed:.1f}s)")
                time.sleep(1)

            if confirm_ok:
                break
            if need_restart:
                continue

        return True


    # ── 动作层 ── 下单操作，依赖上面所有层，被编排层依赖
    #    主线归属：阶段③下单；失败契约：弹窗清场 continue 累计 10 轮放弃，异常重启累计 3 次放弃

    def _do_buy_order(self, stock_code, account_type, buy_ratio, buy_quantity, use_ratio_button=True):
        """执行买入操作

        【两种下单方式（代码都保留，未来切换方便）】
        - use_ratio_button=True（默认）：点击交易主界面窗口 UI 的仓位比例按钮（1/1、1/2 等）
            由交易主界面窗口根据**下单那一刻的实时价格和可用资金**自行计算可买数量。
            这是更安全的默认方式：因为从程序获取行情tick到实际点下单有时间差，
            期间价格可能变动，程序按历史价格算好的 buy_quantity 可能因资金不足
            被拒单，而交易主界面窗口 UI 比例按钮会实时重算可买数量，确保能顺利成交。
        - use_ratio_button=False：直接输入具体买入数量 Edit3
            适合严格控制买入股数的回测或人工复核场景。
        价格无需手动设置：交易主界面窗口输入股票代码后 Edit2 会自动刷新为当前实时价。

        【成功判据（点「买入」后三道复核，缺一即判失败）】
        1. 数量复核：点「买入」前 OCR 确认数量框已填入正整数（比例按钮算出 0 股 /
           数量输入未生效 → 客户端静默无反应，是唯一能发现该形态的途径）
        2. 弹窗防线：点「买入」前清一次模态提示框（否则硬件点击被禁用窗口吞掉、不抛异常）
        3. 拒单检测：点完「买入」后轮询客户端拒单弹窗（异步弹出，实测约 5.8s）
        返回 True 仅代表「客户端已受理且未拒单」，不代表已成交（非交易时段只挂委托）。
        """
        order_attempts = 0
        popup_rounds = 0
        while True:
            try:
                # 循环顶部先清一次弹窗：覆盖"上一轮残留 / 启动时即弹出"的情况——
                # 否则连点获取焦点、F1 切页都会在弹窗遮挡下白做一轮，才被下方切页后检查兜住。
                # 切页后那道防线保留，切页动作本身也可能触发弹窗。
                # ⚠️ continue 路径必须计次：弹窗关不掉时它既不抛异常也不进 except，
                # 只计数 order_attempts 的旧实现会无限空转卡死主循环。
                if self.detect_and_dismiss_blocking_popups():
                    popup_rounds += 1
                    if popup_rounds >= MAX_POPUP_CLEAR_RETRIES:
                        logger.error(f"买入下单累计{popup_rounds}轮检测到遮挡弹窗未消除，放弃本笔单({stock_code} {account_type})，避免无限空转卡死主循环")
                        return False
                    continue
                # 连点 3 次主窗口：pywinauto click_input 对交易主界面窗口自绘控件偶发不生效，
                # 连点是冗余保底，确保窗口真正获得输入焦点（后面 F1 才会切到买入页）
                self.app["网上股票交易系统5.0"].click_input()
                self.app["网上股票交易系统5.0"].click_input()
                self.app["网上股票交易系统5.0"].click_input()

                time.sleep(1)  # 等窗口焦点稳定，否则 F1 可能落到上一个窗口

                # 按 F1 ×3 切到买入页（冗余保底，自绘菜单偶发丢按键）
                self.app["网上股票交易系统5.0"].type_keys('{F1}')
                self.app["网上股票交易系统5.0"].type_keys('{F1}')
                self.app["网上股票交易系统5.0"].type_keys('{F1}')

                time.sleep(1)  # 等买入页渲染完成（自绘页加载无信号可查，只能等足时间）

                # 检查是否出现Begin failed!窗口 / 一键打新窗口（切页动作本身也可能触发弹窗）
                if self.detect_and_dismiss_blocking_popups():
                    popup_rounds += 1
                    if popup_rounds >= MAX_POPUP_CLEAR_RETRIES:
                        logger.error(f"买入下单累计{popup_rounds}轮检测到遮挡弹窗未消除，放弃本笔单({stock_code} {account_type})，避免无限空转卡死主循环")
                        return False
                    continue  # 弹窗已处理，重走下单流程

                # 输入股票代码：以「OCR 读回与目标逐字符一致」为唯一成功判据。
                # 旧实现 win["Edit"].click_input()×3 + win.type_keys() 实测不可靠聚焦
                # （5 只连测成功率仅 1/5），失败时静默停在上一只标的、价格判据还给假阳性，
                # 会在错误标的上继续下单。失败抛 RuntimeError → 走下方 except 重启契约。
                self._input_stock_code(stock_code)

                # 等 Edit2 实时价刷新稳定：优先用 OCR 判据提前结束，行情快时 1~2s 继续；
                # OCR 失败/超时降级为 sleep(5) 兜底，判据本身绝不阻断下单
                if not self._wait_for_price_stable(stock_code, timeout=8.0):
                    time.sleep(5)

                if use_ratio_button:
                    # ===== 方式A：点击UI仓位比例按钮（默认方式，按实时价格计算可买数量）=====
                    self.app["网上股票交易系统5.0"][buy_ratio].click_input()
                    self.app["网上股票交易系统5.0"][buy_ratio].click_input()
                    self.app["网上股票交易系统5.0"][buy_ratio].click_input()
                else:
                    # ===== 方式B：直接输入具体买入数量（代码保留，方便切换）=====
                    self.app["网上股票交易系统5.0"]["Edit3"].click_input()
                    # 连续发送退格键（例如10次，确保清空）
                    for _ in range(10):
                        self.app["网上股票交易系统5.0"]["Edit3"].type_keys('{BACKSPACE}')
                    # 输入新数量（int → str，pywinauto type_keys 要求字符串）
                    self.app["网上股票交易系统5.0"].type_keys(str(buy_quantity))

                time.sleep(1)  # 等交易主界面窗口按实时价+可用资金算出可买数量并填入 Edit3

                # ===== 数量复核闸：确认数量框已填入正整数，否则绝不点「买入」 =====
                # 2027-01-01 真机实测：资金买不起 1 手时比例按钮填 0 股（框为空），点「买入」
                # 客户端静默无反应、连弹窗都不弹 → 旧实现 return True 属假成功。此闸是
                # 该形态的唯一拦截点（_detect_order_rejected 依赖弹窗，此处根本无弹窗）。
                if not self._confirm_order_quantity_filled():
                    return False

                # ===== 第三道防线：点「买入」前清一次通用提示框 =====
                # 与卖出侧对称。前两道防线（循环顶部 / F1 切页后）都早于「输入数量→点买入」
                # 这一段，而模态提示框恰恰在这段之间才弹出来。模态 #32770 会把主窗口置为
                # disabled，pywinauto 的硬件点击落在被禁用窗口上被系统直接丢弃且不抛异常 →
                # 委托根本没提交，而实现仍 return True（静默假成功）。登录早已完成，
                # 登录窗口不会在场，故可安全用通用清理器通杀。
                self._dismiss_non_captcha_popups()

                self.app["网上股票交易系统5.0"]["买入"].click_input()
                self.app["网上股票交易系统5.0"]["买入"].click_input()
                self.app["网上股票交易系统5.0"]["买入"].click_input()

                # 点完「买入」不能立即 return True：客户端是异步弹窗告知结果的（2027-01-01
                # 真机实测「提示提交失败：柜台：可用余额不够。还差:146713.2」在点完买入约
                # 5.8s 才出现）。旧实现点完立即 return True，拒单被当成成功 → 持仓 CSV 凭空
                # 多一只、券商端无委托，静默分叉。卖出侧早已有这段检测，买入侧此前缺失。
                reject_text = self._detect_order_rejected()
                if reject_text:
                    logger.error(f"买入下单被客户端拒绝，判定失败({stock_code} {account_type})：{reject_text}")
                    return False
                return True  # 下单全流程无异常且无拒单提示 → 成功
            except Exception as e:
                order_attempts += 1
                logger.warning(f"买入下单pywinauto控件操作异常,重启交易主界面窗口重走流程(第{order_attempts}次)... ({type(e).__name__}: {e})")
                if order_attempts >= MAX_ORDER_RETRIES:
                    logger.error(f"买入下单连续重启{order_attempts}次仍失败，放弃本笔单({stock_code} {account_type})，避免卡死主循环")
                    return False
                self.start_trade_app()
                self.select_account_action(account_type)

    def _do_sell_order(self, stock_code, account_type, sell_ratio, sell_quantity, use_ratio_button=True):
        """执行卖出操作

        【两种下单方式（代码都保留，未来切换方便）】
        - use_ratio_button=True（默认）：点击交易主界面窗口 UI 的仓位比例按钮（1/1、1/2 等）
            由交易主界面窗口按自身实际持仓计算卖出数量。在封闭系统下这是更安全的默认，
            因为程序不校验本地记录和交易主界面窗口实际持仓是否一致。全仓卖出时，能
            保证股票账户端实际不留尾巴（含碎股），不会出现「程序以为卖光了
            但交易主界面窗口端还残留」的危险情况。
        - use_ratio_button=False：直接输入具体卖出数量 Edit3
            适合严格已知准确持仓数量、或需要精确控制卖出股数的场景。
        价格无需手动设置：交易主界面窗口输入股票代码后 Edit2 会自动刷新为当前实时价。
        """
        order_attempts = 0
        popup_rounds = 0
        while True:
            try:
                # 循环顶部先清一次弹窗：覆盖"上一轮残留 / 启动时即弹出"的情况——
                # 否则连点获取焦点、F2 切页都会在弹窗遮挡下白做一轮，才被下方切页后检查兜住。
                # 切页后那道防线保留，切页动作本身也可能触发弹窗。
                # ⚠️ continue 路径必须计次：弹窗关不掉时它既不抛异常也不进 except，
                # 只计数 order_attempts 的旧实现会无限空转卡死主循环。
                if self.detect_and_dismiss_blocking_popups():
                    popup_rounds += 1
                    if popup_rounds >= MAX_POPUP_CLEAR_RETRIES:
                        logger.error(f"卖出下单累计{popup_rounds}轮检测到遮挡弹窗未消除，放弃本笔单({stock_code} {account_type})，避免无限空转卡死主循环")
                        return False
                    continue
                # 连点 3 次主窗口：pywinauto click_input 对交易主界面窗口自绘控件偶发不生效，
                # 连点是冗余保底，确保窗口真正获得输入焦点（后面 F2 才会切到卖出页）
                self.app["网上股票交易系统5.0"].click_input()
                self.app["网上股票交易系统5.0"].click_input()
                self.app["网上股票交易系统5.0"].click_input()

                time.sleep(1)  # 等窗口焦点稳定，否则 F2 可能落到上一个窗口

                # 按 F2 ×3 切到卖出页（冗余保底，自绘菜单偶发丢按键）
                self.app["网上股票交易系统5.0"].type_keys('{F2}')
                self.app["网上股票交易系统5.0"].type_keys('{F2}')
                self.app["网上股票交易系统5.0"].type_keys('{F2}')

                time.sleep(1)  # 等卖出页渲染完成（自绘页加载无信号可查，只能等足时间）

                # 检查是否出现Begin failed!窗口 / 一键打新窗口（切页动作本身也可能触发弹窗）
                if self.detect_and_dismiss_blocking_popups():
                    popup_rounds += 1
                    if popup_rounds >= MAX_POPUP_CLEAR_RETRIES:
                        logger.error(f"卖出下单累计{popup_rounds}轮检测到遮挡弹窗未消除，放弃本笔单({stock_code} {account_type})，避免无限空转卡死主循环")
                        return False
                    continue  # 弹窗已处理，重走下单流程

                # 输入股票代码：以「OCR 读回与目标逐字符一致」为唯一成功判据。
                # 旧实现 win["Edit"].click_input()×3 + win.type_keys() 实测不可靠聚焦
                # （5 只连测成功率仅 1/5），失败时静默停在上一只标的、价格判据还给假阳性，
                # 会在错误标的上继续下单。失败抛 RuntimeError → 走下方 except 重启契约。
                self._input_stock_code(stock_code)

                # 等 Edit2 实时价刷新稳定：优先用 OCR 判据提前结束，行情快时 1~2s 继续；
                # OCR 失败/超时降级为 sleep(5) 兜底，判据本身绝不阻断下单
                if not self._wait_for_price_stable(stock_code, timeout=8.0):
                    time.sleep(5)

                if use_ratio_button:
                    # ===== 方式A：点击UI仓位比例按钮（默认方式，保证全仓卖出不留尾巴）=====
                    self.app["网上股票交易系统5.0"][sell_ratio].click_input()
                    self.app["网上股票交易系统5.0"][sell_ratio].click_input()
                    self.app["网上股票交易系统5.0"][sell_ratio].click_input()
                else:
                    # ===== 方式B：直接输入具体卖出数量（代码保留，方便切换）=====
                    self.app["网上股票交易系统5.0"]["Edit3"].click_input()
                    # 连续发送退格键（例如10次，确保清空）
                    for _ in range(10):
                        self.app["网上股票交易系统5.0"]["Edit3"].type_keys('{BACKSPACE}')
                    # 输入新数量（int → str，pywinauto type_keys 要求字符串）
                    self.app["网上股票交易系统5.0"].type_keys(str(sell_quantity))

                time.sleep(1)  # 等交易主界面窗口按实际持仓算出可卖数量并填入 Edit3

                # ===== 数量复核闸：确认数量框已填入正整数，否则绝不点「卖出」 =====
                # 2027-01-01 真机实测（原 scripts/probe_sell_zero_ratio.py，脚本已删除、结论
                # 保留；卖非持仓标的物理上不可能成交）：可卖 0 股时比例按钮**不填数量**
                # （对照组有持仓 2700 股时正常填 2700，证明探针有效），点「卖出」客户端静默
                # 无反应、连弹窗都不弹，place_sell_order 返回 True 但委托列表 0 行 → 与买入侧
                # 完全同构的假成功。
                # _detect_order_rejected 依赖弹窗，此形态根本无弹窗，故必须靠数量框本身发现。
                # 注意：卖出侧此前的推断「会弹『股票余额不足』由拒单检测兜住」已被实测否定——
                # 那只在「数量有值、柜台硬拒」时成立（原 verify_order_reject.py 场景，脚本已删除），
                # 数量为空的静默形态它兜不住。
                if not self._confirm_order_quantity_filled():
                    return False

                # ===== 第三道防线：点「卖出」前清一次通用提示框 =====
                # 前两道防线（循环顶部 / F2 切页后）都早于"输入数量→点卖出"这一段，而模态提示框
                # 恰恰在这段之间才弹出来。2027-01-01 真机时间线实测：F2 切到卖出页后约 14s 才弹
                # 「成交价格预警服务」模态框，正好落在点卖出之前；模态 #32770 会把主窗口置为
                # disabled，pywinauto 的硬件点击落在被禁用窗口上被系统直接丢弃且不抛任何异常 →
                # 委托根本没提交，而旧实现仍 return True（静默假成功，持仓 CSV 与券商实际分叉）。
                # 此处登录早已完成，登录窗口不会在场，故可安全用通用清理器通杀。
                self._dismiss_non_captcha_popups()

                self.app["网上股票交易系统5.0"]["卖出"].click_input()
                self.app["网上股票交易系统5.0"]["卖出"].click_input()
                self.app["网上股票交易系统5.0"]["卖出"].click_input()

                # 点完「卖出」不能立即 return True：客户端是异步弹窗告知结果的（2027-01-01
                # 真机实测「提交失败：股票余额不足，不允许卖空」在函数返回后才弹）。必须等结果
                # 判定，否则拒单被当成成功 → 持仓 CSV 与券商实际状态静默分叉。
                # 超时用默认 8s 而不是写死 4s：真机时间线实测弹窗曾到点完卖出 4.2s 才出现，
                # 4s 正好卡在边界上会漏判（漏判=假成功）。没有弹窗时只枚举窗口，几乎不耗时。
                reject_text = self._detect_order_rejected()
                if reject_text:
                    logger.error(f"卖出下单被客户端拒绝，判定失败({stock_code} {account_type})：{reject_text}")
                    return False
                return True  # 下单全流程无异常且无拒单提示 → 成功
            except Exception as e:
                order_attempts += 1
                logger.warning(f"卖出下单pywinauto控件操作异常,重启交易主界面窗口重走流程(第{order_attempts}次)... ({type(e).__name__}: {e})")
                if order_attempts >= MAX_ORDER_RETRIES:
                    logger.error(f"卖出下单连续重启{order_attempts}次仍失败，放弃本笔单({stock_code} {account_type})，避免卡死主循环")
                    return False
                self.start_trade_app()
                self.select_account_action(account_type)


    # ── 真实数据读回层 ── 从交易主界面窗口读真实资金/持仓/成交，替代模拟记账 ──
    #    主线归属：阶段④读回真实数据（也是阶段⑥对账的储备能力，尚未接入主链路）；失败契约：读不到返回空，不重试，重试由调用方负责

    def _dismiss_non_captcha_popups(self):
        """关掉屏幕上所有非验证码的 #32770 弹窗（功能提示/广告/限制提示），避免叠在网格前挡住点击。
        验证码弹窗交给 solve_captcha 处理，这里不动（对验证码弹窗点确定会死循环报"验证码错误!!"）。
        返回是否关了东西。"""
        dismissed = False
        for _ in range(5):
            popups = []

            def _cb(hwnd, _):
                if not win32gui.IsWindowVisible(hwnd):
                    return
                if win32gui.GetClassName(hwnd) != "#32770":
                    return
                if win32gui.GetWindowText(hwnd):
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
                if not any("验证码" in t for t in texts):
                    popups.append(hwnd)

            win32gui.EnumWindows(_cb, None)
            if not popups:
                break
            for hwnd in popups:
                closed = False
                try:
                    dlg = Application(backend="win32").connect(handle=hwnd).window(handle=hwnd)
                    for ctrl in dlg.descendants():
                        try:
                            if ctrl.class_name() == "Button" and ctrl.window_text() in ("确定", "关闭", "我知道了"):
                                ctrl.click_input()
                                closed = True
                                dismissed = True
                                break
                        except Exception:
                            continue
                except Exception:
                    pass
                if not closed:
                    try:
                        win32gui.SetForegroundWindow(hwnd)
                    except Exception:
                        pass
                    pg.press("esc")
                    dismissed = True
            time.sleep(1.0)
        return dismissed

    def _list_visible_popups(self):
        """枚举屏幕上可见的 #32770 弹窗，返回 [(hwnd, rect, child_texts)]。

        只枚举不判定：同花顺这个「提示」窗是自绘皮肤，正文读不出来。2027-01-01 真机实测
        （屏幕 2560×1600，弹窗 hwnd/class='#32770'/title=''/rect=(920,564,1640,964)）：
        屏幕截图上明明显示「提交失败：股票余额不足，不允许卖空。」，但全量枚举所有顶层窗口
        加全部子孙控件的 GetWindowText，连一个「提交失败」都匹配不到 → 正文只能靠 OCR。
        类名/标题/尺寸这三个过滤条件该弹窗全部满足，所以问题只在"读字"，不在"找窗"。
        """
        popups = []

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
            popups.append((hwnd, rect, [win32gui.GetWindowText(c) or "" for c in kids]))

        win32gui.EnumWindows(_cb, None)
        return popups

    def _ocr_popup_text(self, rect):
        """OCR 弹窗区域正文，返回原图 + 灰度放大2x 两个变体识别结果的拼接（已去空格）。

        拼接而不是"取第一个非空"：单个变体可能只识别出「提示」两个字，拼接后关键词才有机会
        完整出现，避免漏判拒单。识别失败返回空串。
        """
        ocr = self._get_ocr_engine()
        l, t, r, b = rect
        try:
            shot = pg.screenshot(region=(l, t, r - l, b - t))
        except Exception:
            return ""
        variants = [shot, shot.convert("L").resize((shot.width * 2, shot.height * 2), Image.LANCZOS)]
        parts = []
        for im in variants:
            try:
                res, _ = ocr(np.array(im))
            except Exception:
                continue
            if not res:
                continue
            ordered = sorted(res, key=lambda item: (item[0][0][1], item[0][0][0]))
            text = "".join(item[1] for item in ordered).replace(" ", "")
            if text:
                parts.append(text)
        return "".join(parts)

    def _detect_order_rejected(self, timeout=8.0, interval=0.3):
        """轮询等待「客户端拒单提示框」，命中则顺手关掉弹窗并返回其文字；无则返回空串。

        为什么必须等：点「卖出」后客户端是**异步**弹窗告知结果的（2027-01-01 真机实测：
        点完卖出到拒单框出现要 4s 左右），旧实现点完 3 次「卖出」立即 return True，既看不到
        拒单也清不掉弹窗，调用方误以为已成交 → 持仓 CSV 与券商实际状态静默分叉（假成功）。

        为什么用 OCR 而不是 GetWindowText：该提示窗是自绘皮肤，正文枚举不出来（见
        `_list_visible_popups` 的实测记录），只能对弹窗矩形截图后 OCR。

        判据只认 `_ORDER_REJECT_KEYWORDS` 的明确拒单文案：正常受理 /「委托已提交」提示不含这些
        词，不会把成功误判成失败；正文含「验证码」的弹窗直接跳过（交给 solve_captcha）。
        没有弹窗时只做窗口枚举（毫秒级），OCR 只在弹窗真的出现时才跑，不拖慢正常下单。
        """
        t0 = time.time()
        while time.time() - t0 < timeout:
            for _hwnd, rect, texts in self._list_visible_popups():
                joined = "|".join(t for t in texts if t)
                if "验证码" in joined:
                    continue
                body = self._ocr_popup_text(rect)
                if not body:
                    continue
                if "验证码" in body:
                    continue
                if any(kw in body for kw in _ORDER_REJECT_KEYWORDS):
                    self._dismiss_non_captcha_popups()
                    return body
            time.sleep(interval)
        return ""

    def _click_grid_focus(self, win):
        """动态定位主窗口下可见的 CVirtualGridCtrl 并点击其中心，验证命中后返回 True。
        固定窗口高度比例不可靠（历史页顶部有日期选择器，网格位置下移）。"""
        best = None
        best_area = 0
        try:
            for ctrl in win.descendants():
                try:
                    if ctrl.class_name() != "CVirtualGridCtrl":
                        continue
                    if not ctrl.is_visible():
                        continue
                    r = ctrl.rectangle()
                    area = (r.right - r.left) * (r.bottom - r.top)
                    if area > best_area:
                        best_area = area
                        best = r
                except Exception:
                    continue
        except Exception:
            pass
        if best is None:
            logger.warning("未找到可见 CVirtualGridCtrl 网格")
            return False
        cx = (best.left + best.right) // 2
        cy = (best.top + best.bottom) // 2

        def _hit(px, py):
            try:
                hwnd_at = win32gui.WindowFromPoint((px, py))
                return win32gui.GetClassName(hwnd_at) == "CVirtualGridCtrl" if hwnd_at else False
            except Exception:
                return False

        for offset in (0, -40, 40, -80, 80):
            pg.click(cx, cy + offset)
            time.sleep(0.6)  # 等点击生效、焦点真正落到网格，再用 WindowFromPoint 校验命中
            if _hit(cx, cy + offset):
                return True
        logger.warning(f"点击网格未命中 CVirtualGridCtrl（中心 {cx},{cy}）")
        return False

    def _read_grid_clipboard(self, focus_key=None, click_button=None):
        """剪贴板读数据网格：触发复制 → 若弹验证码则解题 → 立刻读剪贴板。

        关键机制（踩坑确认）：交易主界面窗口的复制是「延迟执行」的——按 Ctrl+C 时 App 先弹
        验证码拦截（剪贴板为空），解完验证码点确定后 App 才把数据真正写进剪贴板。
        所以解完验证码后**直接读剪贴板**，禁止再清空/重新 Ctrl+C（否则触发新验证码死循环）。
        复制前必须先关掉非验证码弹窗并让焦点命中网格，否则剪贴板空、连验证码都不触发。
        返回原始文本或空串。
        """
        win = self._ensure_trade_window()
        self._dismiss_non_captcha_popups()
        # 复制前清空旧残留（如发微信截图时的旧文本）
        pyperclip.copy("")
        time.sleep(0.3)  # 等 pyperclip 清空写入剪贴板生效
        win.click_input()
        time.sleep(0.4)  # 等主窗口获得输入焦点
        if focus_key:
            win.type_keys(focus_key)
            time.sleep(2.0)  # 等切页（F4/F5 等）后网格渲染完成
        if click_button:
            box = pg.locateOnScreen(str(ASSETS_GUI_TRADE_DIR / click_button), confidence=0.8)
            pg.click(box)
            time.sleep(2.0)  # 等按钮跳转的页面渲染完成
        # 切页后可能弹功能限制提示（如"不支持历史委托查询"），再清一次
        self._dismiss_non_captcha_popups()
        # 聚焦网格：动态定位 + 命中校验，没命中就不复制（避免读空）
        if not self._click_grid_focus(win):
            logger.warning("网格焦点未命中，网格数据读回失败")
            return ""
        pg.hotkey("ctrl", "a")
        time.sleep(0.9)  # 等全选完成
        pg.hotkey("ctrl", "c")
        time.sleep(0.9)  # 等 App 处理复制：若触发验证码此时已弹窗，否则数据已进剪贴板
        raw = pyperclip.paste() or ""
        # 复制触发了验证码 → 解题 → 解完剪贴板已有数据，直接读（不要再清空）
        was, solved = self.solve_captcha()
        if was:
            if solved:
                raw = pyperclip.paste() or raw
            else:
                logger.warning("验证码未解掉，网格数据读回失败")
                return ""
        return raw

    @staticmethod
    def _parse_clipboard_grid(raw):
        """解析剪贴板网格文本：首行表头，其余数据行，返回 list[dict]（表头为键）。"""
        if not raw:
            return []
        lines = [ln for ln in raw.replace("\r\n", "\n").split("\n") if ln.strip()]
        if len(lines) < 2:
            return []
        header = [c.strip() for c in lines[0].split("\t")]
        rows = []
        for ln in lines[1:]:
            cells = ln.split("\t")
            if len(cells) < len(header):
                cells += [""] * (len(header) - len(cells))
            rows.append(dict(zip(header, cells[:len(header)])))
        return rows

    def read_funds(self):
        """读取真实资金汇总（控件文本，不触发验证码，最稳定）。

        **必须在 F4 资金股票页调用**：以「可见的资金标签」为锚点做几何配对，非 F4 页
        资金面板整体隐藏（标签全部 is_visible()=False）→ 无锚点，直接返回 None
        （调用方自行切页后重读）。
        原因（实测 2027-01-01）：窗口里预创建了 3 组资金面板，同名标签坐标几乎叠在
        同一片区域（人民币面板 vis=1、港股面板 vis=0、另一处账户总览 vis=0），且控件
        枚举顺序**不是**几何顺序。原实现「按枚举顺序取标签后紧跟的下一个文本」在
        F4 页恰好正确，换页后顺序变化就串位：实测买入页把「当日盈亏」读成 -274.68
        （那是持仓盈亏的值，真实当日盈亏 +153.32，符号都是反的）。
        现实现：标签必须可见；在标签右侧（left >= 标签 right）、同一行（top 差 ≤ 10px）
        的控件里取最近的一个，优先取符合 `_FUND_VALUE_RE` 的数值。隐藏面板的同名标签
        因 x 坐标落在可见标签左侧而被排除，无需依赖枚举顺序。
        返回 dict，键含：可用金额 / 可取金额 / 股票市值 / 总资产 / 持仓盈亏 /
        当日盈亏 / 当日盈亏比（键已去空格归一化：控件原文「总 资 产」→「总资产」）。
        资金余额、冻结金额不在读取范围（账户内资金余额 == 可用金额 + 冻结金额，
        可用金额 + 股票市值 == 总资产 已能覆盖）。读不到返回 None。
        数据自洽校验：可用金额 + 股票市值 == 总资产。
        """
        win = self._ensure_trade_window()
        wanted = {"可用金额", "可取金额", "股票市值", "总 资 产", "总资产",
                  "持仓盈亏", "当日盈亏", "当日盈亏比"}
        items = []
        for ctrl in win.descendants():
            try:
                t = ctrl.window_text()
                if not t or not t.strip():
                    continue
                r = ctrl.rectangle()
                items.append((t.strip(), r.left, r.top, r.right, ctrl.is_visible()))
            except Exception:
                continue
        result = {}
        for label, left, top, right, vis in items:
            # 控件原文「总 资 产」带空格（MFC Static 为对齐 4 字宽度插的空格），
            # 统一去空格归一化成「总资产」，否则按 docstring 写 funds["总资产"] 会 KeyError
            key = label.replace(" ", "")
            if label not in wanted or not vis or key in result:
                continue
            cands = []
            for c_text, c_left, c_top, _c_right, _c_vis in items:
                if c_text in wanted or c_left < right or abs(c_top - top) > 10:
                    continue
                cands.append((c_left, c_text))
            if not cands:
                continue
            cands.sort()
            nums = [c for c in cands if _FUND_VALUE_RE.match(c[1])]
            result[key] = (nums[0] if nums else cands[0])[1]
        return result if result else None

    def read_positions(self):
        """读取真实持仓明细（F4 资金股份页，剪贴板读回，自动解验证码）。

        返回 list[dict]，每行一个持仓，键为表头（操作/序号/证券代码/证券名称/股票余额/
        可用余额/冻结数量/成本价/市价/盈亏/盈亏比例/当日盈亏/当日盈亏比/市值/仓位占比/
        当日买入/当日卖出/交易市场 等 19 列）。已清仓股票仍保留行（余额 0、盈亏非零）。
        调用前需确保已选好目标账户（select_account_action）。
        """
        raw = self._read_grid_clipboard(focus_key="{F4}")
        return self._parse_clipboard_grid(raw)

    def read_trades(self):
        """读取当日真实成交（点当日成交按钮，剪贴板读回，自动解验证码）。

        返回 list[dict]，每行一笔成交，键为表头（成交时间/证券代码/证券名称/
        操作/成交数量/成交均价/成交金额 等）。今日无成交则返回空列表。
        调用前需确保已选好目标账户。
        """
        raw = self._read_grid_clipboard(click_button="today_trade_log_button.png")
        return self._parse_clipboard_grid(raw)

    def read_orders(self):
        """读取当日委托（F3 撤单页，剪贴板读回，自动解验证码）。

        返回 list[dict]，每行一笔委托，键为表头（委托时间/证券代码/证券名称/操作/备注/
        委托数量/成交数量/委托价格/成交均价/撤消数量/合同编号/交易市场）。
        今日无委托则返回空列表。调用前需确保已选好目标账户。

        **这是判定下单是否真成交的最终依据**：`备注` 列是委托状态、`委托数量` vs
        `成交数量` vs `撤消数量` 可精确区分「全部成交 / 部分成交 / 未成交 / 已撤单」。
        拒单弹窗 OCR 只是过程判据（点完到弹窗超时按成功处理，静默吃掉的点击仍可能漏判），
        必须靠本方法读回的真实委托状态兜底。

        **列数注意（实测）**：表头 13 个字段，但行尾多一个制表符使字段数差 1，
        一律按表头取键，禁止按位置索引、禁止断言列数。
        """
        raw = self._read_grid_clipboard(focus_key="{F3}")
        return self._parse_clipboard_grid(raw)


    # ── 通知实现层（微信）── 阶段⑤通知的具体实现，被编排层 send_daily_trading_report 调用
    #    失败契约：发送失败跳过本轮，绝不影响交易主循环

    # ==================== 微信消息模块 ====================

    @staticmethod
    def _press_wechat_send_shortcut():
        """按下微信发送快捷键（alt+s），替代 pg.hotkey('alt', 's') 的手动按键序列。

        本函数不承载消息内容：内容由调用方先 pyperclip.copy + ctrl+v 粘进输入框，
        这里只负责触发发送。

        pyautogui.hotkey('alt', 's') 在 Windows + Electron 微信上偶尔会出现
        alt 提前释放、单独的 's' 键被注入到输入框的问题。
        这里手动控制按下/释放顺序，确保组合键原子执行。
        """
        pg.keyDown('alt')
        time.sleep(0.05)
        pg.keyDown('s')
        time.sleep(0.05)
        pg.keyUp('s')
        time.sleep(0.05)
        pg.keyUp('alt')

    def start_wechat_app(self):
        while True:
            try:
                # 尝试唤醒微信
                pg.hotkey('ctrl', 'alt', 'w')
                # 检查微信页面是否正确唤醒
                time.sleep(1)
                pg.locateCenterOnScreen(str(ASSETS_GUI_WECHAT_DIR / "wechat_account_picture.png"), confidence=0.8)
                break
            except Exception as e:
                logger.warning(f"唤醒微信失败,重试中... ({type(e).__name__})")

    def find_wechat_target(self):
        """定位微信汇报对象：搜索框输入关键字 → 点搜索结果。

        目标由本地 wechat_config.toml 的 target_mode 决定（get_wechat_target）：
        生产模式取真实联系人（关键字只存本地配置），测试模式取微信内置「文件传输助手」。
        目标不可用时返回 False，绝不拿空串去搜索——空搜索会把搜索框停在默认列表，
        模板匹配可能点到任意联系人，等于把持仓截图发给陌生人。
        返回 True = 已进入目标会话；False = 无法定位，调用方必须放弃本轮推送。
        """
        target = get_wechat_target()
        if target is None:
            logger.error("wechat_config.toml 未配置 target_search_key（生产模式），无法定位微信汇报对象，放弃本轮推送")
            return False
        target_search_key, target_screenshot = target

        while True:
            try:
                # 搜索按钮
                time.sleep(1)
                pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_WECHAT_DIR / "search_bar.png"), confidence=0.8))

                # 将搜索关键字复制到剪贴板
                time.sleep(1)
                pyperclip.copy(target_search_key)
                pg.hotkey('ctrl', 'v')
                # 选择发消息的对象
                time.sleep(1)
                pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_WECHAT_DIR / target_screenshot), confidence=0.8))

                return True
            except Exception as e:
                logger.warning(f"选择消息对象失败,重试中... ({type(e).__name__})")
                # 启动微信页面
                self.start_wechat_app()

    def select_text_bars(self):
        while True:
            try:
                # 选择对话框
                time.sleep(1)
                pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_WECHAT_DIR / "text_bar.png"), confidence=0.8))
                break
            except Exception as e:
                logger.warning(f"选择对话框失败,重试中... ({type(e).__name__})")
                # 启动微信页面
                self.start_wechat_app()
                # 找到目标对象
                self.find_wechat_target()

    def send_current_date(self):
        # 启动微信页面
        self.start_wechat_app()
        # 找到目标对象（定位失败必须放弃本轮：否则后面的粘贴会落到当前任意窗口）
        if not self.find_wechat_target():
            return
        # 选择对话框
        self.select_text_bars()

        # 将中文文本复制到剪贴板
        time.sleep(1)
        current_date = datetime.now().strftime('%Y-%m-%d')
        pyperclip.copy(f"{current_date} 股票持仓截图")
        pg.hotkey('ctrl', 'v')

        # 触发发送
        self._press_wechat_send_shortcut()

    def take_stock_screenshots(self):
        """截两张图存盘供发微信：资金股票页（today_position_data.png）+ 当日成交页（today_trade_log.png）。

        region 用固定屏幕坐标，**依赖交易窗口全屏且屏幕分辨率不变**——这也是
        _activate_trade_window 必须验证全屏的原因：窗口非全屏时坐标会错位截到空白。
        换机器 / 改分辨率 / 改交易主界面窗口字体大小时，下面注释掉的「字体大小（小）」region 需重新校准。
        """
        # 弹窗关不掉时原实现靠"递归调用自己"重试：弹窗常驻 → 无限递归 → RecursionError / 栈溢出，
        # 且整条交易主循环被一起卡死。改为有上限的循环：每轮开头清一次弹窗，清掉就重来一轮，
        # 超过 MAX_POPUP_CLEAR_RETRIES 记 error 并放弃本次截图。截图只是发微信用的旁路功能，
        # 失败可下次再截，绝不能阻塞交易主循环。
        # ⚠️ 这里的循环变量是"轮次序号"，不是下单循环里那个"弹窗累计命中次数"，两者语义不同，
        # 日志必须写"第 N 轮"，不能照抄下单侧的"累计 N 轮"。
        for round_idx in range(MAX_POPUP_CLEAR_RETRIES + 1):
            time.sleep(1)  # 等窗口稳定
            # 入口先清一次弹窗：覆盖"上一轮残留 / 启动时即弹出"的情况，避免连点、F4 切页
            # 在弹窗遮挡下白做一轮才被切页后检查兜住。切页后那道防线保留。
            if self.detect_and_dismiss_blocking_popups():
                if round_idx >= MAX_POPUP_CLEAR_RETRIES:
                    logger.error(f"持仓/成交截图第{round_idx}轮仍检测到遮挡弹窗未消除，放弃本次截图")
                    return
                continue
            # 连点 3 次主窗口：与下单侧一致，pywinauto click_input 对自绘控件偶发不生效，
            # 连点是冗余保底，确保窗口真正获得输入焦点（后面 F4 才会切到资金股票页）
            self.app["网上股票交易系统5.0"].click_input()
            self.app["网上股票交易系统5.0"].click_input()
            self.app["网上股票交易系统5.0"].click_input()

            time.sleep(1)  # 等主窗口获得输入焦点，否则 F4 可能落空
            # 切换到"资金股票"页面（F4 ×3 冗余保底，自绘菜单偶发丢按键）
            self.app["网上股票交易系统5.0"].type_keys('{F4}')
            self.app["网上股票交易系统5.0"].type_keys('{F4}')
            self.app["网上股票交易系统5.0"].type_keys('{F4}')
            time.sleep(3)  # 等资金股票页网格渲染完成（自绘页无加载信号，只能等足时间）

            # 检查是否出现Begin failed!窗口 / 一键打新窗口（切页动作本身也可能触发弹窗）
            if self.detect_and_dismiss_blocking_popups():
                if round_idx >= MAX_POPUP_CLEAR_RETRIES:
                    logger.error(f"持仓/成交截图第{round_idx}轮仍检测到遮挡弹窗未消除，放弃本次截图")
                    return
                continue

            # 截图区域 (x, y, width, height)：全屏下资金股票页的网格范围。
            # 实测（2027-01-01，2560×1600 / DPI 144）网格 rect = (308, 394, 2558, 1487)，
            # region 必须覆盖右边界 2558 与下边界 1487：旧值 width=2190（右边界 2490）会把
            # 「交易市场」列切掉一半，height=1000（下边界 1040）会丢掉底部「汇总」合计行，
            # 持仓超过约 19 行时还会截断下面的行——客户收到的图是残缺的。
            # 「字体大小（小）」是旧配置（交易主界面窗口字体调小时用），当前启用「大」。
            # # 字体大小（小）
            # screenshot = pg.screenshot(region=(300, 40, 2260, 1450))
            # 字体大小（大）
            screenshot = pg.screenshot(region=(300, 40, 2260, 1450))
            screenshot.save(str(WECHAT_REPORT_SCREENSHOT_DIR / "today_position_data.png"))

            time.sleep(1)  # 等上一张截图写入完成、页面切换稳定
            # 切换到"当日成交"页面
            pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "today_trade_log_button.png"), confidence=0.8))
            time.sleep(3)  # 等当日成交页渲染完成

            # 检查是否出现Begin failed!窗口 / 一键打新窗口（点当日成交按钮也可能触发弹窗）
            if self.detect_and_dismiss_blocking_popups():
                if round_idx >= MAX_POPUP_CLEAR_RETRIES:
                    logger.error(f"持仓/成交截图第{round_idx}轮仍检测到遮挡弹窗未消除，放弃本次截图")
                    return
                continue

            # 截图区域 (x, y, width, height)：全屏下当日成交页的网格范围。
            # 实测（2027-01-01）网格 rect = (308, 168, 2558, 1487)，但页面只有 9 列可见
            # （成交时间…成交编号），内容右边界约 x=1422，width=1130（右边界 1430）刚好留余量；
            # 下边界同理必须给到 1490，否则成交笔数多时底部行会被截断。
            # 「字体大小（小）」是旧配置（交易主界面窗口字体调小时用），当前启用「大」。
            # # 字体大小（小）
            # screenshot = pg.screenshot(region=(300, 40, 1130, 1450))
            # 字体大小（大）
            screenshot = pg.screenshot(region=(300, 40, 1130, 1450))
            screenshot.save(str(WECHAT_REPORT_SCREENSHOT_DIR / "today_trade_log.png"))
            return

    def send_stock_screenshots(self):
        # 启动微信页面
        self.start_wechat_app()
        # 找到目标对象（定位失败必须放弃本轮：否则后面的粘贴会落到当前任意窗口）
        if not self.find_wechat_target():
            return
        # 选择对话框
        self.select_text_bars()

        # 复制图片到剪贴板
        self.copy_image_to_clipboard(WECHAT_REPORT_SCREENSHOT_DIR / "today_position_data.png")
        time.sleep(1)
        pg.hotkey('ctrl', 'v')
        # 触发发送
        self._press_wechat_send_shortcut()

        # 复制图片到剪贴板
        self.copy_image_to_clipboard(WECHAT_REPORT_SCREENSHOT_DIR / "today_trade_log.png")
        time.sleep(1)
        pg.hotkey('ctrl', 'v')
        # 触发发送
        self._press_wechat_send_shortcut()

    def send_trade_log(self):
        # 执行股票实时行情数据获取操作（本地读取）
        spot_df = load_stock_spot_snapshot().set_index('stock_code', drop=False)

        # 启动微信页面
        self.start_wechat_app()
        # 找到目标对象（定位失败必须放弃本轮：否则后面的粘贴会落到当前任意窗口）
        if not self.find_wechat_target():
            return
        # 选择对话框
        self.select_text_bars()

        # 初始化交易记录发送次数
        trade_log_sent_times = 0

        # 获取当前日期
        current_date = datetime.now().strftime('%Y-%m-%d')
        # 读取交易日志
        trade_log_df = read_csv_safe(RUNTIME_TRADE_LOG_CSV, dtype=TRADE_LOG_SCHEMA)

        # 如果交易记录为空，直接返回，不发送空消息
        if trade_log_df.empty:
            logger.info("今日无交易记录，跳过发送")
            return

        # 解析股票数据（带类型转换）
        for row in trade_log_df.itertuples(index=False):
            stock_code = coerce_code(row.股票代码)
            stock_name = row.股票名称
            account_type = row.账户类型
            strategy_name = row.策略名称
            trade_type = row.交易类型
            trade_date = row.交易日期
            trade_time = row.交易时间
            trade_price = row.交易价格
            trade_reason = row.交易理由
            trade_quantity = row.交易数量

            # 只输出当天的交易记录
            if current_date == trade_date:

                # 控制是否添加当日数据
                # 读取对应的股票数据csv文件
                stock_data = build_live_indicator_df(stock_code, spot_df)
                # 当数据加载失败时直接跳过
                if stock_data is None:
                    continue
                # 提取所有指标到命名空间
                ind = get_indicator_namespace(stock_data)
                stock_value = ind.stock_value[1]
                stock_name = ind.stock_name[1]
                # 今天下标(i - 1)的获取
                i = len(stock_data) - 1
                # 浮盈比例计算：内部用小数(0~1)，仅展示层才格式化百分比

                float_profit_ratio_decimal = (ind.close_price[i] / trade_price - 1.0) if trade_price and trade_price > 0 else 0.0
                # 卖出时浮盈比例设置为0
                if trade_type == "卖出":
                    float_profit_ratio_decimal = 0.0
                float_profit_ratio_display = f"{float_profit_ratio_decimal * 100:.2f}%"

                # 交易记录发送次数为1时，执行以下代码
                trade_log_sent_times += 1
                if trade_log_sent_times == 1:
                    time.sleep(1)
                    current_date = datetime.now().strftime('%Y-%m-%d')
                    pyperclip.copy(f"{current_date} 交易记录:\n\n")
                    pg.hotkey('ctrl', 'v')

                # 将中文文本复制到剪贴板
                time.sleep(1)
                pyperclip.copy(f"股票代码:{stock_code}\n股票名称:{stock_name}\n账户类型:{account_type}\n"
                               f"策略名称:{strategy_name}\n交易类型:{trade_type}\n交易理由:{trade_reason}\n"
                               f"交易价格:{trade_price}\n交易数量:{trade_quantity}\n交易时间:{trade_time}\n"
                               f"浮盈比例:{float_profit_ratio_display}\n\n")
                pg.hotkey('ctrl', 'v')

        # 触发发送
        self._press_wechat_send_shortcut()

    def copy_image_to_clipboard(self, image_path):
        """
        将图片复制到系统剪贴板 (Windows系统)
        """
        with Image.open(image_path) as image:
            # 转换为RGB模式以确保兼容性
            if image.mode != 'RGB':
                image = image.convert('RGB')

            # 将图像转换为BMP格式的二进制数据
            with BytesIO() as output:
                image.save(output, format='BMP')
                bmp_data = output.getvalue()
                # 移除BMP文件头(14字节)
                if len(bmp_data) > 14:
                    dib_data = bmp_data[14:]

        while True:
            try:
                # 使用win32clipboard操作剪贴板
                win32clipboard.OpenClipboard()
                # 清空剪贴板
                win32clipboard.EmptyClipboard()
                # 将图像数据设置为剪贴板内容，格式为DIB（设备无关位图）
                win32clipboard.SetClipboardData(win32con.CF_DIB, dib_data)
                # 确保剪贴板被关闭
                win32clipboard.CloseClipboard()
                break
            except Exception as e:
                logger.warning(f"win32clipboard操作失败,重试中... ({type(e).__name__})")

    # ── 编排层 ── 最顶层入口，组合上面所有层，外部策略代码直接调用
    #    主线归属：阶段③下单（place_buy_order / place_sell_order）、阶段⑤通知（send_daily_trading_report）
    #    失败契约：返回 False = 本笔放弃并记日志，绝不 raise 给调用方；任何路径都不阻塞交易主循环

    def place_buy_order(self, stock_code, account_type, buy_ratio, buy_quantity, use_ratio_button=True):
        """买入流程编排：启动 → 选账户 → 下单。

        返回 True = 客户端已受理且未拒单（**不代表已成交**，非交易时段只挂委托）。
        返回 False = 账户选择失败 / 控件异常重试耗尽 / 数量框未填出正整数 /
        客户端明确拒单，四者都意味着「券商端没有这笔委托」，调用方必须跳过记账。
        """
        self.start_trade_app()
        if not self.select_account_action(account_type):
            logger.error(f"账户选择失败，放弃买入 {stock_code} {account_type}")
            return False
        if not self._do_buy_order(stock_code, account_type, buy_ratio, buy_quantity, use_ratio_button):
            logger.error(f"买入下单执行失败，放弃买入 {stock_code} {account_type}")
            return False
        return True

    def place_sell_order(self, stock_code, account_type, sell_ratio, sell_quantity, use_ratio_button=True):
        """卖出流程编排：启动 → 选账户 → 下单。返回 True 仅表示流程跑通，不代表成交。"""
        self.start_trade_app()
        if not self.select_account_action(account_type):
            logger.error(f"账户选择失败，放弃卖出 {stock_code} {account_type}")
            return False
        if not self._do_sell_order(stock_code, account_type, sell_ratio, sell_quantity, use_ratio_button):
            logger.error(f"卖出下单执行失败，放弃卖出 {stock_code} {account_type}")
            return False
        return True

    def send_daily_trading_report(self):
        """盘后汇报编排：标题文字 → 逐账户持仓/成交截图 → 交易日志，全部发微信。

        失败契约：跳过本轮，不影响主循环。账户范围取本地映射表配置，
        与交易链路（select_account_action 校验）同源，避免硬编码清单与 toml 漂移。
        """
        logger.info(f"📣 股票交易程序执行结果自动汇报程序，开始执行")

        # 汇报目标不可用时整轮放弃：下面要逐个账户切交易端截图（会把交易端停在别的账户页），
        # 发送侧也必然失败，所以提前拦在入口，不要白跑一遍截图
        if get_wechat_target() is None:
            logger.error("wechat_config.toml 未配置 target_search_key（生产模式），跳过本次盘后汇报")
            return

        # 目标模式显式落日志：测试模式（发文件传输助手）遗留到生产会导致汇报收不到，
        # 必须让人能从日志一眼看出这轮到底发给了谁
        if get_wechat_target_mode() == TARGET_MODE_FILE_TRANSFER_HELPER:
            logger.warning("⚠️ 微信汇报处于测试模式（目标为文件传输助手），非生产汇报对象")
        else:
            logger.info("微信汇报处于生产模式（目标为真实联系人）")

        # 发送当前日期
        self.send_current_date()
        # 账户范围与交易链路同源：读本地映射表，toml 缺失时回退兜底常量
        account_types = get_valid_account_keys()

        # 挨个账户进行截图并发送
        for account_type in account_types:
            # 启动股票交易程序
            self.start_trade_app()
            # 执行选择股票账户
            self.select_account_action(account_type)
            # 账户切换后再次拉前台并最大化，确保后续截图区域正确
            self.start_trade_app()
            # 对股票数据进行截屏
            self.take_stock_screenshots()
            # 发送股票对应的截图
            self.send_stock_screenshots()

        # 发送交易日志
        self.send_trade_log()

        logger.info(f"🏁 股票交易程序执行结果自动汇报程序，执行完毕")
