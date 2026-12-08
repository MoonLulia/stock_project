"""股票实盘交易系统入口：初始化日志与代理补丁、配置实盘策略、启动 Dashboard 与交易主循环。"""

# ---------- 标准库 ----------
import logging
import threading

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本地模块 ----------
from src.utils.logger import setup_logger, TRADE_LOG_FILE
from src.proxy.network import install_patch
from src.trading.scheduler import run
from src.trading.config import StockOverride, TradingConfig


# ---------- 第一时间初始化日志系统 ----------
setup_logger(log_file=TRADE_LOG_FILE)

# ---------- 再加载代理补丁（必须在任何 akshare import 之前） ----------
install_patch(fast=True, retry=999999999)

logger = logging.getLogger(__name__)


# ==================== Dashboard 回调函数（入口侧实现，避免反向依赖）=====
def _start_dashboard():
    from src.dashboard.trade_dashboard import run_trade_dashboard
    dash_thread = threading.Thread(target=run_trade_dashboard, daemon=True)
    dash_thread.start()
    logger.info("📊 Dashboard 已启动，访问 http://127.0.0.1:5000")


# ==================== 主入口 ====================
if __name__ == '__main__':
    # 列名与数据对其显示
    pd.set_option('display.unicode.ambiguous_as_wide', True)
    pd.set_option('display.unicode.east_asian_width', True)
    # 显示所有列
    pd.set_option('display.max_columns', None)
    # 显示所有行
    pd.set_option('display.max_rows', None)
    # 当列太多时显示不清楚(当行数较多时取消自动换行的效果)
    pd.set_option('expand_frame_repr', False)

    # ==================== 统一配置 ====================
    config = TradingConfig(
        enabled_strategies=[
            "换斗移星（华锦版）",
            "法拉利法",
            "鲤鱼跳龙门",
            "慌境",
            "可利融义",
        ],
        stock_pool='hot_rank_top100',
        # -----------------------------------------------------------
        # per-stock 精细覆盖（每只股票独立配置「谁来检测 / 哪个账户 / 多少仓位」）
        # 被 override 的股票会自动追加到选股池，无需再配 extra_stocks
        # -----------------------------------------------------------
        stock_overrides=[
            StockOverride(
                stock_code='000636',
                strategies=['可利融义', '慌境'],
                accounts=['信达证券账户A', '信达证券账户B'],
                buy_ratio='1/1',
            ),
        ],
    )
    # =================================================

    # 运行主交易循环（Dashboard 启动由入口注入，避免反向依赖）
    run(
        config,
        on_start_dashboard=_start_dashboard,
    )