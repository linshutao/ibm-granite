"""统一预测结果的小数位校验与输出格式。"""

from __future__ import annotations

import math


DEFAULT_DECIMAL_PLACES = 2
MAX_DECIMAL_PLACES = 10


def validate_decimal_places(value: int) -> int:
    if type(value) is not int or not 0 <= value <= MAX_DECIMAL_PLACES:
        raise ValueError(f"DECIMAL_PLACES 必须是 0 至 {MAX_DECIMAL_PLACES} 的整数，不能填写布尔值、字符串或带小数点的数值。")
    return value


def format_forecast_value(value: float, decimal_places: int) -> str:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("预测结果包含非有限数值，无法设置输出精度。")
    formatted = f"{number:.{decimal_places}f}"
    # 舍入后为零时去掉负号，保留配置要求的小数位。
    return formatted.lstrip("-") if float(formatted) == 0 else formatted
