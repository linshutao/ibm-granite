"""负载功率的时间轴校验、起点内补值与季节基线。"""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd


FREQUENCY = "5min"
STEP = pd.Timedelta(minutes=5)
DAY_POINTS = 288


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_power_csv(path: Path) -> tuple[pd.Series, dict]:
    before = file_sha256(path)
    frame = pd.read_csv(path, encoding="utf-8-sig", dtype="string", keep_default_na=False)
    if frame.columns.tolist() != ["日期", "时间", "功率(kW)"]:
        raise ValueError("CSV 应包含且仅包含：日期、时间、功率(kW)。")
    if frame.empty:
        raise ValueError("CSV 没有数据。")
    timestamps = pd.to_datetime(
        frame["日期"].str.strip() + " " + frame["时间"].str.strip(),
        format="%Y-%m-%d %H:%M:%S", errors="raise",
    )
    index = pd.DatetimeIndex(timestamps, name="timestamp")
    if index.has_duplicates or not index.is_monotonic_increasing:
        raise ValueError("时间戳必须递增且不重复。")
    if not index.equals(pd.date_range(index[0], index[-1], freq=FREQUENCY, name="timestamp")):
        raise ValueError("时间轴不是连续的 5 分钟网格，请先检查原始文件。")
    if any(index.second) or any(index.minute % 5):
        raise ValueError("时间戳必须位于整 5 分钟位置。")
    text = frame["功率(kW)"].str.strip()
    numeric = pd.to_numeric(text.mask(text.eq("")), errors="raise").to_numpy(dtype=np.float64, na_value=np.nan)
    if np.isinf(numeric).any() or np.any(np.abs(numeric[np.isfinite(numeric)]) > np.finfo(np.float32).max):
        raise ValueError("功率包含无穷值或超出 float32 范围。")
    raw = pd.Series(numeric, index=index, name="raw_kw")
    if not raw.notna().any():
        raise ValueError("没有实测功率值。")
    if file_sha256(path) != before:
        raise RuntimeError("原始文件在读取时发生变化，已停止处理。")
    return raw, {
        "path": str(path), "sha256": before, "size_bytes": path.stat().st_size,
        "rows": len(raw), "missing_count": int(raw.isna().sum()),
        "first_timestamp": str(index[0]), "last_timestamp": str(index[-1]),
        "last_valid_timestamp": str(raw.last_valid_index()),
    }


def prepare_history(raw: pd.Series, cutoff: pd.Timestamp) -> tuple[pd.Series, dict]:
    available = raw.loc[raw.index <= cutoff]
    first, last = available.first_valid_index(), available.last_valid_index()
    if first is None or last is None:
        raise ValueError("预测起点之前没有实测数据。")
    if last != cutoff:
        raise ValueError(f"固定起点 {cutoff} 缺少实测值，不擅自前移起点或补尾。")
    bounded = available.loc[first:last]
    # 两端都位于起点内，插值不接触未来目标数据。
    prepared = bounded.interpolate(method="time", limit_area="inside")
    if not np.isfinite(prepared.to_numpy()).all():
        raise ValueError("历史补值后仍包含非法数值。")
    return prepared, {
        "cutoff": str(cutoff), "origin": str(last), "history_points": len(prepared),
        "imputed_points": int(bounded.isna().sum()),
        "trailing_unfilled_points": int((available.index > last).sum()),
        "leading_unfilled_points": int((available.index < first).sum()),
    }


def target_day_index(day: pd.Timestamp) -> pd.DatetimeIndex:
    return pd.date_range(day, day + pd.Timedelta(days=1), freq=FREQUENCY, inclusive="left", name="timestamp")


def seasonal_baseline(history: pd.Series, target: pd.DatetimeIndex, period: int) -> np.ndarray:
    if len(history) < period:
        raise ValueError("历史长度不足以计算季节基线。")
    distances = ((target - history.index[-1]) / STEP).to_numpy()
    if not np.equal(distances, np.floor(distances)).all() or np.any(distances <= 0):
        raise ValueError("基线预测时间必须在起点之后并位于 5 分钟网格。")
    cycle = history.iloc[-period:].to_numpy(dtype=np.float64)
    # 循环完整已知周期，跨出起点后也不会读取未来实测值。
    return cycle[(distances.astype(np.int64) - 1) % period]


def history_audit(raw: pd.Series, prepared: pd.Series) -> pd.DataFrame:
    result = raw.to_frame()
    result["prepared_kw"] = prepared.reindex(raw.index)
    result["was_imputed"] = result.raw_kw.isna() & result.prepared_kw.notna()
    result["status"] = "observed"
    result.loc[result.raw_kw.isna(), "status"] = "trailing_unfilled"
    result.loc[result.was_imputed, "status"] = "interpolated"
    if prepared.index[0] > raw.index[0]:
        result.loc[raw.index < prepared.index[0], "status"] = "leading_unfilled"
    return result
