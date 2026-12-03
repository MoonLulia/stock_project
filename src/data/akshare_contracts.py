"""akshare 接口契约：源头拉取 + 消费端 rename 双重列名校验，每个接口独立契约。"""

# ---------- 标准库 ----------
import logging

logger = logging.getLogger(__name__)

# ================================================================
#  源头层契约：akshare 接口实际返回的列（中文/原始列名）
#  注意：INDEX_HIST_EN_COLS 是 akshare index_zh_daily_em 原生返回英文列名，
#  不是翻译后的英文名，所以放在源头层。
# ================================================================

STOCK_HIST_CN_COLS = {
    '日期', '股票代码', '开盘', '收盘', '最高', '最低',
    '成交量', '成交额', '振幅', '涨跌幅', '涨跌额', '换手率',
}

FUND_FLOW_CN_COLS = {
    '日期', '收盘价', '涨跌幅',
    '主力净流入-净额', '主力净流入-净占比',
    '超大单净流入-净额', '超大单净流入-净占比',
    '大单净流入-净额', '大单净流入-净占比',
    '中单净流入-净额', '中单净流入-净占比',
    '小单净流入-净额', '小单净流入-净占比',
}

ETF_HIST_CN_COLS = {
    '日期', '开盘', '收盘', '最高', '最低',
    '成交量', '成交额', '振幅', '涨跌幅', '涨跌额', '换手率',
}

LOF_HIST_CN_COLS = {
    '日期', '开盘', '收盘', '最高', '最低',
    '成交量', '成交额', '振幅', '涨跌幅', '涨跌额', '换手率',
}

INDEX_HIST_EN_COLS = {'date', 'open', 'close', 'high', 'low', 'volume', 'amount'}

CYQ_CN_COLS = {
    '日期', '获利比例', '平均成本',
    '90成本-低', '90成本-高', '90集中度',
    '70成本-低', '70成本-高', '70集中度',
}

MINUTE_CN_COLS = {
    '时间', '开盘', '收盘', '最高', '最低',
    '涨跌幅', '涨跌额', '成交量', '成交额', '振幅', '换手率',
}

LHB_CN_COLS = {
    '序号', '代码', '名称', '上榜日', '解读', '收盘价', '涨跌幅',
    '龙虎榜净买额', '龙虎榜买入额', '龙虎榜卖出额', '龙虎榜成交额',
    '市场总成交额', '净买额占总成交比', '成交额占总成交比', '换手率',
    '流通市值', '上榜原因', '上榜后1日', '上榜后2日', '上榜后5日', '上榜后10日',
}

BOARD_NAME_CN_COLS = {
    '排名', '板块名称', '板块代码', '最新价', '涨跌额', '涨跌幅',
    '总市值', '换手率', '上涨家数', '下跌家数',
    '领涨股票', '领涨股票-涨跌幅', '领涨股票-代码',
}

BOARD_CONS_CN_COLS = {
    '序号', '代码', '名称', '最新价', '涨跌幅', '涨跌额',
    '成交量', '成交额', '振幅', '最高', '最低', '今开', '昨收',
    '换手率', '市盈率-动态', '市净率',
}
# 注意：BOARD_CONS_CN_COLS 是 akshare 原始返回（16列），
# BOARD_CONS_COLUMN_MAP 是 updater.py 手工重构后落盘的 Parquet（4列，列名也不同）。
# 两个契约描述的是数据管道的不同阶段，中间有重构层，不是 1:1 关系。

LHB_CN_COLS = {
    '序号', '代码', '名称', '上榜日', '解读', '收盘价', '涨跌幅',
    '龙虎榜净买额', '龙虎榜买入额', '龙虎榜卖出额', '龙虎榜成交额',
    '市场总成交额', '净买额占总成交比', '成交额占总成交比', '换手率',
    '流通市值', '上榜原因', '上榜后1日', '上榜后2日', '上榜后5日', '上榜后10日',
}
# 注意：LHB_CN_COLS 没有对应 COLUMN_MAP，因为龙虎榜数据不落盘 Parquet，
# fetcher.py:get_stock_lhb_detail() 直接返回 DataFrame 给调用方，消费端用中文列名。

SPOT_CN_COLS = {
    '代码', '名称', '最新价', '涨跌幅', '涨跌额',
    '成交量', '成交额', '振幅', '最高', '最低',
    '今开', '昨收', '量比', '换手率',
    '市盈率-动态', '市净率', '总市值', '流通市值',
    '涨速', '5分钟涨跌', '60日涨跌幅', '年初至今涨跌幅',
}

FUND_FLOW_RANK_CN_COLS = {
    '代码', '名称', '最新价',
    '今日涨跌幅',
    '今日主力净流入-净额', '今日主力净流入-净占比',
    '今日超大单净流入-净额', '今日超大单净流入-净占比',
    '今日大单净流入-净额', '今日大单净流入-净占比',
    '今日中单净流入-净额', '今日中单净流入-净占比',
    '今日小单净流入-净额', '今日小单净流入-净占比',
}

HOT_RANK_CN_COLS = {
    '当前排名', '代码', '股票名称', '最新价', '涨跌额', '涨跌幅',
}

HOT_RANK_COLUMN_MAP = {
    '当前排名': 'rank', '代码': 'stock_code', '股票名称': 'stock_name',
    '最新价': 'last_price', '涨跌额': 'price_change_amount', '涨跌幅': 'price_change_pct',
}

HOT_RANK_EN_COLS = {
    'rank', 'stock_code', 'stock_name',
    'last_price', 'price_change_amount', 'price_change_pct',
}

ETF_SPOT_CN_COLS = {
    '代码', '名称', '最新价', 'IOPV实时估值', '基金折价率',
    '涨跌额', '涨跌幅', '成交量', '成交额',
    '开盘价', '最高价', '最低价', '昨收', '振幅', '换手率',
    '量比', '委比', '外盘', '内盘',
    '主力净流入-净额', '主力净流入-净占比',
    '超大单净流入-净额', '超大单净流入-净占比',
    '大单净流入-净额', '大单净流入-净占比',
    '中单净流入-净额', '中单净流入-净占比',
    '小单净流入-净额', '小单净流入-净占比',
    '现手', '买一', '卖一', '最新份额',
    '流通市值', '总市值', '数据日期', '更新时间',
}

LOF_SPOT_CN_COLS = {
    '代码', '名称', '最新价', '涨跌额', '涨跌幅',
    '成交量', '成交额',
    '开盘价', '最高价', '最低价', '昨收',
    '换手率', '流通市值', '总市值',
}

# ================================================================
#  消费端契约：rename 后预期英文列（按 Parquet 文件类型分）
# ================================================================

DAILY_STOCK_EN_COLS = {
    'date', 'stock_code',
    'open_price', 'close_price', 'high_price', 'low_price',
    'trade_volume', 'trade_amount',
    'amplitude', 'price_change_pct', 'price_change_amount', 'turnover_rate',
}

STOCK_MERGED_EN_COLS = {
    'date', 'stock_code',
    'open_price', 'close_price', 'high_price', 'low_price',
    'trade_volume', 'trade_amount',
    'amplitude', 'price_change_pct', 'price_change_amount', 'turnover_rate',
    'main_net_inflow_amount', 'main_net_inflow_pct',
    'huge_net_inflow_amount', 'huge_net_inflow_pct',
    'large_net_inflow_amount', 'large_net_inflow_pct',
    'medium_net_inflow_amount', 'medium_net_inflow_pct',
    'small_net_inflow_amount', 'small_net_inflow_pct',
}

ETF_HIST_EN_COLS = {
    'date',
    'open_price', 'close_price', 'high_price', 'low_price',
    'trade_volume', 'trade_amount',
    'amplitude', 'price_change_pct', 'price_change_amount', 'turnover_rate',
}

LOF_HIST_EN_COLS = {
    'date',
    'open_price', 'close_price', 'high_price', 'low_price',
    'trade_volume', 'trade_amount',
    'amplitude', 'price_change_pct', 'price_change_amount', 'turnover_rate',
}

MINUTE_EN_COLS = {
    'time',
    'open_price', 'close_price', 'high_price', 'low_price',
    'price_change_pct', 'price_change_amount',
    'trade_volume', 'trade_amount', 'amplitude', 'turnover_rate',
}

# ================================================================
#  消费端 rename 映射：从中文列名翻译为内部英文标准列名
#  （纯日线 Parquet 用 STOCK_COLUMN_MAP 也没问题，pandas rename 只匹配存在的键）
# ================================================================

STOCK_COLUMN_MAP = {
    '日期': 'date', '股票代码': 'stock_code',
    '开盘': 'open_price', '收盘': 'close_price',
    '最高': 'high_price', '最低': 'low_price',
    '成交量': 'trade_volume', '成交额': 'trade_amount',
    '振幅': 'amplitude', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '换手率': 'turnover_rate',
    '主力净流入-净额': 'main_net_inflow_amount',
    '主力净流入-净占比': 'main_net_inflow_pct',
    '超大单净流入-净额': 'huge_net_inflow_amount',
    '超大单净流入-净占比': 'huge_net_inflow_pct',
    '大单净流入-净额': 'large_net_inflow_amount',
    '大单净流入-净占比': 'large_net_inflow_pct',
    '中单净流入-净额': 'medium_net_inflow_amount',
    '中单净流入-净占比': 'medium_net_inflow_pct',
    '小单净流入-净额': 'small_net_inflow_amount',
    '小单净流入-净占比': 'small_net_inflow_pct',
}

ETF_COLUMN_MAP = {
    '日期': 'date',
    '开盘': 'open_price', '收盘': 'close_price',
    '最高': 'high_price', '最低': 'low_price',
    '成交量': 'trade_volume', '成交额': 'trade_amount',
    '振幅': 'amplitude', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '换手率': 'turnover_rate',
}

LOF_COLUMN_MAP = {
    '日期': 'date',
    '开盘': 'open_price', '收盘': 'close_price',
    '最高': 'high_price', '最低': 'low_price',
    '成交量': 'trade_volume', '成交额': 'trade_amount',
    '振幅': 'amplitude', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '换手率': 'turnover_rate',
}

MINUTE_COLUMN_MAP = {
    '时间': 'time',
    '开盘': 'open_price', '收盘': 'close_price',
    '最高': 'high_price', '最低': 'low_price',
    '成交量': 'trade_volume', '成交额': 'trade_amount',
    '振幅': 'amplitude', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '换手率': 'turnover_rate',
}

# ================================================================
#  实时行情 / 元数据 COLUMN_MAP & EN_COLS
# ================================================================

SPOT_COLUMN_MAP = {
    '代码': 'stock_code', '名称': 'stock_name',
    '最新价': 'last_price', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '成交量': 'trade_volume',
    '成交额': 'trade_amount', '振幅': 'amplitude',
    '最高': 'high_price', '最低': 'low_price',
    '今开': 'open_price', '昨收': 'prev_close',
    '换手率': 'turnover_rate', '流通市值': 'circulating_market_cap',
    '总市值': 'total_market_cap', '市盈率-动态': 'pe_dynamic',
    '市净率': 'pb_ratio', '量比': 'volume_ratio',
    '涨速': 'price_speed', '5分钟涨跌': 'change_5min',
    '60日涨跌幅': 'change_60d', '年初至今涨跌幅': 'change_ytd',
}

SPOT_EN_COLS = {
    'stock_code', 'stock_name', 'last_price', 'price_change_pct',
    'price_change_amount', 'trade_volume', 'trade_amount',
    'amplitude', 'high_price', 'low_price', 'open_price', 'prev_close',
    'turnover_rate', 'circulating_market_cap', 'total_market_cap',
    'pe_dynamic', 'pb_ratio', 'volume_ratio',
    'price_speed', 'change_5min', 'change_60d', 'change_ytd',
}

FUND_FLOW_RANK_COLUMN_MAP = {
    '代码': 'stock_code', '名称': 'stock_name',
    '最新价': 'last_price', '今日涨跌幅': 'price_change_pct',
    '今日主力净流入-净额': 'main_net_inflow_amount',
    '今日主力净流入-净占比': 'main_net_inflow_pct',
    '今日超大单净流入-净额': 'huge_net_inflow_amount',
    '今日超大单净流入-净占比': 'huge_net_inflow_pct',
    '今日大单净流入-净额': 'large_net_inflow_amount',
    '今日大单净流入-净占比': 'large_net_inflow_pct',
    '今日中单净流入-净额': 'medium_net_inflow_amount',
    '今日中单净流入-净占比': 'medium_net_inflow_pct',
    '今日小单净流入-净额': 'small_net_inflow_amount',
    '今日小单净流入-净占比': 'small_net_inflow_pct',
}

FUND_FLOW_RANK_EN_COLS = {
    'stock_code', 'stock_name', 'last_price', 'price_change_pct',
    'main_net_inflow_amount', 'main_net_inflow_pct',
    'huge_net_inflow_amount', 'huge_net_inflow_pct',
    'large_net_inflow_amount', 'large_net_inflow_pct',
    'medium_net_inflow_amount', 'medium_net_inflow_pct',
    'small_net_inflow_amount', 'small_net_inflow_pct',
}

ETF_SPOT_COLUMN_MAP = {
    '代码': 'etf_code', '名称': 'etf_name',
    '最新价': 'last_price', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '成交量': 'trade_volume',
    '成交额': 'trade_amount', '振幅': 'amplitude',
    '最高价': 'high_price', '最低价': 'low_price',
    '开盘价': 'open_price', '昨收': 'prev_close',
    '换手率': 'turnover_rate', '流通市值': 'circulating_market_cap',
    '总市值': 'total_market_cap',
    'IOPV实时估值': 'iopv', '基金折价率': 'discount_rate',
    '量比': 'volume_ratio', '委比': 'order_ratio',
    '外盘': 'outer_volume', '内盘': 'inner_volume',
    '现手': 'current_lots', '买一': 'bid1', '卖一': 'ask1',
    '最新份额': 'latest_shares', '数据日期': 'data_date', '更新时间': 'update_time',
    '主力净流入-净额': 'main_net_inflow_amount',
    '主力净流入-净占比': 'main_net_inflow_pct',
    '超大单净流入-净额': 'huge_net_inflow_amount',
    '超大单净流入-净占比': 'huge_net_inflow_pct',
    '大单净流入-净额': 'large_net_inflow_amount',
    '大单净流入-净占比': 'large_net_inflow_pct',
    '中单净流入-净额': 'medium_net_inflow_amount',
    '中单净流入-净占比': 'medium_net_inflow_pct',
    '小单净流入-净额': 'small_net_inflow_amount',
    '小单净流入-净占比': 'small_net_inflow_pct',
}

LOF_SPOT_COLUMN_MAP = {
    '代码': 'lof_code', '名称': 'lof_name',
    '最新价': 'last_price', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '成交量': 'trade_volume',
    '成交额': 'trade_amount',
    '最高价': 'high_price', '最低价': 'low_price',
    '开盘价': 'open_price', '昨收': 'prev_close',
    '换手率': 'turnover_rate', '流通市值': 'circulating_market_cap',
    '总市值': 'total_market_cap',
}

ETF_SPOT_EN_COLS = {
    'etf_code', 'etf_name', 'last_price', 'price_change_pct',
    'price_change_amount', 'trade_volume', 'trade_amount',
    'amplitude', 'high_price', 'low_price', 'open_price', 'prev_close',
    'turnover_rate', 'circulating_market_cap', 'total_market_cap',
    'iopv', 'discount_rate', 'volume_ratio', 'order_ratio',
    'outer_volume', 'inner_volume', 'current_lots', 'bid1', 'ask1',
    'latest_shares', 'data_date', 'update_time',
    'main_net_inflow_amount', 'main_net_inflow_pct',
    'huge_net_inflow_amount', 'huge_net_inflow_pct',
    'large_net_inflow_amount', 'large_net_inflow_pct',
    'medium_net_inflow_amount', 'medium_net_inflow_pct',
    'small_net_inflow_amount', 'small_net_inflow_pct',
}

LOF_SPOT_EN_COLS = {
    'lof_code', 'lof_name', 'last_price', 'price_change_pct',
    'price_change_amount', 'trade_volume', 'trade_amount',
    'high_price', 'low_price', 'open_price', 'prev_close',
    'turnover_rate', 'circulating_market_cap', 'total_market_cap',
}

BOARD_NAME_COLUMN_MAP = {
    '排名': 'rank', '板块名称': 'board_name', '板块代码': 'board_code',
    '最新价': 'last_price', '涨跌额': 'price_change_amount',
    '涨跌幅': 'price_change_pct', '总市值': 'total_market_cap',
    '换手率': 'turnover_rate', '上涨家数': 'rise_count',
    '下跌家数': 'fall_count',
    '领涨股票': 'leading_stock', '领涨股票-涨跌幅': 'leading_stock_change_pct',
}

BOARD_CONS_COLUMN_MAP = {
    '股票代码': 'stock_code', '股票名称': 'stock_name',
    '板块代码': 'board_code', '板块名称': 'board_name',
}

BOARD_NAME_EN_COLS = {
    'rank', 'board_name', 'board_code', 'last_price', 'price_change_amount',
    'price_change_pct', 'total_market_cap', 'turnover_rate', 'rise_count',
    'fall_count', 'leading_stock', 'leading_stock_change_pct',
}

BOARD_CONS_EN_COLS = {
    'stock_code', 'stock_name', 'board_code', 'board_name',
}

CYQ_COLUMN_MAP = {
    '日期': 'date', '获利比例': 'profit_ratio',
    '平均成本': 'avg_cost',
    '90成本-低': 'cost_90_low', '90成本-高': 'cost_90_high',
    '90集中度': 'cost_90_concentration',
    '70成本-低': 'cost_70_low', '70成本-高': 'cost_70_high',
    '70集中度': 'cost_70_concentration',
}

CYQ_EN_COLS = {
    'date', 'profit_ratio', 'avg_cost',
    'cost_90_low', 'cost_90_high', 'cost_90_concentration',
    'cost_70_low', 'cost_70_high', 'cost_70_concentration',
}

# ================================================================
#  校验函数（只写一份，全项目复用）
# ================================================================

def check_akshare_cols(df, expected_cols, interface_name):
    """源头层校验：akshare 接口返回后立刻调用。缺失列抛 RuntimeError，多出列打 Warning。"""
    missing = expected_cols - set(df.columns)
    extra = set(df.columns) - expected_cols
    if missing:
        raise RuntimeError(
            f"akshare 接口 [{interface_name}] 缺少预期列: {missing}\n"
            f"  实际返回列: {list(df.columns)}\n"
            f"  预期列: {expected_cols}\n"
            f"  请更新 akshare_contracts.py 中对应的源头契约"
        )
    if extra:
        logger.warning(
            f"akshare 接口 [{interface_name}] 多出新列: {extra}\n"
            f"  实际返回列: {list(df.columns)}\n"
            f"  请确认是否需要更新源头契约"
        )


def check_en_cols(df, expected_cols, source_name):
    """消费端校验：rename 为英文列名后调用。缺失列抛 RuntimeError。"""
    missing = expected_cols - set(df.columns)
    if missing:
        raise RuntimeError(
            f"[{source_name}] rename 后缺少预期英文列: {missing}\n"
            f"  实际列: {list(df.columns)}\n"
            f"  预期列: {expected_cols}\n"
            f"  请检查 Parquet 源文件或 COLUMN_MAPPING / 消费端契约"
        )


def apply_contract(df, column_map, sort_by=None, expected_en_cols=None, sort_by_cn=False):
    """对一个 DataFrame 应用列名映射 + 可选排序 + 可选英文列校验。

    这是全项目唯一的 rename + sort + check_en_cols 入口。
    loader.py 里三个 load_*_data 函数和策略侧的分钟线处理都调它。

    Args:
        df: 原始 DataFrame（中文列名）
        column_map: 中文→英文列名映射字典，如 STOCK_COLUMN_MAP / MINUTE_COLUMN_MAP
        sort_by: 可选，排序列名。默认传 rename 后的英文列名（如 'date'）；
            sort_by_cn=True 时传原始中文列名（如 '日期' 或 '时间'）。
        expected_en_cols: 可选，rename 后的英文列集合，传了才做 check_en_cols。
        sort_by_cn: True 时 sort_by 是中文列名（在 rename 前做排序）。

    Returns:
        rename 后（+ sort 后）的 DataFrame（英文列名）
    """
    if sort_by_cn and sort_by is not None and sort_by in df.columns:
        df = df.sort_values(sort_by).reset_index(drop=True)

    df = df.rename(columns={
        cn: en for cn, en in column_map.items() if cn in df.columns
    })

    if expected_en_cols is not None:
        check_en_cols(df, expected_en_cols, "apply_contract")

    if not sort_by_cn and sort_by is not None and sort_by in df.columns:
        df = df.sort_values(sort_by).reset_index(drop=True)

    return df