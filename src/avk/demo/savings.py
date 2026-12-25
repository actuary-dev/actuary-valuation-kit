"""Invented savings demo: the non-participating endowment's basis tables, parameters, seeded
book and run files.

Every value is invented for teaching (see demo/README.md and docs/products/savings.md). The
basis tables use plain arithmetic on decimal constants, so the written files are identical on
every platform; book amounts are rounded to whole currency units.
"""

from pathlib import Path

import numpy as np
import polars as pl

from avk.demo.common import (
    CURRENCY,
    Locations,
    Put,
    channel_rows,
    expense_rows,
    issue_dates,
    modal_instalment,
    own_tables,
    save_valuation_and_cases,
    step,
    streams,
    valuation_config,
    year_key_rows,
)
from avk.products.savings.bindings import (
    COMMISSIONS,
    ENDOWMENT,
    ENDOWMENT_POLICY_TABLE,
    EXPENSES,
    SURRENDER_RATES,
    SURRENDER_VALUES,
)

YEARS = 32  # policy-year rows of the surrender, commission and surrender-value tables
MAX_PAYMENT_TERM = 30  # surrender-value keys: every premium payment term from 1 year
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
    "death_benefit_premium_multiple": 1.05,
    "lapses_after_payment_term": 1.0,
    "renewal_premium_expense_after_payment_term": 0.0,
}
# Guaranteed maturity benefit: annual premiums accumulated to maturity at this invented rate.
MATURITY_ACCUMULATION = 1.03
DEATH_PREMIUM_MULTIPLE = 10  # guaranteed death sum assured per unit of annual premium


# Invented annual rates of channel 0 by the policy year they start in; channel 1 adds 0.5%.
SURRENDERS = {1: 0.08, 2: 0.06, 3: 0.05, 4: 0.04, 6: 0.03}
COMMISSION = {1: 0.15, 2: 0.075, 3: 0.05, 4: 0.03}


def surrender_value_factor(year: int, payment_term: int) -> float:
    """Invented surrender value factor on premiums paid: none in year 1, 30% in year 2, 35% in
    year 3, 50% in years 4-7, then 4 points a year to 90%; limited premium terms of up to
    7 years add 5 points from year 4."""
    if year == 1:
        return 0.0
    base = 0.30 if year == 2 else 0.35 if year == 3 else min(0.90, 0.50 + 0.04 * max(year - 7, 0))
    return base + (0.05 if payment_term <= 7 and year >= 4 else 0.0)


def savings_basis(put: Put) -> None:
    """Write the endowment's tables (only the savings demo folders hold them)."""
    put(SURRENDER_RATES, channel_rows(YEARS, lambda y, c: step(SURRENDERS, y) + 0.005 * c), "lapse")
    commissions = channel_rows(YEARS, lambda y, c: step(COMMISSION, y) + 0.005 * c)
    put(COMMISSIONS, commissions, "commission")
    factors = year_key_rows(
        range(1, YEARS + 1),
        range(1, MAX_PAYMENT_TERM + 1),
        lambda y, term: {"surrender_value_factor": surrender_value_factor(y, term)},
    )
    put(SURRENDER_VALUES, factors, "ul_year_key")
    initial = {"of_prem": 0.05, "fixed": 150.0, "of_sa": 0.0002}
    renewal = {"fixed_expenses": 36.0, "claim_expenses": 0.002, "of_prem": 0.01}
    put(EXPENSES, expense_rows(1000000.0, initial, renewal), "expenses")


def instalments_paid(
    duration: np.ndarray, frequency: np.ndarray, payment_term: np.ndarray
) -> np.ndarray:
    """Instalments paid from issue to the valuation month: every one that fell due."""
    period = 12 // frequency
    last = np.minimum(duration, payment_term * 12)
    return np.where(last >= 1, (last - 1) // period + 1, 0)


def endowment_book(count: int, seed: int) -> pl.DataFrame:
    """Prefix-stable independent random streams, with no loop over policies."""
    draws = streams(count, seed, 9, 9)
    ages = draws[0].integers(20, 56, count)
    terms = draws[1].integers(10, 26, count)
    choice = np.arange(count) % 5
    payment_terms = np.where(
        choice == 0, terms, np.minimum(terms, np.take([0, 5, 7, 10, 12], choice))
    )
    premium = draws[2].choice([6000.0, 12000.0, 24000.0, 48000.0], count)
    frequency = draws[3].choice([1, 2, 4, 12], count, p=[0.5, 0.1, 0.15, 0.25])
    gender = draws[4].choice(["M", "F"], count)
    channel = draws[5].integers(0, 2, count)
    # Months in force at the valuation date (the valuation month counts): from 1 to one month
    # before maturity, at most 15 years; 5% are new business issued after the valuation date.
    elapsed = 1 + np.floor(draws[6].random(count) * np.minimum(terms * 12 - 1, 180)).astype(int)
    future = draws[7].random(count) < 0.05
    duration = np.where(future, -1, elapsed)
    # Each annual premium k (k = 0 .. payment term - 1) accumulates for (term - k) years.
    growth = np.cumsum(np.concatenate([[0.0], MATURITY_ACCUMULATION ** np.arange(40.0)]))
    accumulation = growth[terms + 1] - growth[terms - payment_terms + 1]
    maturity = np.round(premium * accumulation, -1)
    paid = instalments_paid(duration, frequency, payment_terms) * modal_instalment(
        premium, frequency
    )
    ids = np.char.add("SAV", np.arange(count).astype(str))
    return pl.DataFrame(
        {
            "Policy Number": ids,
            "Policy Start Date": issue_dates(duration)[1],
            "Policy Term (Years)": terms,
            "Premium Payment Term": payment_terms,
            "Age at Policy Start": ages,
            "Gender": gender,
            "Distribution Channel": channel,
            "Premium Amount": premium,
            "Premium Frequency": frequency,
            "Maturity Sum Assured": maturity,
            "Death Sum Assured": premium * DEATH_PREMIUM_MULTIPLE,
            "Premiums Paid to Date": np.round(paid, 2),
        }
    )


def generate_endowment(
    folder: Path, count: int, seed: int, locations: Locations, horizon: int
) -> Path:
    """Write the endowment's tables, the book and the Valuation and Cases run files."""
    locations = own_tables(folder, locations, savings_basis, ENDOWMENT, PARAMETERS)
    endowment_book(count, seed).with_columns(CURRENCY).write_csv(folder / "policies.csv")
    books = {ENDOWMENT_POLICY_TABLE: "policies.csv"}
    return save_valuation_and_cases(
        folder,
        valuation_config(folder, ENDOWMENT, horizon, locations, **books),
        {
            "mortality increase": ("mortality", {"Multiplicative": 1.15}),
            "surrender increase": ("lapse", {"Multiplicative": 1.5}),
        },
    )
