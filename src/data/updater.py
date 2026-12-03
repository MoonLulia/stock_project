"""数据更新器：负责批量增量更新本地数据文件。"""

# ---------- 标准库 ----------
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

# ---------- 第三方库 ----------
import pandas as pd
import requests
from tqdm import tqdm

# ---------- 本地模块 ----------
from src.data.fetcher import (
    fetch_stock_cyq,
    fetch_daily_hist, fetch_fund_flow,
    fetch_etf_spot, fetch_etf_hist, fetch_lof_spot, fetch_lof_hist,
    fetch_index_daily, fetch_board_industry_name, fetch_board_industry_cons,
    fetch_trade_calendar,
    fetch_realtime_spot, fetch_hot_rank,
    fetch_fund_flow_rank, fetch_index_stock_info,
)
from src.data.akshare_contracts import (
    STOCK_HIST_CN_COLS, FUND_FLOW_CN_COLS,
    ETF_HIST_CN_COLS, LOF_HIST_CN_COLS,
    INDEX_HIST_EN_COLS, CYQ_CN_COLS,
    BOARD_NAME_CN_COLS, BOARD_CONS_CN_COLS,
)
from src.utils.paths import (
    STOCK_DAILY_DIR, STOCK_FUND_FLOW_DIR,
    STOCK_CYQ_DIR, ETF_DAILY_DIR, LOF_DAILY_DIR, INDEX_DAILY_DIR,
    STOCK_SPOT_PARQUET, TRADE_CAL_PARQUET,
    ETF_SPOT_PARQUET, LOF_SPOT_PARQUET,
    STOCK_FUND_RANK_PARQUET, INDEX_STOCK_INFO_PARQUET, HOT_RANK_PARQUET,
)
from src.utils.storage import atomic_write_parquet, read_parquet_safe

logger = logging.getLogger(__name__)

def get_ex_dividend_stock_codes():
    today = pd.Timestamp.now().strftime('%Y-%m-%d')
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    params = {
        "sortColumns": "PLAN_NOTICE_DATE",
        "sortTypes": "-1",
        "pageSize": "500",
        "pageNumber": "1",
        "reportName": "RPT_SHAREBONUS_DET",
        "columns": "ALL",
        "source": "WEB",
        "client": "WEB",
        "filter": f"""(EX_DIVIDEND_DATE='{today}')(ASSIGN_PROGRESS="实施分配")""",
    }
    try:
        r = requests.get(url, params=params, timeout=15)
        data = r.json()
    except Exception as e:
        logger.warning(f"查询今日除权除息股票失败: {e}")
        return set()
    if not data.get('success') or not data.get('result'):
        return set()
    codes = set()
    for item in data['result'].get('data', []) or []:
        raw = item.get('SECURITY_CODE')
        if raw is None:
            continue
        code = str(raw).strip()
        if code:
            codes.add(code.strip().zfill(6))
    return codes

# ==================== 股票回测基本行情日频率 ====================
def update_stock_daily():
    logger.info("📊 获取股票回测基本行情日频率数据程序开始执行")
    spot_df = read_parquet_safe(STOCK_SPOT_PARQUET).set_index('代码', drop=False)
    stock_code_list = spot_df['代码']
    end_date = datetime.now().strftime('%Y%m%d')
    period = 'daily'
    adjust = 'qfq'

    logger.info("🔍 正在扫描今日除权除息股票...")
    ex_div_codes = get_ex_dividend_stock_codes()
    logger.info(f"今日有除权除息的股票: {len(ex_div_codes)} 只，这些将全量拉取")

    full_count = 0
    inc_count = 0
    task_args_list = []
    for stock_code in stock_code_list:
        sc = stock_code
        full_refresh = sc in ex_div_codes
        if full_refresh:
            full_count += 1
        else:
            parquet_path = STOCK_DAILY_DIR / f"{sc}.parquet"
            if not parquet_path.exists():
                full_refresh = True
                full_count += 1
            else:
                inc_count += 1
        task_args_list.append((sc, end_date, period, adjust, full_refresh))

    new_or_missing = full_count - len(ex_div_codes)
    logger.info(f"📋 任务分配: 共 {full_count + inc_count} 只股票, "
                f"全量拉取 {full_count} 只 (除权除息 {len(ex_div_codes)} + 新股/无历史 {new_or_missing}), "
                f"增量追加 {inc_count} 只")

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {
            executor.submit(_update_single_stock_daily,
                            sc, end_date, period, adjust, full_refresh):
                sc for sc, end_date, period, adjust, full_refresh in task_args_list
        }
        with tqdm(total=len(futures), desc="获取股票回测基本行情日频率数据进度") as pbar:
            for future in as_completed(futures):
                stock_code = futures[future]
                try:
                    future.result(timeout=900)
                except Exception as e:
                    logger.error(f"时间超时，股票 {stock_code} 获取失败: {e}")
                finally:
                    pbar.update(1)

    logger.info("🏁 获取股票回测基本行情日频率数据程序执行完毕")

def _update_single_stock_daily(stock_code, end_date, period, adjust, full_refresh=True):
    parquet_path = STOCK_DAILY_DIR / f"{stock_code}.parquet"

    if full_refresh:
        new_df = fetch_daily_hist(
            symbol=stock_code, start_date='19900101',
            end_date=end_date, period=period, adjust=adjust,
        )
        if new_df.empty:
            logger.info(f"股票 {stock_code} 日线返回空 DataFrame，跳过（东方财富可能无该股票历史数据）")
            return
        combined_df = new_df
    else:
        try:
            existing_df = pd.read_parquet(parquet_path, engine='pyarrow')
        except Exception:
            existing_df = pd.DataFrame()
        if existing_df.empty:
            new_df = fetch_daily_hist(
                symbol=stock_code, start_date='19900101',
                end_date=end_date, period=period, adjust=adjust,
            )
            if new_df.empty:
                logger.info(f"股票 {stock_code} 日线返回空 DataFrame，跳过（东方财富可能无该股票历史数据）")
                return
            combined_df = new_df
        else:
            last_date = existing_df['日期'].max()
            if hasattr(last_date, 'strftime'):
                last_ts = pd.Timestamp(last_date)
            else:
                last_ts = pd.Timestamp(str(last_date))
            inc_start = (last_ts + timedelta(days=1)).strftime('%Y%m%d')
            new_df = fetch_daily_hist(
                symbol=stock_code, start_date=inc_start,
                end_date=end_date, period=period, adjust=adjust,
            )
            if new_df.empty:
                combined_df = existing_df
            else:
                combined_df = pd.concat([existing_df, new_df], ignore_index=True)

    combined_df['日期'] = pd.to_datetime(combined_df['日期'])
    combined_df = combined_df.sort_values('日期').drop_duplicates(subset='日期', keep='last').reset_index(drop=True)
    STOCK_DAILY_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_parquet(combined_df, parquet_path)

# ==================== 资金流 ====================
def update_stock_fund_flow():
    logger.info("💰 获取股票回测资金流日频率数据程序开始执行")
    spot_df = read_parquet_safe(STOCK_SPOT_PARQUET).set_index('代码', drop=False)
    stock_code_list = spot_df['代码']
    with ThreadPoolExecutor(max_workers=100) as executor:
        futures = {executor.submit(_update_single_stock_fund_flow, stock_code):
                       stock_code for stock_code in stock_code_list}
        for future in tqdm(as_completed(futures), total=len(stock_code_list), desc="获取资金流数据进度"):
            stock_code = futures[future]
            try:
                future.result(timeout=900)
            except Exception as e:
                logger.error(f"股票 {stock_code} 资金流更新失败: {e}")
    logger.info("🏁 获取股票回测资金流日频率数据程序执行完毕")

def _update_single_stock_fund_flow(stock_code):
    parquet_path = STOCK_FUND_FLOW_DIR / f"{stock_code}.parquet"
    existing_df = None
    if parquet_path.exists():
        try:
            existing_df = pd.read_parquet(parquet_path, engine='pyarrow')
        except Exception:
            pass
    market_id = 'sz'
    if stock_code.startswith('0'):
        market_id = 'sz'
    elif stock_code.startswith('6'):
        market_id = 'sh'
    elif stock_code.startswith('8'):
        market_id = 'bj'
    new_df = fetch_fund_flow(stock=stock_code, market=market_id)
    if new_df.empty:
        return
    combined_df = pd.concat([existing_df, new_df], ignore_index=True) if existing_df is not None else new_df
    combined_df['日期'] = pd.to_datetime(combined_df['日期'])
    combined_df = combined_df.sort_values('日期').drop_duplicates(subset='日期', keep='last').reset_index(drop=True)
    STOCK_FUND_FLOW_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_parquet(combined_df, parquet_path)

# ==================== ETF 日线 ====================
def update_etf_daily():
    logger.info("📈 获取股票ETF回测基本行情日频率数据程序开始执行")
    etf_spot_df = fetch_etf_spot().set_index('代码', drop=False)
    stock_code_list = etf_spot_df['代码']
    start_date = '19900101'
    end_date = datetime.now().strftime('%Y%m%d')
    period = 'daily'
    adjust = 'qfq'
    with ThreadPoolExecutor(max_workers=100) as executor:
        futures = {executor.submit(_update_single_etf_daily,
                                   stock_code, start_date, end_date, period, adjust):
                       stock_code for stock_code in stock_code_list}
        for future in tqdm(as_completed(futures), total=len(stock_code_list), desc="获取ETF日线数据进度"):
            stock_code = futures[future]
            try:
                future.result(timeout=900)
            except Exception as e:
                logger.error(f"ETF {stock_code} 更新失败: {e}")
    logger.info("🏁 获取股票ETF回测基本行情日频率数据程序执行完毕")

def _update_single_etf_daily(stock_code, start_date, end_date, period, adjust):
    parquet_path = ETF_DAILY_DIR / f"{stock_code}.parquet"
    existing_df = None
    if parquet_path.exists():
        try:
            existing_df = pd.read_parquet(parquet_path, engine='pyarrow')
        except Exception:
            pass
    new_df = fetch_etf_hist(symbol=stock_code, start_date=start_date, end_date=end_date, period=period, adjust=adjust)
    if new_df.empty:
        return
    combined_df = pd.concat([existing_df, new_df], ignore_index=True) if existing_df is not None else new_df
    combined_df['日期'] = pd.to_datetime(combined_df['日期'])
    combined_df = combined_df.sort_values('日期').drop_duplicates(subset='日期', keep='last').reset_index(drop=True)
    ETF_DAILY_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_parquet(combined_df, parquet_path)

# ==================== LOF 日线 ====================
def update_lof_daily():
    logger.info("📊 获取股票LOF回测基本行情日频率数据程序开始执行")
    lof_spot_df = fetch_lof_spot().set_index('代码', drop=False)
    stock_code_list = lof_spot_df['代码']
    start_date = '19900101'
    end_date = datetime.now().strftime('%Y%m%d')
    period = 'daily'
    adjust = 'qfq'
    with ThreadPoolExecutor(max_workers=100) as executor:
        futures = {executor.submit(_update_single_lof_daily,
                                   stock_code, start_date, end_date, period, adjust):
                       stock_code for stock_code in stock_code_list}
        for future in tqdm(as_completed(futures), total=len(stock_code_list), desc="获取LOF日线数据进度"):
            stock_code = futures[future]
            try:
                future.result(timeout=900)
            except Exception as e:
                logger.error(f"LOF {stock_code} 更新失败: {e}")
    logger.info("🏁 获取股票LOF回测基本行情日频率数据程序执行完毕")

def _update_single_lof_daily(stock_code, start_date, end_date, period, adjust):
    parquet_path = LOF_DAILY_DIR / f"{stock_code}.parquet"
    existing_df = None
    if parquet_path.exists():
        try:
            existing_df = pd.read_parquet(parquet_path, engine='pyarrow')
        except Exception:
            pass
    new_df = fetch_lof_hist(symbol=stock_code, start_date=start_date, end_date=end_date, period=period, adjust=adjust)
    if new_df.empty:
        return
    combined_df = pd.concat([existing_df, new_df], ignore_index=True) if existing_df is not None else new_df
    combined_df['日期'] = pd.to_datetime(combined_df['日期'])
    combined_df = combined_df.sort_values('日期').drop_duplicates(subset='日期', keep='last').reset_index(drop=True)
    LOF_DAILY_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_parquet(combined_df, parquet_path)

# ==================== 筹码分布 ====================
def update_stock_cyq():
    logger.info("🎯 获取股票回测筹码分布数据程序开始执行")
    spot_df = read_parquet_safe(STOCK_SPOT_PARQUET).set_index('代码', drop=False)
    stock_code_list = spot_df['代码']
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = {executor.submit(_update_single_stock_cyq, stock_code):
                       stock_code for stock_code in stock_code_list}
        for future in tqdm(as_completed(futures), total=len(stock_code_list), desc="获取筹码分布数据进度"):
            stock_code = futures[future]
            try:
                future.result(timeout=900)
            except Exception as e:
                logger.error(f"股票 {stock_code} 筹码分布更新失败: {e}")
    logger.info("🏁 获取股票回测筹码分布数据程序执行完毕")

def _update_single_stock_cyq(stock_code):
    parquet_path = STOCK_CYQ_DIR / f"{stock_code}.parquet"
    existing_df = None
    if parquet_path.exists():
        try:
            existing_df = pd.read_parquet(parquet_path, engine='pyarrow')
        except Exception:
            pass
    adjust = 'qfq'
    new_df = fetch_stock_cyq(stock_code, adjust)
    if new_df.empty:
        return
    combined_df = pd.concat([existing_df, new_df], ignore_index=True) if existing_df is not None else new_df
    combined_df['日期'] = pd.to_datetime(combined_df['日期'])
    combined_df = combined_df.sort_values('日期').drop_duplicates(subset='日期', keep='last').reset_index(drop=True)
    STOCK_CYQ_DIR.mkdir(parents=True, exist_ok=True)
    atomic_write_parquet(combined_df, parquet_path)

# ==================== 指数（保留CSV） ====================
def update_index_daily():
    logger.info("📈 获取股票回测指数行情日频率数据程序开始执行")
    INDEX_DAILY_DIR.mkdir(parents=True, exist_ok=True)
    start_date = '19900101'
    end_date = datetime.now().strftime('%Y%m%d')
    index_df_sz = fetch_index_daily(symbol='sz399001', start_date=start_date, end_date=end_date)
    atomic_write_parquet(index_df_sz, INDEX_DAILY_DIR / 'sz399001.parquet')
    index_df_sh = fetch_index_daily(symbol='sh000001', start_date=start_date, end_date=end_date)
    atomic_write_parquet(index_df_sh, INDEX_DAILY_DIR / 'sh000001.parquet')
    logger.info("🏁 获取股票回测指数行情日频率数据程序执行完毕")

# ==================== 行业板块映射 ====================
def fetch_and_save_industry_board_mapping():
    """
    获取所有行业板块的实时行情数据及其对应的成分股，
    将 [股票代码, 股票名称, 板块代码, 板块名称] 的映射关系保存为 Parquet。
    """
    import threading
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import pandas as pd
    from src.utils.paths import BOARD_NAME_PARQUET, BOARD_INDUSTRY_PARQUET, BOARD_CONS_RAW_DIR
    from src.utils.storage import atomic_write_parquet

    logger.info(f"🗂️ 行业板块及成分股映射数据的获取程序，开始执行")
    board_name_df = fetch_board_industry_name()
    atomic_write_parquet(board_name_df, BOARD_NAME_PARQUET)

    BOARD_CONS_RAW_DIR.mkdir(parents=True, exist_ok=True)

    board_row_list = board_name_df.to_dict('records')
    mapping_rows = []
    lock = threading.Lock()

    def fetch_board_stocks(board_row):
        board_code = board_row['板块代码']
        board_name = board_row['板块名称']
        board_cons_df = fetch_board_industry_cons(board_code)

        atomic_write_parquet(board_cons_df.copy(), BOARD_CONS_RAW_DIR / f"{board_code}.parquet")

        temp_rows = []
        for _, stock in board_cons_df.iterrows():
            temp_rows.append({
                '股票代码': str(stock['代码']).zfill(6),
                '股票名称': stock['名称'],
                '板块代码': board_code,
                '板块名称': board_name
            })
        with lock:
            mapping_rows.extend(temp_rows)

    with ThreadPoolExecutor(max_workers=15) as executor:
        futures = {executor.submit(fetch_board_stocks, board_row): board_row for board_row in board_row_list}
        for future in as_completed(futures):
            future.result()

    board_cons_df_all = pd.DataFrame(mapping_rows)
    atomic_write_parquet(board_cons_df_all, BOARD_INDUSTRY_PARQUET)

    logger.info(f"🏁 股票-板块映射记录数据的更新程序，执行完毕")

def update_trade_calendar(refresh_interval_days=7):
    """更新本地交易日历 Parquet。

    交易日历变化极慢（国务院每年仅公布 1-2 次全年调休安排），
    用 sidecar 元数据（.meta.json）记录上次 fetch 时间 + API 返回的 max_date。
    距离上次 fetch 还不到 refresh_interval_days（默认 7 天）→ 跳过，
    避免每次启动都白请求一次（新浪 API 返回范围由官方公布节奏决定，不会天天变）。
    过期或 sidecar 不存在 → fetch → 对比 max_date → 有变化才落盘。

    参数:
        refresh_interval_days: 两次远程 fetch 之间的最小间隔天数，默认 7 天。
            7 天远小于官方公布新调休的间隔（通常每月甚至每季度一次），
            保证不会错过新增数据的同时避免无意义请求。
    """
    import json
    from pathlib import Path

    meta_path = TRADE_CAL_PARQUET.with_suffix('.meta.json')

    # 1. sidecar 有效 + 未过期 → 直接读 Parquet 返回
    if meta_path.exists() and TRADE_CAL_PARQUET.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding='utf-8'))
            last_fetch = datetime.fromisoformat(meta['last_fetch'])
            if (datetime.now() - last_fetch).days < refresh_interval_days:
                try:
                    cal = read_parquet_safe(TRADE_CAL_PARQUET)
                    if not cal.empty:
                        logger.info(
                            f"📅 交易日历近期已更新（{last_fetch.date()}，API 覆盖到 {meta.get('api_max', '?')}），跳过远程"
                        )
                        return cal
                except Exception as e:
                    logger.warning(f"交易日历缓存损坏（{e}），降级到远程更新")
        except Exception as e:
            logger.warning(f"sidecar 元数据损坏（{e}），忽略并触发远程更新")

    # 2. 远程 fetch → 对比 → 有变化才落盘
    cal = fetch_trade_calendar()
    fetched_max = cal['trade_date'].max() if not cal.empty else None
    if hasattr(fetched_max, 'date'):
        fetched_max = fetched_max.date()
    fetched_max_str = str(fetched_max) if fetched_max else None

    # 对比现有数据的 max_date（如果 Parquet 存在）
    existing_max = None
    if TRADE_CAL_PARQUET.exists():
        try:
            import pandas as _pd
            existing = _pd.read_parquet(TRADE_CAL_PARQUET, columns=['trade_date'])
            if not existing.empty:
                existing_max = existing['trade_date'].max()
                if hasattr(existing_max, 'date'):
                    existing_max = existing_max.date()
        except Exception:
            pass

    if existing_max is not None and fetched_max is not None and fetched_max <= existing_max:
        logger.info(
            f"📅 交易日历 API 无新数据（本地覆盖到 {existing_max}，API 仍到 {fetched_max}），不落盘"
        )
    else:
        atomic_write_parquet(cal, TRADE_CAL_PARQUET)
        logger.info(f"📅 交易日历已更新并落盘: {len(cal)} 行，覆盖到 {fetched_max}")

    # 3. 更新 sidecar
    meta = {
        'last_fetch': datetime.now().isoformat(),
        'api_max': fetched_max_str,
        'row_count': len(cal),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
    return cal


# ==================== 实时行情元数据 ====================
def update_stock_spot():
    """拉取全 A 股实时行情 → 落盘 STOCK_SPOT_PARQUET → 返回 DataFrame。

    这是 scheduler 盘中循环的高频主路径：每轮 fetch + 落盘 + 下游消费。
    上游 ak.stock_zh_a_spot_em() 返回的代码列已经是 6 位字符串，无需额外处理。

    返回: 上游原样 DataFrame（中文列）。
    """
    logger.info("📥 A 股实时行情 → 落盘中...")
    spot_df = fetch_realtime_spot()
    if spot_df.empty:
        logger.warning("A 股实时行情返回空 DataFrame")
        return spot_df
    atomic_write_parquet(spot_df, STOCK_SPOT_PARQUET)
    logger.info(f"📥 A 股实时行情已落盘: {len(spot_df)} 只")
    return spot_df


def update_etf_spot():
    """拉取 ETF 实时行情 → 落盘 ETF_SPOT_PARQUET。"""
    logger.info("📥 ETF 实时行情 → 落盘中...")
    df = fetch_etf_spot()
    if df.empty:
        logger.warning("ETF 实时行情返回空 DataFrame")
        return
    atomic_write_parquet(df, ETF_SPOT_PARQUET)
    logger.info(f"📥 ETF 实时行情已落盘: {len(df)} 只")


def update_lof_spot():
    """拉取 LOF 实时行情 → 落盘 LOF_SPOT_PARQUET。"""
    logger.info("📥 LOF 实时行情 → 落盘中...")
    df = fetch_lof_spot()
    if df.empty:
        logger.warning("LOF 实时行情返回空 DataFrame")
        return
    atomic_write_parquet(df, LOF_SPOT_PARQUET)
    logger.info(f"📥 LOF 实时行情已落盘: {len(df)} 只")


def update_fund_flow_rank():
    """拉取个股资金流排名 → 落盘 STOCK_FUND_RANK_PARQUET。

    注意: 上游限流较严，调用前确认不在限流冷却期内。
    """
    logger.info("📥 个股资金流排名 → 落盘中...")
    df = fetch_fund_flow_rank()
    if df.empty:
        logger.warning("个股资金流排名返回空 DataFrame")
        return
    atomic_write_parquet(df, STOCK_FUND_RANK_PARQUET)
    logger.info(f"📥 个股资金流排名已落盘: {len(df)} 只")


def update_index_stock_info():
    """拉取指数列表 → 落盘 INDEX_STOCK_INFO_PARQUET。"""
    logger.info("📥 指数列表 → 落盘中...")
    df = fetch_index_stock_info()
    if df.empty:
        logger.warning("指数列表返回空 DataFrame")
        return
    atomic_write_parquet(df, INDEX_STOCK_INFO_PARQUET)
    logger.info(f"📥 指数列表已落盘: {len(df)} 个")


def update_hot_rank():
    """拉取东方财富人气榜 → 落盘 HOT_RANK_PARQUET。"""
    logger.info("📥 人气榜 → 落盘中...")
    df = fetch_hot_rank()
    if df.empty:
        logger.warning("人气榜返回空 DataFrame")
        return
    atomic_write_parquet(df, HOT_RANK_PARQUET)
    logger.info(f"📥 人气榜已落盘: {len(df)} 名")