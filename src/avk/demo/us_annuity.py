"""Invented United States annuity demos: tables, seeded books and run files.

Every rate is invented, also the ones that stand for a published table or notice. See
docs/united-states.md for the method.
"""

from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from avk.demo import immediate_annuity, us_gaap, us_scenarios
from avk.demo.common import (
    CHANNELS,
    Locations,
    Put,
    channel_rows,
    own_tables,
    save,
    save_valuation_and_cases,
    step,
    streams,
    valuation_config,
    year_key_rows,
)
from avk.products.immediate_annuity.bindings import MORTALITY_TABLE
from avk.products.us_annuity.bindings import (
    FIXED,
    FIXED_POLICY_TABLE,
    FIXED_VALUATION_RATES,
    GUARANTEE_END_SURRENDERS,
    INCOME,
    INCOME_POLICY_TABLE,
    INCOME_VALUATION_RATES,
    MORTALITY_IMPROVEMENT,
    SURRENDER_CHARGES,
    SURRENDER_RATES,
    VALUATION_MORTALITY,
)

# VM-22 applies to valuations from 2026, so these books are valued a year after the others.
VALUED = date(2026, 12, 31)
CONTRACT_END_AGE, YOUNGEST = 95, 50
FIXED_HORIZON = CONTRACT_END_AGE - YOUNGEST + 1
INCOME_HORIZON = immediate_annuity.HORIZON
GUARANTEES = (3, 5, 7, 10)
FIRST_YEAR, LAST_YEAR = 2006, 2035
CURRENCY = pl.lit("USD").alias("Currency")
STREAMS = {FIXED: 210, INCOME: 211}
PARAMETERS = {
    "Inflation": 0.025,
    "prudent_margin_mortality": -0.05,
    "prudent_margin_expense": 0.05,
    "future_mortality_improvement": 0.005,
    "valuation_mortality_year": 2012.0,
}
FIXED_PARAMETERS = PARAMETERS | {
    "prudent_margin_lapse": 0.10,
    "crediting_spread": 0.015,
    "rate_response": 4.0,
    "rate_threshold": 0.005,
    "charge_deterrent": 5.0,
    "surrender_rate_maximum": 0.9,
    "maintenance_expense": 45.0,
    "account_expense": 0.0015,
}
INCOME_PARAMETERS = PARAMETERS | {
    "expense_per_payment": 2.5,
    "annuity_terminal_age": float(immediate_annuity.TERMINAL_AGE),
}


def shared_basis(put: Put) -> None:
    own = immediate_annuity.mortality_rows()
    put(MORTALITY_TABLE, own, "mortality")
    put(
        VALUATION_MORTALITY,
        [row | {"value": round(0.9 * row["value"], 6)} for row in own],
        "mortality",
    )
    put(
        MORTALITY_IMPROVEMENT,
        [
            row | {"value": step({0: 0.010, 80: 0.007, 95: 0.002, 105: 0.0}, row["age"])}
            for row in own
        ],
        "mortality",
    )


def fixed_basis(put: Put) -> None:
    shared_basis(put)
    rates = {1: 0.01, 2: 0.015, 3: 0.02, 5: 0.03, 8: 0.05, 11: 0.07}
    put(
        SURRENDER_RATES,
        channel_rows(30, lambda year, channel: step(rates, year) * (1 + 0.1 * channel)),
        "lapse",
    )
    put(
        SURRENDER_CHARGES,
        channel_rows(30, lambda year, channel: max(0.0, round(0.08 - 0.01 * (year - 1), 4))),
        "lapse",
    )
    ends = {3: 0.45, 5: 0.5, 7: 0.55, 10: 0.6}
    put(
        GUARANTEE_END_SURRENDERS,
        year_key_rows((1,), GUARANTEES, lambda _, key: {"extra_surrender_rate": ends[key]}),
        "ul_year_key",
    )
    put(
        FIXED_VALUATION_RATES,
        year_key_rows(
            range(FIRST_YEAR, LAST_YEAR + 1),
            GUARANTEES,
            lambda year, key: {
                "valuation_rate": 0.0375 + 0.0025 * (year % 3) - (0.0025 if key > 5 else 0.0)
            },
        ),
        "calendar_key",
    )


def income_basis(put: Put) -> None:
    shared_basis(put)
    put(
        INCOME_VALUATION_RATES,
        year_key_rows(
            range(FIRST_YEAR, LAST_YEAR + 1),
            range(1, 5),
            lambda year, quarter: {
                # One rate for the year before 2018, then one for each quarter and letter.
                f"rate_{letter}": 0.035 + 0.0025 * (year % 4)
                if year < 2018
                else 0.035 + 0.0025 * ((year + quarter) % 4) + 0.0025 * place
                for place, letter in enumerate("abcd")
            },
        ),
        "calendar_key",
    )


def start_dates(months: np.ndarray) -> pl.Series:
    """First-of-month start dates for months in force at the valuation date."""
    issued = VALUED.year * 12 + VALUED.month - months  # zero-based month of issue
    return pl.DataFrame({"m": issued}).select(
        pl.date(pl.col("m") // 12, pl.col("m") % 12 + 1, 1).dt.strftime("%Y-%m-%d").alias("m")
    )["m"]


def fixed_book(count: int, seed: int) -> pl.DataFrame:
    """Contracts issued in the 12 years before the valuation date, half of them in 2026."""
    draws = streams(count, seed, STREAMS[FIXED], 7)
    months = np.where(
        draws[0].random(count) < 0.5,
        draws[1].integers(1, 13, count),
        draws[1].integers(13, 145, count),
    )
    ages = draws[2].integers(YOUNGEST, 76, count)
    guarantee = draws[3].choice(GUARANTEES, count)
    credited = np.round(0.032 + 0.0005 * draws[4].integers(0, 31, count), 4)
    premium = draws[5].choice([25000.0, 50000.0, 100000.0, 250000.0], count)
    past = months > 12 * guarantee
    minimum = np.where(draws[6].random(count) < 0.5, 0.01, 0.015)
    return pl.DataFrame(
        {
            "Policy Number": np.char.add("FA", np.arange(count).astype(str)),
            "Policy Start Date": start_dates(months),
            "Age at Policy Start": ages,
            "Gender": draws[6].choice(["M", "F"], count),
            "Distribution Channel": draws[6].choice(CHANNELS, count),
            "Account Value": np.round(premium * (1 + credited) ** (months / 12), 2),
            "Credited Rate": np.where(past, 0.03, credited),
            "Minimum Rate": minimum,
            "Guarantee Period (Years)": guarantee,
            "Contract Period (Years)": CONTRACT_END_AGE - ages,
        }
    )


def income_book(count: int, seed: int) -> pl.DataFrame:
    """The immediate annuity's book, two in five contracts issued in 2026."""
    draws = streams(count, seed, STREAMS[INCOME], 2)
    book = immediate_annuity.book(count, seed)
    recent = start_dates(draws[0].integers(1, 13, count))
    chosen = (draws[1].random(count) < 0.4) & (book["Annuitant Status"] == "Alive").to_numpy()
    return book.with_columns(
        pl.when(pl.Series(chosen))
        .then(recent)
        .otherwise("Policy Start Date")
        .alias("Policy Start Date"),
        # A guarantee that has run out by the later valuation date leaves nothing to pay.
        pl.lit("Alive").alias("Annuitant Status"),
    )


def _save_runs(
    folder: Path,
    config: Mapping[str, Any],
    cases: Mapping[str, tuple[str, dict[str, float]]],
) -> Path:
    config = {**config, "Valuation_Date": VALUED.isoformat()}
    if config["Products_to_run"] == [INCOME]:
        us_gaap.save_gaap(folder, config)
    months = 12 * config["Projection_Term"]
    (folder / "INVENTED.txt").write_text(
        "Every rate and scenario in reserves.json and the files it names is invented.\n"
    )
    settings = {
        "Principle_Based_From": "2026-01-01",
        **us_scenarios.reserve_settings(
            folder, months, "invented_exclusion.csv", "invented_scenarios.csv"
        ),
        "Exclusion_Test": True,
        # A smaller invented materiality limit exercises the fixed stochastic reserve.
        "Exclusion_Limit": 0.01 if config["Products_to_run"] == [FIXED] else 0.06,
        "Improvement_Change": 0.01,
    }
    save(folder, "reserves", config, Run_Type="USAnnuityReserves", US_Annuity_Reserves=settings)
    return save_valuation_and_cases(folder, config, cases)


def generate_fixed_annuity(
    folder: Path, count: int, seed: int, locations: Locations, horizon: int
) -> Path:
    tables = own_tables(
        folder, locations, fixed_basis, FIXED, FIXED_PARAMETERS, modal_factors=False
    )
    tables.pop("premium_frequency_factors", None)
    fixed_book(count, seed).with_columns(CURRENCY).write_csv(folder / "policies.csv")
    config = valuation_config(
        folder, FIXED, horizon, tables, **{FIXED_POLICY_TABLE: "policies.csv"}
    )
    cases = {
        "surrenders up": ("lapse", {"Multiplicative": 1.5}),
        "interest down": ("interest", {"Additive": -0.01}),
    }
    return _save_runs(folder, config, cases)


def generate_income_annuity(
    folder: Path, count: int, seed: int, locations: Locations, horizon: int
) -> Path:
    tables = own_tables(
        folder, locations, income_basis, INCOME, INCOME_PARAMETERS, modal_factors=False
    )
    tables.pop("premium_frequency_factors", None)
    income_book(count, seed).with_columns(CURRENCY).write_csv(folder / "policies.csv")
    config = valuation_config(
        folder, INCOME, horizon, tables, **{INCOME_POLICY_TABLE: "policies.csv"}
    )
    cases = {
        "mortality decrease": ("mortality", {"Multiplicative": 0.85}),
        "interest down": ("interest", {"Additive": -0.01}),
    }
    return _save_runs(folder, config, cases)
