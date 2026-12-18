"""CSV 时间列识别与常量内存时间轴校验。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta


_SINGLE_COLUMN_NAMES = frozenset(
    (
        "timestamp", "datetime", "date_time", "日期时间", "采集时间",
        "记录时间", "时间戳", "时间", "time", "日期", "date",
    )
)
_YEAR_FIRST = re.compile(
    r"[0-9]{4}(?P<separator>[-/])[0-9]{1,2}(?P=separator)[0-9]{1,2}"
    r"(?:(?P<join>[ T])(?P<time>[0-9]{1,2}:[0-9]{2}"
    r"(?::[0-9]{2}(?:\.[0-9]{1,6})?)?)"
    r"(?P<offset>Z|[+-][0-9]{2}:?[0-9]{2}"
    r"(?::?[0-9]{2}(?:\.[0-9]{1,6})?)?)?)?"
)


@dataclass(frozen=True)
class TimeAxis:
    first: datetime
    last: datetime
    interval: timedelta
    time_column: str
    date_column: str | None

    def metadata(self) -> dict:
        return {
            "first_timestamp": self.first.isoformat(sep=" "),
            "last_timestamp": self.last.isoformat(sep=" "),
            "interval_seconds": self.interval.total_seconds(),
            "time_column": self.time_column,
            "date_column": self.date_column,
        }


def _explicit_column(header: list[str], name: str) -> int:
    matches = [index for index, column in enumerate(header) if column == name]
    if not matches:
        raise ValueError(f"CSV 第 1 行表头中找不到时间轴列 {name!r}。")
    if len(matches) != 1:
        raise ValueError(f"CSV 第 1 行表头中时间轴列 {name!r} 重复，无法唯一选择。")
    return matches[0]


def _automatic_columns(header: list[str]) -> tuple[int | None, int | None]:
    names = [name.strip().casefold() for name in header]
    # 完整分列优先；同级别候选不唯一时必须由用户明确选择。
    for date_name, time_name in (("日期", "时间"), ("date", "time")):
        dates = [index for index, name in enumerate(names) if name == date_name]
        times = [index for index, name in enumerate(names) if name == time_name]
        if dates and times:
            if len(dates) != 1 or len(times) != 1:
                raise ValueError(
                    f"CSV 第 1 行表头的 {date_name!r}+{time_name!r} 分列存在歧义；"
                    "请明确指定 time_column 和 date_column。"
                )
            return times[0], dates[0]

    matches = [index for index, name in enumerate(names) if name in _SINGLE_COLUMN_NAMES]
    if len(matches) > 1:
        raise ValueError(
            "CSV 第 1 行表头存在多个候选时间列；请明确指定 time_column。"
        )
    return (matches[0], None) if matches else (None, None)


def _parse_datetime(text: str) -> datetime:
    # ISO 紧凑纯数字可能与 Unix 数字混淆，不作推断。
    if re.fullmatch(
        r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", text
    ):
        raise ValueError("不支持纯数字时间。")
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        pass

    match = _YEAR_FIRST.fullmatch(text)
    if match is None:
        raise ValueError("不是 ISO 或明确的年优先日期时间。")
    separator = match.group("separator")
    date_format = f"%Y{separator}%m{separator}%d"
    time_text = match.group("time")
    if time_text is not None:
        date_format += match.group("join") + "%H:%M"
        if time_text.count(":") == 2:
            date_format += ":%S"
        if "." in time_text:
            date_format += ".%f"
        if match.group("offset") is not None:
            date_format += "%z"
    return datetime.strptime(text, date_format)


class CsvTimeBuffer:
    """校验全部时间记录，不缓存历史行或转换时区。"""

    def __init__(
        self, header: list[str], time_column: str = "auto", date_column: str = ""
    ) -> None:
        mode = time_column.strip().casefold()
        has_date_column = bool(date_column.strip())
        if has_date_column and mode in ("", "none", "auto"):
            raise ValueError(
                "CSV 第 1 行：提供 date_column 时必须明确指定 time_column，"
                "不能使用 auto 或禁用时间轴。"
            )

        if mode in ("", "none"):
            time_index, date_index = None, None
        elif mode == "auto":
            time_index, date_index = _automatic_columns(header)
        else:
            time_index = _explicit_column(header, time_column)
            date_index = (
                _explicit_column(header, date_column) if has_date_column else None
            )
            if date_index == time_index:
                raise ValueError("CSV 第 1 行：日期列与时间列不能是同一列。")

        self._header_length = len(header)
        self._time_index = time_index
        self._date_index = date_index
        self._time_column = header[time_index] if time_index is not None else ""
        self._date_column = header[date_index] if date_index is not None else None
        self._first: datetime | None = None
        self._last: datetime | None = None
        self._interval: timedelta | None = None
        self._row_count = 0
        self._last_line_number = 1

    @property
    def enabled(self) -> bool:
        return self._time_index is not None

    def append(self, row: list[str], line_number: int) -> None:
        time_index = self._time_index
        if time_index is None:
            return
        if len(row) != self._header_length:
            raise ValueError(
                f"CSV 第 {line_number} 行列数为 {len(row)}，"
                f"与表头的 {self._header_length} 列不一致。"
            )

        text = row[time_index].strip()
        if not text:
            raise ValueError(f"CSV 第 {line_number} 行时间列 {self._time_column!r} 为空。")
        if self._date_index is not None:
            date_text = row[self._date_index].strip()
            if not date_text:
                raise ValueError(
                    f"CSV 第 {line_number} 行日期列 {self._date_column!r} 为空。"
                )
            text = f"{date_text} {text}"
        try:
            current = _parse_datetime(text)
        except (ValueError, OverflowError) as exc:
            raise ValueError(
                f"CSV 第 {line_number} 行时间格式无效或超出范围；"
                "请使用含绝对日期的 ISO 或年/月/日格式，不能只有时间或 Unix 数字。"
            ) from exc

        interval = self._interval
        if self._last is not None:
            previous_offset = self._last.utcoffset()
            current_offset = current.utcoffset()
            if (previous_offset is None) != (current_offset is None):
                raise ValueError(
                    f"CSV 第 {line_number} 行混用了带时区与不带时区的时间。"
                )
            if current_offset != previous_offset:
                raise ValueError(f"CSV 第 {line_number} 行 UTC offset 发生变化。")
            try:
                difference = current - self._last
            except OverflowError as exc:
                raise ValueError(f"CSV 第 {line_number} 行时间间隔超出范围。") from exc
            if difference == timedelta(0):
                raise ValueError(f"CSV 第 {line_number} 行时间重复。")
            if difference < timedelta(0):
                raise ValueError(f"CSV 第 {line_number} 行时间倒序，必须严格递增。")
            if interval is not None and difference != interval:
                raise ValueError(
                    f"CSV 第 {line_number} 行采样间隔变化："
                    f"应为 {interval.total_seconds()} 秒，"
                    f"实际为 {difference.total_seconds()} 秒。"
                )
            interval = difference

        # 校验全部通过后才更新状态，避免坏行污染已确认的时间轴。
        if self._first is None:
            self._first = current
        self._last = current
        self._interval = interval
        self._row_count += 1
        self._last_line_number = line_number

    def finish(self) -> TimeAxis | None:
        if not self.enabled:
            return None
        if (
            self._row_count < 2
            or self._first is None
            or self._last is None
            or self._interval is None
        ):
            raise ValueError(
                f"CSV 第 {max(2, self._last_line_number)} 行："
                "时间轴至少需要两行有效数据才能推断采样间隔。"
            )
        return TimeAxis(
            first=self._first,
            last=self._last,
            interval=self._interval,
            time_column=self._time_column,
            date_column=self._date_column,
        )
