"""交易调度器：定时任务调度 + 交易时段控制。"""

# ---------- 标准库 ----------
import time
import threading
import logging

# ---------- 本地模块 ----------
from src.rules.market_rules import is_trading_day, is_trading_time, should_run_trading, is_close_of_day
from src.utils.paths import (
    STOCK_SPOT_PARQUET, STOCK_FUND_RANK_PARQUET,
    INDEX_STOCK_INFO_PARQUET, HS300_PARQUET, ZZ500_PARQUET, ZZ1000_PARQUET, ZZ2000_PARQUET
)
from src.utils.storage import atomic_write_parquet
from src.data import (
    update_stock_daily,
    update_stock_fund_flow,
    fetch_and_save_industry_board_mapping,
    fetch_realtime_spot,
)
from src.data.akshare_contracts import (
    apply_contract, SPOT_COLUMN_MAP, SPOT_EN_COLS,
    FUND_FLOW_RANK_COLUMN_MAP, FUND_FLOW_RANK_EN_COLS,
)
from src.proxy.akshare_src.func import OutsideTradingWindowError
from src.trading.executor import TradeAction, post_market_position_update
from src.trading.engine import choose_stock_action, buy_stock_action, sell_stock_action
from src.trading.worker_pool import destroy_resident_pool
from src.trading.config import TradingConfig
from src.indicators.indicator_precompute import precompute_all

logger = logging.getLogger(__name__)

_IDLE_POLL_SECONDS = 5


def run(config: TradingConfig = None,
        *,
        on_start_dashboard=None):
    """
    股票自动交易主循环

    参数:
        config: TradingConfig 配置实例，如果不传则使用默认配置（全部启用）
        on_start_dashboard: 启动仪表盘的回调函数，可由入口传入（避免反向依赖 dashboard 层）
    """
    if config is None:
        config = TradingConfig()

    # 获取启用的策略列表
    enabled_list = config.enabled_strategies

    logger.info(f"🚀 股票自动交易程序，执行开始！！！！！")
    logger.info(f"📋 启用策略: {enabled_list if enabled_list is not None else '全部'}")

    # ========== 入口校验：非交易日（周末）直接退出，交易日任何时间都允许启动 ==========
    # 交易日开盘前（如 08:00 启动）会走主循环 else 分支 sleep 等待，到 09:30 自动进入交易
    if not is_trading_day():
        logger.warning("=" * 70)
        logger.warning(f"⚠️  今天不是交易日（周末），自动交易程序不启动")
        logger.warning("=" * 70)
        return

    # 初始化交易应用
    trade_action = TradeAction()
    trade_action.start_trade_app()

    # 启动 Dash 监控（守护线程）—— 通过依赖注入回调调用，防止 trading 层反向依赖 dashboard
    if on_start_dashboard is not None:
        on_start_dashboard()
    else:
        logger.info("ℹ️  未配置 on_start_dashboard 回调，跳过 Dashboard 启动")

    # 主程序循环
    while True:
        # 所有时间判断都委托给 market_rules.py，scheduler 只调函数
        if should_run_trading():
            logger.info(f"⏰ 交易时段：行情获取 → 卖出 → 选股 → 买入")

            # 执行股票资金流数据获取操作(暂时不获取，过于消耗IP了)
            flow_rank_df = None

            # # 执行股票资金流数据获取操作
            # flow_rank_df = ak.stock_fund_flow_individual_rank_em(indicator="今日")
            # if '序号' in flow_rank_df.columns:
            #     flow_rank_df.drop(columns='序号', inplace=True)
            # flow_rank_df.drop_duplicates(inplace=True)
            # atomic_write_parquet(flow_rank_df, STOCK_FUND_RANK_PARQUET)
            # # 股票资金流数据清洗与处理
            # flow_rank_df = (
            #     flow_rank_df
            #     # 设置索引
            #     .set_index('代码', drop=False)
            #     # 股票名称过滤（排除ST/PT/退市）
            #     .loc[lambda x: ~x['名称'].str.contains('ST|PT|退')]
            #     # 使用字符串开头过滤代码
            #     .loc[lambda x: ~x['代码'].str.startswith(tuple(['1', '3', '4', '688', '8', '9']))]
            # )
            # logger.info(f"A股股票资金流数据的获取程序，执行完毕")

            t0 = time.time()
            try:
                spot_df = fetch_realtime_spot()
            except OutsideTradingWindowError as e:
                logger.warning(f"行情获取跨越交易时段边界，放弃本轮（{e}）")
                continue
            except Exception as e:
                logger.error(f"行情获取异常（{type(e).__name__}）: {e}")
                continue
            if spot_df.empty:
                logger.warning("行情获取返回空 DataFrame，跳过本轮")
                continue

            raw_count = len(spot_df)
            spot_df = spot_df.copy()
            spot_df['代码'] = spot_df['代码'].astype(str).str.zfill(6)
            atomic_write_parquet(spot_df, STOCK_SPOT_PARQUET)
            spot_df = apply_contract(spot_df, SPOT_COLUMN_MAP, expected_en_cols=SPOT_EN_COLS).set_index('stock_code', drop=False)
            if flow_rank_df is not None:
                flow_rank_df = apply_contract(flow_rank_df, FUND_FLOW_RANK_COLUMN_MAP, expected_en_cols=FUND_FLOW_RANK_EN_COLS).set_index('stock_code', drop=False)
            fetch_sec = time.time() - t0
            logger.info(
                f"📥 行情获取 & 落盘完毕：原始 {raw_count} 只，"
                f"耗时 {fetch_sec:.1f}秒"
            )

            sell_stock_action(spot_df, flow_rank_df)
            choose_stock_action(
                spot_df, flow_rank_df,
                enabled_list, stock_pool_config=config.stock_pool
            )
            buy_stock_action(spot_df, flow_rank_df)

            # # 执行ETF数据获取操作
            # etf_spot_df = ak.fund_etf_spot_em().drop_duplicates()
            # # 设置索引
            # etf_spot_df = etf_spot_df.set_index('代码', drop=False)
            # logger.info(f"ETF实时行情数据的获取程序，执行完毕")
            # # 执行卖出股票操作
            # sell_etf_action(etf_spot_df)
            # # 执行买入股票操作
            # buy_etf_action(etf_spot_df)

            # # 执行LOF数据获取操作
            # lof_spot_df = ak.fund_lof_spot_em().drop_duplicates()
            # # 设置索引
            # lof_spot_df = lof_spot_df.set_index('代码', drop=False)
            # logger.info(f"LOF实时行情数据的获取程序，执行完毕")
            # # 执行卖出股票操作
            # sell_lof_action(lof_spot_df)
            # # 执行买入股票操作
            # buy_lof_action(lof_spot_df)

            # 盘中不 sleep：跑完一轮立即启动下一轮，行情数据不会等你

        elif is_close_of_day():
            # 收盘后：跑一次数据更新 + 预计算
            logger.info("🌙 收盘时段：执行数据更新与预计算")

            destroy_resident_pool(graceful=True)

            trade_action.send_stock_message_all()
            post_market_position_update()

            # # 单次返回所有 沪深京 A 股上市公司的实时行情数据
            # spot_df = ak.stock_zh_a_spot_em()
            # if '序号' in spot_df.columns:
            #     spot_df.drop(columns='序号', inplace=True)
            # spot_df.drop_duplicates(inplace=True)
            # atomic_write_parquet(spot_df, STOCK_SPOT_PARQUET)
            # logger.info(f"A股股票实时行情数据的获取程序，执行完毕")
            #
            # # 单次获取指定类型的个股资金流排名数据
            # flow_rank_df = ak.stock_fund_flow_individual_rank_em(indicator="今日")
            # if '序号' in flow_rank_df.columns:
            #     flow_rank_df.drop(columns='序号', inplace=True)
            # flow_rank_df.drop_duplicates(inplace=True)
            # atomic_write_parquet(flow_rank_df, STOCK_FUND_RANK_PARQUET)
            # logger.info(f"A股股票资金流数据的获取程序，执行完毕")

            # 更新行业板块成分股映射
            # fetch_and_save_industry_board_mapping()

            # # 获取A股主要指数成分股列表
            # index_stock_info = ak.index_stock_info()
            # atomic_write_parquet(index_stock_info, INDEX_STOCK_INFO_PARQUET)
            # # 沪深300指数（000300）：A股市场最具代表性的蓝筹股指数
            # hs300_df = ak.index_stock_cons_csindex(symbol="000300")
            # atomic_write_parquet(hs300_df, HS300_PARQUET)
            # # 中证500指数（000905）：中小盘股代表，沪深300之后500只
            # zz500_df = ak.index_stock_cons_csindex(symbol="000905")
            # atomic_write_parquet(zz500_df, ZZ500_PARQUET)
            # # 中证1000指数（000852）：小盘股代表，中证500之后1000只
            # zz1000_df = ak.index_stock_cons_csindex(symbol="000852")
            # atomic_write_parquet(zz1000_df, ZZ1000_PARQUET)
            # # 中证2000指数（932000）：微盘股代表，中证1000之后2000只
            # zz2000_df = ak.index_stock_cons_csindex(symbol="932000")
            # atomic_write_parquet(zz2000_df, ZZ2000_PARQUET)

            # # 东方财富-ETF 实时行情
            # etf_spot_df = ak.fund_etf_spot_em().drop_duplicates()
            # atomic_write_parquet(etf_spot_df, ETF_SPOT_PARQUET)
            # logger.info(f"ETF实时行情数据的获取程序，执行完毕")
            #
            # # 东方财富-LOF 实时行情
            # lof_spot_df = ak.fund_lof_spot_em().drop_duplicates()
            # atomic_write_parquet(lof_spot_df, LOF_SPOT_PARQUET)
            # logger.info(f"LOF实时行情数据的获取程序，执行完毕")

            # 更新当天的股票基本行情日频率数据
            update_stock_daily()
            # 更新当天的股票资金流日频率数据
            update_stock_fund_flow()

            # # 更新当天的股票筹码日频率数据
            # update_stock_cyq()
            # # 更新当天的股票ETF基本行情日频率数据
            # update_etf_daily()
            # # 更新当天的股票LOF基本行情日频率数据
            # update_lof_daily()
            # # 更新当天的股票指数行情日频率数据
            # update_index_daily()

            # 预计算股票指标，方便后续回测使用（同步执行，约2-3分钟）
            precompute_all()

            logger.info(f"🏁 股票自动交易程序，执行完毕！！！！！")
            break

        else:
            time.sleep(_IDLE_POLL_SECONDS)