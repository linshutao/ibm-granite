"""在 CPU 上运行官方 main 版 FlowState 单变量预测。"""

from __future__ import annotations

import argparse
import math
import os
import platform
import sys
import tempfile
import time
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

from flowstate_io import (
    OUTPUT_NAMES,
    load_csv_data,
    load_demo_data,
    save_forecast,
    validate_output_dir,
    write_run_info,
)
from forecast_precision import DEFAULT_DECIMAL_PLACES, MAX_DECIMAL_PLACES


PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEMP_ROOT = Path(PROJECT_ROOT.anchor) / "tmp" / "granite-flowstate"
MODEL_ID = "ibm-granite/granite-timeseries-flowstate-r1"
MODEL_REVISION = "05effc6cb39ee16dce9dd0064ed1a76e4b8ff464"
CODE_REVISION = "4033eaee2c5548016bdb7b19f4ab60e4e0971532"
MAX_DECODER_POINTS = 16_384


def positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("请输入正整数。") from exc
    if value <= 0:
        raise argparse.ArgumentTypeError("请输入正整数。")
    return value


def nonnegative_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("请输入非负整数。") from exc
    if value < 0:
        raise argparse.ArgumentTypeError("请输入非负整数。")
    return value


def positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("请输入有限正数。") from exc
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("请输入有限正数。")
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="FlowState CPU 单样本预测")
    parser.add_argument("--csv", type=Path, help="自定义 CSV 路径，默认自动识别常见中文编码")
    parser.add_argument("--csv-encoding", default="auto", help="CSV 编码，默认 auto 自动识别")
    parser.add_argument("--auto-interpolate", action="store_true", help="自动插值 CSV 空值：中间线性、首尾最近值填充")
    parser.add_argument("--time-column", default="auto", help="自动识别时间列或指定列名，none 关闭时间轴")
    parser.add_argument("--date-column", default="", help="自定义分列时间的日期列，需同时明确指定时间列")
    parser.add_argument("--value-column", default="value", help="CSV 数值列，默认 value")
    parser.add_argument("--prediction-length", type=positive_int, default=96)
    parser.add_argument("--context-length", type=nonnegative_int, default=0, help="最近历史点数，0 不限")
    parser.add_argument("--scale-factor", type=positive_float, default=1.0)
    parser.add_argument(
        "--decimal-places", type=nonnegative_int, choices=range(MAX_DECIMAL_PLACES + 1),
        default=DEFAULT_DECIMAL_PLACES, help="预测结果保留的小数位，默认 2，0 表示整数",
    )
    parser.add_argument("--output-dir", type=Path, default=Path("results/demo"))
    parser.add_argument("--sample-index", type=nonnegative_int, default=42)
    parser.add_argument("--threads", type=positive_int, choices=range(1, 5), default=min(4, os.cpu_count() or 1))
    args = parser.parse_args()
    if args.auto_interpolate and args.csv is None:
        parser.error("--auto-interpolate 仅用于自定义 CSV，请同时提供 --csv。")
    if args.csv is None and (args.date_column or args.time_column.strip().lower() not in ("auto", "none", "")):
        parser.error("时间列参数仅用于自定义 CSV，请同时提供 --csv。")
    return args


def configure_runtime(threads: int) -> None:
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    for name in ("TEMP", "TMP", "TMPDIR"):
        os.environ[name] = str(TEMP_ROOT)
    tempfile.tempdir = str(TEMP_ROOT)
    os.environ.setdefault("HF_HOME", str(PROJECT_ROOT / ".cache" / "huggingface"))
    os.environ["MPLCONFIGDIR"] = str(TEMP_ROOT / "matplotlib")
    for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[name] = str(threads)


def model_window(config: Any, scale_factor: float, horizon: int, input_length: int) -> dict[str, int]:
    decoder_span = config.decoder_patch_len / scale_factor
    context_span = config.context_length / scale_factor
    if not math.isfinite(decoder_span) or not math.isfinite(context_span):
        raise ValueError("时间尺度导致模型窗口溢出，请增大 scale-factor。")
    decoder_length = int(decoder_span + 1e-6)
    if decoder_length != int(decoder_span):
        raise ValueError("时间尺度触发官方解码取整差异，请调整 scale-factor 后重试。")
    if decoder_length < 1:
        raise ValueError("时间尺度过大，模型预测窗口不足一个时间点。")
    if decoder_length > MAX_DECODER_POINTS:
        raise ValueError("解码窗口超过 16384 点，请增大 scale-factor 以控制内存。")
    mask_length = max(0, horizon - decoder_length)
    capacity = min(16 * 1024, int(context_span)) - mask_length
    if capacity < 1:
        raise ValueError("预测长度与时间尺度超出模型窗口，请减小预测长度或时间尺度。")
    return {"maximum_context_points": capacity, "effective_context_points": min(input_length, capacity)}


def checked_forecast(outputs: Any, horizon: int, levels: list[float]) -> tuple[Any, Any]:
    import torch

    point = getattr(outputs, "prediction_outputs", None)
    quantiles = getattr(outputs, "quantile_outputs", None)
    if not isinstance(point, torch.Tensor) or tuple(point.shape) != (1, horizon, 1):
        shape = getattr(point, "shape", None)
        raise ValueError(f"点预测形状错误：{shape}，应为 [1, {horizon}, 1]。")
    expected = (1, len(levels), horizon, 1)
    if not isinstance(quantiles, torch.Tensor) or tuple(quantiles.shape) != expected:
        raise ValueError(f"分位数形状错误：{getattr(quantiles, 'shape', None)}，应为 {expected}。")
    if not torch.isfinite(point).all().item() or not torch.isfinite(quantiles).all().item():
        raise ValueError("模型预测包含缺失或无穷值，未保存结果。")
    return point[0, :, 0].detach().cpu().contiguous(), quantiles[0, :, :, 0].detach().cpu().contiguous()


def dependency_versions() -> dict[str, str | None]:
    versions: dict[str, str | None] = {}
    for name in ("torch", "granite-tsfm", "transformers", "numpy", "matplotlib", "huggingface-hub", "safetensors"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions


def run(args: argparse.Namespace) -> None:
    started_at = datetime.now(timezone.utc)
    started = time.perf_counter()
    configure_runtime(args.threads)
    import torch
    from huggingface_hub import constants as hub_constants

    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)
    scale_tensor = torch.tensor(args.scale_factor, dtype=torch.float32)
    if not torch.isfinite(scale_tensor).item() or scale_tensor.item() <= 0:
        raise ValueError("时间尺度必须能表示为有限正 float32 数值。")
    csv_path = args.csv.expanduser().resolve() if args.csv is not None else None
    output_dir = validate_output_dir(args.output_dir, csv_path)
    print("读取历史数据。", flush=True)
    phase = time.perf_counter()
    data = (
        load_csv_data(
            csv_path, args.value_column, args.context_length, args.csv_encoding,
            auto_interpolate=args.auto_interpolate,
            time_column=args.time_column, date_column=args.date_column,
        )
        if csv_path is not None
        else load_demo_data(args.sample_index, args.context_length)
    )
    data_seconds = time.perf_counter() - phase
    forecast_first_timestamp = None
    forecast_last_timestamp = None
    if data.time_axis is not None:
        used_columns = (
            f"{data.time_axis.date_column} + {data.time_axis.time_column}"
            if data.time_axis.date_column else data.time_axis.time_column
        )
        try:
            forecast_first_timestamp = (data.time_axis.last + data.time_axis.interval).isoformat(sep=" ")
            forecast_last_timestamp = (
                data.time_axis.last + data.time_axis.interval * args.prediction_length
            ).isoformat(sep=" ")
        except OverflowError as exc:
            raise ValueError("预测时间超出可表示的日期范围，请检查时间列或预测长度。") from exc
        print(
            f"时间列：{used_columns}；采样间隔 {data.time_axis.interval.total_seconds():g} 秒，预测时间："
            f"{forecast_first_timestamp} 至 {forecast_last_timestamp}。",
            flush=True,
        )
    elif csv_path is not None:
        print("未识别或已关闭时间列，本次仅输出 step；可指定 --time-column/--date-column。", flush=True)
    if csv_path is not None:
        print(f"CSV读取编码：{data.source['encoding']}", flush=True)
        imputation = data.source["imputation"]
        if imputation["enabled"]:
            print(
                f"自动插值已开启：全文件缺失 {imputation['missing_points']} 点"
                f"（{imputation['missing_ratio']:.1%}），保留窗口内补齐 {imputation['filled_context_points']} 点；"
                f"最长连续缺失 {imputation['longest_missing_run']} 点。",
                flush=True,
            )
            if imputation["missing_points"]:
                print("提示：补值是估计值，不能恢复缺失期间的真实波动。", flush=True)
            if imputation["leading_missing_points"] or imputation["trailing_missing_points"]:
                print(
                    f"首部 {imputation['leading_missing_points']} 点、尾部 {imputation['trailing_missing_points']} 点"
                    "使用最近有效值填充；预测仍从 CSV 最后一行之后开始。",
                    flush=True,
                )
        else:
            print("自动插值已关闭：历史数值无空值。", flush=True)
    print(f"历史 {data.context.numel()} 点，预测 {args.prediction_length} 点。", flush=True)
    print("加载官方 main 模型，使用 CPU。", flush=True)
    phase = time.perf_counter()
    from tsfm_public.models.flowstate import FlowStateForPrediction

    model = FlowStateForPrediction.from_pretrained(MODEL_ID, revision=MODEL_REVISION).eval()
    model = model.to(device="cpu", dtype=torch.float32)
    model_seconds = time.perf_counter() - phase
    config = getattr(model, "_config", None)
    if config is None:
        config = model.config
    levels = [float(level) for level in config.quantiles]
    if not levels or any(not math.isfinite(level) or not 0 < level < 1 for level in levels):
        raise ValueError("模型分位数配置无效。")
    if len(set(levels)) != len(levels):
        raise ValueError("模型分位数配置包含重复值。")
    window = model_window(config, args.scale_factor, args.prediction_length, data.context.numel())
    if window["effective_context_points"] < data.context.numel():
        print(f"模型窗口使用最近 {window['effective_context_points']} 个历史点。", flush=True)
    endpoint = hub_constants.ENDPOINT.rstrip("/")
    commit = getattr(config, "_commit_hash", None) or getattr(model.config, "_commit_hash", None)
    model_info = {
        "repo_id": MODEL_ID,
        "revision": MODEL_REVISION,
        "commit": commit,
        "source": f"{endpoint}/{MODEL_ID}/tree/{commit or MODEL_REVISION}",
        "official_source": f"https://huggingface.co/{MODEL_ID}",
        "code_source": f"https://github.com/ibm-granite/granite-tsfm/tree/{CODE_REVISION}/tsfm_public/models/flowstate",
        "prediction_type": "mean",
    }
    print("执行预测。", flush=True)
    phase = time.perf_counter()
    with torch.inference_mode():
        outputs = model(
            past_values=data.context.reshape(1, -1, 1),
            prediction_length=args.prediction_length,
            scale_factor=args.scale_factor,
            batch_first=True,
            prediction_type="mean",
        )
        prediction, quantiles = checked_forecast(outputs, args.prediction_length, levels)
    inference_seconds = time.perf_counter() - phase
    point_shape = list(outputs.prediction_outputs.shape)
    quantile_shape = list(outputs.quantile_outputs.shape)
    del model, outputs

    target_points = data.target.numel() if data.target is not None else 0
    metrics: dict[str, Any] = {"mae": None, "mse": None, "evaluated_points": 0}
    if target_points >= args.prediction_length:
        error = prediction.double() - data.target[: args.prediction_length].double()
        metrics.update(
            mae=error.abs().mean().item(),
            mse=error.square().mean().item(),
            evaluated_points=args.prediction_length,
        )
    else:
        metrics["reason"] = "target_missing" if data.target is None else "target_too_short"
    phase = time.perf_counter()
    save_forecast(output_dir, data, prediction, quantiles, levels, decimal_places=args.decimal_places)
    output_seconds = time.perf_counter() - phase
    info = {
        "started_at_utc": started_at.isoformat(),
        "finished_at_utc": datetime.now(timezone.utc).isoformat(),
        "elapsed_seconds": time.perf_counter() - started,
        "timings_seconds": {
            "data_loading": data_seconds,
            "model_loading": model_seconds,
            "inference": inference_seconds,
            "artifact_writing": output_seconds,
        },
        "parameters": {
            "csv": str(csv_path) if csv_path is not None else None,
            "value_column": args.value_column if csv_path is not None else None,
            "csv_encoding": data.source.get("encoding") if csv_path is not None else None,
            "auto_interpolate": args.auto_interpolate if csv_path is not None else None,
            "time_column": args.time_column if csv_path is not None else None,
            "date_column": args.date_column if csv_path is not None else None,
            "prediction_length": args.prediction_length,
            "context_length": args.context_length,
            "scale_factor": args.scale_factor,
            "sample_index": args.sample_index if csv_path is None else None,
            "threads": args.threads,
            "decimal_places": args.decimal_places,
        },
        "runtime": {
            "device": "cpu",
            "dtype": "float32",
            "python": platform.python_version(),
            "platform": platform.platform(),
            "dependencies": dependency_versions(),
            "hf_endpoint": endpoint,
            "hf_home": str(hub_constants.HF_HOME),
            "hf_hub_cache": str(hub_constants.HF_HUB_CACHE),
            "temporary_directory": str(TEMP_ROOT),
        },
        "model": model_info,
        "data": {
            **data.source,
            "original_context_points": data.original_context_length,
            "input_context_points": data.context.numel(),
            "target_points": target_points,
            **window,
        },
        "outputs": {
            "directory": str(output_dir),
            "files": list(OUTPUT_NAMES),
            "prediction_shape": point_shape,
            "quantile_shape": quantile_shape,
            "quantile_levels": levels,
            "context_last_step": 0,
            "forecast_first_step": 1,
            "forecast_first_timestamp": forecast_first_timestamp,
            "forecast_last_timestamp": forecast_last_timestamp,
        },
        "metrics": metrics,
    }
    write_run_info(output_dir, info)
    if metrics["evaluated_points"]:
        print(f"MAE={metrics['mae']:.6g}，MSE={metrics['mse']:.6g}。", flush=True)
    print(f"预测完成：{output_dir}", flush=True)
    print(f"交互曲线：{output_dir / 'forecast.html'}（双击打开，悬停查看数据）", flush=True)


def main() -> int:
    args = parse_args()
    try:
        run(args)
    except KeyboardInterrupt:
        print("运行已中断。", file=sys.stderr)
        return 130
    except Exception as exc:
        print(f"运行失败：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
