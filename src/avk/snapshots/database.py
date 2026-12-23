"""A connection that only reads, one view of the data, and values checked one by one."""

import math
import os
import re
import sqlite3
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import TracebackType
from typing import Any, Self
from urllib.parse import quote, unquote

import polars as pl

from avk.runtime.errors import InputError
from avk.snapshots.request import Column, TableRequest, as_date, as_timestamp, limit_of
from avk.snapshots.statement import one_select

_BATCH = 50_000
# The statements that open a reading transaction. Only SQLite is tested.
_OPENING = {
    "sqlite": ("PRAGMA query_only = ON", "BEGIN"),
    "mysql": (
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ",
        "START TRANSACTION WITH CONSISTENT SNAPSHOT, READ ONLY",
    ),
}
_READ_ONLY = {
    "sqlite": "The file was opened with mode=ro and PRAGMA query_only = ON.",
    "mysql": "START TRANSACTION ... READ ONLY was accepted.",
}
_ONE_VIEW = {
    "sqlite": "All tables were read in one transaction, which sees one state of the file.",
    "mysql": "START TRANSACTION WITH CONSISTENT SNAPSHOT was accepted. It covers InnoDB tables.",
}


@dataclass(frozen=True)
class WatermarkFound:
    highest: str | int | None
    left_out: int


@dataclass(frozen=True)
class Extract:
    rows: pl.DataFrame
    watermark: WatermarkFound | None


# Values -----------------------------------------------------------------------------------


def _text(value: object, column: Column) -> str:
    if not isinstance(value, str):
        raise ValueError("not text")
    return value


def _integer(value: object, column: Column) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise ValueError("not an integer")
    if not -(2**63) <= value < 2**63:
        raise ValueError("an integer beyond 64 bits")
    return value


def _decimal(value: object, column: Column) -> Decimal:
    if isinstance(value, float):
        raise ValueError("binary floating point, not an exact decimal; declare it as number")
    if isinstance(value, bool) or not isinstance(value, Decimal | int | str):
        raise ValueError("not a decimal")
    if isinstance(value, str) and not re.fullmatch(r"-?\d+(\.\d+)?", value):
        raise ValueError("not a decimal like 1234.50")
    scale = column.scale or 0
    try:
        found = Decimal(value)
        rounded = round(found, scale)
    except (InvalidOperation, ValueError, OverflowError):
        raise ValueError("not a decimal of up to 28 digits") from None
    if found != rounded:
        raise ValueError(f"a decimal with more than {scale} decimal(s)")
    return rounded


def _number(value: object, column: Column) -> float:
    if isinstance(value, Decimal):
        raise ValueError("an exact decimal; declare it as decimal")
    if not isinstance(value, float | int) or isinstance(value, bool) or not math.isfinite(value):
        raise ValueError("not a finite number")
    if float(value) != value:
        raise ValueError("an integer that a number cannot hold exactly; declare it as integer")
    return float(value)


def _boolean(value: object, column: Column) -> bool:
    if value not in (0, 1) or isinstance(value, float | Decimal):
        raise ValueError("not true or false (1 or 0)")
    return bool(value)


_READERS: dict[str, tuple[Callable[[Any, Column], Any], pl.DataType | type[pl.DataType]]] = {
    "text": (_text, pl.String),
    "integer": (_integer, pl.Int64),
    "number": (_number, pl.Float64),
    "date": (lambda value, column: as_date(value), pl.Date),
    "timestamp": (lambda value, column: as_timestamp(value), pl.Datetime("us")),
    "boolean": (_boolean, pl.Boolean),
}


class _Reader:
    """Turns the values of one column into its declared type and counts what does not fit."""

    def __init__(self, name: str, column: Column) -> None:
        self.name, self.column = name, column
        self.convert: Callable[[Any, Column], Any] = _decimal
        self.type: pl.DataType | type[pl.DataType] = pl.Decimal(38, column.scale or 0)
        if column.type != "decimal":
            self.convert, self.type = _READERS[column.type]
        self.empty = self.wrong = 0
        self.reason = ""

    def series(self, values: Sequence[Any]) -> pl.Series:
        found: list[Any] = []
        for value in values:
            if value is None:
                self.empty += 1
                found.append(None)
                continue
            try:
                found.append(self.convert(value, self.column))
            except ValueError as error:
                self.wrong += 1
                self.reason = self.reason or str(error)
                found.append(None)
        return pl.Series(self.name, found, dtype=self.type, strict=True)

    @property
    def problem(self) -> str | None:
        if self.wrong:
            return (
                f"column {self.name} must hold {self.column.type} values, but {self.wrong} "
                f"row(s) do not: {self.reason}"
            )
        if self.empty and not self.column.nullable:
            return f"column {self.name} has {self.empty} row(s) without a value"
        return None


def _shape(text: object) -> str:
    return re.sub(r"\d", "0", str(text))


# The connection ---------------------------------------------------------------------------


class Database:
    """The database whose address stands in the environment variable `connection`."""

    def __init__(self, connection: str) -> None:
        self.connection = connection
        self._secrets: list[str] = []
        self._engine: Any = None
        self._open: Any = None
        self.kind = ""

    def __enter__(self) -> Self:
        address = os.environ.get(self.connection)
        if not address:
            raise InputError(
                f"The environment variable {self.connection} is not set. Set it to the address "
                "of the database, for example sqlite:///C:/data/book.db."
            )
        try:
            from sqlalchemy import create_engine
            from sqlalchemy.engine import make_url
            from sqlalchemy.pool import NullPool
        except ImportError:
            raise InputError(
                'Database snapshots need the sql extra: pip install "actuary-valuation-kit[sql]".'
            ) from None
        self._secrets = [address]
        failed = f"The database that {self.connection} names cannot be opened"
        try:
            url = make_url(address)
            self.kind = url.get_backend_name()
            parts = [url.password, url.username, url.host, url.database, *url.query.values()]
            self._secrets += [str(part) for part in parts if part]
            options: dict[str, Any] = {"poolclass": NullPool, "hide_parameters": True}
            if self.kind == "sqlite":
                options["creator"] = _sqlite_reader(url.database)
                url = make_url("sqlite://")
            self._engine = create_engine(url, **options)
            self._open = self._engine.connect()
        except Exception as error:  # every driver has its own errors
            raise InputError(f"{failed}: {self._safe(error)}") from None
        try:
            for statement in _OPENING.get(self.kind, ()):
                self.run(statement)
        except InputError:
            self._close()
            raise
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self._close()

    def _close(self) -> None:
        if self._open is not None:
            self._open.close()
        if self._engine is not None:
            self._engine.dispose()

    @property
    def read_only(self) -> dict[str, Any]:
        how = _READ_ONLY.get(self.kind)
        return {
            "enforced": how is not None,
            "how": how or "Not enforced here. The rights of the account decide.",
        }

    @property
    def one_view(self) -> dict[str, Any]:
        how = _ONE_VIEW.get(self.kind)
        return {
            "held": how is not None,
            "how": how or "Not claimed: rows may have changed between two tables.",
        }

    def _safe(self, error: BaseException) -> str:
        """The first line of a driver's message, without any part of the address."""
        text = str(getattr(error, "orig", None) or error).strip().splitlines()
        shown = text[0] if text else type(error).__name__
        for secret in sorted(self._secrets, key=len, reverse=True):
            for form in {secret, quote(secret), unquote(secret), repr(secret)[1:-1]}:
                shown = shown.replace(form, "***")
        return shown.rstrip(".") + "."

    def run(self, statement: str, **values: Any) -> Any:
        from sqlalchemy import text

        try:
            return self._open.execute(text(statement), values)
        except Exception as error:  # every driver has its own errors
            raise InputError(f"The database refused a statement: {self._safe(error)}") from None

    def _named(self, name: str) -> str:
        quoted = self._engine.dialect.identifier_preparer.quote_identifier
        return ".".join(quoted(part) for part in name.split("."))

    def read(self, table: TableRequest) -> Extract:
        """The rows of one table within the watermark, each value in its declared type."""
        source = (
            one_select(table.select, table.name)
            if table.select is not None
            else f"SELECT * FROM {self._named(table.table or '')}"
        ).replace(":", r"\:")  # a colon is text here, never a parameter
        mark, limit = table.watermark, limit_of(table)
        if mark is None or limit is None:
            return Extract(self._rows(table, self.run(source)), None)
        column = self._engine.dialect.identifier_preparer.quote_identifier(mark.column)
        # SQLite stores dates as text and compares them as text: give it the text as written.
        bound = mark.upto if self.kind == "sqlite" else limit
        inside = f"FROM ({source}) AS avk_rows WHERE {column}"
        rows = self._rows(
            table,
            self.run(f"SELECT * {inside} <= :avk_upto", avk_upto=bound),
            _shape(mark.upto) if self.kind == "sqlite" else None,
        )
        empty = self.run(f"SELECT COUNT(*) {inside} IS NULL").scalar()
        if empty:
            raise InputError(
                f"Table {table.name}: the watermark {mark.column} has no value in {empty} row(s). "
                "They are neither inside nor outside the limit."
            )
        count, low, high = self.run(
            f"SELECT COUNT(*), MIN({column}), MAX({column}) {inside} > :avk_upto", avk_upto=bound
        ).one()
        highest = rows[mark.column].max()
        self._compared(table, limit, highest, [low, high] if count else [])
        shown = highest if isinstance(highest, int) or highest is None else str(highest)
        return Extract(rows, WatermarkFound(shown, int(count)))

    def _compared(
        self, table: TableRequest, limit: Any, highest: Any, outside: Iterable[Any]
    ) -> None:
        """The database's own comparison, held against the declared type of the watermark."""
        assert table.watermark is not None
        mark = table.watermark
        column = table.columns[mark.column]
        try:
            above = [_READERS[column.type][0](value, column) for value in outside]
        except ValueError as error:
            raise InputError(
                f"Table {table.name}: the watermark {mark.column} holds a value above the limit "
                f"that is {error}."
            ) from None
        if (highest is not None and highest > limit) or any(value <= limit for value in above):
            raise InputError(
                f"Table {table.name}: the database does not compare {mark.column} as a "
                f"{table.columns[mark.column].type}. Convert it in the SELECT."
            )

    def _batches(self, table: TableRequest, result: Any) -> Iterator[Any]:
        try:
            yield from result.partitions(_BATCH)
        except Exception as error:  # every driver has its own errors
            raise InputError(
                f"Table {table.name}: the rows cannot be read: {self._safe(error)}"
            ) from None

    def _rows(self, table: TableRequest, result: Any, shape: str | None = None) -> pl.DataFrame:
        names = list(result.keys())
        twice = sorted({name for name in names if names.count(name) > 1})
        missing = sorted(set(table.columns) - set(names))
        extra = sorted(set(names) - set(table.columns))
        problems = [
            f"{text}: {', '.join(found)}"
            for text, found in (
                ("the contract names columns that the database does not return", missing),
                ("the database returns columns that are not in the contract", extra),
                ("the database returns a column more than once", twice),
            )
            if found
        ]
        if problems:
            raise InputError(f"Table {table.name}: {'; '.join(problems)}.")
        readers = [_Reader(name, table.columns[name]) for name in names]
        parts, unlike = [], 0
        for batch in self._batches(table, result):
            columns = list(zip(*batch, strict=True))
            if shape is not None and table.watermark is not None:
                raw = columns[names.index(table.watermark.column)]
                unlike += sum(_shape(value) != shape for value in raw if isinstance(value, str))
            parts.append(pl.DataFrame([r.series(c) for r, c in zip(readers, columns, strict=True)]))
        problems = [problem for reader in readers if (problem := reader.problem)]
        if unlike and table.watermark is not None:
            problems.append(
                f"{unlike} row(s) of {table.watermark.column} are not written like the limit "
                f"{table.watermark.upto}, and this database compares them as text"
            )
        if problems:
            raise InputError(f"Table {table.name}: {'; '.join(problems[:5])}.")
        types = {reader.name: reader.type for reader in readers}
        rows = pl.concat(parts) if parts else pl.DataFrame(schema=types)
        return rows.select(list(table.columns))


def _sqlite_reader(name: str | None) -> Callable[[], sqlite3.Connection]:
    path = Path(name or "")
    if not path.is_file():
        raise InputError("there is no file with this name")
    address = f"{path.resolve().as_uri()}?mode=ro"
    return lambda: sqlite3.connect(address, uri=True, isolation_level=None)
