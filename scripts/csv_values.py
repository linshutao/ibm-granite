"""CSV 数值校验、缺失统计与窗口插值。"""

from __future__ import annotations

import math
from collections import deque

import numpy as np


_MISSING_MARKERS = frozenset(("", "nan", "na", "n/a", "null", "none"))


class CsvValueBuffer:
    """校验全部输入，仅保留指定长度的上下文与必要左锚点。"""

    def __init__(
        self, context_length: int, auto_interpolate: bool, float32_limit: float
    ) -> None:
        if context_length < 0:
            raise ValueError("上下文长度不能为负数。")
        if not math.isfinite(float32_limit) or float32_limit <= 0:
            raise ValueError("float32 数值上限必须是有限正数。")
        self._values: deque[float] = deque(maxlen=context_length or None)
        self._auto_interpolate = bool(auto_interpolate)
        self._float32_limit = float32_limit
        self._left_anchor: tuple[int, float] | None = None
        self._row_count = 0
        self._observed_points = 0
        self._missing_points = 0
        self._leading_missing_points = 0
        self._current_missing_run = 0
        self._longest_missing_run = 0

    @property
    def row_count(self) -> int:
        return self._row_count

    def append(self, text: str, line_number: int) -> None:
        text = text.strip()
        if text.lower() in _MISSING_MARKERS:
            value = math.nan
        else:
            try:
                value = float(text)
            except ValueError as exc:
                raise ValueError(f"CSV 第 {line_number} 行不是有效数值。") from exc

        is_missing = math.isnan(value)
        if is_missing:
            if not self._auto_interpolate:
                raise ValueError(f"CSV 第 {line_number} 行数值缺失。")
        elif not math.isfinite(value) or abs(value) > self._float32_limit:
            raise ValueError(f"CSV 第 {line_number} 行不是有限 float32 数值。")

        if self._values.maxlen is not None and len(self._values) == self._values.maxlen:
            evicted_value = self._values[0]
            if not math.isnan(evicted_value):
                # 缺口跨越窗口边界时，仍需使用窗口外最近的实测点。
                self._left_anchor = (
                    self._row_count - len(self._values),
                    evicted_value,
                )
        self._values.append(value)
        self._row_count += 1
        if is_missing:
            self._missing_points += 1
            self._current_missing_run += 1
            if self._observed_points == 0:
                self._leading_missing_points += 1
            self._longest_missing_run = max(
                self._longest_missing_run, self._current_missing_run
            )
        else:
            self._observed_points += 1
            self._current_missing_run = 0

    def finish(self) -> tuple[list[float], dict]:
        if self._row_count == 0:
            raise ValueError("CSV 没有可用的历史数据。")
        if self._missing_points and self._observed_points < 2:
            raise ValueError("CSV 存在缺失值，自动插值至少需要两个有效数值。")

        values = np.fromiter(
            self._values, dtype=np.float64, count=len(self._values)
        )
        missing_mask = np.isnan(values)
        filled_context_points = int(np.count_nonzero(missing_mask))
        if filled_context_points:
            known_positions = np.flatnonzero(~missing_mask)
            known_values = values[known_positions]
            if self._left_anchor is not None:
                anchor_index, anchor_value = self._left_anchor
                window_start = self._row_count - len(self._values)
                # 使用窗口相对位置，避免累计行号放大浮点精度损失。
                known_positions = np.concatenate(
                    ([anchor_index - window_start], known_positions)
                )
                known_values = np.concatenate(([anchor_value], known_values))
            values[missing_mask] = np.interp(
                np.flatnonzero(missing_mask), known_positions, known_values
            )

        trailing_missing_points = self._current_missing_run
        statistics = {
            "enabled": self._auto_interpolate,
            "method": "linear_nearest_edges" if self._auto_interpolate else "reject",
            "missing_points": self._missing_points,
            "missing_ratio": self._missing_points / self._row_count,
            "observed_points": self._observed_points,
            "leading_missing_points": self._leading_missing_points,
            "trailing_missing_points": trailing_missing_points,
            "interior_missing_points": (
                self._missing_points
                - self._leading_missing_points
                - trailing_missing_points
            ),
            "longest_missing_run": self._longest_missing_run,
            "filled_context_points": filled_context_points,
        }
        return values.tolist(), statistics
