"""Runs the engine on an invented book and values the same policies with the second
calculation, which reads the same tables but shares no formula with the engine."""

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any, Literal

import polars as pl

from tests.us import second_calculation as second
from tests.us import second_projection as projection

CLASS = {("M", "NS"): "male_nonsmoker", ("F", "NS"): "female_nonsmoker"} | {
    ("M", "S"): "male_smoker",
    ("F", "S"): "female_smoker",
}
VALUATION = date(2025, 12, 31)
type Basis = Literal["reserving", "be"]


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

    def level_end(self, name: str, level: int) -> dict[int, float]:
        rows = self.read(name).items()
        return {year: number for (year, key, _), number in rows if key == level}

    def statutory(self, year: int, years: int) -> float:
        band = 10 if years <= 10 else 20 if years <= 20 else 30
        return self.read("invented_us_valuation_rates")[year, band, "valuation_rate"]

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
    deaths = tables.by_age("invented_us_valuation_mortality", column)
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


# The engine's monthly columns and the lists of the second projection they must equal.
MONTHLY = {
    "DECREMENTS_NUM_ALIVE_BEGIN": "lives_start",
    "DECREMENTS_NUM_ALIVE_END": "lives_end",
    "DECREMENTS_NUM_DEATHS": "deaths",
    "DECREMENTS_NUM_LAPSES": "lapses",
    "DECREMENTS_NUM_MATURITIES": "maturities",
    "CASHFLOWS_PREMIUMS": "premiums",
    "CASHFLOWS_COMMISSIONS": "commissions",
    "CASHFLOWS_INITIAL_EXPENSE": "initial_expense",
    "CASHFLOWS_RENEWAL_EXPENSES": "renewal_expenses",
    "CASHFLOWS_CLAIM_EXPENSES": "claim_expenses",
    "CASHFLOWS_DEATH_BENEFITS": "death_benefits",
    "CASHFLOWS_SURRENDER_BENEFITS": "surrender_benefits",
    "CASHFLOWS_MATURITY_BENEFITS": "maturity_benefits",
}


type Changed = Callable[[projection.Assumptions], dict[str, Any]]


def projected(
    tables: Tables, row: dict[str, Any], basis: Basis, changed: Changed | None = None
) -> projection.Projection:
    """The second projection of one row of a policy file, on one basis. `changed` gives the
    assumptions of a case that differ."""
    level = row.get("Level Period (Years)")
    code, lapses = (
        ("US_TERM", "lapse_rates_us_term")
        if level
        else ("US_WHOLE_LIFE", "surrender_rates_us_whole_life")
    )
    column, channel = CLASS[row["Gender"], row["Smoking Status"]], row["Distribution Channel"]
    elapsed = months_in_force(row["Policy Start Date"])
    interest, yearly = tables.read("interest_rates"), tables.read(lapses)
    commissions = tables.read(f"commissions_{code.lower()}")
    # The demo has one band of initial expenses, so the first row holds for every sum assured.
    expenses = {key: v for key, v in tables.read(f"expenses_{code.lower()}").items() if not key[1]}
    extra = tables.level_end("level_end_lapses_us_term", level) if level else {1: 0.0}
    factor = tables.level_end("level_end_mortality_us_term", level) if level else {1: 1.0}
    policy = projection.Policy(
        product="term" if level else "whole_life",
        policy_number=row["Policy Number"],
        policy_start_date=date.fromisoformat(row["Policy Start Date"]),
        issue_age=row["Age at Policy Start"],
        gender=row["Gender"],
        smoking_status=row["Smoking Status"],
        sum_assured=row["Sum Assured"],
        annual_premium=row["Premium Amount"],
        instalments_per_year=row["Premium Frequency"],
        policy_term=row["Policy Term (Years)"],
        premium_years=row["Premium Payment Term"],
        distribution_channel=str(channel),
        completed_months=elapsed,
        level_period=level,
        rating=row.get("Mortality Rating", 1.0),
        policy_fee=row.get("Policy Fee", 0.0),
    )
    assumptions = projection.Assumptions(
        mortality=tables.by_age("us_mortality", column),
        lapse=lambda year: yearly[min(year, 40), channel],
        extra_lapse=extra.__getitem__,
        extra_lapse_rows=len(extra),
        mortality_factor=factor.__getitem__,
        mortality_factor_rows=len(factor),
        commission=lambda year: commissions[year, channel],
        commission_rows=max(year for year, _ in commissions),
        instalment_factor=tables.read("premium_frequency_factors")[
            row["Premium Frequency"], code.lower()
        ],
        renewal_rate_per_1000=(
            tables.by_age("renewal_premiums_us_term", column) if level else lambda age: 0.0
        ),
        roi=lambda year: interest[year, "roi"],
        vroi=lambda year: interest[year, "vroi"],
        cash_value=lambda month: value(tables, row, month).cash_value,
        initial_fixed=expenses["initial", 0.0, "fixed"],
        initial_premium_share=expenses["initial", 0.0, "of_prem"],
        initial_sum_assured_share=expenses["initial", 0.0, "of_sa"],
        renewal_fixed=expenses["renewal", 0.0, "fixed_expenses"],
        renewal_premium_share=expenses["renewal", 0.0, "of_prem"],
        claim_expense_share=expenses["renewal", 0.0, "claim_expenses"],
        inflation=tables.parameter(code, "Inflation"),
        mortality_margin=tables.parameter(code, "prudent_margin_mortality"),
        lapse_margin=tables.parameter(code, "prudent_margin_lapse"),
        expense_margin=tables.parameter(code, "prudent_margin_expense"),
    )
    if changed is not None:
        assumptions = replace(assumptions, **changed(assumptions))
    return projection.project(policy, assumptions, basis)
