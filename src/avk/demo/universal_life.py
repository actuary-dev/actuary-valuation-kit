"""Invented universal life demo: the basis tables, parameters, seeded book and run files.

Every value is invented for teaching (see demo/README.md and docs/products/universal-life.md).
The basis tables use plain arithmetic on decimal constants, so the written files are
identical on every platform; book amounts are rounded to whole currency units.
"""

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from avk.demo.mortality import base_mortality
from avk.demo.savings import own_tables
from avk.products.universal_life.bindings import (
    CODE,
    COI_RATES,
    COMMISSIONS,
    EXPENSES,
    POLICY_TABLE,
    PREMIUM_PATTERNS,
    SURRENDER_CHARGES,
    SURRENDER_RATES,
)

Put = Callable[[str, list[dict[str, Any]], str], None]
TABLES = (COI_RATES, SURRENDER_RATES, SURRENDER_CHARGES, COMMISSIONS, PREMIUM_PATTERNS, EXPENSES)
YEARS = 32  # policy-year rows of the year-keyed tables
VALUATION = date(2025, 12, 31)
# Instalment per unit of annual premium: modal loadings for more frequent payment.
MODAL_FACTORS = {1: 1.0, 2: 0.51, 4: 0.2575, 12: 0.0875}
PARAMETERS = {
    "Inflation": 0.025,
    "Tax Rate": 0.20,
    "profit_transfer_rate": 0.015,
    "prudent_margin_mortality": 0.12,
    "prudent_margin_lapse": -0.10,
    "prudent_margin_expense": 0.10,
    "reserve_capital_factor": 0.04,
    "sum_at_risk_capital_factor": 0.003,
    "reserve_reinsurance_credit_floor": 0.85,
    "sum_at_risk_reinsurance_credit_floor": 0.5,
    "target_capital_ratio": 1.5,
    "lapses_after_payment_term": 1.0,
    "renewal_premium_expense_after_payment_term": 0.0,
    "premium_load": 0.05,
    "monthly_policy_fee": 6.0,
    "crediting_spread": 0.015,
    "crediting_floor_applies": 1.0,
    "grace_period_months": 2.0,
}
# The cost-of-insurance rate per unit of net amount at risk: the demo mortality loaded by 25%.
COI_LOADING = 1.25
# Premium patterns: the share of the planned premium paid in each policy year.
PATTERNS = {
    0: "every planned premium",
    1: "planned premiums for five years, then none",
    2: "planned premiums for five years, then half",
    3: "no premium after the first year",
}
# Minimum credited rates by issue year: contracts sold when rates were higher carry a higher
# floor. With the demo curves the declared rate is 4.0% - 1.5% = 2.5% a year, so the 3%
# floor binds on the deterministic path and the lower floors bind only when rates fall.
FLOORS = ((2012, 0.03), (2019, 0.02), (9999, 0.01))


def premium_fraction(year: int, pattern: int) -> float:
    """The invented premium pattern: the share of the planned premium paid in a policy year."""
    if pattern == 0:
        return 1.0
    if pattern == 1:
        return 1.0 if year <= 5 else 0.0
    if pattern == 2:
        return 1.0 if year <= 5 else 0.5
    return 1.0 if year == 1 else 0.0


def surrender_rate(year: int) -> float:
    """Invented annual surrender rate by policy year (channel 0)."""
    return 0.07 if year == 1 else 0.05 if year == 2 else 0.04 if year <= 5 else 0.03


def surrender_charge(year: int) -> float:
    """Invented surrender charge on the account: 10% in year 1, one point less each year,
    none from year 11."""
    return max(0.0, 0.11 - 0.01 * year)


def commission_rate(year: int) -> float:
    """Invented commission on premiums paid (channel 0)."""
    return 0.30 if year == 1 else 0.05 if year <= 3 else 0.02


def universal_life_basis(put: Put) -> None:
    """Write the universal life's tables (only its own demo folder holds them)."""
    put(
        COI_RATES,
        [
            {
                "age": age,
                "field": field,
                "value": min(1.0, base_mortality(age) * sex * COI_LOADING),
            }
            for age in range(121)
            for field, sex in (("male", 1.0), ("female", 0.82), ("transgender", 0.91))
        ],
        "mortality",
    )
    channels = (0, 1)
    put(
        SURRENDER_RATES,
        [
            {"year": y, "channel": c, "value": surrender_rate(y) + 0.005 * c}
            for y in range(1, YEARS + 1)
            for c in channels
        ],
        "lapse",
    )
    put(
        SURRENDER_CHARGES,
        [
            {"year": y, "channel": c, "value": surrender_charge(y)}
            for y in range(1, YEARS + 1)
            for c in channels
        ],
        "lapse",
    )
    put(
        COMMISSIONS,
        [
            {"year": y, "channel": c, "value": commission_rate(y) + 0.005 * c}
            for y in range(1, YEARS + 1)
            for c in channels
        ],
        "commission",
    )
    put(
        PREMIUM_PATTERNS,
        [
            {
                "year": y,
                "key": k,
                "field": "premium_fraction",
                "value": premium_fraction(y, k),
            }
            for y in range(1, YEARS + 1)
            for k in PATTERNS
        ],
        "ul_year_key",
    )
    initial = [
        {"section": "initial", "index": face, "field": field, "value": value}
        for face in (0.0, 2000000.0)
        for field, value in (("sa", face), ("of_prem", 0.05), ("fixed", 150.0), ("of_sa", 0.0001))
    ]
    renewal = [
        {"section": "renewal", "index": 0.0, "field": field, "value": value}
        for field, value in (("fixed_expenses", 48.0), ("claim_expenses", 0.002), ("of_prem", 0.01))
    ]
    put(EXPENSES, initial + renewal, "expenses")


def frequency_rows() -> list[dict[str, Any]]:
    """The universal life's modal factors, as rows of the shared premium frequency table."""
    return [
        {"frequency": frequency, "field": CODE.lower(), "value": factor}
        for frequency, factor in MODAL_FACTORS.items()
    ]


def parameter_rows() -> list[dict[str, Any]]:
    return [
        {"product": CODE, "parameter": key, "value": value} for key, value in PARAMETERS.items()
    ]


def universal_life_book(count: int, seed: int) -> pl.DataFrame:
    """Prefix-stable independent random streams, with no loop over policies.

    The opening account is invented, not projected: the planned premiums the pattern paid to
    the valuation date, less 12% of them for charges, grown at 2.5% a year for half the time
    in force. Every 200th policy in force is in its first month of grace with an empty account
    on premium pattern 3 (no premium after policy year 1), so past year 1 it lapses in the
    first projected month unless it dies first; new business (5%) starts after the valuation
    date with no account.
    """
    if count <= 0:
        raise ValueError("require a positive policy count")
    streams = [np.random.default_rng(s) for s in np.random.SeedSequence([seed, 10]).spawn(10)]
    ages = streams[0].integers(25, 61, count)
    terms = streams[1].integers(10, 31, count)
    payment_terms = np.where(streams[2].random(count) < 0.8, terms, np.minimum(terms, 10))
    premium = streams[3].choice([1200.0, 2400.0, 6000.0, 12000.0], count)
    frequency = streams[4].choice([1, 2, 4, 12], count, p=[0.4, 0.1, 0.15, 0.35])
    gender = streams[5].choice(["M", "F"], count)
    channel = streams[6].integers(0, 2, count)
    pattern = streams[7].choice([0, 1, 2, 3], count, p=[0.6, 0.15, 0.15, 0.1])
    face = np.round(premium * streams[8].choice([15.0, 25.0, 40.0], count), -3)
    option = np.where(streams[9].random(count) < 0.7, "Level", "Increasing")
    # Months in force at the valuation date (the valuation month counts): from 1 to one month
    # before maturity, at most 20 years; 5% are new business issued after the valuation date.
    shared = np.random.default_rng(np.random.SeedSequence([seed, 10, 1]))
    elapsed = 1 + np.floor(shared.random(count) * np.minimum(terms * 12 - 1, 240)).astype(int)
    future = shared.random(count) < 0.05
    duration = np.where(future, -1, elapsed)
    months = VALUATION.year * 12 + VALUATION.month - duration  # zero-based month of issue
    issue_year = months // 12
    starts = pl.DataFrame({"year": issue_year, "month": months % 12 + 1}).select(
        pl.date("year", "month", 1).dt.strftime("%Y-%m-%d")
    )
    floor = np.select(
        [issue_year < FLOORS[0][0], issue_year < FLOORS[1][0]],
        [FLOORS[0][1], FLOORS[1][1]],
        FLOORS[2][1],
    )
    # Planned annual premiums paid to date: whole policy years elapsed, within the payment
    # term, each at the pattern's fraction.
    years_paid = np.minimum(np.maximum(duration, 0) / 12, payment_terms)
    fractions = np.array([[premium_fraction(y, k) for k in PATTERNS] for y in range(1, YEARS + 1)])
    cumulative = np.vstack([np.zeros(len(PATTERNS)), np.cumsum(fractions, axis=0)])
    whole = np.floor(years_paid).astype(int)
    paid_years = (
        cumulative[whole, pattern]
        + (years_paid - whole) * fractions[np.minimum(whole, YEARS - 1), pattern]
    )
    account = np.round(premium * paid_years * 0.88 * 1.025 ** (years_paid / 2))
    in_grace = (~future) & (np.arange(count) % 200 == 199)
    account = np.where(future | in_grace, 0.0, account)
    pattern = np.where(in_grace, 3, pattern)
    ids = np.char.add("UL", np.arange(count).astype(str))
    return pl.DataFrame(
        {
            "Policy Number": ids,
            "Policy Start Date": starts.to_series(),
            "Policy Term (Years)": terms,
            "Premium Payment Term": payment_terms,
            "Age at Policy Start": ages,
            "Gender": gender,
            "Distribution Channel": channel,
            "Face Amount": face,
            "Death Benefit Option": option,
            "Planned Premium": premium,
            "Premium Frequency": frequency,
            "Premium Pattern": pattern,
            "Account Value": account,
            "Minimum Credited Rate": floor,
            "Grace Months Elapsed": in_grace.astype(int),
        }
    )


def generate_universal_life(
    folder: Path, count: int, seed: int, locations: dict[str, dict[str, str]], horizon: int
) -> Path:
    """Write the universal life's own tables, the book and the Valuation, Cases and
    stochastic guarantee run files."""
    locations = own_tables(
        folder, locations, universal_life_basis, parameter_rows(), frequency_rows()
    )
    universal_life_book(count, seed).write_csv(folder / "policies.csv")
    inputs: dict[str, Any] = {
        "Replace": {**locations, POLICY_TABLE: {"Path": str(folder / "policies.csv")}}
    }
    config = {
        "Valuation_Date": VALUATION.isoformat(),
        "fiscal_start_month": 1,
        "Projection_Term": horizon,
        "Run_Type": "Valuation",
        "Products_to_run": [CODE],
        "Output_path": str(folder / "output/valuation"),
        "Output_seriatim_cf_flag": 0,
        "Batch_Size": 8192,
        "Inputs": inputs,
    }
    result = folder / "valuation.json"
    result.write_text(json.dumps(config, indent=2) + "\n")
    cases = {
        **config,
        "Output_path": str(folder / "output/cases"),
        "Cases": [
            {"Name": "mortality increase", "Shocks": {"mortality": {"Multiplicative": 1.15}}},
            {"Name": "surrender increase", "Shocks": {"lapse": {"Multiplicative": 1.5}}},
        ],
    }
    (folder / "cases.json").write_text(json.dumps(cases, indent=2) + "\n")
    # Risk-neutral Hull-White paths for the paired guarantee cost (avk guarantee-cost).
    stochastic = {
        **config,
        "Output_path": str(folder / "output/guarantee"),
        "Output_Request": {"Aggregate_Only": True},
        "Inputs": {
            **inputs,
            "Scenarios": {
                "Source": "generator",
                "Generator": "HullWhiteRatesESG",
                "Settings": {
                    "Scenarios": 200,
                    "Seed": 2026,
                    "Measure": "risk_neutral",
                    "Mean_Reversion": 0.05,
                    "Volatility": 0.01,
                },
            },
        },
    }
    (folder / "guarantee.json").write_text(json.dumps(stochastic, indent=2) + "\n")
    return result
