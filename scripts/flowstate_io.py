"""FlowState 的单样本读取与结果保存。"""

from __future__ import annotations

import csv
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from csv_encoding import detect_csv_encoding
from csv_time import CsvTimeBuffer, TimeAxis
from csv_values import CsvValueBuffer
from forecast_html import save_forecast_html
from forecast_precision import DEFAULT_DECIMAL_PLACES, format_forecast_value, validate_decimal_places

if TYPE_CHECKING:
    import torch


DEMO_REPO = "hf-internal-testing/etth1-hourly-batch"
DEMO_FILE = "train-batch.pt"
DEMO_REVISION = "7d1482216facd15edcfd425bc3450c935209d07e"
OUTPUT_NAMES = ("context.csv", "forecast.csv", "forecast.png", "forecast.html", "run_info.json")


@dataclass
class SeriesData:
    context: torch.Tensor
    target: torch.Tensor | None
    original_context_length: int
    source: dict[str, Any]
    time_axis: TimeAxis | None = None


def _copy_vector(values: torch.Tensor, label: str) -> torch.Tensor:
    import torch

    if values.ndim != 1 or values.numel() == 0:
        raise ValueError(f"{label}必须是非空一维序列。")
    if values.is_complex() or values.dtype == torch.bool:
        raise ValueError(f"{label}必须是实数序列。")
    result = values.detach().to(device="cpu", dtype=torch.float32, copy=True).contiguous()
    if not torch.isfinite(result).all().item():
        raise ValueError(f"{label}包含缺失、无穷或超出 float32 范围的值。")
    return result


def load_csv_data(
    csv_path: Path,
    value_column: str,
    context_length: int,
    encoding: str = "auto",
    auto_interpolate: bool = False,
    time_column: str = "auto",
    date_column: str = "",
) -> SeriesData:
    import torch

    if not csv_path.is_file():
        raise ValueError(f"CSV 文件不存在：{csv_path}")
    if not value_column.strip():
        raise ValueError("数值列名不能为空。")
    buffer = CsvValueBuffer(context_length, auto_interpolate, torch.finfo(torch.float32).max)
    selected_encoding = detect_csv_encoding(csv_path, encoding)
    try:
        with csv_path.open("r", encoding=selected_encoding, newline="") as handle:
            reader = csv.reader(handle, strict=True)
            header = next(reader, None)
            if not header:
                raise ValueError("CSV 缺少表头。")
            if len(set(header)) != len(header):
                raise ValueError("CSV 包含重复列名。")
            if value_column not in header:
                raise ValueError(f"CSV 中找不到指定列：{value_column}；读取编码为 {selected_encoding}，请检查列名或指定 CSV 编码。")
            column_index = header.index(value_column)
            timeline = CsvTimeBuffer(header, time_column, date_column)
            # 即使只保留末尾上下文，也校验指定列的全部数据。
            for row in reader:
                if len(row) != len(header):
                    raise ValueError(f"CSV 第 {reader.line_num} 行为空或列数不符。")
                buffer.append(row[column_index], reader.line_num)
                timeline.append(row, reader.line_num)
    except UnicodeDecodeError as exc:
        raise ValueError(f"CSV 无法按 {selected_encoding} 完整读取，请检查编码或文件是否正在修改。") from exc
    except csv.Error as exc:
        raise ValueError(f"CSV 格式错误：{exc}") from exc
    values, imputation = buffer.finish()
    time_axis = timeline.finish()
    return SeriesData(
        context=torch.tensor(values, dtype=torch.float32),
        target=None,
        original_context_length=buffer.row_count,
        source={
            "kind": "csv", "path": str(csv_path), "value_column": value_column,
            "encoding": selected_encoding, "imputation": imputation,
            "time_axis": time_axis.metadata() if time_axis is not None else None,
        },
        time_axis=time_axis,
    )


def load_demo_data(sample_index: int, context_length: int) -> SeriesData:
    import torch
    from huggingface_hub import hf_hub_download

    cache_path = Path(
        hf_hub_download(
            repo_id=DEMO_REPO, filename=DEMO_FILE, repo_type="dataset", revision=DEMO_REVISION
        )
    )
    batch = torch.load(cache_path, weights_only=True, map_location="cpu")
    if not isinstance(batch, Mapping):
        raise ValueError("官方样本应包含 past_values 和 future_values。")
    past, future = batch.get("past_values"), batch.get("future_values")
    for name, tensor in (("past_values", past), ("future_values", future)):
        if not isinstance(tensor, torch.Tensor) or tensor.ndim != 3:
            raise ValueError(f"官方样本 {name} 必须具有 [样本, 时间, 通道] 三维形状。")
        if any(size == 0 for size in tensor.shape):
            raise ValueError(f"官方样本 {name} 不能为空。")
    if past.shape[0] != future.shape[0] or past.shape[2] != future.shape[2]:
        raise ValueError("官方样本的历史与目标样本数、通道数不一致。")
    if not 0 <= sample_index < past.shape[0]:
        raise ValueError(f"样本索引应在 0 至 {past.shape[0] - 1} 之间。")
    original_length = past.shape[1]
    start = max(0, original_length - context_length) if context_length else 0
    # 独立复制一个样本的第 0 通道，释放整批数据的底层存储。
    context = _copy_vector(past[sample_index, start:, 0], "样本历史")
    target = _copy_vector(future[sample_index, :, 0], "样本目标")
    commit = cache_path.parent.name if cache_path.parent.parent.name == "snapshots" else None
    return SeriesData(
        context=context,
        target=target,
        original_context_length=original_length,
        source={
            "kind": "official_demo",
            "repo_id": DEMO_REPO,
            "filename": DEMO_FILE,
            "revision": DEMO_REVISION,
            "commit": commit,
            "sample_index": sample_index,
            "channel": 0,
            "cache_path": str(cache_path),
            "official_source": f"https://huggingface.co/datasets/{DEMO_REPO}",
        },
    )


def validate_output_dir(output_dir: Path, csv_path: Path | None) -> Path:
    output_dir = output_dir.expanduser().resolve()
    if output_dir.exists() and not output_dir.is_dir():
        raise ValueError(f"输出目录不是文件夹：{output_dir}")
    for name in OUTPUT_NAMES:
        destination = output_dir / name
        if destination.is_dir():
            raise ValueError(f"输出文件位置已被目录占用：{destination}")
        if csv_path is not None:
            same_path = destination.resolve() == csv_path.resolve()
            same_file = destination.exists() and csv_path.exists() and destination.samefile(csv_path)
            if same_path or same_file:
                raise ValueError("输出文件会覆盖输入 CSV，请更换输出目录。")
    return output_dir


def _write_csv(path: Path, header: list[str], rows: Any) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def save_forecast(
    output_dir: Path,
    data: SeriesData,
    prediction: torch.Tensor,
    quantiles: torch.Tensor,
    levels: list[float],
    decimal_places: int = DEFAULT_DECIMAL_PLACES,
) -> None:
    validate_decimal_places(decimal_places)
    import matplotlib

    matplotlib.use("Agg", force=True)
    import matplotlib.pyplot as plt
    import numpy as np

    output_dir.mkdir(parents=True, exist_ok=True)
    history = data.context.numpy()
    point_text = [format_forecast_value(value, decimal_places) for value in prediction.tolist()]
    bands_text = [
        [format_forecast_value(value, decimal_places) for value in band]
        for band in quantiles.tolist()
    ]
    # 图表直接使用已导出精度的数值，模型输出仍保留原始精度供指标计算。
    point = np.asarray(point_text, dtype=np.float64)
    bands = np.asarray(bands_text, dtype=np.float64)
    target = data.target.numpy() if data.target is not None else None
    horizon = len(point)
    timeline = data.time_axis
    history_times = (
        [timeline.last - timeline.interval * (len(history) - 1 - index) for index in range(len(history))]
        if timeline is not None else None
    )
    future_times = (
        [timeline.last + timeline.interval * (index + 1) for index in range(horizon)]
        if timeline is not None else None
    )
    time_header = ["timestamp"] if timeline is not None else []
    _write_csv(
        output_dir / "context.csv",
        [*time_header, "step", "value"],
        (
            [
                *([history_times[index].isoformat(sep=" ")] if history_times is not None else []),
                index + 1 - len(history), float(value),
            ]
            for index, value in enumerate(history)
        ),
    )
    _write_csv(
        output_dir / "forecast.csv",
        [*time_header, "step", "mean", *[f"quantile_{level:g}" for level in levels], "target"],
        (
            [
                *([future_times[index].isoformat(sep=" ")] if future_times is not None else []),
                index + 1,
                point_text[index],
                *[band[index] for band in bands_text],
                float(target[index]) if target is not None and index < len(target) else "",
            ]
            for index in range(horizon)
        ),
    )
    figure, axis = plt.subplots(figsize=(12, 4.5))
    try:
        history_steps = history_times if history_times is not None else np.arange(1 - len(history), 1)
        future_steps = future_times if future_times is not None else np.arange(1, horizon + 1)
        axis.plot(history_steps, history, color="#4b5563", label="Context", linewidth=1)
        axis.plot(future_steps, point, color="#007f73", label="Mean", linewidth=1.4)
        low = min(range(len(levels)), key=levels.__getitem__)
        high = max(range(len(levels)), key=levels.__getitem__)
        axis.fill_between(
            future_steps,
            bands[low],
            bands[high],
            color="#007f73",
            alpha=0.18,
            label=f"{levels[low] * 100:g}%-{levels[high] * 100:g}% interval",
        )
        if target is not None:
            count = min(horizon, len(target))
            axis.plot(future_steps[:count], target[:count], color="#c34c45", label="Target")
        axis.axvline(timeline.last if timeline is not None else 0, color="#9ca3af", linestyle="--", linewidth=0.8)
        axis.set(title="FlowState forecast", xlabel="Time" if timeline is not None else "Step", ylabel="Value")
        if timeline is not None:
            from matplotlib.dates import AutoDateLocator, ConciseDateFormatter

            locator = AutoDateLocator(tz=timeline.last.tzinfo, minticks=3, maxticks=8)
            axis.xaxis.set_major_locator(locator)
            axis.xaxis.set_major_formatter(ConciseDateFormatter(locator, tz=timeline.last.tzinfo))
        axis.grid(alpha=0.2)
        axis.legend(loc="best")
        figure.tight_layout()
        figure.savefig(output_dir / "forecast.png", dpi=160)
    finally:
        plt.close(figure)
    save_forecast_html(
        output_dir / "forecast.html",
        timestamps=[value.isoformat(sep=" ") for value in future_times] if future_times is not None else None,
        values=point.tolist(),
        y_label=data.source.get("value_column", "数值"),
        decimal_places=decimal_places,
    )


def write_run_info(output_dir: Path, info: dict[str, Any]) -> None:
    with (output_dir / "run_info.json").open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(info, handle, ensure_ascii=False, allow_nan=False, indent=2)
        handle.write("\n")
