"""实盘执行器：GUI 自动化 + 券商接口对接（通达信 pyautogui/pywinauto）。"""

# ---------- 标准库 ----------
import time
import logging
import subprocess
from io import BytesIO
from datetime import datetime

# ---------- 第三方库 ----------
import pyautogui as pg
import pyperclip
import win32clipboard
import win32con
from PIL import Image
from pywinauto import Application

# ---------- 本地模块 ----------
from src.indicators.indicator_core import get_indicator_namespace
from src.utils.paths import (
    RUNTIME_TRADE_LOG_CSV,
    ASSETS_GUI_TRADE_DIR, ASSETS_GUI_MESSAGE_DIR, SCREENSHOT_DIR
)
from src.utils.storage import read_csv_safe
from src.indicators.indicator_pipeline import build_realtime_indicator_df
from src.data.loader import load_stock_spot_snapshot
from src.data.internal_contracts import TRADE_LOG_SCHEMA
from src.utils.code_normalize import coerce_code

logger = logging.getLogger(__name__)


def _send_wechat_msg():
    """发送微信消息（替代 pg.hotkey('alt', 's') 的手动按键序列）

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


# ==================== 交易执行器类 ====================
class TradeAction:
    """交易软件自动化操作类"""

    # ── 工具层 ── 最底层工具函数，被所有人调用，自身不依赖任何其他 TradeAction 方法

    def exit_begin_failed_window(self):
        """关闭意外跳出的Begin failed!窗口"""

        try:
            # 寻找Begin failed!窗口是否出现
            begin_failed_pos = pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "begin_failed.png"), confidence=0.8)
            # 当找到后进行下一步操作
            if begin_failed_pos is not None:
                # 点击登录账号按钮右边的空白区域，尝试将确认按钮变白
                login_account_pos = pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "login_account.png"), confidence=0.8)
                if login_account_pos is not None:
                    pg.click(login_account_pos[0] + 100, login_account_pos[1])
                    pg.click(login_account_pos[0] + 100, login_account_pos[1])
                    pg.click(login_account_pos[0] + 100, login_account_pos[1])
                # 点击确认按钮以关闭Begin failed!窗口
                pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "begin_failed_confirm.png"), confidence=0.8))
                # 确认关闭Begin failed!窗口，重新执行当前操作，返回True
                return True
            # 没有找到Begin failed!窗口，返回False
            return False

        except Exception:
            # 找不到或出错就认为没出现Begin failed!窗口，返回False
            return False


    def exit_ipo_subscription_window(self):
        """关闭意外跳出的一键打新窗口"""

        try:
            # 寻找一键打新窗口是否出现
            ipo_subscription_pos = pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "ipo_subscription.png"), confidence=0.8)
            # 当找到后进行下一步操作
            if ipo_subscription_pos is not None:
                # 点击退出按钮以关闭一键打新窗口
                pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "ipo_subscription_exit.png"), confidence=0.8))
                # 确认关闭一键打新窗口，重新执行当前操作，返回True
                return True
            # 没有找到一键打新窗口，返回False
            return False

        except Exception:
            # 找不到或出错就认为没出现一键打新窗口，返回False
            return False


    # ── 基础设施层 ── 启动/重启通达信，被导航层和动作层依赖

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
        所有路径最终都会调这个，保证截图/点击坐标基于全屏。"""
        import win32gui
        self.app = Application(backend='win32').connect(path='xiadan.exe')
        self.trade_window = self.app.window(title=u"网上股票交易系统5.0")
        self.trade_window.wait('exists', timeout=10)
        try: self.trade_window.set_focus()
        except Exception: pass
        time.sleep(0.3)
        try: self.trade_window.maximize()
        except Exception: pass
        time.sleep(0.3)
        try: win32gui.ShowWindow(self.trade_window.handle, win32con.SW_SHOW)
        except Exception: pass
        time.sleep(1)

    def _kill_xiadan(self):
        """直接 taskkill 杀掉 xiadan.exe，确保进程完全消失才返回。
        用 taskkill 而非托盘退出：托盘图标经常在通达信不在前台时找不到。
        数据安全由「同花顺主程序间接启动交易端」保证，xiadan 只承载交易界面。"""
        subprocess.run(['taskkill', '/F', '/IM', 'xiadan.exe'], capture_output=True)

        # 等进程真的退干净（否则下次启动可能写坏账户配置）
        start = time.time()
        while time.time() - start < 20:
            if not self._is_xiadan_running():
                logger.info(f"通达信进程已退出,耗时 {time.time() - start:.1f}s")
                return
            time.sleep(1)
        logger.warning("等待通达信进程退出超时，继续尝试启动")

    def start_trade_app(self):
        """启动通达信并确保进入主交易界面。

        三层逻辑，从轻到重：
        ① trade_window_ready_icon.png 已在屏幕上 → _activate_trade_window() + return
        ② xiadan 进程在跑 → _activate_trade_window() + 再测 trade_window_ready_icon.png
           （处理交易界面被同花顺主程序盖住、被最小化等情况）
        ③ 还是不行 → 点 ths_icon.png 启动同花顺 → 等 order_button.png →
           点击进入交易界面 → _activate_trade_window()

        用同花顺主程序间接打开交易端，避免直接启动 xiadan.exe 导致账号数据丢失。
        失败则杀掉 xiadan 重头再来，没有次数上限。
        无论哪条路径，返回前交易窗口都保证全屏置顶。
        """
        while True:
            try:
                # ── ①：主界面已在屏幕上 ──
                try:
                    if pg.locateOnScreen(
                        str(ASSETS_GUI_TRADE_DIR / "trade_window_ready_icon.png"), confidence=0.8
                    ):
                        logger.info("通达信主界面已就绪，激活窗口")
                        try:
                            self._activate_trade_window()
                        except Exception:
                            pass
                        return
                except pg.ImageNotFoundException:
                    pass

                # ── ②：xiadan 进程在跑，尝试把交易窗口拉到前台 ──
                if self._is_xiadan_running():
                    logger.info("xiadan 进程存在，尝试激活交易窗口到前台")
                    try:
                        self._activate_trade_window()
                    except Exception as e:
                        logger.warning(f"激活已有窗口失败: {e}")

                    # 拉到前台后再测 trade_window_ready_icon
                    try:
                        if pg.locateOnScreen(
                            str(ASSETS_GUI_TRADE_DIR / "trade_window_ready_icon.png"), confidence=0.8
                        ):
                            logger.info("激活后通达信主界面就绪")
                            return
                    except pg.ImageNotFoundException:
                        pass

                    # 拉到前台还是找不到？这个进程有问题，杀了重来
                    logger.warning("激活后主界面仍不可见，杀掉重来")
                    self._kill_xiadan()

                # ── ③：点任务栏图标启动同花顺主程序 → 进入交易界面 ──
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
                    ths_win = ths_app.top_window()
                    ths_win.wait('exists', timeout=15)
                    try: ths_win.set_focus()
                    except Exception: pass
                    time.sleep(0.3)
                    try: ths_win.maximize()
                    except Exception: pass
                    logger.info("同花顺主程序窗口已激活")
                except Exception as e:
                    logger.warning(f"连接同花顺主程序失败（可能尚未启动）: {e}")

                # 等同花顺主程序加载出 order_button（交易按钮）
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

                # 点击「交易」按钮 → 直接进入交易界面
                pg.click(order_btn)
                # 鼠标移开交易按钮，避免交易界面加载期间被挡
                pg.moveTo(order_btn.left - 30, order_btn.top + order_btn.height // 2)
                logger.info("已点击交易按钮，等待交易界面加载...")

                # 等交易界面的 trade_window_ready_icon.png 出现
                start = time.time()
                while time.time() - start < 30:
                    time.sleep(1)
                    try:
                        if pg.locateOnScreen(
                            str(ASSETS_GUI_TRADE_DIR / "trade_window_ready_icon.png"), confidence=0.8
                        ):
                            logger.info(f"通达信交易界面就绪，耗时 {time.time() - start:.1f}s")
                            # 激活新窗口到全屏最前
                            try:
                                self._activate_trade_window()
                            except Exception:
                                pass
                            return
                    except pg.ImageNotFoundException:
                        pass
                raise RuntimeError("等待交易界面加载超时")

            except Exception as e:
                logger.warning(f"启动通达信失败，杀掉重来... ({type(e).__name__}: {e})")
                self._kill_xiadan()


    # ── 导航层 ── 账户切换，依赖基础设施层，被动作层和编排层依赖

    def select_account_action(self, account_type):
        """切换股票账户（start_trade_app 已保证通达信在主界面）

        三段流程：
        第一段：主界面 → 点 login_account.png 进入登录界面
        第二段：登录界面 → 点 select_account.png 打开账户下拉列表
        第三段：账户列表 → 点 account_xxx.png 登录目标账户

        超时重启策略：任何一步等 30s 还找不到图片
        → start_trade_app 重启（杀干净 + 拉全新实例 + 等自动登录完成）
        → 重走大循环。
        第三段是二级菜单（列表可能意外关了），只需重开列表，不重启通达信。
        """

        # ── 大循环：任何一步超时重启后，回这里重走完整三段流程 ──
        while True:
            # ── 第一段：主界面 → 登录界面 ──
            # start_trade_app 刚验证过 login_account.png 存在，正常情况下这里立刻能找到
            first_fail = None
            while True:
                try:
                    time.sleep(1)
                    pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "login_account.png"), confidence=0.8))
                    break
                except Exception as e:
                    if first_fail is None:
                        first_fail = time.time()
                    elapsed = time.time() - first_fail
                    if elapsed > 30:
                        logger.warning(f"等待登录按钮超时({elapsed:.1f}s),重启通达信...")
                        first_fail = None
                        self.start_trade_app()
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
                        logger.warning(f"等待账户下拉按钮超时({elapsed:.1f}s),重启通达信重走流程...")
                        self.start_trade_app()
                        need_restart = True
                        break
                    else:
                        logger.warning(f"打开账户列表失败,等待加载... ({elapsed:.1f}s)")

            if need_restart:
                continue

            # ── 第三段：账户列表 → 选择目标账户 ──
            # 二级菜单（列表可能意外关了），重开列表即可，不重启通达信
            while True:
                try:
                    time.sleep(1)
                    if account_type == "信达证券账户A":
                        pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "account_xdzq_a.png"), confidence=0.95))
                    elif account_type == "信达证券账户B":
                        pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "account_xdzq_b.png"), confidence=0.95))
                    elif account_type == "南京证券账户A":
                        pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "account_njzq_a.png"), confidence=0.95))
                    elif account_type == "模拟炒股账户A":
                        pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "account_simulate_a.png"), confidence=0.95))
                    break
                except Exception as e:
                    logger.warning(f"选择股票账户失败,重试中... ({type(e).__name__})")
                    time.sleep(1)
                    try:
                        box = pg.locateOnScreen(str(ASSETS_GUI_TRADE_DIR / "select_account.png"), confidence=0.8)
                        pg.click(box)
                        pg.moveTo(box.left - 50, box.top + box.height // 2)
                    except Exception:
                        pass

            # 三段全部成功 → 等交易主界面完全渲染好再往下走
            first_fail = None
            confirm_ok = False
            while True:
                try:
                    pg.locateOnScreen(
                        str(ASSETS_GUI_TRADE_DIR / "trade_window_ready_icon.png"), confidence=0.8
                    )
                    self._activate_trade_window()
                    confirm_ok = True
                    break
                except Exception:
                    if first_fail is None:
                        first_fail = time.time()
                    elapsed = time.time() - first_fail
                    if elapsed > 30:
                        logger.warning(f"等待交易主界面就绪超时({elapsed:.1f}s),重启通达信重走流程...")
                        first_fail = None
                        confirm_ok = False
                        self.start_trade_app()
                        need_restart = True
                        break
                    else:
                        logger.warning(f"等待交易主界面就绪中... ({elapsed:.1f}s)")
                    time.sleep(1)

            if confirm_ok:
                break
            if need_restart:
                continue


    # ── 动作层 ── 下单操作，依赖上面所有层，被编排层依赖

    def _do_buy_order(self, stock_code, account_type, buy_ratio, buy_quantity, use_ratio_button=True):
        """执行买入操作

        【两种下单方式（代码都保留，未来切换方便）】
        - use_ratio_button=True（默认）：点击通达信 UI 的仓位比例按钮（1/1、1/2 等）
            由通达信根据**下单那一刻的实时价格和可用资金**自行计算可买数量。
            这是更安全的默认方式：因为从程序获取行情tick到实际点下单有时间差，
            期间价格可能变动，程序按历史价格算好的 buy_quantity 可能因资金不足
            被拒单，而通达信UI比例按钮会实时重算可买数量，确保能顺利成交。
        - use_ratio_button=False：直接输入具体买入数量 Edit3
            适合严格控制买入股数的回测或人工复核场景。
        价格无需手动设置：通达信输入股票代码后 Edit2 会自动刷新为当前实时价。
        """
        while True:
            try:
                # 买入股票操作
                self.app["网上股票交易系统5.0"].click_input()
                self.app["网上股票交易系统5.0"].click_input()
                self.app["网上股票交易系统5.0"].click_input()

                time.sleep(1)

                # 买入界面快捷切换
                self.app["网上股票交易系统5.0"].type_keys('{F1}')
                self.app["网上股票交易系统5.0"].type_keys('{F1}')
                self.app["网上股票交易系统5.0"].type_keys('{F1}')

                time.sleep(1)

                # 检查是否出现Begin failed!窗口
                if self.exit_begin_failed_window():
                    continue  # 弹窗已关，重走下单流程

                # 检查是否出现一键打新窗口
                if self.exit_ipo_subscription_window():
                    continue  # 弹窗已关，重走下单流程

                # 输入目标操作股票代码
                self.app["网上股票交易系统5.0"]["Edit"].click_input()
                self.app["网上股票交易系统5.0"]["Edit"].click_input()
                self.app["网上股票交易系统5.0"]["Edit"].click_input()
                self.app["网上股票交易系统5.0"].type_keys(stock_code)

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

                time.sleep(1)

                self.app["网上股票交易系统5.0"]["买入"].click_input()
                self.app["网上股票交易系统5.0"]["买入"].click_input()
                self.app["网上股票交易系统5.0"]["买入"].click_input()
                break  # 下单全流程无异常 → 成功，跳出循环
            except Exception as e:
                logger.warning(f"买入下单pywinauto控件操作异常,重启通达信重走流程... ({type(e).__name__}: {e})")
                self.start_trade_app()
                self.select_account_action(account_type)


    def _do_sell_order(self, stock_code, account_type, sell_ratio, sell_quantity, use_ratio_button=True):
        """执行卖出操作

        【两种下单方式（代码都保留，未来切换方便）】
        - use_ratio_button=True（默认）：点击通达信 UI 的仓位比例按钮（1/1、1/2 等）
            由通达信按自身实际持仓计算卖出数量。在封闭系统下这是更安全的默认，
            因为程序不校验本地记录和通达信实际持仓是否一致。全仓卖出时，能
            保证股票账户端实际不留尾巴（含碎股），不会出现「程序以为卖光了
            但通达信端还残留」的危险情况。
        - use_ratio_button=False：直接输入具体卖出数量 Edit3
            适合严格已知准确持仓数量、或需要精确控制卖出股数的场景。
        价格无需手动设置：通达信输入股票代码后 Edit2 会自动刷新为当前实时价。
        """
        while True:
            try:
                # 卖出股票操作
                self.app["网上股票交易系统5.0"].click_input()
                self.app["网上股票交易系统5.0"].click_input()
                self.app["网上股票交易系统5.0"].click_input()

                time.sleep(1)

                # 卖出界面快捷切换
                self.app["网上股票交易系统5.0"].type_keys('{F2}')
                self.app["网上股票交易系统5.0"].type_keys('{F2}')
                self.app["网上股票交易系统5.0"].type_keys('{F2}')

                time.sleep(1)

                # 检查是否出现Begin failed!窗口
                if self.exit_begin_failed_window():
                    continue  # 弹窗已关，重走下单流程

                # 检查是否出现一键打新窗口
                if self.exit_ipo_subscription_window():
                    continue  # 弹窗已关，重走下单流程

                # 输入目标操作股票代码
                self.app["网上股票交易系统5.0"]["Edit"].click_input()
                self.app["网上股票交易系统5.0"]["Edit"].click_input()
                self.app["网上股票交易系统5.0"]["Edit"].click_input()
                self.app["网上股票交易系统5.0"].type_keys(stock_code)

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

                time.sleep(1)

                self.app["网上股票交易系统5.0"]["卖出"].click_input()
                self.app["网上股票交易系统5.0"]["卖出"].click_input()
                self.app["网上股票交易系统5.0"]["卖出"].click_input()
                break  # 下单全流程无异常 → 成功，跳出循环
            except Exception as e:
                logger.warning(f"卖出下单pywinauto控件操作异常,重启通达信重走流程... ({type(e).__name__}: {e})")
                self.start_trade_app()
                self.select_account_action(account_type)


    # ── 编排层 ── 最顶层入口，组合上面所有层，外部策略代码直接调用

    def place_buy_order(self, stock_code, account_type, buy_ratio, buy_quantity, use_ratio_button=True):
        """买入流程编排：启动 → 选账户 → 下单（每步内部都有自己的异常兜底）"""
        self.start_trade_app()
        self.select_account_action(account_type)
        self._do_buy_order(stock_code, account_type, buy_ratio, buy_quantity, use_ratio_button)


    def place_sell_order(self, stock_code, account_type, sell_ratio, sell_quantity, use_ratio_button=True):
        """卖出流程编排：启动 → 选账户 → 下单（每步内部都有自己的异常兜底）"""
        self.start_trade_app()
        self.select_account_action(account_type)
        self._do_sell_order(stock_code, account_type, sell_ratio, sell_quantity, use_ratio_button)


    # ==================== 微信消息模块 ====================

    def start_message_app(self):
        while True:
            try:
                # 尝试唤醒微信
                pg.hotkey('ctrl', 'alt', 'w')
                # 检查微信页面是否正确唤醒
                time.sleep(1)
                pg.locateCenterOnScreen(str(ASSETS_GUI_MESSAGE_DIR / "message_account_picture.png"), confidence=0.8)
                break
            except Exception as e:
                logger.warning(f"唤醒微信失败,重试中... ({type(e).__name__})")


    def find_message_target(self):
        while True:
            try:
                # 搜索按钮
                time.sleep(1)
                pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_MESSAGE_DIR / "search_bar.png"), confidence=0.8))

                # 将中文文本复制到剪贴板
                time.sleep(1)
                pyperclip.copy("wechat_target")
                pg.hotkey('ctrl', 'v')
                # 选择发消息的对象
                time.sleep(1)
                pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_MESSAGE_DIR / "wechat_target_user.png"), confidence=0.8))

                # # 将中文文本复制到剪贴板
                # time.sleep(1)
                # pyperclip.copy("文件传输助手")
                # pg.hotkey('ctrl', 'v')
                # # 选择发消息的对象
                # time.sleep(1)
                # pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_MESSAGE_DIR / "user_file_transfer_helper.png"), confidence=0.8))

                break
            except Exception as e:
                logger.warning(f"选择消息对象失败,重试中... ({type(e).__name__})")
                # 启动微信页面
                self.start_message_app()


    def select_text_bars(self):
        while True:
            try:
                # 选择对话框
                time.sleep(1)
                pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_MESSAGE_DIR / "text_bar.png"), confidence=0.8))
                break
            except Exception as e:
                logger.warning(f"选择对话框失败,重试中... ({type(e).__name__})")
                # 启动微信页面
                self.start_message_app()
                # 找到目标对象
                self.find_message_target()


    def send_current_date(self):
        # 启动微信页面
        self.start_message_app()
        # 找到目标对象
        self.find_message_target()
        # 选择对话框
        self.select_text_bars()

        # 将中文文本复制到剪贴板
        time.sleep(1)
        current_date = datetime.now().strftime('%Y-%m-%d')
        pyperclip.copy(f"{current_date} 股票持仓截图")
        pg.hotkey('ctrl', 'v')

        # 发送消息
        _send_wechat_msg()


    def take_stock_screenshots(self):
        # 股票截屏操作
        time.sleep(1)
        self.app["网上股票交易系统5.0"].click_input()

        time.sleep(1)
        # 切换到"资金股票"页面
        self.app["网上股票交易系统5.0"].type_keys('{F4}')
        time.sleep(3)

        # 检查是否出现Begin failed!窗口
        if self.exit_begin_failed_window():
            # 确认关闭Begin failed!窗口，重新执行当前操作
            self.take_stock_screenshots()
            # 执行成功后直接返回，避免重复执行
            return

        # 检查是否出现一键打新窗口
        if self.exit_ipo_subscription_window():
            # 确认关闭一键打新窗口，重新执行当前操作
            self.take_stock_screenshots()
            # 执行成功后直接返回，避免重复执行
            return

        # 定义截图区域: (x, y, width, height)
        # # 字体大小（小）
        # screenshot = pg.screenshot(region=(300, 40, 1850, 1000))
        # 字体大小（大）
        screenshot = pg.screenshot(region=(300, 40, 2190, 1000))
        screenshot.save(str(SCREENSHOT_DIR / "today_position_data.png"))

        time.sleep(1)
        # 切换到"当日成交"页面
        pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "today_trade_log_button.png"), confidence=0.8))
        time.sleep(3)

        # 检查是否出现Begin failed!窗口
        if self.exit_begin_failed_window():
            # 确认关闭Begin failed!窗口，重新执行当前操作
            self.take_stock_screenshots()
            # 执行成功后直接返回，避免重复执行
            return

        # 检查是否出现一键打新窗口
        if self.exit_ipo_subscription_window():
            # 确认关闭一键打新窗口，重新执行当前操作
            self.take_stock_screenshots()
            # 执行成功后直接返回，避免重复执行
            return

        # 定义截图区域: (x, y, width, height)
        # # 字体大小（小）
        # screenshot = pg.screenshot(region=(300, 40, 850, 1000))
        # 字体大小（大）
        screenshot = pg.screenshot(region=(300, 40, 1130, 1000))
        screenshot.save(str(SCREENSHOT_DIR / "today_trade_log.png"))


    def send_stock_screenshots(self):
        # 启动微信页面
        self.start_message_app()
        # 找到目标对象
        self.find_message_target()
        # 选择对话框
        self.select_text_bars()

        # 复制图片到剪贴板
        self.copy_image_to_clipboard(SCREENSHOT_DIR / "today_position_data.png")
        time.sleep(1)
        pg.hotkey('ctrl', 'v')
        # 发送消息
        _send_wechat_msg()

        # 复制图片到剪贴板
        self.copy_image_to_clipboard(SCREENSHOT_DIR / "today_trade_log.png")
        time.sleep(1)
        pg.hotkey('ctrl', 'v')
        # 发送消息
        _send_wechat_msg()


    def send_trade_log(self):
        # 执行股票实时行情数据获取操作（本地读取）
        spot_df = load_stock_spot_snapshot().set_index('stock_code', drop=False)


        # 启动微信页面
        self.start_message_app()
        # 找到目标对象
        self.find_message_target()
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
                stock_data = build_realtime_indicator_df(stock_code, spot_df)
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

        # 发送消息
        _send_wechat_msg()


    def send_current_trade_message(self, stock_code, stock_name, account_type, strategy_name, trade_type, trade_reason, trade_price, trade_quantity, trade_time):
        # 启动微信页面
        self.start_message_app()
        # 找到目标对象
        self.find_message_target()
        # 选择对话框
        self.select_text_bars()

        # 将中文文本复制到剪贴板
        time.sleep(1)
        pyperclip.copy(f"交易提示:程序进行以下操作\n"
                       f"股票代码:{stock_code}\n股票名称:{stock_name}\n账户类型:{account_type}\n"
                       f"策略名称:{strategy_name}\n交易类型:{trade_type}\n交易理由:{trade_reason}\n"
                       f"交易价格:{trade_price}\n交易数量:{trade_quantity}\n交易时间:{trade_time}")
        pg.hotkey('ctrl', 'v')

        # 发送消息
        _send_wechat_msg()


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

    def send_stock_message_all(self):
        logger.info(f"📣 股票交易程序执行结果自动汇报程序，开始执行")

        # 发送当前日期
        self.send_current_date()
        # 账户类型的初始化
        account_types = ["信达证券账户A","信达证券账户B","南京证券账户A","模拟炒股账户A"]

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
