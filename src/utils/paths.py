"""路径常量定义：项目目录结构 + 数据/输出路径管理。"""

# ---------- 标准库 ----------
from pathlib import Path

# -------- 根目录 --------
PROJECT_ROOT = Path(__file__).parent.parent.parent

# -------- 行情数据 --------
MARKET_DATA_DIR = PROJECT_ROOT / "market_data"
MARKET_DATA_RAW_DIR = MARKET_DATA_DIR / "raw"
MARKET_DATA_RUNTIME_DIR = MARKET_DATA_DIR / "runtime"

# -------- 原始行情数据（Parquet） --------
STOCK_DAILY_DIR = MARKET_DATA_RAW_DIR / "stock_daily_hist"
STOCK_FUND_FLOW_DIR = MARKET_DATA_RAW_DIR / "stock_fund_flow"
STOCK_CYQ_DIR = MARKET_DATA_RAW_DIR / "stock_cyq"
ETF_DAILY_DIR = MARKET_DATA_RAW_DIR / "etf_daily_hist"
LOF_DAILY_DIR = MARKET_DATA_RAW_DIR / "lof_daily_hist"
STOCK_INDICATORS_DIR = MARKET_DATA_RAW_DIR / "stock_indicators"
INDEX_DAILY_DIR = MARKET_DATA_RAW_DIR / "index_daily"

# -------- 元数据（Parquet） --------
META_DIR = MARKET_DATA_RAW_DIR / "stock_meta"
STOCK_SPOT_PARQUET = META_DIR / "stock_spot.parquet"
STOCK_FUND_RANK_PARQUET = META_DIR / "fund_flow_rank.parquet"
ETF_SPOT_PARQUET = META_DIR / "etf_spot.parquet"
LOF_SPOT_PARQUET = META_DIR / "lof_spot.parquet"
BOARD_CONS_RAW_DIR = MARKET_DATA_RAW_DIR / "board_cons_raw"
BOARD_INDUSTRY_PARQUET = META_DIR / "board_industry_cons.parquet"
BOARD_NAME_PARQUET = META_DIR / "board_industry_names.parquet"
INDEX_STOCK_INFO_PARQUET = META_DIR / "index_stock_info.parquet"
TRADE_CAL_PARQUET = META_DIR / "trade_calendar.parquet"
HOT_RANK_PARQUET = META_DIR / "hot_rank.parquet"

# -------- 指数成分股（Parquet） --------
INDEX_CONS_DIR = MARKET_DATA_RAW_DIR / "index_cons"

HS300_PARQUET = INDEX_CONS_DIR / "hs300.parquet"
ZZ500_PARQUET = INDEX_CONS_DIR / "zz500.parquet"
ZZ1000_PARQUET = INDEX_CONS_DIR / "zz1000.parquet"
ZZ2000_PARQUET = INDEX_CONS_DIR / "zz2000.parquet"

# -------- 运行时数据（CSV，保留人类可读性） --------
RUNTIME_ACCOUNT_DATA_CSV = MARKET_DATA_RUNTIME_DIR / "account_data.csv"
RUNTIME_POSITION_DATA_CSV = MARKET_DATA_RUNTIME_DIR / "position_data.csv"
RUNTIME_TRADE_LOG_CSV = MARKET_DATA_RUNTIME_DIR / "trade_log.csv"
RUNTIME_CHOSEN_STOCK_CSV = MARKET_DATA_RUNTIME_DIR / "chosen_stock.csv"

# -------- 输出目录 --------
OUTPUT_DIR = PROJECT_ROOT / "output"
LOG_DIR = OUTPUT_DIR / "logs"
REPORT_DIR = OUTPUT_DIR / "reports"
SCREENSHOT_DIR = OUTPUT_DIR / "screenshots"

# -------- 资源目录（GUI 按钮模板） --------
ASSETS_DIR = PROJECT_ROOT / "assets"
ASSETS_BUTTON_PICTURE_DIR = ASSETS_DIR / "button_picture"
ASSETS_GUI_TRADE_DIR = ASSETS_BUTTON_PICTURE_DIR / "trade_app"
ASSETS_GUI_MESSAGE_DIR = ASSETS_BUTTON_PICTURE_DIR / "message_app"
ASSETS_GUI_BACKTEST_DIR = ASSETS_BUTTON_PICTURE_DIR / "backtest"

# -------- 通达信执行文件 --------
# THS_EXE_PATH = Path(r"D:\MG\Apps\THS\xiadan.exe")

THS_EXE_PATH = Path(r"C:\同花顺软件\同花顺\xiadan.exe")



# -------- 初始化 --------
def ensure_dirs():
    for d in [MARKET_DATA_RAW_DIR, MARKET_DATA_RUNTIME_DIR, LOG_DIR, REPORT_DIR, SCREENSHOT_DIR]:
        d.mkdir(parents=True, exist_ok=True)

ensure_dirs()