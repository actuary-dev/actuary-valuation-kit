"""What to read, and what the result must look like. A request never holds a secret."""

import json
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, StrictStr, ValidationError

from avk.runtime.errors import InputError

SCHEMA = "avk.snapshot-request/1"
_DEVICES = {"con", "prn", "aux", "nul", *(f"{d}{n}" for d in ("com", "lpt") for n in range(10))}

type Kind = Literal["text", "integer", "decimal", "number", "date", "timestamp", "boolean"]
type Limit = int | date | datetime


class _Strict(BaseModel):
    # A mistyped request may hold the address of the database: no message repeats a value.
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class Column(_Strict):
    type: Kind
    nullable: StrictBool = False
    scale: Annotated[StrictInt, Field(ge=0, le=18)] | None = None  # decimals after the point


class Watermark(_Strict):
    """Rows whose `column` is above `upto` stay out of the snapshot."""

    column: StrictStr
    upto: StrictInt | StrictStr


class TableRequest(_Strict):
    name: Annotated[StrictStr, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")]
    table: Annotated[StrictStr, Field(min_length=1)] | None = None
    select: Annotated[StrictStr, Field(min_length=1)] | None = None
    key: Annotated[tuple[StrictStr, ...], Field(min_length=1)]
    columns: Annotated[dict[StrictStr, Column], Field(min_length=1)]
    watermark: Watermark | None = None
    expected_rows: Annotated[StrictInt, Field(ge=0)] | None = None
    totals: dict[StrictStr, Decimal] = {}


class SnapshotRequest(_Strict):
    schema_: Annotated[Literal["avk.snapshot-request/1"], Field(alias="schema")]
    name: StrictStr = ""
    connection: Annotated[StrictStr, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]
    tables: Annotated[tuple[TableRequest, ...], Field(min_length=1)]


def as_date(value: object) -> date:
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        return date.fromisoformat(value)
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    raise ValueError("not a date like 2025-12-31")


def as_timestamp(value: object) -> datetime:
    found = value
    if isinstance(value, str) and re.search(r"[.,]\d{7}", value):
        raise ValueError("a timestamp finer than a microsecond; round it in the SELECT")
    if isinstance(value, str) and re.match(r"\d{4}-\d\d-\d\d[ T]\d\d:\d\d", value):
        found = datetime.fromisoformat(value)
    if not isinstance(found, datetime):
        raise ValueError("not a timestamp like 2025-12-31 23:59:59")
    if found.tzinfo is not None:
        raise ValueError("a timestamp with a time zone; convert it to one zone in the SELECT")
    return found


def limit_of(table: TableRequest) -> Limit | None:
    """The upper limit of the watermark in the type of its column."""
    if table.watermark is None:
        return None
    value, kind = table.watermark.upto, table.columns[table.watermark.column].type
    if kind == "integer" and isinstance(value, int):
        return value
    if kind == "date":
        return as_date(value)
    if kind == "timestamp":
        return as_timestamp(value)
    raise ValueError(f"not a limit for a column of type {kind}")


def _problem(table: TableRequest) -> str | None:
    """The first thing that contradicts itself in one table of the request."""
    columns = table.columns
    if table.name.lower() in _DEVICES:
        return "the name is reserved by Windows; choose another name"
    if (table.table is None) == (table.select is None):
        return "give either table or select"
    for role, names in (
        ("key", table.key),
        ("totals", tuple(table.totals)),
        ("watermark", (table.watermark.column,) if table.watermark else ()),
    ):
        for name in names:
            if name not in columns:
                return f"{role} names the column {name}, which is not in columns"
    for name in table.key:
        if columns[name].nullable:
            return f"the key column {name} cannot be nullable"
    for name, column in columns.items():
        if (column.type == "decimal") != (column.scale is not None):
            return f"column {name}: give scale for the type decimal, and for no other type"
    for name in table.totals:
        if columns[name].type not in ("decimal", "number"):
            return f"totals: the column {name} is not an amount (decimal or number)"
    try:
        limit_of(table)
    except ValueError as error:
        assert table.watermark is not None
        return f"the watermark of {table.watermark.column} is {error}"
    return None


def load_request(path: str | Path) -> tuple[SnapshotRequest, dict[str, object]]:
    """The checked request, and its content as written for the digest."""
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8-sig")
        content = json.loads(text)
        request = SnapshotRequest.model_validate(json.loads(text, parse_float=Decimal))
    except ValidationError as error:
        problems = [
            f"{'.'.join(str(part) for part in item['loc']) or 'the file'}: {item['msg']}"
            for item in error.errors(include_input=False, include_url=False, include_context=False)
        ]
        raise InputError(
            f"The snapshot request {path.name} is not valid. " + "; ".join(problems[:5])
        ) from None
    except (OSError, ValueError) as error:
        raise InputError(f"The snapshot request {path.name} cannot be read as JSON.") from error
    names = [table.name.lower() for table in request.tables]
    for table in request.tables:
        problem = _problem(table)
        if names.count(table.name.lower()) > 1:
            problem = "two tables have this name"
        if problem:
            raise InputError(f"Table {table.name}: {problem}.")
    return request, content
