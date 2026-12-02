"""回测引擎：编排数据加载→股票池解析→批量回测→结果汇总的完整流程，具体回测逻辑委托给 StockBacktestWorker。"""

# ---------- 标准库 ----------
import logging
from typing import Optional

# ---------- 本地模块 ----------
from .config import BacktestConfig
from src.utils.paths import (
    STOCK_SPOT_PARQUET, STOCK_FUND_RANK_PARQUET,
)
from src.utils.storage import read_parquet_safe
from src.rules.stock_filters import apply_standard_filters
from src.data.akshare_contracts import (
    apply_contract, SPOT_COLUMN_MAP, SPOT_EN_COLS,
    FUND_FLOW_RANK_COLUMN_MAP, FUND_FLOW_RANK_EN_COLS,
)
from src.strategies import get_backtest_strategy_names, get_backtest_strategy_class
from .pool_resolver import StockPoolResolver
from .worker import StockBacktestWorker
from .performance import PerformanceCalculator
from .batch import run_batch_backtest, collect_results
from .field_registry import (
    SUMMARY_META, register_field, register_strategy_excel_fields,
)

logger = logging.getLogger(__name__)


class StockStrategyBacktester:
    def __init__(self, config: BacktestConfig, strategies=None):
        """
        股票回测引擎（纯构造，无全局副作用）

        参数:
        config: 回测配置对象
        strategies: 策略对象列表（直接传入时跳过自动加载）
        """
        self.config = config
        self._strategies_input = strategies
        self._pool_resolver = StockPoolResolver({
            'position_ratio': config.position_ratio,
            'stock_pool': config.stock_pool,
        })

        self.strategies = None
        self.all_trades = None
        self.stock_performance = None
        self.overall_performance = None
        self.stock_results = None

    def _ensure_strategies_loaded(self):
        """注册 field + 加载策略（有全局副作用，但只在真正跑回测时才触发）"""
        register_strategy_excel_fields(register_field)
        if self._strategies_input is not None:
            self.strategies = self._strategies_input
        else:
            enabled = self.config.enabled_strategies
            if enabled is None:
                selected_names = get_backtest_strategy_names()
            else:
                selected_names = enabled
            self.strategies = []
            for name in selected_names:
                cls = get_backtest_strategy_class(name)
                if cls:
                    self.strategies.append(cls())
                    logger.info(f"✅ 加载策略: {name}")
                else:
                    logger.warning(f"⚠️ 未知策略: {name}，请检查策略文件是否已注册")
            logger.info(f"启用的回测策略: {[s.name for s in self.strategies]}")

    def run_backtest(self, max_workers: Optional[int] = None):
        """执行批量回测"""
        self._ensure_strategies_loaded()

        cfg = self.config

        self.all_trades = []
        self.stock_performance = {}
        self.overall_performance = {}
        self.stock_results = {}

        # 1. 加载数据（回测全程离线，固定读本地 CSV）
        spot_df = read_parquet_safe(STOCK_SPOT_PARQUET)
        flow_rank_df = read_parquet_safe(STOCK_FUND_RANK_PARQUET)

        spot_df = apply_contract(spot_df, SPOT_COLUMN_MAP, expected_en_cols=SPOT_EN_COLS)
        flow_rank_df = apply_contract(flow_rank_df, FUND_FLOW_RANK_COLUMN_MAP, expected_en_cols=FUND_FLOW_RANK_EN_COLS)

        # 2. 数据清洗
        spot_df = apply_standard_filters(spot_df)
        flow_rank_df = apply_standard_filters(flow_rank_df)

        # 3. 解析股票池（直接调 resolver）
        stock_code_list = self._pool_resolver.resolve(spot_df)
        logger.info(f"开始批量回测 {len(stock_code_list)} 只股票")

        # 4. 创建 Worker 并执行批量回测
        worker = StockBacktestWorker(
            strategies=self.strategies,
            strategy_config={
                'position_ratio': cfg.position_ratio,
                'stock_pool': cfg.stock_pool,
            },
            initial_capital_per_stock=cfg.initial_capital,
            start_date=cfg.start_date,
            end_date=cfg.end_date,
        )

        results = run_batch_backtest(
            worker_fn=worker,
            stock_codes=stock_code_list,
            spot_df=spot_df,
            flow_rank_df=flow_rank_df,
            max_workers=max_workers,
            desc="股票回测进度",
        )

        # 5. 收集结果（纯函数，返回聚合字典）
        aggregated = collect_results(results)
        self.all_trades = aggregated['all_trades']
        self.stock_performance = aggregated['stock_performance']
        self.stock_results = aggregated['stock_results']

        # 6. 计算总体绩效并输出日志
        self._calculate_overall_performance()
        self._log_performance_summary()

    def _calculate_overall_performance(self):
        """计算总体绩效"""
        self.overall_performance = PerformanceCalculator.calculate_overall(
            all_trades=self.all_trades,
            stock_performance=self.stock_performance,
            initial_capital_per_stock=self.config.initial_capital
        )

    def _log_performance_summary(self):
        """打日志输出绩效汇总（引擎只记录，Excel/Dashboard 报告由外部生成）"""
        p = self.overall_performance
        logger.info("\n" + "=" * 70)
        logger.info("总体回测效果汇总")
        logger.info("=" * 70)

        for label, key, fmt in SUMMARY_META:
            value = p.get(key, 0)
            if key in ('total_return', 'win_rate', 'avg_return', 'avg_profit', 'avg_loss',
                       'max_profit', 'max_loss', 'sum_price_change'):
                logger.info(f"{label}: {value * 100:.2f}%")
            elif key in ('total_initial_capital', 'total_final_capital', 'total_profit',
                         'original_result', 'final_result'):
                logger.info(f"{label}: {value:,.2f}元")
            elif key == 'avg_position_days':
                logger.info(f"{label}: {value:.1f}天")
            else:
                logger.info(f"{label}: {value}")

        logger.info("=" * 70)