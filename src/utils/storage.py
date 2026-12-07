"""原子化存储工具：安全读写 CSV / Parquet。

本模块是项目唯一的磁盘 DataFrame 读写入口，在 pandas 裸 API 之上
提供了原子写入、CSV 代码列类型安全、Parquet mmap 跨进程共享三层保障。
所有磁盘读写必须通过本模块，禁止直接调用 pd.read_csv / .to_csv。
"""

# ---------- 标准库 ----------
import logging
import os
import time
from pathlib import Path
from typing import Union

# ---------- 第三方库 ----------
import pandas as pd

# ---------- 本项目 ----------
from src.utils.code_normalize import normalize_code_cols, guess_code_cols

logger = logging.getLogger(__name__)

# ========== 常量 ==========
DEFAULT_ENCODING = 'utf-8-sig'


# ========== 原子替换 ==========
def _atomic_replace(tmp_path: Path, target_path: Path, max_retries: int = 3) -> None:
    """Windows 安全的原子替换。

    用 os.replace（底层 MoveFileEx(MOVEFILE_REPLACE_EXISTING)）代替 shutil.move：
    - 一步完成，不需要先 DeleteFile 再 Rename，对 Defender/PyArrow 异步 flush 锁更鲁棒
    - 若目标文件正被 mmap 等方式锁定，加 0.1s / 0.2s 指数退避 retry 兜底
    """
    last_err = None
    for attempt in range(max_retries):
        try:
            os.replace(str(tmp_path), str(target_path))
            return
        except OSError as e:
            last_err = e
            if attempt < max_retries - 1:
                time.sleep(0.1 * (2 ** attempt))
    raise last_err


# ========== 写入 ==========
def atomic_write_csv(df: pd.DataFrame, path: Union[str, Path], **kwargs) -> None:
    """原子写入 CSV。

    安全措施：
      - 先写 .tmp 再 os.replace，进程间并发不会读到半截文件
      - 自动 index=False, encoding='utf-8-sig'
      - 委托 code_normalize.normalize_code_cols 规整代码列（不修改传入 df）
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + '.tmp')
    kwargs.setdefault('index', False)
    kwargs.setdefault('encoding', DEFAULT_ENCODING)

    safe_df = normalize_code_cols(df)
    safe_df.to_csv(tmp_path, **kwargs)
    _atomic_replace(tmp_path, path)
    logger.debug(f"原子写入成功: {path}")


def atomic_write_parquet(df: pd.DataFrame, path: Union[str, Path], **kwargs) -> None:
    """原子写入 Parquet（同样使用 tmp + os.replace）。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + '.tmp')
    kwargs.setdefault('engine', 'pyarrow')
    kwargs.setdefault('compression', 'zstd')
    df.to_parquet(tmp_path, **kwargs)
    _atomic_replace(tmp_path, path)


# ========== 读取 ==========
def read_csv_safe(path: Union[str, Path], **kwargs) -> pd.DataFrame:
    """安全读取 CSV。

    安全措施：
      - 文件不存在 → 返回空 DataFrame（调用方免 try-except）
      - 默认 encoding='utf-8-sig', keep_default_na=False
      - 委托 code_normalize.guess_code_cols 识别代码列 → 强制 dtype=str，
        防止 pandas 将 000034 推断为 int 34（P0 bug）
      - 调用方传 dtype dict → 全 str 读（keep_default_na=False 稳定空值为 ''）
        → 再按 dtype 转数值 + 空值清洗（'' → NaN → float/int）
    """
    path = Path(path)
    if not path.exists():
        return pd.DataFrame()
    kwargs.setdefault('encoding', DEFAULT_ENCODING)
    kwargs.setdefault('keep_default_na', False)

    user_dtype = kwargs.pop('dtype', None)

    if user_dtype is None or not isinstance(user_dtype, dict):
        code_cols = guess_code_cols(path, kwargs['encoding'])
        if code_cols:
            kwargs['dtype'] = {c: str for c in code_cols}
        return pd.read_csv(path, **kwargs)

    code_cols = guess_code_cols(path, kwargs['encoding'])
    all_cols = set(user_dtype.keys()) | set(code_cols)
    kwargs['dtype'] = {c: str for c in all_cols}
    df = pd.read_csv(path, **kwargs)

    for col, target in user_dtype.items():
        if col not in df.columns:
            continue
        if target == str:
            continue
        if target in (float, 'float'):
            df[col] = pd.to_numeric(df[col], errors='coerce').astype(float)
        elif target in (int, 'int', 'Int64'):
            df[col] = pd.to_numeric(df[col], errors='coerce').astype('Int64')
        else:
            df[col] = df[col].astype(target)

    return df


def read_parquet_safe(path: Union[str, Path], use_mmap: bool = True) -> pd.DataFrame:
    """安全读取 Parquet。

    use_mmap=True（默认）：用 pyarrow.memory_map 打开文件 → OS Page Cache 跨进程
    共享同一物理页，31 进程读同一 Parquet → 内存只存 1 份（P0 核心优化）。
    pyarrow 不可用 / mmap 失败时自动回退到常规 pd.read_parquet。
    """
    path = Path(path)
    if not path.exists():
        return pd.DataFrame()
    try:
        if use_mmap:
            try:
                import pyarrow.parquet as pq
                with pq.ParquetFile(path, memory_map=True) as pf:
                    table = pf.read()
                    return table.to_pandas()
            except Exception:
                pass
        return pd.read_parquet(path, engine='pyarrow')
    except Exception as e:
        logger.error(f"读取 Parquet 失败 {path}: {e}", exc_info=True)
        raise