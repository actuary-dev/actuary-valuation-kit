"""Read a run's output folder for the studio: file list, pages of tables and headline
figures. Reading never changes the outputs."""

import math
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import polars as pl

RECORDS = ("run_record.json", "run_status.json", "main.log", "error.log")


def classify(relative: str, codes: Iterable[str]) -> dict[str, Any]:
    """The role, product and case of an output file, from its name."""
    path = Path(relative)
    name = path.name
    stem = path.stem
    info: dict[str, Any] = {"kind": "table", "product": None, "case": None}
    if name in RECORDS or path.suffix in (".log", ".json"):
        info["kind"] = "record"
        return info
    for code in sorted(codes, key=len, reverse=True):
        if stem.startswith(code + "_"):
            info["product"] = code
            rest = stem[len(code) + 1 :]
            for suffix, kind in (
                ("_aggregate_output", "aggregate"),
                ("_seriatim_output", "seriatim"),
                ("_policy_month_output", "policy_month"),
                ("_IFRS17_group_output", "ifrs17_group"),
                ("_IFRS17_policy_output", "ifrs17_policy"),
            ):
                if rest.endswith(suffix) or rest == suffix[1:]:
                    info["kind"] = kind
                    case = rest[: -len(suffix)] if rest.endswith(suffix) else ""
                    info["case"] = case or None
                    break
            break
    if stem == "cases_impact":
        info["kind"] = "impact"
    elif stem == "IFRS17_rollforward":
        info["kind"] = "rollforward"
    if len(path.parts) > 1:
        info["section"] = path.parts[0]
    return info


def list_outputs(folder: Path, codes: Iterable[str]) -> list[dict[str, Any]]:
    if not folder.is_dir():
        return []
    codes = tuple(codes)
    found = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.suffix == ".tmp":
            continue
        relative = path.relative_to(folder).as_posix()
        found.append({"path": relative, "size": path.stat().st_size, **classify(relative, codes)})
    order = {
        "impact": 0,
        "aggregate": 1,
        "seriatim": 2,
        "ifrs17_group": 3,
        "ifrs17_policy": 4,
        "rollforward": 5,
        "table": 6,
        "policy_month": 7,
        "record": 8,
    }
    found.sort(key=lambda item: (order.get(item["kind"], 9), item["path"].count("/"), item["path"]))
    return found


def safe_file(folder: Path, relative: str) -> Path:
    folder = folder.resolve()
    path = (folder / relative).resolve()
    if folder not in path.parents or not path.is_file():
        raise FileNotFoundError(relative)
    return path


def _scan(path: Path) -> pl.LazyFrame:
    if path.suffix == ".parquet":
        return pl.scan_parquet(path)
    return pl.scan_csv(path, infer_schema_length=None)


def _clean(value: Any) -> Any:
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def rows_of(frame: pl.DataFrame) -> list[list[Any]]:
    return [[_clean(value) for value in row] for row in frame.iter_rows()]


def dtype_name(dtype: pl.DataType) -> str:
    if dtype.is_integer():
        return "int"
    if dtype.is_float():
        return "float"
    if dtype == pl.Boolean:
        return "bool"
    return "text"


def page(
    frame: pl.DataFrame | pl.LazyFrame,
    *,
    offset: int = 0,
    limit: int = 500,
    columns: Sequence[str] | None = None,
    search: str = "",
    sort: str | None = None,
    descending: bool = False,
    filters: Sequence[tuple[str, str]] = (),
) -> dict[str, Any]:
    """One page of a table, optionally searched (any text column contains the words),
    filtered (`column`, `value` pairs, exact text) and sorted."""
    lazy = frame.lazy()
    schema = lazy.collect_schema()
    names = list(schema.names())
    if search:
        text_columns = [name for name in names if dtype_name(schema[name]) == "text"] or names
        for word in search.lower().split():
            lazy = lazy.filter(
                pl.any_horizontal(
                    pl.col(name).cast(pl.String).str.to_lowercase().str.contains(word, literal=True)
                    for name in text_columns
                )
            )
    for column, value in filters:
        if column in names:
            lazy = lazy.filter(pl.col(column).cast(pl.String) == value)
    if sort and sort in names:
        lazy = lazy.sort(sort, descending=descending, nulls_last=True)
    total = lazy.select(pl.len()).collect().item()
    wanted = [name for name in (columns or names) if name in names]
    chunk = lazy.select(wanted).slice(offset, limit).collect()
    return {
        "columns": wanted,
        "all_columns": names,
        "dtypes": {name: dtype_name(schema[name]) for name in wanted},
        "total": total,
        "offset": offset,
        "rows": rows_of(chunk),
    }


def read_output(path: Path, **options: Any) -> dict[str, Any]:
    return page(_scan(path), **options)


def column_values(path: Path, columns: Sequence[str]) -> dict[str, Any]:
    """Whole columns of a (small) table, for charts."""
    lazy = _scan(path)
    names = lazy.collect_schema().names()
    wanted = [name for name in columns if name in names]
    frame = lazy.select(wanted).collect()
    return {name: [_clean(value) for value in frame[name].to_list()] for name in wanted}


CAPITAL_METRICS = (
    "total_capital",
    "diversified_capital",
    "operational_risk",
    "cost_of_capital",
    "pv_cost_of_capital",
)
"""Headline measures of a stress-capital aggregate, which has no product reporting columns."""


def headline(
    folder: Path, files: Sequence[dict[str, Any]], products: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    """Each aggregate file's headline measures at the product's reporting step."""
    result = []
    for item in files:
        if item["kind"] != "aggregate" or item["product"] not in products:
            continue
        info = products[item["product"]]
        path = folder / item["path"]
        try:
            lazy = _scan(path)
            names = lazy.collect_schema().names()
            step = info.get("headline_step", 1)
            metrics = [m for m in info.get("headline_metrics", ()) if m in names]
            metrics = metrics or [m for m in CAPITAL_METRICS if m in names]
            if not metrics or "Projection_Step" not in names:
                continue
            keys = [name for name in ("Scenario",) if name in names]
            frame = (
                lazy.filter(pl.col("Projection_Step") == step).select([*keys, *metrics]).collect()
            )
        except (OSError, pl.exceptions.PolarsError):
            continue
        if frame.height == 0:
            continue
        values = {
            metric: _clean(float(frame[metric].mean()))
            if frame[metric].dtype.is_numeric()
            else None
            for metric in metrics
        }
        result.append(
            {
                "file": item["path"],
                "product": item["product"],
                "case": item.get("case") or "Base",
                "step": step,
                "scenarios": frame.height,
                "values": values,
            }
        )
    return result
