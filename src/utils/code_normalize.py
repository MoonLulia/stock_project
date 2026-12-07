"""股票代码规整工具：在无 schema 的 CSV 读写边界上补一层类型安全。

背景：pandas 对 CSV 无原生类型约束，000034 会被推断为 int 34 → str(34)='34'
→ 拼 Parquet 路径 '34.parquet' 不存在 → 实盘买入失败。
本模块提供读侧 dtype=str 强制 + 写侧 zfill(6) 规整的完整链路。
"""

# ---------- 标准库 ----------
import re

# ---------- 第三方库 ----------
import pandas as pd

_CODE_COL_CANDIDATES = ('股票代码', '代码')
_CODE_PREFIX_RE = re.compile(r'^(SH|SZ|BJ|sh|sz|bj)\s*', re.IGNORECASE)


def coerce_code(v):
    """单个代码值 → 6 位数字字符串。任何异常值安全回退，永不 crash。

    处理链:
        NaN / 空串 → 原样保留
        'SH600000' / 'sz002828' → re 剥前缀 → zfill(6)
        628 / 628.0 → float→int→zfill(6) → '000628'
        '000034'    → 已是 6 位 → 原样
        'ABC乱码'   → 无法解析 → 原样返回 (不 crash，靠上层发现)
    """
    if pd.isna(v):
        return v
    s = str(v).strip()
    if not s:
        return v
    s = _CODE_PREFIX_RE.sub('', s)
    try:
        return str(int(float(s))).zfill(6)
    except (ValueError, TypeError):
        return s


def normalize_code_cols(df: pd.DataFrame) -> pd.DataFrame:
    """规整 df 中所有"股票代码"/"代码"列 → str + zfill(6)。

    返回新 DataFrame，不修改传入对象。
    """
    result = df.copy()
    for col in _CODE_COL_CANDIDATES:
        if col in result.columns:
            result[col] = result[col].apply(coerce_code)
    return result


def guess_code_cols(path, encoding='utf-8-sig') -> list:
    """快速扫 CSV 表头，找出可能是代码的列名（读侧用）。"""
    try:
        head = pd.read_csv(path, nrows=0, encoding=encoding)
        return [c for c in head.columns if c in _CODE_COL_CANDIDATES]
    except Exception:
        return []
