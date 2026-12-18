"""仅针对原始实测目标计算逐日和合并误差。"""

from __future__ import annotations

import numpy as np
import pandas as pd


METHOD_COLUMNS = {
    "FlowState": "flowstate_kw",
    "昨日同刻": "yesterday_kw",
    "上周同刻": "last_week_kw",
}


def score_frame(frame: pd.DataFrame, date_label: str) -> list[dict]:
    predictions = frame[list(METHOD_COLUMNS.values())].to_numpy(dtype=np.float64)
    actual = frame.actual_kw.to_numpy(dtype=np.float64)
    valid = frame.actual_observed.to_numpy(dtype=bool) & np.isfinite(actual) & np.isfinite(predictions).all(axis=1)
    count = int(valid.sum())
    if count == 0:
        raise ValueError(f"{date_label} 没有可用于回测的实测目标。")
    truth = actual[valid]
    denominator = float(np.abs(truth).sum())
    rows = []
    for method, column in METHOD_COLUMNS.items():
        prediction = frame[column].to_numpy(dtype=np.float64)[valid]
        error = prediction - truth
        coverage = np.nan
        if method == "FlowState":
            lower = frame.q0_1_kw.to_numpy(dtype=np.float64)[valid]
            upper = frame.q0_9_kw.to_numpy(dtype=np.float64)[valid]
            coverage = float(((truth >= lower) & (truth <= upper)).mean() * 100)
        rows.append({
            "date": date_label, "method": method, "n": count,
            "mae_kw": float(np.abs(error).mean()),
            "rmse_kw": float(np.sqrt(np.square(error).mean())),
            "wape_pct": float(np.abs(error).sum() / denominator * 100) if denominator else np.nan,
            "bias_kw": float(error.mean()), "coverage_10_90_pct": coverage,
        })
    return rows


def backtest_metrics(frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for day, group in frame.groupby("target_date", sort=True):
        rows.extend(score_frame(group, day))
    rows.extend(score_frame(frame, "overall"))
    return pd.DataFrame(rows)
