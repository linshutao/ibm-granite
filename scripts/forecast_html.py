"""将预测数据和图表资源打包为可离线浏览的单个 HTML。"""

from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

from forecast_precision import format_forecast_value, validate_decimal_places


def _checked_values(values: list[float]) -> list[float]:
    result = []
    for value in values:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("交互图表包含非有限数值。")
        result.append(number)
    return result


def _unit_from_label(label: str) -> str:
    text = label.rstrip()
    pairs = {")": "(", "）": "（", "]": "[", "】": "【"}
    if text[-1:] not in pairs:
        return ""
    stack = []
    # 从末尾配对，保留 kW/(m2) 等带嵌套括号的完整单位。
    for index in range(len(text) - 1, -1, -1):
        character = text[index]
        if character in pairs:
            stack.append(character)
        elif character in pairs.values():
            if not stack or character != pairs[stack.pop()]:
                return ""
            if not stack:
                return text[index + 1:-1].strip()
    return ""


def save_forecast_html(
    path: Path,
    *,
    timestamps: list[str] | None,
    values: list[float],
    title: str = "预测结果",
    y_label: str = "数值",
    decimal_places: int | None = None,
) -> None:
    if decimal_places is not None:
        decimal_places = validate_decimal_places(decimal_places)
    prediction = _checked_values(values)
    if not prediction:
        raise ValueError("交互图表缺少预测数据。")
    display_values = None
    if decimal_places is not None:
        display_values = [format_forecast_value(value, decimal_places) for value in prediction]
        prediction = [float(value) for value in display_values]
    if timestamps is not None:
        if len(timestamps) != len(prediction):
            raise ValueError("交互图表的预测长度与时间轴不一致。")
        try:
            for timestamp in timestamps:
                datetime.fromisoformat(timestamp)
        except (TypeError, ValueError) as exc:
            raise ValueError("交互图表必须使用实际日期时间。") from exc
    payload = {
        "title": title,
        "y_label": y_label,
        "unit": _unit_from_label(y_label),
        "decimal_places": decimal_places,
        "labels": timestamps if timestamps is not None else [],
        "values": prediction if timestamps is not None else [],
        "display_values": display_values if timestamps is not None else [],
        "message": None if timestamps is not None else (
            "缺少时间数据，无法显示预测时间曲线。请在历史 CSV 中提供日期时间列，"
            "并通过 TIME_COLUMN / DATE_COLUMN 或命令行时间列参数指定后重新预测。"
        ),
    }
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    # 防止列名等文本提前闭合内嵌的数据脚本。
    for character, escaped in (("&", "\\u0026"), ("<", "\\u003c"), (">", "\\u003e"),
                               ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
        encoded = encoded.replace(character, escaped)
    resources = Path(__file__).resolve().parent
    page = (resources / "forecast_chart.html").read_text(encoding="utf-8")
    page = page.replace("__FORECAST_STYLE__", (resources / "forecast_chart.css").read_text(encoding="utf-8"))
    page = page.replace("__FORECAST_SCRIPT__", (resources / "forecast_chart.js").read_text(encoding="utf-8"))
    page = page.replace("__FORECAST_DATA__", encoded)
    path.write_text(page, encoding="utf-8", newline="\n")
