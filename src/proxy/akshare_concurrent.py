# !/usr/bin/env python
"""
akshare 原生 fetch_paginated_data 的并发增强补丁。

=== 替换原理 ===
akshare 原生 utils/func.fetch_paginated_data 是串行分页：for page in range(2, total+1)
    一页一页顺序请求，每页还 sleep(0.5~1.5s) 限流。
实盘 30s 窗口约束下，20 页就是 20 × (RTT + 1s) ≈ 30s+，直接超时。

本模块重写 fetch_paginated_data 为 ThreadPoolExecutor(max_workers=8) 并发版，
    配合 timeout=15s（覆盖 akshare 全局默认 (10, 60) 的 60s 读取容忍值）、
    交易时段 stop_flag 熔断、单页错误隔离。

=== 如何生效 ===
src/proxy/http_patch.py.install_fast_patch() 在启动时遍历 sys.modules 中所有 akshare*
    子模块，把它们各自的 fetch_paginated_data 指针指向这里的并发版。
    只替换这一个函数，akshare 原生其他函数一律不动。
当前 patch 覆盖约 19 个 akshare 子模块（stock_zh_a_hist、stock_fund_em 等）。

=== 本模块只暴露两个内部函数 ===
_get_page / fetch_paginated_data。其余 akshare.utils.func 的函数（ffill_to_index、
    resample_kline、check_kline_period、set_df_columns）不在本模块重复，
    patch 机制也不碰它们。
"""

# ---------- 标准库 ----------
import logging
import math
import random
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, Optional

# ---------- 第三方库 ----------
import pandas as pd
from akshare.utils import http
from akshare.utils.tqdm import get_tqdm

# ---------- 本地模块 ----------
from src.rules.trading_calendar import is_trading_time

logger = logging.getLogger(__name__)


class OutsideTradingWindowError(Exception):
    """行情获取过程中跨越了交易时段边界，数据不完整，调用方应放弃本轮"""


def _get_page(url: str, params: Dict, timeout: int = 15):
    """
    取一页东方财富分页数据；每次新建连接，失败时按 http.request_with_retry 的策略重试
    :return: 响应对象
    :rtype: requests.Response
    """
    r = http.request_with_retry(
        "get", url, params=params, fresh_session=True, timeout=timeout
    )
    r.raise_for_status()
    return r


def fetch_paginated_data(url: str, base_params: Dict, timeout: int = 15):
    """
    东方财富-分页获取数据并合并结果
    https://quote.eastmoney.com/f1.html?newcode=0.000001
    :param url: 股票代码
    :type url: str
    :param base_params: 基础请求参数
    :type base_params: dict
    :param timeout: 请求超时时间
    :type timeout: int
    :return: 合并后的数据
    :rtype: pandas.DataFrame
    :raises OutsideTradingWindowError: 分页进行中已跨越交易时段边界
    """
    params = base_params.copy()
    r = _get_page(url, params, timeout)
    data_json = r.json()
    per_page_num = len(data_json["data"]["diff"])
    total_page = math.ceil(data_json["data"]["total"] / per_page_num)
    temp_list = []
    temp_list.append(pd.DataFrame(data_json["data"]["diff"]))
    pages = list(range(2, total_page + 1))
    if pages:
        if not is_trading_time():
            logger.warning(
                "⏰ 已非交易时段，放弃本轮行情获取（跳过剩余 %d 页）",
                len(pages),
            )
            raise OutsideTradingWindowError(
                f"非交易时段，跳过剩余 {len(pages)} 页"
            )

        tqdm = get_tqdm()
        stop_flag = threading.Event()

        def fetch_page(page: int) -> Optional[pd.DataFrame]:
            if stop_flag.is_set():
                return None
            if not is_trading_time():
                stop_flag.set()
                return None
            page_params = base_params.copy()
            page_params.update({"pn": page})
            time.sleep(random.uniform(0.5, 1.5))
            r = _get_page(url, page_params, timeout)
            return pd.DataFrame(r.json()["data"]["diff"])

        with ThreadPoolExecutor(max_workers=min(8, len(pages))) as executor:
            futures = {executor.submit(fetch_page, page): page for page in pages}
            page_results = {}
            for future in tqdm(
                as_completed(futures), total=len(futures), leave=False
            ):
                page_results[futures[future]] = future.result()

        if stop_flag.is_set():
            logger.warning("⏰ 行情获取中途跨越交易时段边界，放弃本轮")
            raise OutsideTradingWindowError("分页进行中跨越交易时段边界")

        temp_list.extend(page_results[p] for p in pages if page_results.get(p) is not None)

    temp_df = pd.concat(temp_list, ignore_index=True)
    temp_df["f3"] = pd.to_numeric(temp_df["f3"], errors="coerce")
    temp_df = temp_df.sort_values(by=["f3"], ascending=False, ignore_index=True)
    temp_df = temp_df.reset_index()
    temp_df["index"] = temp_df["index"].astype(int) + 1
    return temp_df
