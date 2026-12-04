"""实盘执行器：买卖指令执行 + 券商接口对接。"""

# ---------- 标准库 ----------
import time
import logging
import subprocess
from io import BytesIO
from datetime import datetime
from pathlib import Path

# ---------- 第三方库 ----------
import pandas as pd
import pyautogui as pg
import pyperclip
import win32clipboard
import win32con
from PIL import Image
from pywinauto import Application

# ---------- 本地模块 ----------
from src.indicators.indicator_core import get_indicator_namespace
from src.utils.paths import (
    RUNTIME_ACCOUNT_DATA_CSV, RUNTIME_POSITION_DATA_CSV, RUNTIME_TRADE_LOG_CSV, RUNTIME_CHOSEN_STOCK_CSV,
    STOCK_SPOT_PARQUET, STOCK_FUND_RANK_PARQUET, THS_EXE_PATH,
    ASSETS_GUI_TRADE_DIR, ASSETS_GUI_MESSAGE_DIR, SCREENSHOT_DIR
)
from src.rules.fees import (
    calc_max_buy_units,
    calc_buy_total_cost,
    calc_sell_proceeds_and_profit,
    calc_buy_fees,
    calc_sell_fees,
)
from src.utils.storage import atomic_write_csv, read_parquet_safe, read_csv_safe
from src.indicators.indicator_loader import load_and_compute_indicators_realtime
from src.core import get_trading_strategy_class
from src.data.akshare_contracts import apply_contract, SPOT_COLUMN_MAP, SPOT_EN_COLS
from src.data.internal_contracts import POSITION_ORDER, TRADE_LOG_ORDER, ACCOUNT_ORDER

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


def _get_trading_strategy_max_positions(strategy_name: str) -> int:
    """获取策略在单账户下的最大持仓数

    所有实盘策略类必须自身定义「max_positions_per_account」类属性。
    找不到（策略未注册或属性未定义）兜底返回 0，防止误开仓。
    """
    cls = get_trading_strategy_class(strategy_name)
    if cls is not None:
        val = getattr(cls, 'max_positions_per_account', None)
        if isinstance(val, int) and val >= 0:
            return val
    return 0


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

    def _kill_xiadan(self):
        """退出通达信：优先托盘优雅退出（数据完整），失败则 taskkill 硬杀。
        确保进程完全消失才返回，避免下次启动时账户配置文件写入冲突。"""
        # ① 托盘优雅退出
        try:
            pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "trade_app_icon.png"), confidence=0.9))
            time.sleep(1)
            pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "upper_triangle_arrow.png"), confidence=0.8))
            time.sleep(1)
            pg.rightClick(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "trade_app_icon_small.png"), confidence=0.9))
            time.sleep(1)
            pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "exit_trade_app.png"), confidence=0.8))
        except Exception as e:
            logger.warning(f"托盘退出通达信失败,尝试硬杀进程 ({type(e).__name__}: {e})")
            try:
                subprocess.run(['taskkill', '/F', '/IM', 'xiadan.exe'], capture_output=True)
            except Exception:
                pass

        # ② 等进程真的退干净（否则下次启动可能写坏账户配置）
        start = time.time()
        while time.time() - start < 20:
            if not self._is_xiadan_running():
                logger.info(f"通达信进程已退出,耗时 {time.time() - start:.1f}s")
                return
            time.sleep(1)
        logger.warning("等待通达信进程退出超时,强制结束")
        subprocess.run(['taskkill', '/F', '/IM', 'xiadan.exe'], capture_output=True)
        time.sleep(2)

    def start_trade_app(self):
        """启动通达信并确保进入主交易界面。

        三层逻辑，从轻到重：
        ① login_account.png 已在屏幕上 → 直接返回
        ② xiadan 进程在跑 → connect + 激活主窗口到最前 → 再测 login_account.png
           （处理交易界面被同花顺主程序盖住、被最小化等情况）
        ③ 还是不行 → 点 ths_icon.png 启动同花顺 → 等 order_button.png →
           点击进入交易界面

        用同花顺主程序间接打开交易端，避免直接启动 xiadan.exe 导致账号数据丢失。
        失败则杀掉 xiadan 重头再来，没有次数上限。
        """
        while True:
            try:
                # ── ①：主界面已在屏幕上 ──
                try:
                    if pg.locateOnScreen(
                        str(ASSETS_GUI_TRADE_DIR / "login_account.png"), confidence=0.8
                    ):
                        logger.info("通达信主界面已就绪，无需重启")
                        if not hasattr(self, 'app') or self.app is None:
                            try:
                                self.app = Application(backend='win32').connect(path=str(THS_EXE_PATH))
                                self.trade_window = self.app.window(title=u"网上股票交易系统5.0")
                            except Exception:
                                pass
                        return
                except pg.ImageNotFoundException:
                    pass

                # ── ②：xiadan 进程在跑，尝试把交易窗口拉到前台 ──
                if self._is_xiadan_running():
                    logger.info("xiadan 进程存在，尝试激活交易窗口到前台")
                    import win32gui
                    try:
                        self.app = Application(backend='win32').connect(path=str(THS_EXE_PATH))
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
                        # 拉到前台后再测
                        try:
                            if pg.locateOnScreen(
                                str(ASSETS_GUI_TRADE_DIR / "login_account.png"), confidence=0.8
                            ):
                                logger.info("激活后通达信主界面就绪")
                                return
                        except pg.ImageNotFoundException:
                            pass
                    except Exception as e:
                        logger.warning(f"激活已有窗口失败: {e}")

                    # 拉到前台还是找不到？这个进程有问题，杀了重来
                    logger.warning("激活后主界面仍不可见，杀掉重来")
                    self._kill_xiadan()

                # ── ③：点任务栏图标启动同花顺主程序 → 进入交易界面 ──
                ths_icon = pg.locateCenterOnScreen(
                    str(ASSETS_GUI_TRADE_DIR / "ths_icon.png"), confidence=0.8
                )
                pg.click(ths_icon)
                logger.info("已点击同花顺任务栏图标，等待主程序登录...")

                # 等同花顺主程序加载出 order_button（交易按钮）
                start = time.time()
                order_btn = None
                while time.time() - start < 60:
                    time.sleep(1)
                    try:
                        order_btn = pg.locateCenterOnScreen(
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
                logger.info("已点击交易按钮，等待交易界面加载...")

                # 等交易界面的 login_account.png 出现
                start = time.time()
                while time.time() - start < 30:
                    time.sleep(1)
                    try:
                        if pg.locateOnScreen(
                            str(ASSETS_GUI_TRADE_DIR / "login_account.png"), confidence=0.8
                        ):
                            logger.info(f"通达信交易界面就绪，耗时 {time.time() - start:.1f}s")
                            # connect + 激活新窗口到全屏最前
                            import win32gui
                            try:
                                self.app = Application(backend='win32').connect(path=str(THS_EXE_PATH))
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
                    pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "select_account.png"), confidence=0.8))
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
                    pg.click(pg.locateCenterOnScreen(str(ASSETS_GUI_TRADE_DIR / "select_account.png"), confidence=0.8))

            # 三段全部成功 → 账户切换完成
            break


    # ── 动作层 ── 下单操作，依赖上面所有层，被编排层依赖

    def buy_stock_action(self, stock_code, account_type, buy_ratio, buy_quantity, use_ratio_button=True):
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


    def sell_stock_action(self, stock_code, account_type, sell_ratio, sell_quantity, use_ratio_button=True):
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

    def stock_buy_action(self, stock_code, account_type, buy_ratio, buy_quantity, use_ratio_button=True):
        """买入流程编排：启动 → 选账户 → 下单（每步内部都有自己的异常兜底）"""
        self.start_trade_app()
        self.select_account_action(account_type)
        self.buy_stock_action(stock_code, account_type, buy_ratio, buy_quantity, use_ratio_button)


    def stock_sell_action(self, stock_code, account_type, sell_ratio, sell_quantity, use_ratio_button=True):
        """卖出流程编排：启动 → 选账户 → 下单（每步内部都有自己的异常兜底）"""
        self.start_trade_app()
        self.select_account_action(account_type)
        self.sell_stock_action(stock_code, account_type, sell_ratio, sell_quantity, use_ratio_button)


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
        spot_df = read_parquet_safe(STOCK_SPOT_PARQUET)
        spot_df = apply_contract(spot_df, SPOT_COLUMN_MAP, expected_en_cols=SPOT_EN_COLS).set_index('stock_code', drop=False)

        # 资金流数据不获取
        flow_rank_df = None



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
        trade_log_df = read_csv_safe(RUNTIME_TRADE_LOG_CSV)

        # 如果交易记录为空，直接返回，不发送空消息
        if trade_log_df.empty:
            logger.info("今日无交易记录，跳过发送")
            return

        # 解析股票数据（带类型转换）
        for index, row in trade_log_df.iterrows():
            stock_code = str(row['股票代码']).zfill(6)
            stock_name = str(row['股票名称'])
            account_type = str(row['账户类型'])
            strategy_name = str(row['策略名称'])
            trade_type = str(row['交易类型'])
            trade_date = str(row['交易日期'])
            trade_time = str(row['交易时间'])
            trade_price = float(row['交易价格'])
            trade_reason = str(row['交易理由'])
            trade_quantity = int(row['交易数量'])

            # 只输出当天的交易记录
            if current_date == trade_date:

                # 控制是否添加当日数据
                update_with_today_data = True
                # 读取对应的股票数据csv文件
                stock_data = load_and_compute_indicators_realtime(
                    stock_code, update_with_today_data,
                    spot_df, flow_rank_df
                )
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


# ==================== 交易记录更新模块 ====================

def execute_buy_action_and_update_records(
        stock_code, stock_name, strategy_name, account_types,
        buy_price, buy_reason, buy_ratio, position_days,
        today_buy_status, today_sell_status, today_add_position_status, expect_sell_price
):
    """执行买入并更新持仓/账户/日志

    【实盘强制规则】
    ``buy_price`` 必须是**下单时刻的实时市场价格**（``ind.close_price[i]``），
    严禁传入策略计算的理论/历史参考价（如秦安P买、昨日收盘价等）。
    通达信交易软件只会以实时价成交，记录价格必须与实际成交价保持一致，
    否则后续卖出时的盈亏判断将全部失真，客户也会看到不符的交易记录。
    """
    trade_action = TradeAction()

    actually_bought = False

    # 遍历选择买入的账户类型
    for account_type in account_types:

        # # 模拟炒股账户A买入比例统一设置为1/2
        # if (account_type == "模拟炒股账户A"):
        #     buy_ratio = "1/2"

        # 设置交易类型
        trade_type = "买入"

        # 解析买入比例
        if '/' in buy_ratio:
            numerator, denominator = map(int, buy_ratio.split('/'))
            ratio = numerator / denominator
        else:
            ratio = 1.0  # 默认全仓



        # 读取账户数据
        account_df = read_csv_safe(RUNTIME_ACCOUNT_DATA_CSV)
        account_row = account_df[account_df['账户类型'] == account_type].iloc[0]
        total_assets, available_funds = account_row['总资产'], account_row['可用余额']

        # 读取持仓数据
        position_df = read_csv_safe(RUNTIME_POSITION_DATA_CSV)
        filtered_df = position_df[position_df['账户类型'] == account_type]
        market_capitalization = (filtered_df['买入价格'] * filtered_df['买入数量']).sum()

        # 根据比例计算买入可用资金
        buy_available_funds = available_funds * ratio
        # 使用统一精算函数计算最大可买数量（考虑手续费后迭代试算，与回测口径一致）
        buy_quantity, actual_cost = calc_max_buy_units(buy_available_funds, buy_price, position_ratio=1.0)

        # --- 计算买入成交金额与费用（日志/核对用） ---
        trade_amount, _ = calc_buy_total_cost(buy_price, buy_quantity)
        commission, transfer_fee, total_buy_fee = calc_buy_fees(trade_amount)



        # 当预计买入数量为0时拒绝买入
        if buy_quantity <= 0:
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"可用资金不足（买入数量={buy_quantity}）"
            )
            continue
        # 检查该股票账户是否已持有该股票,如有时拒绝买入
        if not filtered_df[filtered_df['股票代码'] == stock_code].empty:
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"已持有该股票"
            )
            continue
        # 当模拟炒股账户A可用余额过低时拒绝买入
        if (account_type == "模拟炒股账户A") and (available_funds < 10000):
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"可用余额不足10000（当前={available_funds:.2f}）"
            )
            continue
        # 当南京证券账户A尝试买入以"0"开头的股票代码时拒绝买入
        if (account_type == "南京证券账户A") and (stock_code[0] == "0"):
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"券商限制：南京证券不允许买入0开头股票"
            )
            continue
        # 获取当前账户下该策略（按名称）已有的持仓数量
        strategy_count = len(filtered_df[filtered_df['策略名称'] == strategy_name])
        max_allowed = _get_trading_strategy_max_positions(strategy_name)
        # 限定当前账户对同一策略的持仓数量
        if max_allowed == 0:
            # 策略配置本身完全禁止买入（可能是故意熔断或忘记配置），打告警日志便于排查
            logger.warning(
                f"跳过买入：策略[{strategy_name}]的 max_positions_per_account=0，"
                f"该策略被全局禁止开新仓。若需启用，请在策略类中将此值改为≥1。"
            )
            continue
        if strategy_count >= max_allowed:
            logger.warning(
                f"跳过买入：[{stock_code} {stock_name}] 策略[{strategy_name}] 账户[{account_type}] "
                f"该策略已持仓 {strategy_count} 只，已达上限 {max_allowed}"
            )
            continue

        logger.info(
            f"💵 买入提示:程序进行以下操作\n"
            f"股票代码:{stock_code}\n股票名称:{stock_name}\n账户类型:{account_type}\n"
            f"策略名称:{strategy_name}\n交易类型:{trade_type}\n买入理由:{buy_reason}\n"
            f"买入价格:{buy_price}\n买入数量:{buy_quantity}\n"
        )

        # # 改为发送交易预警消息而不是直接执行交易操作
        # trade_action.send_current_trade_message(stock_code, stock_name, account_type, scheme_name, "买入", buy_reason, buy_price, buy_quantity, buy_time)

        # 执行买入操作
        trade_action.stock_buy_action(stock_code, account_type, buy_ratio, buy_quantity)



        # 记录买入日期
        buy_date = datetime.now().strftime('%Y-%m-%d')
        # 记录买入时间
        buy_time = datetime.now().strftime('%H:%M:%S')



        # 读取交易日志
        trade_log_df = read_csv_safe(RUNTIME_TRADE_LOG_CSV)
        # 更新交易记录数据
        new_log = pd.DataFrame([{
            '股票代码': stock_code, '股票名称': stock_name, '账户类型': account_type,
            '策略名称': strategy_name, '交易类型': trade_type,
            '交易日期': buy_date, '交易时间': buy_time,
            '交易价格': buy_price, '交易理由': buy_reason, '交易数量': buy_quantity,
        }])
        # 删除所有全为 NA 的列,以避免FutureWarning
        trade_log_df = trade_log_df.dropna(axis=1, how='all')
        # 保存更新后的交易记录数据
        updated_trade_log = pd.concat([trade_log_df, new_log], ignore_index=True)
        assert set(updated_trade_log.columns) == set(TRADE_LOG_ORDER), f"RUNTIME_TRADE_LOG_CSV 列不匹配: 缺少 {set(TRADE_LOG_ORDER) - set(updated_trade_log.columns)}, 多余 {set(updated_trade_log.columns) - set(TRADE_LOG_ORDER)}"
        atomic_write_csv(updated_trade_log, RUNTIME_TRADE_LOG_CSV)



        # 更新持仓数据
        new_position = pd.DataFrame([{
            '股票代码': stock_code, '股票名称': stock_name, '账户类型': account_type,
            '策略名称': strategy_name,
            '买入日期': buy_date, '买入价格': buy_price, '买入理由': buy_reason,
            '买入数量': buy_quantity, '持仓天数': position_days,
            '今日买入状态': today_buy_status, '今日卖出状态': today_sell_status,
            '今日加仓状态': today_add_position_status, '预期卖出价格': expect_sell_price,
        }])
        # 删除所有全为 NA 的列,以避免FutureWarning
        position_df = position_df.dropna(axis=1, how='all')
        # 保存更新后的持仓数据
        updated_positions = pd.concat([position_df, new_position], ignore_index=True)
        assert set(updated_positions.columns) == set(POSITION_ORDER), f"RUNTIME_POSITION_DATA_CSV 列不匹配: 缺少 {set(POSITION_ORDER) - set(updated_positions.columns)}, 多余 {set(updated_positions.columns) - set(POSITION_ORDER)}"
        atomic_write_csv(updated_positions, RUNTIME_POSITION_DATA_CSV)



        # 更新账户数据
        # 可用余额 -= 实际总支出（成交金额+买入手续费）
        account_df.loc[account_df['账户类型'] == account_type, '可用余额'] = round(available_funds - actual_cost, 2)
        # 总资产 -= 买入手续费（持仓成本只按裸价计入持仓表，手续费是实付成本，必须直接扣减总资产）
        # 注：卖出时通过 actual_profit（卖出净收入 - 含手续费买入成本）已自动修正，
        #     这里在买入时即时扣除，避免持仓期间总资产虚高、与实际账户不符。
        account_df.loc[account_df['账户类型'] == account_type, '总资产'] = round(total_assets - total_buy_fee, 2)
        assert set(account_df.columns) == set(ACCOUNT_ORDER), f"RUNTIME_ACCOUNT_DATA_CSV 列不匹配: 缺少 {set(ACCOUNT_ORDER) - set(account_df.columns)}, 多余 {set(account_df.columns) - set(ACCOUNT_ORDER)}"
        atomic_write_csv(account_df, RUNTIME_ACCOUNT_DATA_CSV)

        actually_bought = True

    return actually_bought


def execute_sell_action_and_update_records(
        stock_code, stock_name, strategy_name, account_type,
        buy_price, buy_quantity, sell_price, sell_reason, sell_ratio, expect_sell_price
):
    """执行卖出并更新持仓/账户/日志

    【实盘强制规则】
    ``sell_price`` 必须是**下单时刻的实时市场价格**（``ind.close_price[i]``），
    严禁传入策略计算的理论参考价（如 ``buy_price * 1.15``、昨日最高价*0.98 等）。
    通达信交易软件只会以实时价成交，记录价格必须与实际成交价保持一致，
    否则账户盈亏计算将全部失真，客户也会看到不符的交易记录。
    """
    trade_action = TradeAction()

    # 设置交易类型
    trade_type = "卖出"

    # 解析卖出比例
    if '/' in sell_ratio:
        numerator, denominator = map(int, sell_ratio.split('/'))
        ratio = numerator / denominator
    else:
        # 尝试解析为浮点数
        try:
            ratio = float(sell_ratio)
        except:
            ratio = 1.0  # 默认全仓



    # ===== 使用统一口径：先计算含买入手续费的总买入成本（与回测对齐） =====
    _, buy_total_cost_all = calc_buy_total_cost(buy_price, buy_quantity)

    # 根据比例计算卖出数量
    sell_quantity = int(buy_quantity * ratio)
    # 卖出数量处理：
    # - 正常流程下本系统买入都是100股整数倍，100取整是合理的；
    # - 但 ratio≥1.0（全仓卖出）时不做100取整，直接取原始数量，
    #   因为若因外部原因（送股、手动操作等）账户存在碎股，
    #   全仓卖出必须把碎股也带上，否则程序记录和通达信实际成交会出现数量偏差。
    #   （默认 use_ratio_button=True 时，通达信UI「全仓」按钮也会这么做）
    if ratio < 1.0:
        sell_quantity = (sell_quantity // 100) * 100
    else:
        sell_quantity = buy_quantity

    # --- 使用统一函数计算卖出净收入与盈亏（与回测PositionManager口径100%一致） ---
    trade_amount, actual_proceeds, sell_part_cost, actual_profit = calc_sell_proceeds_and_profit(
        sell_price, sell_quantity, buy_total_cost_all, buy_quantity
    )

    # 费用明细（日志/核对用，兼容旧逻辑引用）
    commission, transfer_fee, stamp_tax, total_sell_fee = calc_sell_fees(trade_amount)



    # # 当前卖出价格<预期卖出价格时跳过卖出
    # if (sell_price < expect_sell_price):
    #     return
    # 如果卖出数量为0，则跳过卖出
    if (sell_quantity <= 0):
        return

    logger.info(
        f"💴 卖出提示:程序进行以下操作\n"
        f"股票代码:{stock_code}\n股票名称:{stock_name}\n账户类型:{account_type}\n"
        f"策略名称:{strategy_name}\n交易类型:{trade_type}\n卖出理由:{sell_reason}\n"
        f"卖出价格:{sell_price}\n卖出数量:{sell_quantity}\n"
    )

    # # 改为发送交易预警消息而不是直接执行交易操作
    # trade_action.send_current_trade_message(stock_code, stock_name, account_type, strategy_name, "卖出", sell_reason, sell_price, sell_quantity, sell_time)

    # 执行卖出操作
    trade_action.stock_sell_action(stock_code, account_type, sell_ratio, sell_quantity)



    # 记录卖出日期
    sell_date = datetime.now().strftime('%Y-%m-%d')
    # 记录卖出时间
    sell_time = datetime.now().strftime('%H:%M:%S')



    # 读取交易日志
    trade_log_df = read_csv_safe(RUNTIME_TRADE_LOG_CSV)
    # 更新交易记录数据
    new_log = pd.DataFrame([{
        '股票代码': stock_code, '股票名称': stock_name, '账户类型': account_type,
        '策略名称': strategy_name, '交易类型': trade_type,
        '交易日期': sell_date, '交易时间': sell_time,
        '交易价格': sell_price, '交易理由': sell_reason, '交易数量': sell_quantity,
    }])
    # 删除所有全为 NA 的列,以避免FutureWarning
    trade_log_df = trade_log_df.dropna(axis=1, how='all')
    # 保存更新后的交易记录数据
    updated_trade_log = pd.concat([trade_log_df, new_log], ignore_index=True)
    assert set(updated_trade_log.columns) == set(TRADE_LOG_ORDER), f"RUNTIME_TRADE_LOG_CSV 列不匹配: 缺少 {set(TRADE_LOG_ORDER) - set(updated_trade_log.columns)}, 多余 {set(updated_trade_log.columns) - set(TRADE_LOG_ORDER)}"
    atomic_write_csv(updated_trade_log, RUNTIME_TRADE_LOG_CSV)



    # ---- 更新持仓数据 ----
    position_df = read_csv_safe(RUNTIME_POSITION_DATA_CSV)

    # ---- 更新账户数据 ----
    account_df = read_csv_safe(RUNTIME_ACCOUNT_DATA_CSV)
    account_mask = (account_df['账户类型'] == account_type)

    # 特定持仓股票掩码
    stock_code_mask = ((position_df['股票代码'] == stock_code) &
                       (position_df['账户类型'] == account_type))

    if sell_quantity >= buy_quantity:
        # 全仓卖出：移除该持仓记录
        position_df = position_df[~stock_code_mask]  # 删除对应行的持仓记录
    else:
        # 部分卖出：更新持仓数量，保留该记录
        remaining_quantity = buy_quantity - sell_quantity
        position_df.loc[stock_code_mask, '买入数量'] = remaining_quantity
        position_df.loc[stock_code_mask, '今日卖出状态'] = 1

    # 更新账户：总资产加上本次盈亏，可用余额加上到手资金
    account_df.loc[account_mask, '总资产'] = round(account_df.loc[account_mask, '总资产'] + actual_profit, 2)
    account_df.loc[account_mask, '可用余额'] = round(account_df.loc[account_mask, '可用余额'] + actual_proceeds, 2)

    # 写回文件
    assert set(position_df.columns) == set(POSITION_ORDER), f"RUNTIME_POSITION_DATA_CSV 列不匹配: 缺少 {set(POSITION_ORDER) - set(position_df.columns)}, 多余 {set(position_df.columns) - set(POSITION_ORDER)}"
    atomic_write_csv(position_df, RUNTIME_POSITION_DATA_CSV)
    assert set(account_df.columns) == set(ACCOUNT_ORDER), f"RUNTIME_ACCOUNT_DATA_CSV 列不匹配: 缺少 {set(ACCOUNT_ORDER) - set(account_df.columns)}, 多余 {set(account_df.columns) - set(ACCOUNT_ORDER)}"
    atomic_write_csv(account_df, RUNTIME_ACCOUNT_DATA_CSV)


def execute_add_position_action_and_update_records(
        stock_code, stock_name, account_type, strategy_name,
        orig_buy_price, orig_buy_quantity, new_buy_price
):
    """执行加仓操作

    【实盘强制规则】
    ``new_buy_price`` 必须是**下单时刻的实时市场价格**（``ind.close_price[i]``），
    严禁传入策略计算的理论/历史参考价。通达信交易软件只会以实时价成交，
    记录价格必须与实际成交价保持一致，否则后续盈亏判断将全部失真。
    """
    trade_action = TradeAction()

    # 设置交易类型
    trade_type = "加仓"

    # 设置加仓理由
    add_position_reason = f"趋势向好，KDJ回钩+OBV拐点，亏损超过3%加仓"



    # 获取当前股票的持仓数据（用于获取上次加仓时间、次数等）
    position_df = read_csv_safe(RUNTIME_POSITION_DATA_CSV)
    mask = (position_df['股票代码'] == stock_code) & (position_df['账户类型'] == account_type)
    if mask.sum() == 0:
        return

    # 计算可用资金
    account_df = read_csv_safe(RUNTIME_ACCOUNT_DATA_CSV)
    account_row = account_df[account_df['账户类型'] == account_type].iloc[0]
    total_assets, available_funds = account_row['总资产'], account_row['可用余额']
    if available_funds < 1000:
        return

    # 加仓数量：初始仓位的50%，且为100的整数倍
    add_position_quantity = int(orig_buy_quantity * 0.5)
    add_position_quantity = (add_position_quantity // 100) * 100
    if add_position_quantity <= 0:
        return

    # 计算买入成本（使用统一口径，与回测对齐）
    buy_price = new_buy_price
    trade_amount, total_cost = calc_buy_total_cost(buy_price, add_position_quantity)
    commission, transfer_fee, total_buy_fee = calc_buy_fees(trade_amount)
    if total_cost > available_funds:
        return

    logger.info(
        f"📥 加仓提示:程序进行以下操作\n"
        f"股票代码:{stock_code}\n股票名称:{stock_name}\n账户类型:{account_type}\n"
        f"策略名称:{strategy_name}\n交易类型:{trade_type}\n加仓理由:{add_position_reason}\n"
        f"加仓价格:{new_buy_price}\n加仓数量:{add_position_quantity}\n"
    )

    # 执行买入操作（调用现有的买入动作）
    buy_ratio = "1/1"   # 实际操作中按实际数量买入
    trade_action.stock_buy_action(stock_code, account_type, buy_ratio, add_position_quantity)



    # 记录加仓日期
    add_position_date = datetime.now().strftime('%Y-%m-%d')
    # 记录加仓时间
    add_position_time = datetime.now().strftime('%H:%M:%S')



    # 更新持仓数据：合并买入数量，重新计算平均成本
    new_total_quantity = orig_buy_quantity + add_position_quantity
    new_avg_price = (orig_buy_price * orig_buy_quantity + buy_price * add_position_quantity) / new_total_quantity
    position_df.loc[mask, '买入数量'] = new_total_quantity
    position_df.loc[mask, '买入价格'] = round(new_avg_price, 2)
    position_df.loc[mask, '今日加仓状态'] = 1   # 标记已加仓
    assert set(position_df.columns) == set(POSITION_ORDER), f"RUNTIME_POSITION_DATA_CSV 列不匹配: 缺少 {set(POSITION_ORDER) - set(position_df.columns)}, 多余 {set(position_df.columns) - set(POSITION_ORDER)}"
    atomic_write_csv(position_df, RUNTIME_POSITION_DATA_CSV)

    # 更新账户资金（与买入口径一致）
    # 可用余额 -= 实际总支出（成交金额+买入手续费）
    account_df.loc[account_df['账户类型'] == account_type, '可用余额'] = round(available_funds - total_cost, 2)
    # 总资产 -= 加仓手续费（与买入时同样处理，避免持仓期间总资产虚高）
    account_df.loc[account_df['账户类型'] == account_type, '总资产'] = round(total_assets - total_buy_fee, 2)
    assert set(account_df.columns) == set(ACCOUNT_ORDER), f"RUNTIME_ACCOUNT_DATA_CSV 列不匹配: 缺少 {set(ACCOUNT_ORDER) - set(account_df.columns)}, 多余 {set(account_df.columns) - set(ACCOUNT_ORDER)}"
    atomic_write_csv(account_df, RUNTIME_ACCOUNT_DATA_CSV)

    # 记录交易日志
    trade_log_df = read_csv_safe(RUNTIME_TRADE_LOG_CSV)
    new_log = pd.DataFrame([{
        '股票代码': stock_code, '股票名称': stock_name, '账户类型': account_type,
        '策略名称': strategy_name, '交易类型': trade_type,
        '交易日期': add_position_date, '交易时间': add_position_time,
        '交易价格': buy_price, '交易理由': add_position_reason, '交易数量': add_position_quantity
    }])
    updated_log = pd.concat([trade_log_df, new_log], ignore_index=True)
    assert set(updated_log.columns) == set(TRADE_LOG_ORDER), f"RUNTIME_TRADE_LOG_CSV 列不匹配: 缺少 {set(TRADE_LOG_ORDER) - set(updated_log.columns)}, 多余 {set(updated_log.columns) - set(TRADE_LOG_ORDER)}"
    atomic_write_csv(updated_log, RUNTIME_TRADE_LOG_CSV)


def post_market_position_update():
    """收盘后更新持仓数据（持仓天数+1，重置今日状态）"""
    # 读取持仓数据
    position_df = read_csv_safe(RUNTIME_POSITION_DATA_CSV)
    # 收盘后更新对应数据参数
    position_df['持仓天数'] = position_df['持仓天数'] + 1
    position_df['今日买入状态'] = 0
    position_df['今日卖出状态'] = 0
    position_df['今日加仓状态'] = 0
    # 写回文件
    assert set(position_df.columns) == set(POSITION_ORDER), f"RUNTIME_POSITION_DATA_CSV 列不匹配: 缺少 {set(POSITION_ORDER) - set(position_df.columns)}, 多余 {set(position_df.columns) - set(POSITION_ORDER)}"
    atomic_write_csv(position_df, RUNTIME_POSITION_DATA_CSV)

    logger.info(f"💼 股票持仓数据的盘后处理程序，执行完毕")