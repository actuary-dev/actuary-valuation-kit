"""Reads Treasury yields from a scenario file in the layout the NAIC's provider publishes.

One row for each `Scen` and month `TIME`, with coupon yields as decimals. Only the two yields that
the reserves need are read, so a file with all published columns costs little more.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.runtime.errors import InputError
from avk.runtime.progress import fingerprint

type Array = npt.NDArray[np.float64]

SCENARIO, MONTH = "Scen", "TIME"
SOURCE = "Get the file from the NAIC's scenario provider, or write the same column names"


BASELINE, DETERMINISTIC = 9, 12
TESTED = tuple(range(1, 17))


def test_paths(path: Path, years: int, months: int) -> "Scenarios":
    scenarios = read_scenarios(path, years, months)
    if scenarios.ids != TESTED:
        raise InputError(
            f"{path.name} must hold the 16 scenarios of the exclusion test, numbered 1 to 16"
        )
    return scenarios


def yield_column(years: int) -> str:
    return f"US Treasury {years} Year Yield - Coupon"


def yearly_rate(coupon: Array) -> Array:
    """The yearly rate of a yield that is paid twice a year."""
    result: Array = (1 + coupon / 2) ** 2 - 1
    return result


@dataclass(frozen=True)
class Scenarios:
    """Yearly Treasury rates: one row per scenario, one column per month from 0."""

    ids: tuple[int, ...]
    one_year: Array
    term: Array

    def only(self, scenario: int) -> "Scenarios":
        row = [self.ids.index(scenario)]
        return Scenarios((scenario,), self.one_year[row], self.term[row])


def read_scenarios(path: Path, years: int, months: int) -> Scenarios:
    """The 1-year and `years`-year Treasury of every scenario at months 0 to `months`."""
    names = {SCENARIO: "scenario", MONTH: "month", yield_column(1): "one"}
    names[yield_column(years)] = "one" if years == 1 else "term"
    try:
        with path.open("rb") as stream:
            fingerprint(path, hashlib.file_digest(stream, "sha256").hexdigest())
        source = pl.scan_csv(path, infer_schema_length=0)
        missing = [name for name in names if name not in source.collect_schema().names()]
        if missing:
            raise InputError(f"{path.name} has no column {', '.join(missing)}. {SOURCE}")
        frame = (
            source.select(
                pl.col(SCENARIO, MONTH).str.strip_chars().cast(pl.Int64, strict=False),
                *(
                    pl.col(name).str.strip_chars().cast(pl.Float64, strict=False)
                    for name in names
                    if name not in (SCENARIO, MONTH)
                ),
            )
            .rename(names)
            .filter(pl.col("month").is_null() | (pl.col("month") <= months))
            .sort("scenario", "month", nulls_last=False)
            .collect()
        )
    except (OSError, UnicodeError, pl.exceptions.PolarsError) as exc:
        raise InputError(f"Cannot read the scenario file {path}: {exc}") from exc
    if years == 1:
        frame = frame.with_columns(pl.col("one").alias("term"))
    if frame.is_empty():
        raise InputError(f"{path.name} has no scenario")
    if frame.null_count().sum_horizontal().item():
        raise InputError(f"{path.name} has a blank or a text where a number belongs")
    ids = frame["scenario"].unique(maintain_order=True)
    expected = np.tile(np.arange(months + 1), len(ids))
    if frame.height != len(expected) or (frame["month"].to_numpy() != expected).any():
        raise InputError(
            f"{path.name} must have one row for each month from 0 to {months} in every scenario"
        )
    values = frame.select("one", "term").to_numpy().astype(np.float64)
    if not np.isfinite(values).all() or (np.abs(values) >= 1).any():
        raise InputError(f"{path.name} must hold yields as decimals: 0.045 for 4.5%")
    one, term = (yearly_rate(values[:, i].reshape(len(ids), months + 1)) for i in (0, 1))
    return Scenarios(tuple(ids.to_list()), one, term)
