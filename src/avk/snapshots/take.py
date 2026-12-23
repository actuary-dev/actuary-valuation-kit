"""Take a snapshot: read, check, write once."""

import math
import shutil
from dataclasses import dataclass
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp
from typing import Any

import polars as pl

from avk.runtime.errors import InputError
from avk.runtime.progress import replace_file
from avk.snapshots.database import Database, Extract
from avk.snapshots.receipt import RECEIPT, SCHEMA, as_json, digest_of, file_digest, now, sealed
from avk.snapshots.request import TableRequest, load_request

AGREES, NOT_GIVEN = "agrees", "not given"


@dataclass(frozen=True)
class Snapshot:
    """A finished snapshot: where it is, what identifies it and what the receipt says."""

    folder: Path
    receipt_sha256: str  # changes with the time of the snapshot
    content_sha256: str  # the same for the same request and the same files
    receipt: dict[str, Any]


def _checked_keys(table: TableRequest, rows: pl.DataFrame) -> pl.DataFrame:
    """The rows in key order. Each needs a key of its own."""
    texts = [name for name in table.key if rows.schema[name] == pl.String]
    if texts:
        blank = rows.filter(
            pl.any_horizontal(pl.col(name).str.strip_chars() == "" for name in texts)
        )
        if blank.height:
            raise InputError(f"Table {table.name}: {blank.height} row(s) without a key.")
    shared = int(rows.select(pl.struct(table.key).is_duplicated().sum()).item())
    if shared:
        raise InputError(
            f"Table {table.name}: {shared} row(s) share a key ({', '.join(table.key)}). "
            "The key must name one row."
        )
    return rows.sort(table.key)


def _control(
    name: str, expected: int | Decimal | None, found: int | Decimal | float, exact: bool
) -> dict[str, Any]:
    if expected is None:
        result = NOT_GIVEN
    elif exact:
        result = AGREES if expected == found else "differs"
    else:  # sums of binary floating point: allow what adding up can lose
        size = max(abs(float(expected)), abs(float(found)))
        close = abs(float(expected) - float(found)) <= 1e-9 * size + 1e-5
        result = AGREES if close else "differs"
    count = isinstance(found, int)
    return {
        "name": name,
        "expected": expected if expected is None or count else str(expected),
        "found": found if count else str(found),
        "exact": exact,
        "result": result,
    }


def _controls(table: TableRequest, rows: pl.DataFrame) -> list[dict[str, Any]]:
    """The row count and the total of every amount, each with what was expected of it."""
    found = [_control("rows", table.expected_rows, rows.height, True)]
    for name, column in table.columns.items():
        expected = table.totals.get(name)
        if column.type == "decimal":
            total = rows[name].sum() if rows.height else Decimal(0)
            found.append(_control(name, expected, total, True))
        elif column.type == "number":
            found.append(_control(name, expected, math.fsum(rows[name].drop_nulls()), False))
    differing = [item for item in found if item["result"] == "differs"]
    if differing:
        raise InputError(
            f"Table {table.name}: "
            + "; ".join(
                f"{item['name']}: expected {item['expected']}, found {item['found']}"
                for item in differing[:5]
            )
            + "."
        )
    return found


def _write(folder: Path, table: TableRequest, extract: Extract) -> dict[str, Any]:
    rows = _checked_keys(table, extract.rows)
    controls = _controls(table, rows)
    path = folder / f"{table.name}.parquet"
    # Fixed settings: the same rows give the same bytes with the same version of the package.
    rows.write_parquet(
        path, compression="zstd", compression_level=3, statistics=True, row_group_size=100_000
    )
    mark = extract.watermark
    return {
        "name": table.name,
        "file": path.name,
        "sha256": file_digest(path),
        "bytes": path.stat().st_size,
        "rows": rows.height,
        "key": list(table.key),
        "columns": [
            {
                "name": name,
                **column.model_dump(exclude_none=True),
                "without_value": rows[name].null_count(),
            }
            for name, column in table.columns.items()
        ],
        "watermark": None
        if table.watermark is None or mark is None
        else {
            "column": table.watermark.column,
            "upto": table.watermark.upto,
            "highest": mark.highest,
            "left_out": mark.left_out,
        },
        "controls": controls,
    }


def take_snapshot(request: str | Path, out: str | Path) -> Snapshot:
    """Read the tables of `request` and write them with a receipt to the new folder `out`.

    The database is only read. Anything that breaks the contract of a table stops the
    snapshot, and then no folder is written.
    """
    wanted, content = load_request(request)
    out = Path(out).resolve()
    if out.exists():
        raise InputError(f"{out.name} already exists. Choose a new folder for the snapshot.")
    begun = now()
    out.parent.mkdir(parents=True, exist_ok=True)
    partial = Path(mkdtemp(prefix=".avk-snapshot-", dir=out.parent))
    try:
        with Database(wanted.connection) as database:
            tables = [_write(partial, table, database.read(table)) for table in wanted.tables]
            how = {"read_only": database.read_only, "one_view": database.one_view}
            kind = database.kind
        request_sha256 = digest_of(content)
        receipt = sealed(
            {
                "schema": SCHEMA,
                "name": wanted.name,
                "request_sha256": request_sha256,
                "content_sha256": digest_of(
                    [request_sha256, *((item["file"], item["sha256"]) for item in tables)]
                ),
                "package_version": version("actuary-valuation-kit"),
                "taken_at": begun,
                "finished_at": now(),
                "database": {"kind": kind, "connection": wanted.connection},
                **how,
                "tables": tables,
            }
        )
        (partial / RECEIPT).write_text(as_json(receipt), encoding="utf-8", newline="\n")
        if out.exists():
            raise InputError(f"{out.name} was made by someone else in the meantime.")
        replace_file(partial, out)
    finally:
        shutil.rmtree(partial, ignore_errors=True)
    return Snapshot(out, receipt["receipt_sha256"], receipt["content_sha256"], receipt)
