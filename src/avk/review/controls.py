"""Control totals: what must agree between the source, the inputs read and the results."""

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

from avk.outputs.labels import column_label, product_label
from avk.review.figures import dictionary, table_total
from avk.review.finished import OPENING, PATH, POLICY, STEP, FinishedRun, Input
from avk.runs.operator.kinds import summable
from avk.runtime.errors import InputError

TIES = "ties"
FAILS = "does not tie"
UNKNOWN = "not available"
IMPORT_SCHEMA = "avk.import/1"

type Value = float | int | str | None


@dataclass(frozen=True)
class ControlTotal:
    """Two figures that must agree, and whether they do."""

    name: str
    expected: Value
    found: Value
    difference: float | None
    tolerance: float | None
    status: str
    note: str
    variable: str = ""  # the result column compared, for a total of one


def compared(
    name: str,
    expected: float | None,
    found: float | None,
    *,
    exact: bool,
    note: str,
    relative: float = 1e-6,
    variable: str = "",
) -> ControlTotal:
    """Counts must be equal. Projected values allow 1e-6 of their size, and 1e-5 near zero;
    sums of the same stored amounts are held to a smaller `relative` difference."""
    if expected is None or found is None:
        return ControlTotal(name, expected, found, None, None, UNKNOWN, note, variable)
    tolerance = 0.0 if exact else relative * max(abs(expected), abs(found)) + 1e-5
    difference = found - expected
    status = TIES if abs(difference) <= tolerance else FAILS
    return ControlTotal(name, expected, found, difference, tolerance, status, note, variable)


def same(name: str, expected: str | None, found: str | None, note: str) -> ControlTotal:
    if not expected or not found:
        return ControlTotal(name, expected, found, None, None, UNKNOWN, note)
    return ControlTotal(
        name, expected, found, None, None, TIES if expected == found else FAILS, note
    )


def _read(item: Input) -> pl.LazyFrame | None:
    """The policy file, only while it is still the one the run read."""
    if item.state != "same":
        return None
    if item.path.suffix.lower() == ".parquet":
        return pl.scan_parquet(item.path, glob=False)
    if item.path.suffix.lower() == ".csv":
        return pl.scan_csv(item.path, infer_schema=False, glob=False)
    return None


def _policy_file(run: FinishedRun, product: str) -> Input | None:
    info = run.products.get(product)
    name = info.policy_table if info else None
    return next((item for item in run.inputs if item.name == name), None)


def run_controls(run: FinishedRun) -> list[ControlTotal]:
    """The run against itself: policies read, valued and written; details against the book."""
    found = []
    for code in run.codes:
        valued = run.policies.get(code)
        item = _policy_file(run, code)
        frame = None if item is None else _read(item)
        rows = None if frame is None else int(frame.select(pl.len()).collect().item())
        note = "Rows of the policy file against the policies the run counted."
        if frame is None:
            note = "The policy file the run read is no longer here to count."
        found.append(
            compared(f"{product_label(code)}: policies read", rows, valued, exact=True, note=note)
        )
    meanings = dictionary(run, seriatim=True)
    books = {(table.product, table.case): table for table in run.named("aggregate")}
    for table in run.named("seriatim"):
        if PATH in table.columns or POLICY not in table.columns:
            continue
        label = f"{product_label(table.product or '')}, {table.case}"
        start = table.case == OPENING
        valued = None if start else run.policies.get(table.product or "")
        found.append(
            compared(
                f"{label}: policies written",
                valued,
                table.rows,
                exact=True,
                note="The run counts the policies at the end of the period only."
                if start
                else "Policies the run counted against rows of the policy-level table.",
            )
        )
        book, info = books.get((table.product, table.case)), run.products.get(table.product or "")
        if book is None or info is None or PATH in book.columns:
            continue
        for name in table.columns:
            kind = meanings.get((info.code, name), {}).get("Kind")
            if name not in book.columns or not summable(str(kind)):
                continue
            step = int(info.seriatim_steps.get(name, 0))
            total, _ = table_total(run, table, name, step)
            row = book.scan().filter(pl.col(STEP) == step).select(name).collect()
            value = float(row[name][0]) if row.height == 1 and row[name][0] is not None else None
            if value is not None and not math.isfinite(value):
                value = None
            found.append(
                compared(
                    f"{label}: {column_label(name)}",
                    total,
                    value,
                    exact=False,
                    note=f"Sum of the policy values against the book value, both at step {step}.",
                    variable=name,
                )
            )
    return found


def read_import_record(path: str | Path) -> dict[str, Any]:
    """The record the policy import wrote (`import.json`, or the folder that holds it)."""
    path = Path(path)
    path = path / "import.json" if path.is_dir() else path
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InputError(f"{path.name} cannot be read as an import record.") from error
    needed = ("product", "policy_table", "source", "rows", "totals", "output")
    if (
        not isinstance(record, dict)
        or record.get("schema") != IMPORT_SCHEMA
        or any(name not in record for name in needed)
    ):
        raise InputError(f"{path.name} is not an import record.")
    return record


def import_controls(run: FinishedRun, record: Mapping[str, Any]) -> list[ControlTotal]:
    """From the source system's file, through the import, to the policies the run valued."""
    code, rows = str(record["product"]), record["rows"]
    if code not in run.codes:
        raise InputError(
            f"The import holds {code} policies; the run values {', '.join(run.codes)}."
        )
    item = _policy_file(run, code)
    accounted = sum(int(rows[key]) for key in ("blank", "excluded", "rejected", "written"))
    found = [
        compared(
            "Import: rows of the source",
            int(rows["source"]),
            accounted,
            exact=True,
            note="Source rows against blank, left out, rejected and written rows together.",
        ),
        same(
            "Import: policy file valued",
            str(record["output"]["sha256"]),
            None if item is None else item.sha256,
            "SHA-256 of the imported policy file against the policy file the run read.",
        ),
        same(
            "Import: valuation date",
            record.get("valuation_date"),
            run.settings.get("Valuation_Date"),
            "The date the import was checked for against the date of the run.",
        ),
        compared(
            "Import: policies valued",
            int(rows["written"]),
            run.policies.get(code),
            exact=True,
            note="Rows the import wrote against the policies the run counted.",
        ),
    ]
    frame = None if item is None else _read(item)
    names = [] if frame is None else frame.collect_schema().names()
    for total in record["totals"]:
        field = str(total["field"])
        if field == "rows":
            continue
        parts = math.fsum(float(total[key]) for key in ("excluded", "rejected", "accepted"))
        found.append(
            compared(
                f"Import: {field} in the source",
                float(total["source"]),
                parts,
                exact=False,
                relative=1e-9,
                note=f"Source total against left out, rejected and accepted ({total['unit']}).",
            )
        )
        value = None
        if frame is not None and field in names:
            column = frame.select(pl.col(field).cast(pl.Float64, strict=False)).collect()[field]
            value = math.fsum(column.drop_nulls())
        found.append(
            compared(
                f"Import: {field} in the policy file",
                float(total["written"]),
                value,
                exact=False,
                relative=1e-9,
                note=f"Total the import recorded against the file read ({total['written_unit']}).",
            )
        )
    return found
