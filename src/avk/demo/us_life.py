"""Invented United States level term and whole life demos: tables, seeded books and run files.

Every rate is invented, also the ones that stand for a published table: no figure comes from a
CSO table, a rate notice or a company. See docs/united-states.md for the method.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from avk.demo import us_scenarios
from avk.demo.common import (
    VALUATION,
    Locations,
    Put,
    channel_rows,
    expense_rows,
    issue_dates,
    own_tables,
    save,
    save_valuation_and_cases,
    step,
    streams,
    valuation_config,
    year_key_rows,
)
from avk.demo.mortality import base_mortality
from avk.products.us_life import issue
from avk.products.us_life.bindings import (
    CASH_VALUE_RATE_FLOOR,
    GUARANTEE_BANDS,
    INSURED_MORTALITY,
    LEVEL_END_LAPSES,
    LEVEL_END_MORTALITY,
    LEVEL_TERM,
    RENEWAL_PREMIUMS,
    TERM_COMMISSIONS,
    TERM_EXPENSES,
    TERM_LAPSES,
    TERM_POLICY_TABLE,
    VALUATION_MORTALITY,
    VALUATION_RATES,
    WHOLE_LIFE,
    WHOLE_LIFE_AGE,
    WHOLE_LIFE_COMMISSIONS,
    WHOLE_LIFE_EXPENSES,
    WHOLE_LIFE_LAPSES,
    WHOLE_LIFE_POLICY_TABLE,
)

TERM_HORIZON, WHOLE_LIFE_HORIZON = 70, 96
TERM_END_AGE = 95
YEARS = 40  # policy-year rows of the lapse and commission tables
POLICY_FEE = 60.0
CURRENCY = pl.lit("USD").alias("Currency")
PARAMETERS = {
    "Inflation": 0.025,
    "Tax Rate": 0.21,
    "profit_transfer_rate": 0.0,
    "prudent_margin_mortality": 0.10,
    "prudent_margin_lapse": -0.10,
    "prudent_margin_expense": 0.05,
    "lapses_after_payment_term": 1.0,
    "renewal_premium_expense_after_payment_term": 0.0,
}
# The four risk classes: a relative death rate for each sex and smoking status.
CLASSES = (
    ("male_nonsmoker", 1.0),
    ("female_nonsmoker", 0.8),
    ("male_smoker", 2.2),
    ("female_smoker", 1.8),
)
INSURED, PRESCRIBED, RENEWAL = 0.9, 1.25, 3.0  # each table's rate, relative to the demo scale
# Rates by the policy year they start in.
LAPSES = {1: 0.08, 2: 0.06, 5: 0.04, 11: 0.03}
COMMISSION = {1: 0.90, 2: 0.07, 11: 0.04}  # with premium taxes of 2%
LEVEL_END_LAPSE = {1: 0.65, 2: 0.30, 3: 0.15, 4: 0.05, 5: 0.0}
LEVEL_END_MORTALITY_FACTOR = {1: 2.0, 3: 1.6, 6: 1.3}
LEVEL_PERIODS = (10, 20, 30)
CASES = {
    "mortality increase": ("mortality", {"Multiplicative": 1.1}),
    "lapse decrease": ("lapse", {"Multiplicative": 0.9}),
}


def class_rate(level: float) -> Callable[[int], np.ndarray]:
    """The four classes' death rates at an age: `level` times the shared demo scale."""
    relative = np.array([factor for _, factor in CLASSES])
    return lambda age: np.minimum(base_mortality(age) * relative * level, 1.0)


def shared_basis(put: Put) -> None:
    def by_age(name: str, rate: Callable[[int], np.ndarray]) -> None:
        put(
            name,
            [
                {"age": age, "field": field, "value": float(value)}
                for age in range(WHOLE_LIFE_AGE)
                for (field, _), value in zip(CLASSES, rate(age), strict=True)
            ],
            "mortality",
        )

    by_age(INSURED_MORTALITY, class_rate(INSURED))
    by_age(VALUATION_MORTALITY, class_rate(PRESCRIBED))
    # Longer guarantees carry a lower rate, as in the published rates.
    put(
        VALUATION_RATES,
        [
            {
                "year": year,
                "key": band,
                "field": "valuation_rate",
                "value": round(0.0375 - 0.0025 * i + (0.0025 if year >= 2024 else 0.0), 4),
            }
            for year in range(2020, VALUATION.year + 1)
            for i, band in enumerate(GUARANTEE_BANDS)
        ],
        "calendar_key",
    )


def contract_basis(put: Put, lapses: str, commissions: str, expenses: str) -> None:
    put(lapses, channel_rows(YEARS, lambda y, c: step(LAPSES, y) + 0.01 * c), "lapse")
    put(commissions, channel_rows(YEARS, lambda y, c: step(COMMISSION, y) - 0.02 * c), "commission")
    initial = {"of_prem": 0.0, "fixed": 250.0, "of_sa": 0.0005}
    renewal = {"fixed_expenses": 45.0, "claim_expenses": 0.001, "of_prem": 0.0}
    put(expenses, expense_rows(5000000.0, initial, renewal), "expenses")


def term_basis(put: Put) -> None:
    shared_basis(put)
    contract_basis(put, TERM_LAPSES, TERM_COMMISSIONS, TERM_EXPENSES)
    renewal = class_rate(RENEWAL)
    put(
        RENEWAL_PREMIUMS,
        [
            {"age": age, "field": field, "value": round(1000 * float(value), 2)}
            for age in range(WHOLE_LIFE_AGE)
            for (field, _), value in zip(CLASSES, renewal(age), strict=True)
        ],
        "mortality",
    )
    for name, column, values in (
        (LEVEL_END_LAPSES, "extra_lapse_rate", LEVEL_END_LAPSE),
        (LEVEL_END_MORTALITY, "mortality_factor", LEVEL_END_MORTALITY_FACTOR),
    ):

        def field(
            y: int, _: int, column: str = column, values: dict[int, float] = values
        ) -> dict[str, float]:
            return {column: step(values, y)}

        put(name, year_key_rows(range(1, 11), LEVEL_PERIODS, field), "ul_year_key")


def whole_life_basis(put: Put) -> None:
    shared_basis(put)
    contract_basis(put, WHOLE_LIFE_LAPSES, WHOLE_LIFE_COMMISSIONS, WHOLE_LIFE_EXPENSES)


def named_as_invented(locations: Locations) -> Locations:
    """The two tables that stand for published ones say in their file name that they are not. A
    table file has no room for a note: its reader refuses any other column."""
    renamed = dict(locations)
    for name in (VALUATION_MORTALITY, VALUATION_RATES):
        path = Path(locations[name]["Path"])
        renamed[name] = locations[name] | {
            "Path": str(path.replace(path.with_stem(f"invented_{name}")))
        }
    return renamed


def lives(draws: list[np.random.Generator], count: int, oldest: int) -> dict[str, Any]:
    """What both books draw alike: age, class, amount, instalments, channel and start."""
    duration = draws[6].integers(1, 72, count)
    sex, smoker = draws[1].choice(["M", "F"], count), draws[2].random(count) < 0.15
    return {
        "age": draws[0].integers(25, oldest + 1, count),
        "sex": sex,
        "smoker": smoker,
        "class": (sex == "F") + 2 * smoker,
        "amount": draws[3].choice([100000.0, 250000.0, 500000.0, 1000000.0], count),
        "frequency": draws[4].choice([1, 2, 4, 12], count, p=[0.3, 0.05, 0.1, 0.55]),
        "channel": draws[5].integers(0, 2, count),
        "rating": draws[7].choice([1.0, 1.5, 2.0], count, p=[0.94, 0.04, 0.02]),
        "start": issue_dates(duration)[1],
    }


def book(prefix: str, held: dict[str, Any], **columns: Any) -> pl.DataFrame:
    count = len(held["age"])
    return pl.DataFrame(
        {
            "Policy Number": np.char.add(prefix, np.arange(count).astype(str)),
            "Policy Start Date": held["start"],
            "Age at Policy Start": held["age"],
            "Gender": held["sex"],
            "Smoking Status": np.where(held["smoker"], "S", "NS"),
            "Mortality Rating": held["rating"],
            "Sum Assured": held["amount"],
            "Premium Frequency": held["frequency"],
            "Distribution Channel": held["channel"],
            "Policy Status": np.ones(count, dtype=int),
            **columns,
        }
    ).with_columns(CURRENCY)


def deaths(held: dict[str, Any], level: float) -> issue.ByYear:
    """Each policy's death rate in policy year `k`."""
    table = np.array([class_rate(level)(age) for age in range(WHOLE_LIFE_AGE)])

    def rate(year: int | issue.Whole) -> issue.Vector:
        row = np.minimum(held["age"] + year - 1, WHOLE_LIFE_AGE - 1)
        result: issue.Vector = np.minimum(table[row, held["class"]] * held["rating"], 1.0)
        return result

    return rate


def level_term_book(count: int, seed: int) -> pl.DataFrame:
    """The level premium is 1.1 times the average prescribed death cost of the level period plus
    the policy fee, so the first premium after the period is several times as high."""
    draws = streams(count, seed, 11, 9)
    held = lives(draws, count, 60)
    level = draws[8].choice(LEVEL_PERIODS, count, p=[0.3, 0.5, 0.2])
    rate, total = deaths(held, PRESCRIBED), np.zeros(count)
    for year in range(1, max(LEVEL_PERIODS) + 1):
        total += np.where(year <= level, rate(year), 0.0)
    premium = np.round(1.1 * held["amount"] * total / level + POLICY_FEE, 2)
    cover = TERM_END_AGE - held["age"]
    return book(
        "UT",
        held,
        **{
            "Policy Term (Years)": cover,
            "Level Period (Years)": level,
            "Premium Payment Term": cover,
            "Premium Amount": premium,
            "Policy Fee": np.full(count, POLICY_FEE),
        },
    )


def whole_life_book(count: int, seed: int) -> pl.DataFrame:
    """Premiums for life, or for 20 years, at 1.1 times a net premium at 3.5%."""
    draws = streams(count, seed, 12, 9)
    held = lives(draws, count, 70)
    years = WHOLE_LIFE_AGE - held["age"]
    payments = np.where(draws[8].random(count) < 0.7, years, 20)
    net = issue.adjusted_premium(
        years=years,
        payments=payments,
        amount=held["amount"],
        rate=deaths(held, PRESCRIBED),
        interest=np.full(count, 0.035),
    )
    return book(
        "UW",
        held,
        **{
            "Policy Term (Years)": years,
            "Premium Payment Term": payments,
            "Premium Amount": np.round(1.1 * net, 2),
        },
    )


def save_runs(folder: Path, config: dict[str, Any], horizon: int) -> Path:
    """The valuation, its cases, and the reserves of the group on invented scenarios."""
    us_scenarios.exclusion_scenarios(folder / "us_exclusion_scenarios.csv", 12 * horizon)
    us_scenarios.stochastic_scenarios(folder / "us_scenarios.csv", 12 * horizon)
    settings = {
        "Exclusion_Scenario_File": "us_exclusion_scenarios.csv",
        "Scenario_File": "us_scenarios.csv",
        "Starting_Yield": 0.045,
        "Asset_Term_Years": us_scenarios.ASSET_TERM,
        "Reinvestment_Spread": 0.01,
        "Alternative_Spread": 0.009,
    }
    save(folder, "reserves", config, Run_Type="USReserves", US_Reserves=settings)
    return save_valuation_and_cases(folder, config, CASES)


def generate_level_term(
    folder: Path, count: int, seed: int, locations: Locations, horizon: int
) -> Path:
    locations = named_as_invented(own_tables(folder, locations, term_basis, LEVEL_TERM, PARAMETERS))
    level_term_book(count, seed).write_csv(folder / "policies.csv")
    books = {TERM_POLICY_TABLE: "policies.csv"}
    config = valuation_config(folder, LEVEL_TERM, horizon, locations, **books)
    return save_runs(folder, config, horizon)


def generate_whole_life(
    folder: Path, count: int, seed: int, locations: Locations, horizon: int
) -> Path:
    parameters = PARAMETERS | {CASH_VALUE_RATE_FLOOR: 0.02}
    locations = named_as_invented(
        own_tables(folder, locations, whole_life_basis, WHOLE_LIFE, parameters)
    )
    whole_life_book(count, seed).write_csv(folder / "policies.csv")
    books = {WHOLE_LIFE_POLICY_TABLE: "policies.csv"}
    config = valuation_config(folder, WHOLE_LIFE, horizon, locations, **books)
    return save_runs(folder, config, horizon)
