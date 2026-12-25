"""Read and inspect a policy extract before its columns are mapped."""

import codecs
import csv
import hashlib
import io
import re
import tempfile
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from itertools import islice
from pathlib import Path
from typing import Literal
from zipfile import BadZipFile, ZipFile, is_zipfile

import polars as pl
import pyarrow as pa  # type: ignore[import-untyped]
import pyarrow.parquet as pq  # type: ignore[import-untyped]

from avk.onboarding.source import Finding, SourceOptions, SourceTable
from avk.onboarding.xlsx import SheetIssue, SheetRows, cell_reference, read_sheet
from avk.runtime.errors import ConfigError, InputError

type _Format = Literal["csv", "parquet", "xlsx"]
_FORMATS: dict[str, _Format] = {
    ".csv": "csv",
    ".txt": "csv",
    ".xlsx": "xlsx",
    ".xlsm": "xlsx",
    ".parquet": "parquet",
    ".pq": "parquet",
}
_DELIMITERS = (",", ";", "\t", "|")
_OLE = bytes.fromhex("D0 CF 11 E0")
_DISPLAY_LITERALS = re.compile(r'"[^"]*"|\[[^\]]*\]|[\\_*].')
_END_OF_INTEGER_FORMAT = re.compile(r"[.eE/]")


def _no_data(path: Path) -> InputError:
    return InputError(
        f"{path.name}: no policies under the headings. Check the row "
        "that holds the headings, or export the file again."
    )


def _label(text: str) -> str:
    return " ".join(text.replace("\ufeff", "").split())


def _check_header(path: Path, first_row: int, preview: Sequence[Sequence[str | None]]) -> None:
    if preview and sum(bool(_label(text or "")) for text in preview[0]) == 1:
        for number, row in enumerate(preview[1:], first_row + 1):
            if sum(bool(_label(text or "")) for text in row) > 1:
                raise InputError(
                    f"{path.name}: file row {first_row} has one heading. "
                    f"Try file row {number} as the header. Set header_row to {number}."
                )


def _encoding(
    path: Path, payload: bytes, options: SourceOptions, findings: list[Finding]
) -> tuple[str, str]:
    encoding = options.encoding
    if payload.startswith(codecs.BOM_UTF8):
        encoding = "utf-8-sig"
    elif payload.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encoding = "utf-16"
    elif encoding is not None:
        try:
            encoding = codecs.lookup(encoding).name
        except LookupError as exc:
            raise ConfigError(f"{path.name}: unknown encoding. Set a text encoding.") from exc
    try:
        if encoding is None:
            try:
                return payload.decode("utf-8"), "utf-8"
            except UnicodeDecodeError:
                encoding = "cp1252"
                findings.append(
                    Finding(
                        "encoding-assumed",
                        "review",
                        f"{path.name}: the CSV is not UTF-8. Read using Windows-1252.",
                        "Confirm the encoding or specify it when reading the file.",
                    )
                )
        return payload.decode(encoding), encoding
    except (UnicodeError, LookupError) as exc:
        raise InputError(
            f"{path.name}: this is not readable text ({encoding}). Export it "
            "again as CSV UTF-8 or .xlsx, or set encoding."
        ) from exc


def _delimiter(stream: io.StringIO, path: Path, header_row: int) -> str:
    fits: list[str] = []
    evidence: list[str] = []
    single: list[str] = []
    broken = False  # a separator splits the records, but their quoting is faulty
    for delimiter in _DELIMITERS:
        stream.seek(0)
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        widths: set[int] = set()
        try:
            for record in islice(reader, header_row - 1, header_row + 19):
                if record:
                    widths.add(len(record))
        except csv.Error:
            broken |= any(width > 1 for width in widths)
            continue
        if widths == {1} or not widths:
            single.append(delimiter)
        if any(width > 1 for width in widths):
            evidence.append(delimiter)
            if len(widths) == 1:
                fits.append(delimiter)
    if len(fits) == 1:
        return fits[0]
    if not fits and len(evidence) == 1:
        # A single separator can still identify a file with a title or ragged rows.
        return evidence[0]
    if not evidence and broken:
        raise InputError(
            f"{path.name}: the CSV has an unfinished or misplaced quote near its first rows. "
            "Check the quoting and export the file again."
        )
    if not evidence and single:
        return single[0]
    raise InputError(
        f"{path.name}: it is not clear what separates the columns. Export it "
        "again with commas, or set delimiter."
    )


def _internal_columns(width: int) -> list[str]:
    return [f"column_{i + 1}" for i in range(width)]


def _row_finding(
    path: Path,
    findings: list[Finding],
    rule: str,
    severity: Literal["blocker", "review", "info"],
    description: str,
    mask: pl.Series,
    remedy: str = "",
) -> int:
    count = int(mask.sum())
    if count:
        first = int(mask.arg_max() or 0) + 1
        findings.append(
            Finding(
                rule,
                severity,
                f"{path.name}: {count} {description}, first at data row {first}.",
                remedy,
                rows=count,
                first_row=first,
            )
        )
    return count


def _csv_body(body: str, width: int, delimiter: str, count: int) -> pl.DataFrame:
    columns = _internal_columns(width)
    schema = dict.fromkeys(columns, pl.String())
    # Polars uses LF record boundaries. A bare CR can be significant inside a quoted cell.
    if not body.startswith("\ufeff") and not re.search(r"\r(?!\n)", body):
        try:
            frame = pl.read_csv(
                body.encode("utf-8"),
                has_header=False,
                separator=delimiter,
                schema=schema,
                n_rows=count,
            )
            if frame.height == count:
                return frame.with_columns(pl.when(pl.all() != "").then(pl.all()).otherwise(None))
        except pl.exceptions.PolarsError:
            pass
    return _csv_module_body(body, delimiter, count, schema)


def _csv_module_body(
    body: str, delimiter: str, count: int, schema: dict[str, pl.String]
) -> pl.DataFrame:
    reader = csv.reader(io.StringIO(body, newline=""), delimiter=delimiter, strict=True)
    values = islice(reader, count)
    width = len(schema)
    return pl.DataFrame(
        (tuple(record) + (None,) * (width - len(record)) for record in values),
        schema=schema,
        orient="row",
    ).with_columns(pl.when(pl.all() != "").then(pl.all()).otherwise(None))


def _read_csv(
    path: Path, payload: bytes, options: SourceOptions, findings: list[Finding]
) -> tuple[tuple[str, ...], pl.DataFrame, SourceOptions]:
    if not payload:
        raise _no_data(path)
    if payload.startswith(_OLE):
        raise InputError(f"{path.name}: expected CSV text. Save the Excel file as .xlsx or CSV.")
    if payload.startswith(b"PAR1") and payload.endswith(b"PAR1"):
        raise InputError(f"{path.name}: the file is Parquet. Use a .parquet or .pq suffix.")
    if is_zipfile(io.BytesIO(payload)):
        with ZipFile(io.BytesIO(payload)) as archive:
            if "xl/workbook.xml" in archive.namelist():
                raise InputError(f"{path.name}: the file is Excel. Use a .xlsx or .xlsm suffix.")
        raise InputError(f"{path.name}: expected CSV text. Extract the CSV from the ZIP file.")
    content, encoding = _encoding(path, payload, options, findings)
    stream = io.StringIO(content, newline="")
    delimiter = options.delimiter or _delimiter(stream, path, options.header_row)
    stream.seek(0)
    reader = csv.reader(stream, delimiter=delimiter, strict=True)
    try:
        header = next(islice(reader, options.header_row - 1, options.header_row), None)
        if header is None:
            raise _no_data(path)
        body_start = stream.tell()
        preview = [header, *islice(reader, max(0, 20 - options.header_row))]
        if options.header_row <= 20:
            _check_header(path, options.header_row, preview)
        stream.seek(body_start)
        reader = csv.reader(stream, delimiter=delimiter, strict=True)
        widths = pl.Series("width", map(len, reader), dtype=pl.UInt32)
    except csv.Error as exc:
        raise InputError(
            f"{path.name}: cannot parse CSV near line {reader.line_num}. "
            "Check the quoting and delimiter."
        ) from exc
    nonempty_records = widths.ne(0).arg_true()
    if nonempty_records.is_empty():
        raise _no_data(path)
    count = int(nonempty_records[-1]) + 1
    widths = widths.head(count)
    long = widths.gt(len(header))
    if long.any():
        first = int(long.arg_max() or 0) + 1
        raise InputError(
            f"{path.name}: ragged-rows. {int(long.sum())} rows have more cells than "
            f"there are headings, first at "
            f"data row {first}. Check the delimiter and make each row match the header."
        )
    _row_finding(
        path,
        findings,
        "short-rows",
        "blocker",
        "rows have fewer cells than the header",
        (widths > 0) & (widths < len(header)),
        "Check for missing delimiters or shifted cells.",
    )
    if delimiter in {";", "\t"}:
        label = "a tab" if delimiter == "\t" else "a semicolon"
        findings.append(
            Finding("delimiter", "info", f"{path.name}: the CSV uses {label} delimiter.")
        )
    frame = _csv_body(content[body_start:], len(header), delimiter, count)
    return tuple(header), frame, replace(options, delimiter=delimiter, encoding=encoding)


@contextmanager
def _snapshot(path: Path) -> Iterator[tuple[tempfile.SpooledTemporaryFile[bytes], int, str]]:
    digest = hashlib.sha256()
    size = 0
    # A private snapshot binds the parse to the digest even when the source is edited in place.
    with path.open("rb") as source, tempfile.SpooledTemporaryFile(max_size=8 * 1024**2) as snapshot:
        while chunk := source.read(1024**2):
            snapshot.write(chunk)
            digest.update(chunk)
            size += len(chunk)
        snapshot.seek(0)
        yield snapshot, size, digest.hexdigest()


def _read_parquet(
    path: Path, snapshot: tempfile.SpooledTemporaryFile[bytes]
) -> tuple[tuple[str, ...], pl.DataFrame]:
    if snapshot.read(4) != b"PAR1":
        raise InputError(f"{path.name}: expected a Parquet file. Check the file suffix.")
    snapshot.seek(-4, io.SEEK_END)
    if snapshot.read(4) != b"PAR1":
        raise InputError(f"{path.name}: Parquet footer is missing. Re-export the file.")
    snapshot.seek(0)
    with pq.ParquetFile(snapshot) as parquet:
        schema = parquet.schema_arrow
        headers = tuple(schema.names)
        if len(set(headers)) != len(headers):
            raise InputError(f"{path.name}: Parquet has duplicate column names. Rename them.")
        for column, field in enumerate(schema, 1):
            dtype = field.type
            while isinstance(dtype, pa.BaseExtensionType) or pa.types.is_dictionary(dtype):
                dtype = (
                    dtype.storage_type
                    if isinstance(dtype, pa.BaseExtensionType)
                    else (dtype.value_type)
                )
            if pa.types.is_nested(dtype):
                kind = "nested"
            elif (
                pa.types.is_binary(dtype)
                or pa.types.is_large_binary(dtype)
                or pa.types.is_fixed_size_binary(dtype)
                or pa.types.is_binary_view(dtype)
            ):
                kind = "binary"
            else:
                continue
            raise InputError(
                f"{path.name}: Parquet column {column} has a {kind} type. "
                "Export a flat table with text or scalar columns."
            )
        frame = pl.from_arrow(parquet.read())
    assert isinstance(frame, pl.DataFrame)
    frame.columns = _internal_columns(frame.width)
    return headers, frame


def _excel_issue(
    path: Path, issue: SheetIssue | None, header_row: int, rule: str, description: str, remedy: str
) -> list[Finding]:
    if issue is None:
        return []
    first = issue.first_row - header_row
    return [
        Finding(
            rule,
            "blocker",
            f"{path.name}: {issue.cells} {description} across {issue.rows} rows, "
            f"first at data row {first}.",
            remedy,
            rows=issue.rows,
            first_row=first,
        )
    ]


def _read_xlsx(
    path: Path,
    snapshot: tempfile.SpooledTemporaryFile[bytes],
    options: SourceOptions,
    findings: list[Finding],
) -> tuple[tuple[str, ...], pl.DataFrame, SheetRows]:
    if snapshot.read(4) == _OLE:
        raise InputError(
            f"{path.name}: this Excel workbook may be password-protected. "
            "Open it in Excel and save an unprotected .xlsx or CSV copy."
        )
    snapshot.seek(0)
    sheet = read_sheet(snapshot, options.sheet, header_row=options.header_row, name=path.name)
    top = options.header_row - 1
    if len(sheet.rows) <= options.header_row:
        raise _no_data(path)
    if top < 20:
        _check_header(path, options.header_row, sheet.rows[top:20])
    body = sheet.rows[options.header_row :]
    width = max(map(len, sheet.rows[top:]))
    headers = tuple(text or "" for text in sheet.rows[top]) + ("",) * (width - len(sheet.rows[top]))
    frame = pl.DataFrame(
        (row + (None,) * (width - len(row)) for row in body),
        schema=dict.fromkeys(_internal_columns(width), pl.String()),
        orient="row",
    )
    findings.extend(
        _excel_issue(
            path,
            sheet.errors,
            options.header_row,
            "excel-error",
            "Excel error cells",
            "Correct the Excel errors and save the workbook again.",
        )
    )
    if sheet.long_numbers is not None:
        first = sheet.long_numbers.first_row - options.header_row
        findings.append(
            Finding(
                "long-number",
                "review",
                f"{path.name}: {sheet.long_numbers.cells} numbers have more than 15 digits across "
                f"{sheet.long_numbers.rows} rows, first at data row {first}. Excel keeps 15 "
                "digits, so the last digits may already be lost.",
                "Export long policy numbers as text from the source system.",
                rows=sheet.long_numbers.rows,
                first_row=first,
            )
        )
    return headers, frame, sheet


def _blank(column: str, dtype: pl.DataType) -> pl.Expr:
    expr = pl.col(column)
    if dtype in (pl.String, pl.Categorical, pl.Enum):
        return expr.cast(pl.String).str.strip_chars().eq("").fill_null(True)
    return expr.is_null()


def _labels(
    path: Path, cleaned: tuple[str, ...], has_data: tuple[bool, ...], findings: list[Finding]
) -> tuple[str, ...]:
    counts = Counter(cleaned)
    reserved = set(cleaned)
    for value, count in counts.items():
        if value and count > 1:
            positions = ", ".join(
                str(i) for i, heading in enumerate(cleaned, 1) if heading == value
            )
            findings.append(
                Finding(
                    "duplicate-header",
                    "review",
                    f"{path.name}: the same header appears in columns {positions}.",
                    "Check which column to use when mapping the extract.",
                )
            )
    labels: list[str] = []
    for index, name in enumerate(cleaned, 1):
        if name and counts[name] == 1:
            labels.append(name)
            continue
        base = f"{name} (column {index})" if name else f"(column {index})"
        label = base
        suffix = 2
        while label in reserved:
            label = f"{base} [{suffix}]"
            suffix += 1
        reserved.add(label)
        labels.append(label)
        if not name and has_data[index - 1]:
            findings.append(
                Finding(
                    "missing-header",
                    "review",
                    f"{path.name}: column {index} has data and no header.",
                    "Name the column in the source or check it when mapping.",
                    field=label,
                )
            )
    return tuple(labels)


def _shows_leading_zeros(code: str) -> bool:
    sections = _DISPLAY_LITERALS.sub("", code).split(";")
    return any(
        _END_OF_INTEGER_FORMAT.split(section, maxsplit=1)[0].count("0") > 1
        for section in sections[:2]
    )


def _finish(
    path: Path,
    source_format: _Format,
    size: int,
    digest: str,
    options: SourceOptions,
    headers: tuple[str, ...],
    frame: pl.DataFrame,
    sheet: SheetRows | None,
    findings: list[Finding],
) -> SourceTable:
    if not frame.height:
        raise _no_data(path)
    if options.header_row > 1:
        findings.append(
            Finding(
                "rows-above-header",
                "info",
                f"{path.name}: ignored {options.header_row - 1} rows above the header.",
            )
        )
    physical_rows = frame.height
    blank = [_blank(name, dtype) for name, dtype in frame.schema.items()]
    has_data = frame.select(
        *(expr.not_().any().alias(name) for expr, name in zip(blank, frame.columns, strict=True))
    ).row(0)
    cleaned = tuple(map(_label, headers))
    width = max(
        (
            i
            for i, (name, data) in enumerate(zip(cleaned, has_data, strict=True), 1)
            if name or data
        ),
        default=0,
    )
    labels = _labels(path, cleaned[:width], has_data[:width], findings)
    blank_mask = frame.select(pl.all_horizontal(blank)).to_series()
    count = _row_finding(path, findings, "blank-rows", "info", "blank row(s)", blank_mask)
    if source_format != "parquet" and width:
        same_as_header = [
            pl.col(name)
            .str.replace_all("\ufeff", "")
            .str.strip_chars()
            .str.replace_all(r"\s+", " ")
            .fill_null("")
            .eq(header)
            for name, header in zip(frame.columns, cleaned, strict=True)
        ]
        repeated = frame.select(pl.all_horizontal(same_as_header)).to_series() & ~blank_mask
        _row_finding(
            path,
            findings,
            "repeated-header",
            "blocker",
            "rows repeat the header",
            repeated,
            "Remove repeated header rows from the extract.",
        )
    row_numbers = pl.int_range(1, physical_rows + 1, dtype=pl.UInt32, eager=True)
    row_numbers = row_numbers.filter(~blank_mask)
    frame = frame.filter(~blank_mask).select(frame.columns[:width])
    frame.columns = list(labels)
    formats = sheet.number_formats if sheet else {}
    number_formats = {labels[i]: codes for i, codes in formats.items() if i < width}
    numeric_rows = (
        {
            labels[i]: pl.Series(rows, dtype=pl.UInt32)
            for i, rows in sheet.numeric_rows.items()
            if i < width
        }
        if sheet
        else {}
    )
    if sheet:
        for col, issue in sheet.uncalculated.items():
            if col >= width:
                continue
            first = issue.first_row - options.header_row
            findings.append(
                Finding(
                    "uncalculated-formula",
                    "blocker",
                    f"{path.name}, sheet {sheet.name}, column {labels[col]} has {issue.cells} "
                    f"formula cell(s) that need recalculation. The first is "
                    f"{cell_reference(col, issue.first_row)} at data row {first}.",
                    "Open the workbook in Excel, save it, and import again.",
                    field=labels[col],
                    rows=issue.rows,
                    first_row=first,
                )
            )
    for label, codes in number_formats.items():
        if any(_shows_leading_zeros(code) for code in codes):
            findings.append(
                Finding(
                    "zero-padded-format",
                    "review",
                    f"{path.name}: the display format for {label} shows leading zeros "
                    "the stored number does not hold.",
                    "Check the intended width or export the column as text.",
                    field=label,
                )
            )
    return SourceTable(
        path,
        source_format,
        size,
        digest,
        options,
        headers[:width],
        labels,
        frame,
        row_numbers,
        physical_rows,
        count,
        sheet.sheets if sheet else (),
        number_formats,
        tuple(findings),
        numeric_rows,
    )


def read_source(path: str | Path, options: SourceOptions = SourceOptions()) -> SourceTable:  # noqa: B008
    """Read the source without interpreting policy fields, and report structural findings."""
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix in {".xls", ".xlsb"}:
        raise InputError(f"{path.name}: this Excel format cannot be read. Save it as .xlsx or CSV.")
    source_format = _FORMATS.get(suffix)
    if source_format is None:
        raise InputError(
            f"{path.name}: this kind of file cannot be read. Save it as CSV, Excel or Parquet."
        )
    if not isinstance(options.header_row, int) or options.header_row < 1:
        raise ConfigError(f"{path.name}: header_row must be a positive whole number.")
    if options.delimiter is not None and options.delimiter not in _DELIMITERS:
        raise ConfigError(f"{path.name}: choose a comma, semicolon, tab or pipe delimiter.")
    if source_format == "parquet" and options.header_row != 1:
        raise ConfigError(f"{path.name}: Parquet uses schema names. Leave header_row at 1.")

    findings: list[Finding] = []
    sheet: SheetRows | None = None
    try:
        if source_format == "csv":
            payload = path.read_bytes()
            size, digest = len(payload), hashlib.sha256(payload).hexdigest()
            headers, frame, options = _read_csv(path, payload, options, findings)
        else:
            with _snapshot(path) as (snapshot, size, digest):
                if source_format == "parquet":
                    headers, frame = _read_parquet(path, snapshot)
                else:
                    headers, frame, sheet = _read_xlsx(path, snapshot, options, findings)
                    options = replace(options, sheet=sheet.name)
        return _finish(path, source_format, size, digest, options, headers, frame, sheet, findings)
    except (OSError, BadZipFile, pl.exceptions.PolarsError, pa.ArrowException) as exc:
        raise InputError(
            f"{path.name}: cannot read the {source_format} file. Check the extract."
        ) from exc
