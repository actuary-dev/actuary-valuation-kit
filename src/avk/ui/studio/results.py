"""Read a run's output folder for the studio: file list, pages of tables and headline
figures. Reading never changes the outputs."""

import io
import math
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from types import MappingProxyType
from typing import Any

import polars as pl

from avk.api import column_label, product_label, run_type_label, with_column_names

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
                ("_IFRS17_group_output", "ifrs17_group"),
                ("_IFRS17_policy_output", "ifrs17_policy"),
                ("_output", "policy_month"),  # last: the others end with it too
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


# These labels are identifiers even when every row happens to contain digits.
_TEXT_KEYS = {
    "Policy Number",
    "Policy ID",
    "Policy_Number",
    "Scenario",
    "portfolio",
    "profitability",
    "Product",
    "Case",
}

# Order also controls the overview. Fractions, rates and grouping keys are never summed.
_STEPS = (
    "OPENING",
    "NEW_BUSINESS",
    "INTEREST",
    "EXPERIENCE",
    "ASSUMPTIONS",
    "RELEASE",
    "CLOSING",
)
_BALANCES = ("CSM", "LOSS_COMPONENT", "RI_CSM", "LOSS_RECOVERY_COMPONENT")
_ROLLFORWARD = (
    *(f"{balance}_{step}" for balance in _BALANCES for step in _STEPS),
    "BEL_CURRENT",
    "RA_CURRENT",
)
_MEASUREMENT = (
    "POLICIES",
    "BEL_CURRENT",
    "RA_CURRENT",
    "FULFILMENT_CASHFLOW",
    "CSM_AT_RECOGNITION",
    "LOSS_COMPONENT",
    "CSM_INTEREST",
    "BEL_LOCKED",
    "RA_LOCKED",
)


def scan(path: Path) -> pl.LazyFrame:
    if path.suffix == ".parquet":
        return with_column_names(pl.scan_parquet(path, glob=False))
    header = pl.scan_csv(path, infer_schema=False, glob=False).collect_schema().names()
    return with_column_names(
        pl.scan_csv(
            path,
            glob=False,
            infer_schema_length=None,
            schema_overrides={key: pl.String for key in header if key.strip() in _TEXT_KEYS},
        )
    )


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


def _amount(name: str, dtype: pl.DataType) -> pl.Expr:
    if dtype.is_numeric() or dtype == pl.String:
        return pl.col(name).cast(pl.Float64, strict=False)
    # Preserve length when every value is invalid. Boolean flags are never amounts.
    return pl.repeat(None, pl.len(), dtype=pl.Float64).alias(name)


def _group_sum(values: pl.Series) -> float | None:
    """Sum signed group movements without losing small offsets against large balances."""
    if not len(values) or values.null_count() or not values.is_finite().all():
        return None
    try:
        return math.fsum(values)
    except OverflowError:
        return None


def matching(
    lazy: pl.LazyFrame, search: str = "", filters: Sequence[tuple[str, str]] = ()
) -> pl.LazyFrame:
    """The rows a search and filters keep: any text column contains every word, and each
    (`column`, `value`) pair matches as exact text."""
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
    return lazy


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
    additive: Sequence[str] = (),
    projection: bool = False,
    currencies: Mapping[str, str | None] = MappingProxyType({}),
) -> dict[str, Any]:
    """One page of a table, optionally searched (any text column contains the words),
    filtered (`column`, `value` pairs, exact text) and sorted.

    `currencies` gives the currency of each product: rows in two currencies have no total."""
    lazy = frame.lazy()
    schema = lazy.collect_schema()
    names = list(schema.names())
    measures = [c for c in additive if c in names] if "Scenario" not in names else []
    if measures:
        # An invalid cell must not turn the rest of a numeric column into text or silently
        # disappear from the total. Count missing/non-finite cells on the filtered book.
        lazy = lazy.with_columns(
            _amount(c, schema[c]) for c in measures if not schema[c].is_numeric()
        )
        schema = lazy.collect_schema()
    lazy = matching(lazy, search, filters)
    wanted = [name for name in (columns or names) if name in names]
    measures = [c for c in measures if c in wanted]
    paths = []
    mixed = "Product" in names and len({held for held in currencies.values() if held}) > 1
    if mixed and measures:
        paths.append(pl.col("Product").cast(pl.String).unique().implode().alias("products"))
    if projection and "Scenario" in names:
        paths.append(pl.col("Scenario").cast(pl.String).unique().sort().implode().alias("paths"))
    stats = (
        lazy.select(
            pl.len().alias("rows"),
            *paths,
            *(
                pl.col(c).map_batches(_group_sum, return_dtype=pl.Float64, returns_scalar=True)
                for c in measures
            ),
            *(pl.col(c).is_finite().sum().alias(c + "_valid") for c in measures),
        )
        .collect()
        .row(0, named=True)
    )
    total = stats["rows"]
    if sort and sort in names:
        lazy = lazy.sort(sort, descending=descending, nulls_last=True)
    chunk = lazy.select(wanted).slice(offset, limit).collect()
    result = {
        "columns": wanted,
        "all_columns": names,
        "dtypes": {name: dtype_name(schema[name]) for name in wanted},
        "total": total,
        "offset": offset,
        "rows": rows_of(chunk),
    }
    if "paths" in stats:
        result["scenarios"] = stats["paths"]
    if measures:
        held = {currencies.get(product) for product in stats.get("products") or ()} - {None}
        result["totals"] = {
            c: {
                "value": stats[c] if len(held) < 2 else None,
                **({"currencies": sorted(held)} if len(held) > 1 else {}),
                "missing": total - stats[c + "_valid"],
            }
            for c in measures
        }
    return result


def read_output(path: Path, **options: Any) -> dict[str, Any]:
    additive: tuple[str, ...] = ()
    if path.stem == "IFRS17_rollforward":
        additive = _ROLLFORWARD
    elif path.stem.endswith("_IFRS17_group_output"):
        additive = _MEASUREMENT
    return page(
        scan(path),
        additive=additive,
        projection=path.stem.endswith("_aggregate_output"),
        **options,
    )


def column_values(
    path: Path, columns: Sequence[str], *, scenario: str | None = None
) -> dict[str, Any]:
    """Chart columns, optionally restricted to a single path before materialisation."""
    lazy = scan(path)
    names = lazy.collect_schema().names()
    if scenario is not None:
        if "Scenario" not in names:
            raise ValueError(
                "This table has no economic paths to choose from. Show it without a path."
            )
        lazy = lazy.filter(pl.col("Scenario").cast(pl.String) == scenario)
    wanted = [name for name in columns if name in names]
    frame = lazy.select(wanted).collect()
    return {name: [_clean(value) for value in frame[name].to_list()] for name in wanted}


CAPITAL_METRICS = (
    "TOTAL_CAPITAL",
    "DIVERSIFIED_CAPITAL",
    "OPERATIONAL_RISK",
    "COST_OF_CAPITAL",
    "PV_COST_OF_CAPITAL",
)
"""Headline measures of a stress-capital aggregate, which has no product reporting columns."""


def _headline_values(
    frame: pl.DataFrame, metrics: Sequence[str], paths: object, *, single: bool
) -> dict[str, Any]:
    """Match reporting rows to recorded economic paths before reducing each metric."""
    import numpy as np

    from avk import api

    def unavailable(reason: str) -> dict[str, Any]:
        return {
            "statistic": "unavailable",
            "measure": None,
            "reason": reason,
            "values": dict.fromkeys(metrics),
        }

    values = frame.select(_amount(name, frame.schema[name]) for name in metrics)
    if single:
        return {
            "statistic": "single",
            "measure": None,
            "reason": None,
            "values": {name: _clean(values[name][0]) for name in metrics},
        }
    if not isinstance(paths, dict):
        return unavailable("Scenario probabilities were not recorded. Rerun to see a mean.")
    ids, weights, measure = paths.get("ids"), paths.get("weights"), paths.get("measure")
    if (
        not isinstance(ids, list)
        or not ids
        or not all(isinstance(name, str) and name.strip() for name in ids)
        or len(set(ids)) != len(ids)
        or not isinstance(measure, str)
        or not measure
        or not isinstance(weights, list)
        or not all(type(w) in (int, float) for w in weights)
    ):
        return unavailable("The recorded scenario set is incomplete or invalid.")
    if "Scenario" not in frame.columns:
        return unavailable("The aggregate has no scenario IDs.")
    positions = {name: i for i, name in enumerate(frame["Scenario"].cast(pl.String))}
    if frame.height != len(ids) or positions.keys() != set(ids):
        return unavailable("Expected exactly one reporting row for each recorded scenario.")
    ordered = values.to_numpy()[[positions[name] for name in ids]]
    try:
        probabilities = np.asarray(weights, dtype=float)
        means = api.summarize_scenarios(ordered, probabilities, (), (), "upper")[0]
    except (ValueError, OverflowError):
        return unavailable("The recorded scenario probabilities are invalid.")
    return {
        "statistic": "single" if len(ids) == 1 else "weighted",
        "measure": measure,
        "reason": None,
        "values": {name: _clean(float(mean)) for name, mean in zip(metrics, means, strict=True)},
    }


def headline(
    folder: Path,
    files: Sequence[dict[str, Any]],
    products: dict[str, dict[str, Any]],
    record: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Each aggregate file's headline measures at the product's reporting step."""
    sets = record.get("scenario_sets") if isinstance(record, dict) else None
    result = []
    for item in files:
        if item["kind"] != "aggregate" or item["product"] not in products:
            continue
        info = products[item["product"]]
        path = folder / item["path"]
        paths = sets.get(item["product"]) if isinstance(sets, dict) else None
        try:
            lazy = scan(path)
            names = lazy.collect_schema().names()
            step = info.get("headline_step", 1)
            metrics = [m for m in info.get("headline_metrics", ()) if m in names]
            if not metrics:
                # The capital of each stress comes with the total it is combined into.
                risks = [m for m in names if m.startswith("CAPITAL_")]
                metrics = [m for m in CAPITAL_METRICS if m in names]
                metrics += risks if metrics else []
            if not metrics or "Projection_Step" not in names:
                continue
            keys = [name for name in ("Scenario",) if name in names]
            frame = (
                lazy.filter(pl.col("Projection_Step") == step).select([*keys, *metrics]).collect()
            )
            single = frame.height == 1 and paths is None
            if single and "Scenario" in frame.columns:
                # A second path in an old file might lack its reporting row.
                count = lazy.select(pl.col("Scenario").n_unique()).collect().item()
                single = count == 1 and frame["Scenario"][0] is not None
        except (OSError, pl.exceptions.PolarsError):
            continue
        if frame.height == 0 and paths is None:
            continue
        result.append(
            {
                "file": item["path"],
                "product": item["product"],
                "case": item.get("case") or "Base",
                "step": step,
                "scenarios": frame.height,
                **_headline_values(frame, metrics, paths, single=single),
            }
        )
    return result


# A sheet Excel opens without a long wait; a larger table stays a CSV file.
MOST_CELLS = 1_000_000
MOST_ROWS = 1_048_576 - 2
SHEETS = {
    "impact": "cases",
    "aggregate": "by month",
    "seriatim": "by policy",
    "policy_month": "policy months",
}


def workbook(
    folder: Path,
    run: Mapping[str, Any],
    files: Sequence[Mapping[str, Any]],
    figures: Sequence[Mapping[str, Any]],
) -> bytes:
    """The headline figures of a run and its tables, one sheet each, as an .xlsx file."""
    import xlsxwriter

    out = io.BytesIO()
    options = {
        "strings_to_formulas": False,
        "strings_to_urls": False,
        "strings_to_numbers": False,
        "default_date_format": "yyyy-mm-dd",
    }
    with xlsxwriter.Workbook(out, options) as book:
        bold = book.add_format({"bold": True})
        faint = book.add_format({"font_color": "#666666"})
        amount = book.add_format({"num_format": "#,##0.00"})
        summary = book.add_worksheet("Results")
        summary.set_column(0, 0, 22)
        summary.set_column(1, 1, 22)
        summary.set_column(2, 2, 52)
        summary.set_column(3, 3, 20, amount)
        facts = [
            ("Run", run["label"]),
            ("Run type", run_type_label(run["run_type"])),
            ("Valuation date", run["valuation_date"]),
            ("Currency", run.get("currency") or "Not recorded"),
            ("Made", run["created"]),
        ]
        for row, (name, value) in enumerate(facts):
            summary.write_string(row, 0, name, bold)
            summary.write_string(row, 1, str(value))
        row = len(facts) + 1
        summary.write_row(row, 0, ["Product", "Case", "Figure", "Amount"], bold)
        for item in figures:
            for name, value in item["values"].items():
                row += 1
                cells = [product_label(item["product"]), item["case"], column_label(name)]
                summary.write_row(row, 0, [*cells, "Not available" if value is None else value])
        row += 2
        summary.write_row(row, 0, ["Sheet", "File", "What it holds"], bold)
        taken = {"results"}
        for item in files:
            if item["kind"] == "record" or Path(item["path"]).suffix not in (".csv", ".parquet"):
                continue
            row += 1
            lazy = scan(folder / item["path"])
            names = lazy.collect_schema().names()
            height = lazy.select(pl.len()).collect().item()
            if height > MOST_ROWS or height * len(names) > MOST_CELLS:
                why = f"{height:,} rows are too many for a sheet. Download the file under Tables."
                summary.write_row(row, 0, ["Not in this workbook", item["path"], why])
                continue
            code, case = item.get("product"), item.get("case")
            what = " ".join(part for part in (code and product_label(code), case) if part)
            if item["kind"] in SHEETS:
                ending = SHEETS[item["kind"]]
                if case and len(what) + len(ending) > 30:
                    what = case  # the product is in the name of the file beside it
                sheet_name = _sheet_name(what, taken, ending)
            else:
                sheet_name = _sheet_name(Path(item["path"]).stem, taken)
            summary.write_row(row, 0, [sheet_name, item["path"], f"{height:,} rows"])
            sheet = book.add_worksheet(sheet_name)
            sheet.write_row(0, 0, [column_label(name) for name in names], bold)
            sheet.write_row(1, 0, names, faint)
            sheet.freeze_panes(2, 1)
            sheet.set_column(0, len(names) - 1, 18)
            for at, values in enumerate(lazy.collect().iter_rows(), 2):
                sheet.write_row(at, 0, [_clean(value) for value in values])
    return out.getvalue()


def _sheet_name(name: str, taken: set[str], ending: str = "") -> str:
    """A name Excel accepts: at most 31 characters, none of []:*?/\\, and not used yet.
    A long name is cut before its ending, which says what the sheet holds."""
    plain = "".join("-" if letter in "[]:*?/\\" else letter for letter in name).strip("' ")
    chosen, count = f"{plain[: 30 - len(ending)].strip()} {ending}".strip(), 1
    while chosen.casefold() in taken or not chosen:
        count += 1
        chosen = f"{plain[: 27 - len(ending)].strip()} {count} {ending}".strip()
    taken.add(chosen.casefold())
    return chosen
