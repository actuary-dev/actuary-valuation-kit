"""The Solvency II risk margin: the cost of holding each future year's capital.

Section 2 of docs/solvency-ii.md. The discount curve is always the basic one.
"""

import csv
from pathlib import Path

import numpy as np
import polars as pl

from avk.model.measures.stress import Array
from avk.runs.numbers import finite_number
from avk.runs.solvency_ii_curve import discount_factors
from avk.runs.solvency_ii_settings import RuleVersion
from avk.runtime.errors import ConfigError
from avk.runtime.progress import fingerprint

COST_OF_CAPITAL = {
    "before_2027": 0.06,  # Delegated Regulation 39
    "from_2027": 0.0475,  # Directive 77(6) and Delegated Regulation 39, as amended
}
TIME_FACTOR, TIME_FLOOR = 0.96, 0.5  # Delegated Regulation 37(1), as amended
HEADER = ["year", "capital"]


def time_factors(years: int, version: RuleVersion) -> Array:
    """The share of each future year's capital that the version counts."""
    if version == "before_2027":
        return np.ones(years)
    factors: Array = np.maximum(TIME_FACTOR ** np.arange(years, dtype=np.float64), TIME_FLOOR)
    return factors


def margin_table(capital: Array, basic: Array, version: RuleVersion) -> pl.DataFrame:
    """One row per year of the run-off; the costs add up to the risk margin."""
    years = len(capital)
    factors, discounts = time_factors(years, version), discount_factors(basic)[:years]
    return pl.DataFrame(
        {
            "Rule_Version": [version] * years,
            "Projection_Year": np.arange(years),
            "Capital": capital,
            "Time_Factor": factors,
            "Discount_Factor": discounts,
            "Cost_of_Capital": COST_OF_CAPITAL[version] * factors * capital * discounts,
        }
    )


def risk_margin(capital: Array, basic: Array, version: RuleVersion) -> float:
    return float(margin_table(capital, basic, version)["Cost_of_Capital"].sum())


def read_capital(path: Path, years: int) -> Array:
    """The capital at the end of years 0, 1, 2, ... that a user supplies instead of a projection."""

    def refuse(reason: str) -> ConfigError:
        return ConfigError(f"Solvency_II.Risk_Margin_Capital, {path.name}: {reason}")

    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = [row for row in csv.reader(stream) if row]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise refuse(f"cannot read the file: {exc}") from exc
    fingerprint(path)
    if not rows or rows[0] != HEADER or len(rows) < 2:
        raise refuse("use the columns year and capital, and a row for year 0")
    if any(len(row) != 2 for row in rows) or [row[0] for row in rows[1:]] != [
        str(year) for year in range(len(rows) - 1)
    ]:
        raise refuse("write one capital for each of the years 0, 1, 2, ... without a gap")
    if len(rows) - 1 > years:
        raise refuse(f"it has {len(rows) - 1} years and the curve has {years}")
    capital = np.array([finite_number(row[1], f"year {row[0]}: capital") for row in rows[1:]])
    if (capital < 0).any():
        raise refuse("capital must not be negative")
    return capital
