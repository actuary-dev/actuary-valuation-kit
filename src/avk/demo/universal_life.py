"""Invented universal life demo: the basis tables, parameters, seeded book and run files.

Every value is invented for teaching (see demo/README.md and docs/products/universal-life.md).
The basis tables use plain arithmetic on decimal constants, so the written files are
identical on every platform; book amounts are rounded to whole currency units.
"""

from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from avk.demo.common import (
    CURRENCY,
    MORTALITY_BY_SEX,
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

YEARS = 32  # policy-year rows of the year-keyed tables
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
# Premium patterns: the share of the planned premium paid, by the policy year it starts in.
PATTERNS = {
    0: {1: 1.0},  # every planned premium
    1: {1: 1.0, 6: 0.0},  # planned premiums for five years, then none
    2: {1: 1.0, 6: 0.5},  # planned premiums for five years, then half
    3: {1: 1.0, 2: 0.0},  # no premium after the first year
}
# Invented annual rates of channel 0 by the policy year they start in; channel 1 adds 0.5%.
SURRENDERS = {1: 0.07, 2: 0.05, 3: 0.04, 6: 0.03}
COMMISSION = {1: 0.30, 2: 0.05, 4: 0.02}
# Minimum credited rates by issue year: contracts sold when rates were higher carry a higher
# floor. With the demo curves the declared rate is 4.0% - 1.5% = 2.5% a year, so the 3%
# floor binds on the deterministic path and the lower floors bind only when rates fall.
FLOORS = ((2012, 0.03), (2019, 0.02), (9999, 0.01))


def surrender_charge(year: int) -> float:
    """Invented surrender charge on the account: 10% in year 1, one point less each year,
    none from year 11."""
    return max(0.0, 0.11 - 0.01 * year)


def universal_life_basis(put: Put) -> None:
    """Write the universal life's tables (only its own demo folder holds them)."""
    insurance = [
        {"age": age, "field": field, "value": min(1.0, base_mortality(age) * sex * COI_LOADING)}
        for age in range(121)
        for field, sex in MORTALITY_BY_SEX
    ]
    put(COI_RATES, insurance, "mortality")
    put(SURRENDER_RATES, channel_rows(YEARS, lambda y, c: step(SURRENDERS, y) + 0.005 * c), "lapse")
    put(SURRENDER_CHARGES, channel_rows(YEARS, lambda y, c: surrender_charge(y)), "lapse")
    commissions = channel_rows(YEARS, lambda y, c: step(COMMISSION, y) + 0.005 * c)
    put(COMMISSIONS, commissions, "commission")
    fractions = year_key_rows(
        range(1, YEARS + 1), PATTERNS, lambda y, k: {"premium_fraction": step(PATTERNS[k], y)}
    )
    put(PREMIUM_PATTERNS, fractions, "ul_year_key")
    initial = {"of_prem": 0.05, "fixed": 150.0, "of_sa": 0.0001}
    renewal = {"fixed_expenses": 48.0, "claim_expenses": 0.002, "of_prem": 0.01}
    put(EXPENSES, expense_rows(2000000.0, initial, renewal), "expenses")


def universal_life_book(count: int, seed: int) -> pl.DataFrame:
    """Prefix-stable independent random streams, with no loop over policies.

    The opening account is invented, not projected: the planned premiums the pattern paid to
    the valuation date, less 12% of them for charges, grown at 2.5% a year for half the time
    in force. Every 200th policy in force is in its first month of grace with an empty account
    on premium pattern 3 (no premium after policy year 1), so past year 1 it lapses in the
    first projected month unless it dies first; new business (5%) starts after the valuation
    date with no account.
    """
    draws = streams(count, seed, 10, 10)
    ages = draws[0].integers(25, 61, count)
    terms = draws[1].integers(10, 31, count)
    payment_terms = np.where(draws[2].random(count) < 0.8, terms, np.minimum(terms, 10))
    premium = draws[3].choice([1200.0, 2400.0, 6000.0, 12000.0], count)
    frequency = draws[4].choice([1, 2, 4, 12], count, p=[0.4, 0.1, 0.15, 0.35])
    gender = draws[5].choice(["M", "F"], count)
    channel = draws[6].integers(0, 2, count)
    pattern = draws[7].choice([0, 1, 2, 3], count, p=[0.6, 0.15, 0.15, 0.1])
    face = np.round(premium * draws[8].choice([15.0, 25.0, 40.0], count), -3)
    option = np.where(draws[9].random(count) < 0.7, "Level", "Increasing")
    # Months in force at the valuation date (the valuation month counts): from 1 to one month
    # before maturity, at most 20 years; 5% are new business issued after the valuation date.
    shared = np.random.default_rng(np.random.SeedSequence([seed, 10, 1]))
    elapsed = 1 + np.floor(shared.random(count) * np.minimum(terms * 12 - 1, 240)).astype(int)
    future = shared.random(count) < 0.05
    duration = np.where(future, -1, elapsed)
    issue_year, starts = issue_dates(duration)
    floor = np.select(
        [issue_year < FLOORS[0][0], issue_year < FLOORS[1][0]],
        [FLOORS[0][1], FLOORS[1][1]],
        FLOORS[2][1],
    )
    # Planned annual premiums paid to date: whole policy years elapsed, within the payment
    # term, each at the pattern's fraction.
    years_paid = np.minimum(np.maximum(duration, 0) / 12, payment_terms)
    fractions = np.array([[step(p, y) for p in PATTERNS.values()] for y in range(1, YEARS + 1)])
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
            "Policy Start Date": starts,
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
    folder: Path, count: int, seed: int, locations: Locations, horizon: int
) -> Path:
    """Write the universal life's own tables, the book and the Valuation, Cases and
    stochastic guarantee run files."""
    locations = own_tables(folder, locations, universal_life_basis, CODE, PARAMETERS)
    universal_life_book(count, seed).with_columns(CURRENCY).write_csv(folder / "policies.csv")
    books = {POLICY_TABLE: "policies.csv"}
    config = valuation_config(folder, CODE, horizon, locations, **books)
    # Risk-neutral Hull-White paths for the paired guarantee cost (avk guarantee-cost).
    scenarios: dict[str, Any] = {
        "Source": "generator",
        "Generator": "HullWhiteRatesESG",
        "Settings": {
            "Scenarios": 200,
            "Seed": 2026,
            "Measure": "risk_neutral",
            "Mean_Reversion": 0.05,
            "Volatility": 0.01,
        },
    }
    save(
        folder,
        "guarantee",
        config,
        Output_Request={"Aggregate_Only": True},
        Inputs=config["Inputs"] | {"Scenarios": scenarios},
    )
    return save_valuation_and_cases(
        folder,
        config,
        {
            "mortality increase": ("mortality", {"Multiplicative": 1.15}),
            "surrender increase": ("lapse", {"Multiplicative": 1.5}),
        },
    )
