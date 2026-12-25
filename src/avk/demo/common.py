"""What the demo products share: packaged tables, common rows, issue dates and run files."""

import csv
import json
from collections.abc import Callable, Iterable, Mapping
from datetime import date
from importlib.resources import files
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

type Rows = list[dict[str, Any]]
type Put = Callable[[str, Rows, str], None]
"""Write a basis table: its name, its rows and its short format name."""
type Locations = dict[str, dict[str, str]]

VALUATION = date(2025, 12, 31)
# A label of the invented amounts, in no formula. One for all books: a run adds one currency only.
CURRENCY = pl.lit("INR").alias("Currency")
CHANNELS = (0, 1)
# Instalment per unit of annual premium: modal loadings for more frequent payment.
MODAL_FACTORS = {1: 1.0, 2: 0.51, 4: 0.2575, 12: 0.0875}
MORTALITY_BY_SEX = (("male", 1.0), ("female", 0.82), ("transgender", 0.91))


def _value(text: str) -> Any:
    for kind in (int, float):
        try:
            return kind(text)
        except ValueError:
            continue
    return text


def records(name: str) -> Rows:
    """The rows of `demo/data/<name>.csv`."""
    text = files("avk.demo").joinpath("data", f"{name}.csv").read_text(encoding="utf-8")
    return [{k: _value(v) for k, v in row.items()} for row in csv.DictReader(text.splitlines())]


def by_column(name: str) -> dict[str, dict[str, float]]:
    """`demo/data/<name>.csv`, whose first column names the fields: fields by heading."""
    rows = records(name)
    return {key: {row["field"]: row[key] for row in rows} for key in list(rows[0])[1:]}


def step(values: Mapping[int, float], year: int) -> float:
    """The value of the last step at or before `year`; steps are keyed by their first year."""
    return values[max(first for first in values if first <= year)]


def keyed_rows(table: Mapping[str, Mapping[str, float]]) -> Rows:
    return [
        {"key": key, "field": field, "value": float(value)}
        for key, fields in table.items()
        for field, value in fields.items()
    ]


def channel_rows(years: int, rate: Callable[[int, int], float]) -> Rows:
    """`rate(year, channel)` for every policy year and distribution channel."""
    return [
        {"year": y, "channel": c, "value": rate(y, c)}
        for y in range(1, years + 1)
        for c in CHANNELS
    ]


def curve_rows(
    years: int, curves: Mapping[str, float] | Callable[[int], Mapping[str, float]]
) -> Rows:
    """Annual curves by name: level ones, or a function of the year."""
    return [
        {"year": y, "field": field, "value": value}
        for y in range(1, years + 1)
        for field, value in (curves(y) if callable(curves) else curves).items()
    ]


def year_key_rows(
    years: Iterable[int], keys: Iterable[int], fields: Callable[[int, int], Mapping[str, float]]
) -> Rows:
    """`fields(year, key)` for every year and key."""
    keys = tuple(keys)
    return [
        {"year": y, "key": k, "field": field, "value": value}
        for y in years
        for k in keys
        for field, value in fields(y, k).items()
    ]


def expense_rows(
    highest: float, initial: Mapping[str, float], renewal: Mapping[str, float]
) -> Rows:
    """Level initial expenses by sum assured from 0 to `highest`, then the renewal expenses."""
    return [
        {"section": "initial", "index": sa, "field": field, "value": value}
        for sa in (0.0, highest)
        for field, value in {"sa": sa, **initial}.items()
    ] + [
        {"section": "renewal", "index": 0.0, "field": field, "value": value}
        for field, value in renewal.items()
    ]


def parameter_rows(product: str, parameters: Mapping[str, float]) -> Rows:
    return [
        {"product": product, "parameter": key, "value": value} for key, value in parameters.items()
    ]


def streams(count: int, seed: int, stream: int, number: int) -> list[np.random.Generator]:
    """Prefix-stable independent random streams, apart from the other demo products'."""
    if count <= 0:
        raise ValueError("require a positive policy count")
    return [np.random.default_rng(s) for s in np.random.SeedSequence([seed, stream]).spawn(number)]


def issue_dates(duration: np.ndarray) -> tuple[np.ndarray, pl.Series]:
    """Issue years and first-of-month issue dates for months in force at the valuation date."""
    months = VALUATION.year * 12 + VALUATION.month - duration  # zero-based month of issue
    starts = pl.DataFrame({"year": months // 12, "month": months % 12 + 1}).select(
        pl.date("year", "month", 1).dt.strftime("%Y-%m-%d")
    )
    return months // 12, starts.to_series()


def modal_instalment(premium: np.ndarray, frequency: np.ndarray) -> np.ndarray:
    modal = np.zeros(13)
    modal[list(MODAL_FACTORS)] = list(MODAL_FACTORS.values())
    instalment: np.ndarray = np.round(premium * modal[frequency], 2)
    return instalment


def own_tables(
    folder: Path,
    locations: Locations,
    write: Callable[[Put], None],
    product: str,
    parameters: Mapping[str, float],
    *,
    modal_factors: bool = True,
) -> Locations:
    """Write a product's own tables into its demo folder and append its column to the shared
    parameter and modal factor tables there; other products' folders never hold them. Returns
    the run file's input locations."""
    tables = dict(locations)

    def put(name: str, rows: Rows, fmt: str) -> None:
        path = folder / "basis" / f"{name}.csv"
        pl.DataFrame(rows).write_csv(path)
        tables[name] = {"Path": str(path), "Format": f"avk_{fmt}_v1"}

    write(put)
    shared = {"product_parameters": parameter_rows(product, parameters)}
    if modal_factors:
        shared["premium_frequency_factors"] = [
            {"frequency": frequency, "field": product.lower(), "value": factor}
            for frequency, factor in MODAL_FACTORS.items()
        ]
    for name, rows in shared.items():
        path = Path(locations[name]["Path"])
        pl.concat([pl.read_csv(path), pl.DataFrame(rows)]).write_csv(path)
    return tables


def save(folder: Path, name: str, config: Mapping[str, Any], **changes: Any) -> Path:
    """Write the run file `<name>.json`: `config` with `changes`, results in `output/<name>`."""
    path = folder / f"{name}.json"
    run = {**config, "Output_path": str(folder / "output" / name), **changes}
    path.write_text(json.dumps(run, indent=2) + "\n")
    return path


def valuation_config(
    folder: Path, product: str, horizon: int, locations: Locations, **books: str
) -> dict[str, Any]:
    """The settings every demo run starts from; `books` names each policy table's file."""
    return {
        "Valuation_Date": VALUATION.isoformat(),
        "fiscal_start_month": 1,
        "Projection_Term": horizon,
        "Run_Type": "Valuation",
        "Products_to_run": [product],
        "Output_path": "",
        "Output_seriatim_cf_flag": 0,
        "Batch_Size": 8192,
        "Inputs": {
            "Replace": locations | {t: {"Path": str(folder / file)} for t, file in books.items()}
        },
    }


def save_valuation_and_cases(
    folder: Path, config: Mapping[str, Any], cases: Mapping[str, tuple[str, dict[str, float]]]
) -> Path:
    """The valuation run file and one with a shocked case for each name in `cases`."""
    named = [{"Name": name, "Shocks": {risk: shock}} for name, (risk, shock) in cases.items()]
    save(folder, "cases", config, Cases=named)
    return save(folder, "valuation", config)
