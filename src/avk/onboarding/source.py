"""The shapes shared by every onboarding step: a source table as read, and a finding.

A source table holds what the file says, before any meaning is given to it. CSV and Excel
cells stay text, so an identifier written as `000123` is never turned into a number. The
table remembers where each row came from: rejected rows, messages and control totals all
refer to the data row a person sees in the file.
"""

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal

import polars as pl

BLOCKER = "blocker"  # the import cannot be written
REVIEW = "review"  # the import can be written; a person must accept the point
INFO = "info"


@dataclass(frozen=True)
class Finding:
    """One observation about a source file, a mapping or an import.

    `message` states the rule, the place and the count. It never repeats a cell value or a
    policy number, so findings can be copied into an issue or a review pack.
    """

    rule: str  # a stable identifier such as "duplicate-header"
    severity: Literal["blocker", "review", "info"]
    message: str
    remedy: str = ""
    field: str | None = None  # a contract field or a source column label
    rows: int = 0  # affected data rows
    first_row: int | None = None  # the first affected data row, counted from 1

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SourceOptions:
    """How to read a file, when its own content does not decide."""

    sheet: str | None = None  # Excel only
    header_row: int = 1  # the file row holding the column names, counted from 1
    delimiter: str | None = None  # CSV only: "," ";" "\t" or "|"
    encoding: str | None = None  # CSV only: "utf-8", "utf-16" or "cp1252"


@dataclass(frozen=True)
class SourceTable:
    """A policy file as read: text cells (CSV, Excel) or typed columns (Parquet)."""

    path: Path
    format: Literal["csv", "parquet", "xlsx"]
    size: int  # bytes
    sha256: str
    options: SourceOptions  # with every default resolved to what was used
    headers: tuple[str, ...]  # header cells as written, in file order
    columns: tuple[str, ...]  # unique labels of the same columns, in the same order
    frame: pl.DataFrame  # one column per label; blank rows are left out
    row_numbers: pl.Series  # UInt32: the data row (from 1, after the header) of each frame row
    physical_rows: int  # data rows in the file, blank rows included
    blank_rows: int
    sheets: tuple[str, ...] = ()  # Excel: every sheet, in workbook order
    number_formats: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # Excel: the distinct number formats of a column's numeric cells, for example "00000000"
    findings: tuple[Finding, ...] = ()
    numeric_rows: dict[str, pl.Series] = field(default_factory=dict)

    def numeric_mask(self, column: str | None) -> pl.Series | None:
        if column is None or column not in self.numeric_rows:
            return None
        return self.row_numbers.is_in(self.numeric_rows[column].implode())

    @property
    def name(self) -> str:
        return self.path.name
