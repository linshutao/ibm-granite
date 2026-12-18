"""使用固定 FlowState 权重回测负载功率并预测指定日期。"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import sys
import time

from run_flowstate import (
    CODE_REVISION, MODEL_ID, MODEL_REVISION, PROJECT_ROOT,
    checked_forecast, configure_runtime, dependency_versions, model_window,
)


SCALE_FACTOR = 1 / 12


def predict_day(model, history, day):
    import numpy as np
    import pandas as pd
    import torch
    from power_data import DAY_POINTS, STEP, seasonal_baseline, target_day_index

    target = target_day_index(day)
    origin = history.index[-1]
    horizon = int((target[-1] - origin) / STEP)
    if horizon <= 0:
        raise ValueError("预测日期必须在历史之后。")
    config = getattr(model, "_config", None) or model.config
    levels = [float(value) for value in config.quantiles]
    if not np.allclose(levels, np.arange(1, 10) / 10):
        raise ValueError("本流程要求 P10 至 P90 的九个有序分位数。")
    window = model_window(config, SCALE_FACTOR, horizon, len(history))
    if window["effective_context_points"] != len(history):
        raise ValueError("历史超过本流程允许的模型窗口，请明确缩短历史后重试。")
    tensor = torch.tensor(history.to_numpy(dtype=np.float32), dtype=torch.float32).reshape(1, -1, 1)
    started = time.perf_counter()
    with torch.inference_mode():
        outputs = model(
            past_values=tensor, prediction_length=horizon, scale_factor=SCALE_FACTOR,
            batch_first=True, prediction_type="mean",
        )
        point, quantiles = checked_forecast(outputs, horizon, levels)
    elapsed = time.perf_counter() - started
    full_index = pd.date_range(origin + STEP, periods=horizon, freq="5min", name="timestamp")
    full = pd.DataFrame({"flowstate_kw": point.numpy()}, index=full_index)
    for i, level in enumerate(levels):
        full[f"q0_{round(level * 10)}_kw"] = quantiles[i].numpy()
    frame = full.loc[target].copy()
    frame["yesterday_kw"] = seasonal_baseline(history, target, DAY_POINTS)
    frame["last_week_kw"] = seasonal_baseline(history, target, DAY_POINTS * 7)
    if len(frame) != DAY_POINTS or not np.isfinite(frame.to_numpy()).all():
        raise ValueError("预测结果未覆盖完整目标日或包含非法数值。")
    return frame, {"horizon": horizon, "target_points": len(frame), "inference_seconds": elapsed, **window}


def run(args: argparse.Namespace) -> None:
    started = time.perf_counter()
    configure_runtime(args.threads)
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    import numpy as np
    import pandas as pd
    import torch
    from power_data import file_sha256, history_audit, prepare_history, read_power_csv
    from power_metrics import backtest_metrics
    from power_report import save_power_outputs
    from tsfm_public import FlowStateForPrediction

    day = pd.Timestamp(args.target_date)
    if pd.isna(day) or day.tzinfo is not None or day != day.normalize():
        raise ValueError("目标日期应为 YYYY-MM-DD，不附带时区或时间。")
    source_path = args.csv.expanduser().resolve()
    raw, source = read_power_csv(source_path)
    if raw.index[-1] >= day:
        raise ValueError("正式预测的输入只能包含目标日期之前的数据。")
    dates = pd.date_range(day - pd.Timedelta(days=args.backtest_days), day - pd.Timedelta(days=1), freq="D")
    initial_history, _ = prepare_history(raw, dates[0] - pd.Timedelta(hours=1))
    if len(initial_history) < 2016:
        raise ValueError("首个回测日期之前可使用的历史不足一周，请减少回测天数。")
    output = args.output_dir or Path("results") / f"power_{day.date()}_{datetime.now():%Y%m%d_%H%M%S_%f}"
    output = output.expanduser().resolve()
    output.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    torch.manual_seed(0)
    np.random.seed(0)
    print(f"读取 {len(raw)} 个时间点，空值 {source['missing_count']} 个。", flush=True)
    print("加载已缓存的固定 FlowState 模型，CPU 推理。", flush=True)
    model = FlowStateForPrediction.from_pretrained(MODEL_ID, revision=MODEL_REVISION).to(device="cpu", dtype=torch.float32).eval()
    results, folds = [], []
    for test_day in dates:
        prepared, info = prepare_history(raw, test_day - pd.Timedelta(hours=1))
        print(f"回测 {test_day.date()}：仅使用 {info['origin']} 及以前历史。", flush=True)
        frame, timing = predict_day(model, prepared, test_day)
        frame["actual_kw"] = raw.reindex(frame.index)
        frame["actual_observed"] = frame.actual_kw.notna()
        frame["target_date"] = str(test_day.date())
        frame["origin"] = info["origin"]
        results.append(frame)
        folds.append({"date": str(test_day.date()), **info, **timing, "observed_target_points": int(frame.actual_observed.sum())})
    backtests = pd.concat(results)
    metrics = backtest_metrics(backtests)
    overall = metrics.loc[metrics.date.eq("overall")]
    for row in overall.itertuples(index=False):
        print(f"回测汇总 {row.method}：MAE={row.mae_kw:.3f} kW，WAPE={row.wape_pct:.2f}%。", flush=True)
    print(f"正式预测 {day.date()}，继续使用固定参数，不按回测调参。", flush=True)
    prepared, preprocessing = prepare_history(raw, day - pd.Timedelta(hours=1))
    forecast, final_timing = predict_day(model, prepared, day)
    del model
    if file_sha256(source_path) != source["sha256"]:
        raise RuntimeError("输入文件在运行中发生变化，停止输出，请检查是否有其他进程写入。")
    bands = forecast[[f"q0_{i}_kw" for i in range(1, 10)]].to_numpy()
    peak = forecast.flowstate_kw.idxmax()
    run_info = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(), "target_date": str(day.date()),
        "frequency": "5min", "output_dir": str(output), "source": source,
        "preprocessing": {
            "method": "origin_bounded_time_linear_interpolation_no_tail_fill",
            "final_context_points": len(prepared), "final_imputed_points": preprocessing["imputed_points"],
            "final_trailing_unfilled_points": int((raw.isna() & (raw.index > prepared.index[-1])).sum()),
            "origin": preprocessing["origin"], "cutoff": preprocessing["cutoff"],
            "leakage_policy": "slice_before_interpolation_score_original_observations_only",
        },
        "model": {"repo_id": MODEL_ID, "revision": MODEL_REVISION, "code_revision": CODE_REVISION, "scale_factor": SCALE_FACTOR, "quantile_sorting": "official_forward_sorts_before_return"},
        "backtest": {"dates": [str(value.date()) for value in dates], "origin_policy": "previous_day_23:00_required_observed", "folds": folds},
        "runtime": {"device": "cpu", "threads": args.threads, "seed": 0, "python": platform.python_version(), "dependencies": dependency_versions(), "elapsed_seconds": time.perf_counter() - started},
        "forecast_summary": {
            "min_kw": float(forecast.flowstate_kw.min()), "max_kw": float(forecast.flowstate_kw.max()),
            "mean_kw": float(forecast.flowstate_kw.mean()), "peak_timestamp": str(peak),
            "negative_mean_points": int(forecast.flowstate_kw.lt(0).sum()),
            "negative_quantile_points": int((bands < 0).sum()),
            "quantile_crossing_rows": int((np.diff(bands, axis=1) < 0).any(axis=1).sum()),
            **final_timing,
        },
    }
    save_power_outputs(output, forecast, backtests, metrics, history_audit(raw, prepared), run_info)
    print(f"预测及回测完成：{output}", flush=True)
    print(f"交互曲线：{output / 'forecast.html'}（双击打开，悬停查看数据）", flush=True)
    print(json.dumps(run_info["forecast_summary"], ensure_ascii=False), flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="负载功率 5 分钟回测与次日预测")
    parser.add_argument("--csv", type=Path, required=True, help="本机历史功率 CSV 路径，业务数据不随仓库提供")
    parser.add_argument("--target-date", default="2026-12-18")
    parser.add_argument("--backtest-days", type=int, choices=range(1, 15), default=7)
    parser.add_argument("--threads", type=int, choices=range(1, 5), default=4)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    try:
        run(args)
    except KeyboardInterrupt:
        print("运行已中断。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"负载预测失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
