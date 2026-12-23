"""Read worksheet cells and their stored formats without opening Excel."""

import math
import posixpath
import re
from collections import Counter
from collections.abc import Generator
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from tempfile import SpooledTemporaryFile
from typing import IO, BinaryIO
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from avk.runtime.errors import InputError

_WORKBOOK = "xl/workbook.xml"
_RELATIONSHIPS = "xl/_rels/workbook.xml.rels"
_MAX_UNCOMPRESSED = 1_500_000_000
_DATE_IDS = {14, 15, 16, 17, 22}
_BUILTIN_FORMATS = {
    0: "General",
    1: "0",
    2: "0.00",
    3: "#,##0",
    4: "#,##0.00",
    5: '"$"#,##0_);("$"#,##0)',
    6: '"$"#,##0_);[Red]("$"#,##0)',
    7: '"$"#,##0.00_);("$"#,##0.00)',
    8: '"$"#,##0.00_);[Red]("$"#,##0.00)',
    9: "0%",
    10: "0.00%",
    11: "0.00E+00",
    12: "# ?/?",
    13: "# ??/??",
    18: "h:mm AM/PM",
    19: "h:mm:ss AM/PM",
    20: "h:mm",
    21: "h:mm:ss",
    37: "#,##0 ;(#,##0)",
    38: "#,##0 ;[Red](#,##0)",
    39: "#,##0.00;(#,##0.00)",
    40: "#,##0.00;[Red](#,##0.00)",
    41: '_(* #,##0_);_(* (#,##0);_(* "-"_);_(@_)',
    42: '_("$"* #,##0_);_("$"* (#,##0);_("$"* "-"_);_(@_)',
    43: '_(* #,##0.00_);_(* (#,##0.00);_(* "-"??_);_(@_)',
    44: '_("$"* #,##0.00_);_("$"* (#,##0.00);_("$"* "-"??_);_(@_)',
    45: "mm:ss",
    46: "[h]:mm:ss",
    47: "mmss.0",
    48: "##0.0E+0",
    49: "@",
}
_FORMAT_LITERALS = re.compile(r'"[^"]*"|\[[^\]]*\]|[\\_*].')
_ELAPSED = re.compile(r"\[(?:h+|m+|s+)\]", re.IGNORECASE)
_ESCAPED = re.compile(r"_x([0-9A-Fa-f]{4})_")
_CELL_REF = re.compile(r"([A-Z]{1,3})([1-9][0-9]*)")
_MAX_ROW = 1_048_576
_MAX_COLUMN = 16_384


@dataclass(frozen=True)
class SheetIssue:
    """Count cells and affected rows, with the first row in worksheet coordinates."""

    cells: int
    rows: int
    first_row: int


@dataclass(frozen=True)
class SheetRows:
    """Read one worksheet as text, with its row gaps and numeric format codes."""

    name: str
    sheets: tuple[str, ...]
    rows: list[tuple[str | None, ...]]
    number_formats: dict[int, tuple[str, ...]]
    numeric_rows: dict[int, list[int]]
    errors: SheetIssue | None
    uncalculated: dict[int, SheetIssue]
    long_numbers: SheetIssue | None  # whole numbers past the 15 digits Excel can hold


@dataclass(frozen=True)
class _NumberFormat:
    code: str
    is_date: bool = False


class _XmlPart:
    def __init__(self, handle: IO[bytes], name: str) -> None:
        self.handle = handle
        self.name = name
        self.tail = b""

    def read(self, size: int = -1, /) -> bytes:
        chunk = self.handle.read(size)
        # Removing zero bytes also catches UTF-16 declarations before Expat sees them.
        scan = self.tail + chunk.replace(b"\0", b"")
        if b"<!DOCTYPE" in scan:
            raise InputError(f"{self.name}: Excel XML contains a DOCTYPE. Re-export the workbook.")
        self.tail = scan[-8:]
        return chunk


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _elements(archive: ZipFile, part: str, name: str, *tags: str) -> Generator[ET.Element]:
    """Keep only the current requested element and its children."""
    with archive.open(part) as handle:
        stack: list[ET.Element] = []
        retained_depth = 0
        for event, element in ET.iterparse(_XmlPart(handle, name), events=("start", "end")):
            if event == "start":
                stack.append(element)
                if not retained_depth and _local(element.tag) in tags:
                    retained_depth = len(stack)
            else:
                if len(stack) == retained_depth:
                    yield element
                    retained_depth = 0
                if not retained_depth:
                    if len(stack) > 1:
                        stack[-2].remove(element)
                    element.clear()
                stack.pop()


def _child(element: ET.Element, tag: str) -> ET.Element | None:
    return element.find(f"{{*}}{tag}")


def _unescaped(text: str) -> str:
    """Excel writes a control character as `_x000D_`, and a literal `_x` as `_x005F_x`."""
    return _ESCAPED.sub(lambda match: chr(int(match[1], 16)), text)


def _rich_text(element: ET.Element) -> str:
    return _unescaped(
        "".join(
            text.text or ""
            for child in element
            for text in ([child] if _local(child.tag) == "t" else child.findall("{*}t"))
            if _local(child.tag) in {"t", "r"}
        )
    )


def _date_text(value: float, date1904: bool) -> str:
    day = math.floor(value)
    fraction = value - day
    # The serial's whole part still identifies the date when the time rounds up to midnight.
    seconds = min(round(fraction * 86_400), 86_399)
    if not date1904 and day == 60:
        text = "1900-02-29"
    else:
        epoch = date(1904, 1, 1) if date1904 else date(1899, 12, 31)
        text = (epoch + timedelta(days=day - int(not date1904 and day > 60))).isoformat()
    if fraction:
        hour, remainder = divmod(seconds, 3600)
        minute, second = divmod(remainder, 60)
        text += f" {hour:02}:{minute:02}:{second:02}"
    return text


def _format(code: str, format_id: int) -> _NumberFormat:
    is_date = format_id in _DATE_IDS
    if format_id >= 164:
        tokens = _FORMAT_LITERALS.sub(
            lambda match: match[0] if _ELAPSED.fullmatch(match[0]) else "", code.lower()
        )
        # "m" is a month beside a day or a year, or alone; in a time format it is minutes.
        is_date = _ELAPSED.search(tokens) is None and (
            any(c in tokens for c in "dy") or ("m" in tokens and not any(c in tokens for c in "hs"))
        )
    return _NumberFormat(code, is_date)


def _column(reference: str) -> int:
    match = _CELL_REF.fullmatch(reference)
    if not match:
        raise ValueError("Invalid cell reference")
    column = 0
    for letter in match[1]:
        column = column * 26 + ord(letter) - ord("A") + 1
    if column > _MAX_COLUMN:
        raise ValueError("Cell reference outside worksheet")
    return column - 1


def cell_reference(column: int, row: int) -> str:
    letters = ""
    while column >= 0:
        column, remainder = divmod(column, 26)
        letters = chr(ord("A") + remainder) + letters
        column -= 1
    return f"{letters}{row}"


class _Workbook:
    def __init__(self, archive: ZipFile, name: str) -> None:
        self.archive = archive
        self.name = name
        self.parts: set[str] = set()
        self.expanded_size = 0
        if _WORKBOOK not in archive.namelist():
            raise InputError(f"{name}: expected an Excel workbook. Check the file suffix.")
        self.sheets: dict[str, str] = {}
        self.date1904 = False
        self.recalculate = False
        self.related: dict[str, str] = {}
        relationships: dict[str, tuple[str, str]] = {}
        for element in self.elements(_RELATIONSHIPS, "Relationship"):
            if element.get("TargetMode") == "External":
                continue
            kind = element.attrib["Type"].rsplit("/", 1)[-1]
            target = element.attrib["Target"]
            part = posixpath.normpath(
                target.lstrip("/") if target.startswith("/") else posixpath.join("xl", target)
            )
            if kind in {"worksheet", "styles", "sharedStrings"}:
                relationships[element.attrib["Id"]] = (kind, part)
                if kind != "worksheet":
                    self.related[kind] = part
        for element in self.elements(_WORKBOOK, "workbookPr", "calcPr", "sheet"):
            if _local(element.tag) == "workbookPr":
                self.date1904 = element.get("date1904") in {"1", "true"}
                continue
            if _local(element.tag) == "calcPr":
                self.recalculate = element.get("fullCalcOnLoad") in {"1", "true"}
                continue
            if element.get("state") == "veryHidden":
                continue
            key = next((val for att, val in element.attrib.items() if _local(att) == "id"), "")
            relationship = relationships.get(key)
            if relationship is not None and relationship[0] == "worksheet":
                self.sheets[element.attrib["name"]] = relationship[1]

    def reserve(self, part: str) -> None:
        if part not in self.parts:
            self.expanded_size += self.archive.getinfo(part).file_size
            if self.expanded_size > _MAX_UNCOMPRESSED:
                raise InputError(
                    f"{self.name}: Excel parts in use exceed 1.5 GB uncompressed. "
                    "Split the workbook and re-export."
                )
            self.parts.add(part)

    def elements(self, part: str, *tags: str) -> Generator[ET.Element]:
        self.reserve(part)
        return _elements(self.archive, part, self.name, *tags)

    def shared_strings(self) -> list[str]:
        part = self.related.get("sharedStrings")
        if part is None:
            return []
        return [_rich_text(element) for element in self.elements(part, "si")]

    def formats(self) -> list[_NumberFormat]:
        part = self.related.get("styles")
        if part is None:
            return []
        custom: dict[int, str] = {}
        styles: list[int] = []
        for element in self.elements(part, "numFmt", "cellXfs"):
            if _local(element.tag) == "numFmt":
                custom[int(element.attrib["numFmtId"])] = element.attrib["formatCode"]
            else:
                styles.extend(int(xf.get("numFmtId", "0")) for xf in element.findall("{*}xf"))
        return [
            _format(custom.get(key, _BUILTIN_FORMATS.get(key, f"Built-in format {key}")), key)
            for key in styles
        ]


def _sheet_rows(book: _Workbook, sheet: str) -> Generator[tuple[int, ET.Element]]:
    row_number = 0
    with closing(book.elements(book.sheets[sheet], "row")) as elements:
        for element in elements:
            number = int(element.get("r", str(row_number + 1)))
            if not row_number < number <= _MAX_ROW:
                raise ValueError("Invalid worksheet row order")
            row_number = number
            yield number, element


def _has_data(book: _Workbook, sheet: str, header_row: int, strings: list[str]) -> bool:
    with closing(_sheet_rows(book, sheet)) as rows:
        for number, row in rows:
            if number <= header_row:
                continue
            for cell in row.findall("{*}c"):
                if _child(cell, "f") is not None or _child(cell, "v") is not None:
                    value = _child(cell, "v")
                    if value is None or not value.text:
                        if _child(cell, "f") is not None:
                            return True
                    elif cell.get("t") != "s" or strings[int(value.text)].strip():
                        return True
                inline = _child(cell, "is")
                if inline is not None and _rich_text(inline).strip():
                    return True
    return False


def _read_cell(
    cell: ET.Element, book: _Workbook, strings: list[str], formats: list[_NumberFormat]
) -> tuple[str | None, str | None, str | None]:
    kind = cell.get("t", "n")
    if kind == "inlineStr":
        inline = _child(cell, "is")
        if inline is not None:
            return _rich_text(inline) or None, None, None
    cached = _child(cell, "v")
    value = cached.text if cached is not None else None
    if value is None:
        formula = _child(cell, "f")
        # A cached text result can legitimately be an empty string.
        if formula is not None and (cached is None or kind != "str"):
            return None, None, "uncalculated"
        return None, None, None
    if kind == "s":
        index = int(value)
        if index < 0:
            raise ValueError("Invalid shared string index")
        return strings[index] or None, None, None
    if kind == "b":
        return {"0": "FALSE", "1": "TRUE"}[value], None, None
    if kind == "e":
        return value, None, "error"
    if kind != "n":
        return _unescaped(value), None, None
    index = int(cell.get("s", "0"))
    if index < 0:
        raise ValueError("Invalid number format index")
    style = formats[index] if formats else _NumberFormat("General")
    numeric = float(value)
    if style.is_date:
        return _date_text(numeric, book.date1904), None, None
    if not numeric.is_integer():
        return repr(numeric), style.code, None
    return str(int(numeric)), style.code, "long" if abs(numeric) >= 1e15 else None


def _issue(counts: Counter[int]) -> SheetIssue | None:
    return SheetIssue(counts.total(), len(counts), next(iter(counts))) if counts else None


def _read_sheet(book: _Workbook, sheet: str | None, header_row: int) -> SheetRows:
    sheets = tuple(book.sheets)
    if sheet is not None and sheet not in book.sheets:
        raise InputError(
            f"{book.name}: choose a sheet from {', '.join(sheets) or 'no worksheets'}."
        )
    if not sheets:
        raise InputError(f"{book.name}: Excel workbook has no worksheets. Add a policy sheet.")
    for part in (book.sheets[sheet],) if sheet is not None else book.sheets.values():
        book.reserve(part)
    for part in book.related.values():
        book.reserve(part)
    strings = book.shared_strings()
    if sheet is None:
        populated = (
            [name for name in sheets if _has_data(book, name, header_row, strings)]
            if len(sheets) > 1
            else []
        )
        if len(populated) > 1:
            raise InputError(
                f"{book.name}: more than one sheet has data ({', '.join(populated)}). Set sheet."
            )
        sheet = populated[0] if populated else sheets[0]

    formats = book.formats()
    rows: list[tuple[str | None, ...]] = []
    number_formats: dict[int, set[str]] = {}
    numeric_rows: dict[int, list[int]] = {}
    uncalculated: dict[int, Counter[int]] = {}
    issues: dict[str, Counter[int]] = {
        "error": Counter(),
        "long": Counter(),
    }
    for number, row in _sheet_rows(book, sheet):
        cells: list[str | None] = []
        column = -1
        meaningful = False
        for cell in row.findall("{*}c"):
            reference = cell.get("r")
            column = _column(reference) if reference else column + 1
            value, code, issue = _read_cell(cell, book, strings, formats)
            if book.recalculate and _child(cell, "f") is not None:
                issue = "uncalculated"
            if value is not None:
                cells.extend([None] * (column + 1 - len(cells)))
                cells[column] = value
            meaningful |= value is not None or issue is not None
            if number > header_row:
                if code is not None:
                    number_formats.setdefault(column, set()).add(code)
                    numeric_rows.setdefault(column, []).append(number - header_row)
                if issue == "uncalculated":
                    uncalculated.setdefault(column, Counter())[number] += 1
                elif issue is not None:
                    issues[issue][number] += 1
        if meaningful:
            rows.extend([()] * (number - len(rows) - 1))
            rows.append(tuple(cells))
    return SheetRows(
        sheet,
        sheets,
        rows,
        {column: tuple(sorted(codes)) for column, codes in number_formats.items()},
        numeric_rows,
        _issue(issues["error"]),
        {
            i: SheetIssue(rows.total(), len(rows), next(iter(rows)))
            for i, rows in uncalculated.items()
        },
        _issue(issues["long"]),
    )


_WORKBOOK_FAILURES = (
    BadZipFile,
    ET.ParseError,
    OSError,
    ValueError,
    KeyError,
    IndexError,
    OverflowError,
    NotImplementedError,
    RuntimeError,
)


def sheet_names(path: str | Path) -> tuple[str, ...]:
    """List visible and hidden worksheets in workbook order."""
    name = Path(path).name
    try:
        with ZipFile(path) as archive:
            return tuple(_Workbook(archive, name).sheets)
    except _WORKBOOK_FAILURES as exc:
        raise InputError(f"{name}: cannot read Excel workbook. Re-export as .xlsx or CSV.") from exc


def read_sheet(
    source: Path | BinaryIO | SpooledTemporaryFile[bytes],
    sheet: str | None = None,
    *,
    header_row: int = 1,
    name: str = "Excel",
) -> SheetRows:
    """Read the selected worksheet, or choose the only worksheet holding data."""
    if isinstance(source, Path):
        name = source.name
    try:
        with ZipFile(source) as archive:
            return _read_sheet(_Workbook(archive, name), sheet, header_row)
    except _WORKBOOK_FAILURES as exc:
        raise InputError(f"{name}: cannot read Excel workbook. Re-export as .xlsx or CSV.") from exc
