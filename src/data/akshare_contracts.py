"""akshare 接口契约：源头拉取 + 消费端 rename 双重列名校验。

每个接口 = 一个 CN→EN 映射 dict（schema）。源头校验用 set(schema.keys())，
消费端校验用 set(schema.values())。源头和消费端用同一份 dict，消除三写冗余。

特殊情况：
  - STOCK_HIST 和 FUND_FLOW 是两个独立接口、独立 schema。merge 在 loader.py 按需做。
    FUND_FLOW 有 '收盘价'/'涨跌幅' 两列与 STOCK_HIST 重复（不同 CN key、同 EN value），
    merge 时 loader.py 会 drop 掉 FUND_FLOW 的重复列。
  - BOARD_CONS 有两层落盘：ODS 层（BOARD_CONS_CN_COLS，保真存上游 16 列）
    + DWD 层（BOARD_CONS_SCHEMA，updater.py 重构为 4 列映射表）。
  - INDEX_HIST_EN_COLS 是 akshare 原生英文列，不是翻译结果，放源头层。
  - LHB_CN_COLS / TRADE_CAL_COLS 只有源头校验，下游不消费。
====================================================================
"""

# ---------- 标准库 ----------
import logging

logger = logging.getLogger(__name__)

# ================================================================
#  一、STOCK 日线历史 + 资金流（两个独立接口，各自独立 schema）
# ================================================================

STOCK_HIST_SCHEMA = {
    '日期': 'date', '股票代码': 'stock_code',
    '开盘': 'open_price', '收盘': 'close_price',
    '最高': 'high_price', '最低': 'low_price',
    '成交量': 'trade_volume', '成交额': 'trade_amount',
    '振幅': 'amplitude', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '换手率': 'turnover_rate',
}

FUND_FLOW_SCHEMA = {
    '日期': 'date',
    '收盘价': 'close_price',                    # 和 STOCK_HIST 的 '收盘' 映射到同一 EN
    '涨跌幅': 'price_change_pct',               # 同上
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

# ================================================================
#  二、ETF 日线历史
# ================================================================

ETF_HIST_SCHEMA = {
    '日期': 'date',
    '开盘': 'open_price', '收盘': 'close_price',
    '最高': 'high_price', '最低': 'low_price',
    '成交量': 'trade_volume', '成交额': 'trade_amount',
    '振幅': 'amplitude', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '换手率': 'turnover_rate',
}

# ================================================================
#  三、LOF 日线历史
# ================================================================

LOF_HIST_SCHEMA = {
    '日期': 'date',
    '开盘': 'open_price', '收盘': 'close_price',
    '最高': 'high_price', '最低': 'low_price',
    '成交量': 'trade_volume', '成交额': 'trade_amount',
    '振幅': 'amplitude', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '换手率': 'turnover_rate',
}

# ================================================================
#  四、分钟线（30 分钟 K 线）
# ================================================================

MINUTE_SCHEMA = {
    '时间': 'time',
    '开盘': 'open_price', '收盘': 'close_price',
    '最高': 'high_price', '最低': 'low_price',
    '成交量': 'trade_volume', '成交额': 'trade_amount',
    '振幅': 'amplitude', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '换手率': 'turnover_rate',
}

# ================================================================
#  五、SPOT 股票实时行情
# ================================================================

SPOT_SCHEMA = {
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

# ================================================================
#  六、ETF 实时行情
# ================================================================

ETF_SPOT_SCHEMA = {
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

# ================================================================
#  七、LOF 实时行情
# ================================================================

LOF_SPOT_SCHEMA = {
    '代码': 'lof_code', '名称': 'lof_name',
    '最新价': 'last_price', '涨跌幅': 'price_change_pct',
    '涨跌额': 'price_change_amount', '成交量': 'trade_volume',
    '成交额': 'trade_amount',
    '最高价': 'high_price', '最低价': 'low_price',
    '开盘价': 'open_price', '昨收': 'prev_close',
    '换手率': 'turnover_rate', '流通市值': 'circulating_market_cap',
    '总市值': 'total_market_cap',
}

# ================================================================
#  八、资金流排名
# ================================================================

FUND_FLOW_RANK_SCHEMA = {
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

# ================================================================
#  九、人气榜（HOT_RANK）
# ================================================================

HOT_RANK_SCHEMA = {
    '当前排名': 'rank', '代码': 'stock_code', '股票名称': 'stock_name',
    '最新价': 'last_price', '涨跌额': 'price_change_amount', '涨跌幅': 'price_change_pct',
}

# ================================================================
#  十、板块名称列表
# ================================================================

BOARD_NAME_CN_COLS = {
    '排名', '板块名称', '板块代码', '最新价', '涨跌额', '涨跌幅',
    '总市值', '换手率', '上涨家数', '下跌家数',
    '领涨股票', '领涨股票-涨跌幅', '领涨股票-代码',
}

BOARD_NAME_SCHEMA = {
    '排名': 'rank', '板块名称': 'board_name', '板块代码': 'board_code',
    '最新价': 'last_price', '涨跌额': 'price_change_amount',
    '涨跌幅': 'price_change_pct', '总市值': 'total_market_cap',
    '换手率': 'turnover_rate', '上涨家数': 'rise_count',
    '下跌家数': 'fall_count',
    '领涨股票': 'leading_stock', '领涨股票-涨跌幅': 'leading_stock_change_pct',
}

# ================================================================
#  十一、板块成分股（两层落盘）
# ================================================================
# ODS 层（board_cons_raw/）：严格保真，按板块代码分文件存上游 16 列，
#   BOARD_CONS_CN_COLS 直接对应。identity 靠文件名（BK1427.parquet 等）。
# DWD 层（board_industry_cons.parquet）：updater.py 手工重构后的 4 列映射表，
#   从所有板块合并 + 提取 [股票代码, 股票名称, 板块代码, 板块名称]，
#   供股票池解析等消费场景直接用。BOARD_CONS_SCHEMA 对应这层。
# 两层之间由 updater.py update_board_industry_cons 里的重构代码连接。

BOARD_CONS_CN_COLS = {
    '序号', '代码', '名称', '最新价', '涨跌幅', '涨跌额',
    '成交量', '成交额', '振幅', '最高', '最低', '今开', '昨收',
    '换手率', '市盈率-动态', '市净率',
}

BOARD_CONS_SCHEMA = {
    '股票代码': 'stock_code', '股票名称': 'stock_name',
    '板块代码': 'board_code', '板块名称': 'board_name',
}

# ================================================================
#  十二、CYQ 筹码分布
# ================================================================

CYQ_SCHEMA = {
    '日期': 'date', '获利比例': 'profit_ratio',
    '平均成本': 'avg_cost',
    '90成本-低': 'cost_90_low', '90成本-高': 'cost_90_high',
    '90集中度': 'cost_90_concentration',
    '70成本-低': 'cost_70_low', '70成本-高': 'cost_70_high',
    '70集中度': 'cost_70_concentration',
}

# ================================================================
#  十三、只有源头校验的接口（下游不消费，无 COLUMN_MAP / EN_COLS）
# ================================================================

# 龙虎榜（fetcher.py 拉取后落盘，下游不做 rename 消费）
LHB_CN_COLS = {
    '序号', '代码', '名称', '上榜日', '解读', '收盘价', '涨跌幅',
    '龙虎榜净买额', '龙虎榜买入额', '龙虎榜卖出额', '龙虎榜成交额',
    '市场总成交额', '净买额占总成交比', '成交额占总成交比', '换手率',
    '流通市值', '上榜原因', '上榜后1日', '上榜后2日', '上榜后5日', '上榜后10日',
}

# 指数日线（akshare 原生英文列，不是翻译结果）
INDEX_HIST_EN_COLS = {'date', 'open', 'close', 'high', 'low', 'volume', 'amount'}

# 指数列表（akshare 原生英文列，不是翻译结果）
INDEX_INFO_EN_COLS = {'index_code', 'display_name', 'publish_date'}

# 交易日历（fetcher.py 拉取后直接用，无消费端 EN_COLS）
TRADE_CAL_COLS = {'trade_date'}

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


def apply_contract(df, column_map, expected_en_cols, sort_by=None):
    """对一个 DataFrame 应用列名映射 + 英文列校验 + 可选排序。

    这是全项目唯一的 rename + check_en_cols + sort 入口。
    loader.py 里三个 load_*_data 函数、scheduler.py、策略侧分钟线处理都调它。

    Args:
        df: 原始 DataFrame（中文列名）
        column_map: 中文→英文列名映射字典，如 STOCK_HIST_SCHEMA / MINUTE_SCHEMA
        expected_en_cols: 必填，rename 后的预期英文列集合，缺失抛 RuntimeError
        sort_by: 可选，rename 后的排序列名（英文），如 'date' 或 'time'

    Returns:
        rename（+ sort）后的 DataFrame（英文列名）
    """
    df = df.rename(columns={
        cn: en for cn, en in column_map.items() if cn in df.columns
    })

    check_en_cols(df, expected_en_cols, "apply_contract")

    if sort_by is not None and sort_by in df.columns:
        df = df.sort_values(sort_by).reset_index(drop=True)

    return df
