"""批量回测：多策略并行回测，接收 callable worker_fn，不与引擎耦合。"""

# ---------- 标准库 ----------
import logging
import multiprocessing
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Callable, List, Optional

# ---------- 第三方库 ----------
import pandas as pd
from tqdm import tqdm

logger = logging.getLogger(__name__)


def run_batch_backtest(
        worker_fn: Callable,
        stock_codes: List[str],
        stock_zh_a_spot_em_df: pd.DataFrame,
        stock_individual_fund_flow_rank_df: pd.DataFrame,
        max_workers: Optional[int] = None,
        desc: str = "股票回测进度"
) -> List[tuple]:
    """
    批量并行执行回测

    参数:
        worker_fn: 可调用对象，签名为 fn(stock_code, spot_df, fund_flow_df) -> tuple
        stock_codes: 股票代码列表
        stock_zh_a_spot_em_df: 实时行情数据
        stock_individual_fund_flow_rank_df: 资金流数据
        max_workers: 最大工作进程数，None 表示 CPU核心数-1
        desc: 进度条描述

    返回:
        List[tuple]: (stock_code, success, perf, trades, stock_data, value_history)
    """
    if max_workers is None:
        max_workers = max(1, multiprocessing.cpu_count() - 1)

    results = []

    with ProcessPoolExecutor(max_workers=max_workers) as executor:
        futures = {
            executor.submit(
                worker_fn,
                stock_code,
                stock_zh_a_spot_em_df,
                stock_individual_fund_flow_rank_df
            ): stock_code
            for stock_code in stock_codes
        }

        for future in tqdm(as_completed(futures), total=len(stock_codes), desc=desc):
            try:
                result = future.result()
                results.append(result)
            except Exception as e:
                stock_code = futures[future]
                logger.error(f"股票 {stock_code} 回测失败: {e}")
                results.append((stock_code, False, None, None, None, None))

    return results


def collect_results(results: List[tuple]) -> dict:
    """
    收集并汇总回测结果（纯函数，返回聚合数据字典）

    参数:
        results: run_batch_backtest 返回的结果列表

    返回:
        dict: {
            'stock_performance': {stock_code: perf_dict, ...},
            'all_trades': [trade_dict, ...],
            'stock_results': {stock_code: {performance, trades, stock_data, value_history}, ...}
        }
    """
    stock_performance = {}
    all_trades = []
    stock_results = {}

    for stock_code, success, perf, trades, stock_data, value_history in results:
        if success and perf is not None:
            stock_performance[stock_code] = perf
            if trades:
                all_trades.extend(trades)
            stock_results[stock_code] = {
                'performance': perf,
                'trades': trades or [],
                'stock_data': stock_data,
                'value_history': value_history or [],
            }

    return {
        'stock_performance': stock_performance,
        'all_trades': all_trades,
        'stock_results': stock_results,
    }