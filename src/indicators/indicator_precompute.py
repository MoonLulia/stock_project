"""收盘预计算任务：日终数据预处理 + 指标批量计算。"""

# ---------- 标准库 ----------
import logging
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor, as_completed

# ---------- 第三方库 ----------
from tqdm import tqdm

# ---------- 本地模块 ----------
from src.utils.paths import STOCK_DAILY_HIST_DIR, STOCK_INDICATORS_DIR
from src.utils.storage import atomic_write_parquet
from src.indicators.indicator_pipeline import build_precompute_indicator_df
from src.utils.logger import setup_logger

logger = logging.getLogger(__name__)

PRECOMPUTE_MAX_WORKERS_HARD_CAP = 28


def _get_precompute_max_workers(cpu_cores: int) -> int:
    """【页面文件保护】多进程 worker 数推导。

    Windows spawn 下每个子进程会重新 import pandas/numpy（~100~200MB 提交内存），
    若 32 核机器直接 spawn 31 个 = 瞬间 ~6GB 额外提交内存，极易触发：
        ImportError: DLL load failed: 页面文件太小，无法完成操作。
    故加一层硬上限（28）+ 环境变量覆盖（STOCK_PRECOMPUTE_POOL_SIZE）。
    engine 实盘进程池（STOCK_PROC_POOL_SIZE）不受此影响。
    """
    _env = os.environ.get('STOCK_PRECOMPUTE_POOL_SIZE', '').strip()
    if _env.isdigit():
        return max(1, min(int(_env), cpu_cores))
    return max(1, min(cpu_cores - 1, PRECOMPUTE_MAX_WORKERS_HARD_CAP))


def process_one_stock(stock_code):
    try:
        df = build_precompute_indicator_df(stock_code)
        if df is None:
            return stock_code, 'skip'
        out_path = STOCK_INDICATORS_DIR / f"{stock_code}.parquet"
        atomic_write_parquet(df, out_path)
        return stock_code, 'ok'
    except Exception as e:
        logger.error(f"预计算异常 {stock_code}: {e}")
        return stock_code, 'error'


def precompute_all():
    """【收盘后预计算入口】全量重算所有股票指标（含今日最新K线）。"""
    stock_codes = sorted([p.stem for p in STOCK_DAILY_HIST_DIR.glob("*.parquet")])
    if not stock_codes:
        logger.info("没有需要预计算的股票，直接结束")
        return

    logger.info(f"共发现 {len(stock_codes)} 只股票，开始全量重算所有指标（含今日最新K线）")
    cpu_cores = multiprocessing.cpu_count()
    max_workers = _get_precompute_max_workers(cpu_cores)
    logger.info(
        f"CPU 核心数: {cpu_cores}，预计算使用 {max_workers} 个工作进程"
        f"（硬上限={PRECOMPUTE_MAX_WORKERS_HARD_CAP}，可用环境变量 STOCK_PRECOMPUTE_POOL_SIZE 覆盖）"
    )

    ctx = multiprocessing.get_context('spawn')
    with ProcessPoolExecutor(max_workers=max_workers, mp_context=ctx) as executor:
        futures = {executor.submit(process_one_stock, code): code for code in stock_codes}
        ok_count = 0
        skip_count = 0
        error_count = 0
        error_details = []
        for future in tqdm(as_completed(futures), total=len(futures), desc="计算进度"):
            try:
                result = future.result()
                code, status = result
                if status == 'ok':
                    ok_count += 1
                elif status == 'skip':
                    skip_count += 1
                elif status == 'error':
                    error_count += 1
                    error_details.append(code)
            except Exception as e:
                code = futures.get(future, '?')
                logger.error(f"子进程崩溃 股票={code}: {repr(e)}")
                error_count += 1
                error_details.append(code)
    total = len(stock_codes)
    logger.info(f"预计算完成：成功 {ok_count} 只 / 跳过 {skip_count} 只（日线不足或无数据） / 异常 {error_count} 只 / 总计 {total} 只")
    if error_details:
        logger.warning(f"异常股票列表: {error_details[:20]}{' ...' if len(error_details) > 20 else ''}")


if __name__ == '__main__':
    setup_logger(level=logging.INFO)
    precompute_all()
