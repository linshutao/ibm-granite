"""读取并校验唯一的手动预测配置。"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path


@dataclass(frozen=True)
class ForecastConfig:
    csv_path: str
    value_column: str
    csv_encoding: str
    time_column: str
    date_column: str
    auto_interpolate: bool
    prediction_length: int
    scale_factor: float
    context_length: int
    threads: int
    output_root: str


def load_config(project_root: Path) -> ForecastConfig:
    config_path = project_root / "manual_forecast.local.toml"
    template_path = project_root / "templates" / "manual_forecast.example.toml"
    hint = f"请检查根配置 {config_path}，并参考模板 {template_path}。"

    def invalid(message: str) -> ValueError:
        return ValueError(f"{message}\n{hint}")

    try:
        with config_path.open("rb") as config_file:
            values = tomllib.load(config_file)
    except FileNotFoundError as exc:
        raise invalid("缺少手动预测配置文件，请先从模板复制创建。") from exc
    except OSError as exc:
        raise invalid("无法读取手动预测配置文件，请检查文件路径和读取权限。") from exc
    except ValueError as exc:
        # 同时覆盖 TOML 语法、UTF-8 解码和超长整数字面量错误。
        raise invalid("手动预测配置的 TOML 格式、UTF-8 编码或数值无效。") from exc

    key_names = {field.name.upper(): field.name for field in fields(ForecastConfig)}
    missing = sorted(key_names.keys() - values.keys())
    unknown = sorted(values.keys() - key_names.keys())
    problems = []
    if missing:
        problems.append(f"缺少配置项：{', '.join(missing)}")
    if unknown:
        problems.append(f"未知配置项：{', '.join(unknown)}")
    if problems:
        raise invalid("；".join(problems) + "。")

    for key in (
        "CSV_PATH",
        "VALUE_COLUMN",
        "CSV_ENCODING",
        "TIME_COLUMN",
        "DATE_COLUMN",
        "OUTPUT_ROOT",
    ):
        value = values[key]
        if type(value) is not str:
            raise invalid(f"{key} 必须是字符串，请使用引号包围。")
        if key not in ("TIME_COLUMN", "DATE_COLUMN") and not value.strip():
            raise invalid(f"{key} 不能为空或仅包含空白字符。")

    if type(values["AUTO_INTERPOLATE"]) is not bool:
        raise invalid("AUTO_INTERPOLATE 必须填写 TOML 布尔值 true/false，不加引号。")

    for key, minimum, maximum, description in (
        ("PREDICTION_LENGTH", 1, None, "大于 0 的整数"),
        ("CONTEXT_LENGTH", 0, None, "大于或等于 0 的整数"),
        ("THREADS", 1, 4, "1 至 4 的整数"),
    ):
        value = values[key]
        if (
            type(value) is not int
            or value < minimum
            or (maximum is not None and value > maximum)
        ):
            raise invalid(f"{key} 必须是{description}，不能填写布尔值或带小数点的数值。")

    scale_factor = values["SCALE_FACTOR"]
    scale_error = "SCALE_FACTOR 必须是可表示为浮点数的有限正数，不能填写布尔值或字符串。"
    if type(scale_factor) not in (int, float):
        raise invalid(scale_error)
    try:
        scale_factor = float(scale_factor)
    except OverflowError as exc:
        raise invalid(scale_error) from exc
    if not math.isfinite(scale_factor) or scale_factor <= 0:
        raise invalid(scale_error)

    normalized_values = {name: values[key] for key, name in key_names.items()}
    normalized_values["scale_factor"] = scale_factor
    return ForecastConfig(**normalized_values)
