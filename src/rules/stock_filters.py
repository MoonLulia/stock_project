"""股票池通用过滤（回测/实盘共用）：ST/PT/退市风险过滤 + 代码前缀过滤（仅保留主板）。

本模块是回测引擎和实盘引擎共用的股票池过滤逻辑的唯一数据源。
选择在 shared/ 层是因为 ST 过滤和主板过滤是纯数据操作，回测和实盘需要完全一致的过滤标准。
"""

# ---------- 第三方库 ----------
import pandas as pd

# 主板保留：排除 1/3/4/688/8/9 开头的代码
# 1/3/4 = 旧三板/新三板/创业板（已独立识别）
# 688 = 科创板
# 8/9 = 北交所/其他
MAINBOARD_EXCLUDE_PREFIXES = tuple(['1', '3', '4', '688', '8', '9'])


def filter_st_stocks(df: pd.DataFrame, name_col: str = 'stock_name') -> pd.DataFrame:
    """过滤 ST/PT/退市股票（名称列包含 ST/PT/退 的记录）。

    参数:
        df: 含名称列的 DataFrame
        name_col: 名称列名，默认 'stock_name'

    返回:
        过滤后的 DataFrame（原 df 的子集）
    """
    if name_col not in df.columns:
        return df
    name_series = df[name_col].astype(str)
    not_risk = (
        ~name_series.str.contains('ST', case=False, na=False)
        & ~name_series.str.contains('PT', case=False, na=False)
        & ~name_series.str.contains('退', na=False)
    )
    return df.loc[not_risk]


def filter_mainboard_only(df: pd.DataFrame, code_col: str = 'stock_code') -> pd.DataFrame:
    """仅保留主板股票（排除 1/3/4/688/8/9 开头的代码）。

    参数:
        df: 含代码列的 DataFrame
        code_col: 代码列名，默认 'stock_code'

    返回:
        过滤后的 DataFrame
    """
    if code_col not in df.columns:
        return df
    codes_series = df[code_col].astype(str)
    allowed_mask = ~codes_series.str.startswith(MAINBOARD_EXCLUDE_PREFIXES)
    return df.loc[allowed_mask]


def apply_standard_filters(df: pd.DataFrame,
                          name_col: str = 'stock_name',
                          code_col: str = 'stock_code') -> pd.DataFrame:
    """一次性应用 ST 过滤 + 主板过滤（回测引擎使用）。

    参数:
        df: 含名称和代码列的 DataFrame
        name_col: 名称列名
        code_col: 代码列名

    返回:
        过滤后的 DataFrame，代码列设为索引（drop=False 保留原列）
    """
    result = filter_st_stocks(df, name_col)
    result = filter_mainboard_only(result, code_col)
    return result.set_index(code_col, drop=False)
