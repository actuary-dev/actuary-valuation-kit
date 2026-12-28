"""Runs the engine on an invented book and values the same policies with the second
calculation, which reads the same tables but shares no formula with the engine."""

from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from tests.us import second_calculation as second

CLASS = {("M", "NS"): "male_nonsmoker", ("F", "NS"): "female_nonsmoker"} | {
    ("M", "S"): "male_smoker",
    ("F", "S"): "female_smoker",
}
VALUATION = date(2025, 12, 31)


class Tables:
    """The basis tables of a run folder as plain dictionaries."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.cache: dict[str, dict[tuple[Any, ...], float]] = {}

    def read(self, name: str) -> dict[tuple[Any, ...], float]:
        if name not in self.cache:
            frame = pl.read_csv(self.folder / "basis" / f"{name}.csv")
            self.cache[name] = {row[:-1]: row[-1] for row in frame.iter_rows()}
        return self.cache[name]

    def by_age(self, name: str, column: str) -> Callable[[int], float]:
        table = self.read(name)
        last = max(age for age, _ in table)
        return lambda age: table[min(age, last), column]

    def statutory(self, year: int, years: int) -> float:
        band = 10 if years <= 10 else 20 if years <= 20 else 30
        return self.read("us_valuation_rates")[year, band, "valuation_rate"]

    def parameter(self, product: str, name: str) -> float:
        return self.read("product_parameters")[product, name]


def months_in_force(start: str) -> int:
    issued = date.fromisoformat(start)
    return (VALUATION.year - issued.year) * 12 + VALUATION.month - issued.month + 1


def value(tables: Tables, row: dict[str, Any], completed_months: int) -> second.Result:
    """The second calculation for one row of a policy file."""
    term = "Level Period (Years)" in row
    years, column = row["Policy Term (Years)"], CLASS[row["Gender"], row["Smoking Status"]]
    policy = second.Policy(
        product="term" if term else "whole_life",
        issue_age=row["Age at Policy Start"],
        sum_assured=row["Sum Assured"],
        annual_premium=row["Premium Amount"],
        instalments_per_year=row["Premium Frequency"],
        completed_months=completed_months,
        rating=row.get("Mortality Rating", 1.0),
        level_period=row.get("Level Period (Years)"),
        expiry_age=row["Age at Policy Start"] + years if term else None,
        policy_fee=row.get("Policy Fee", 0.0),
        premium_years=None if term else row["Premium Payment Term"],
    )
    deaths = tables.by_age("us_valuation_mortality", column)
    rate = tables.statutory(date.fromisoformat(row["Policy Start Date"]).year, years)
    if term:
        renewal = tables.by_age("renewal_premiums_us_term", column)
        return second.level_term(policy, deaths, renewal, second.term_rate(rate))
    floor = tables.parameter("US_WHOLE_LIFE", "cash_value_interest_floor")
    return second.whole_life(policy, deaths, rate, second.nonforfeiture_rate(rate, floor))


def differences(folder: Path, output: pl.DataFrame) -> list[tuple[str, str, float, float]]:
    """Every reserve figure of the policy file that differs beyond AVK's tolerance for money."""
    tables = Tables(folder)
    book = pl.read_csv(folder / "policies.csv", infer_schema_length=None)
    found = []
    for row, engine in zip(book.iter_rows(named=True), output.iter_rows(named=True), strict=True):
        result = value(tables, row, months_in_force(row["Policy Start Date"]))
        for name, expected in (
            ("NPR_BEFORE_FLOORS", result.reserve_before_floors),
            ("NPR_INSURANCE_COST_FLOOR", result.cost_of_insurance_floor),
            ("NPR_CASH_VALUE", result.cash_value),
            ("NPR", result.npr),
            ("NPR_DEFERRED_PREMIUM", result.deferred_premium),
        ):
            if abs(engine[name] - expected) > max(1e-5, 1e-6 * abs(expected)):
                found.append((row["Policy Number"], name, engine[name], expected))
    return found
