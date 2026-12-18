"""严格校验 CSV 编码；GB18030 候选通过不代表能唯一确定原始编码。"""

from __future__ import annotations

import codecs
import re
from pathlib import Path


_CHUNK_CHARACTERS = 64 * 1024
_FORBIDDEN_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_OFFICE_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
# UTF-32 LE 的前两个字节也是 UTF-16 LE 的 BOM，必须优先匹配。
_BOM_ENCODINGS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
    (codecs.BOM_UTF8, "utf-8-sig"),
)
_COMPACT_ALIASES = {
    "utf8sig": "utf-8-sig",
    "utf16le": "utf-16-le",
    "utf16be": "utf-16-be",
    "utf32le": "utf-32-le",
    "utf32be": "utf-32-be",
}


def _normalize_encoding(requested: str) -> str:
    name = requested.strip()
    compact = name.lower().replace("-", "").replace("_", "").replace(" ", "")
    name = _COMPACT_ALIASES.get(compact, name)
    try:
        encoding = codecs.lookup(name).name
        # bytes.decode 会拒绝 Base64、压缩等非文本 codec。
        b"".decode(encoding, errors="strict")
    except (UnicodeError, LookupError, TypeError) as exc:
        raise ValueError(
            f"不支持 CSV 文本编码 {requested!r}；请将 CSV_ENCODING 设置为有效的"
            "文本编码，例如 utf-8、gbk 或 utf-16-le。"
        ) from exc
    return encoding


def _validate_text(path: Path, encoding: str) -> None:
    with path.open("r", encoding=encoding, errors="strict", newline="") as stream:
        while chunk := stream.read(_CHUNK_CHARACTERS):
            match = _FORBIDDEN_CONTROLS.search(chunk)
            if match is not None:
                control = ord(match.group())
                raise ValueError(
                    f"CSV 按 {encoding} 解码后含有不允许的控制字符 U+{control:04X}；"
                    "请确认文件为文本 CSV，并将 CSV_ENCODING 设置为实际编码。"
                )


def _validate_selected(path: Path, encoding: str, *, has_bom: bool = False) -> str:
    try:
        _validate_text(path, encoding)
    except (UnicodeError, LookupError, TypeError) as exc:
        reason = "BOM 指定" if has_bom else "指定"
        raise ValueError(
            f"CSV 无法按{reason}编码 {encoding} 严格读取，文件可能损坏或编码不符；"
            "请检查原文件，或将 CSV_ENCODING 设置为正确的文本编码。"
        ) from exc
    return encoding


def detect_csv_encoding(path: Path, requested: str = "auto") -> str:
    """返回可严格读取全文的编码，不改写文件，也不保证候选编码唯一。"""
    if not isinstance(requested, str):
        raise ValueError("CSV_ENCODING 必须是编码名称或 auto。")

    with path.open("rb") as stream:
        signature = stream.read(8)
    if signature.startswith(_OFFICE_SIGNATURES):
        raise ValueError(
            "检测到 Excel 工作簿或 ZIP 文件，修改扩展名不能转换为 CSV；"
            "请先导出 CSV，再按需要设置 CSV_ENCODING。"
        )

    if requested.strip().lower() != "auto":
        return _validate_selected(path, _normalize_encoding(requested))

    for bom, encoding in _BOM_ENCODINGS:
        if signature.startswith(bom):
            # 有 BOM 时锁定编码，损坏数据不能通过其他候选编码蒙混过关。
            return _validate_selected(path, encoding, has_bom=True)

    last_error: UnicodeError | LookupError | TypeError | None = None
    for encoding in ("utf-8", "gb18030"):
        try:
            _validate_text(path, encoding)
        except (UnicodeError, LookupError, TypeError) as exc:
            last_error = exc
        else:
            return encoding

    raise ValueError(
        "CSV 无法按 UTF-8 或 GB18030 严格读取，可能已损坏或使用其他编码；"
        "自动识别不能保证唯一确定编码，请检查文件并设置 CSV_ENCODING。"
    ) from last_error
