"""Invented savings demo: the non-participating endowment's basis tables, parameters, seeded
book and run files.

Every value is invented for teaching (see demo/README.md and docs/products/savings.md). The
basis tables use plain arithmetic on decimal constants, so the written files are identical on
every platform; book amounts are rounded to whole currency units.
"""

import json
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from avk.products.savings.bindings import (
    COMMISSIONS,
    ENDOWMENT,
    ENDOWMENT_POLICY_TABLE,
    EXPENSES,
    SURRENDER_RATES,
    SURRENDER_VALUES,
)

Put = Callable[[str, list[dict[str, Any]], str], None]
TABLES = (SURRENDER_RATES, COMMISSIONS, SURRENDER_VALUES, EXPENSES)
YEARS = 32  # policy-year rows of the surrender, commission and surrender-value tables
MAX_PAYMENT_TERM = 30  # surrender-value keys: every premium payment term from 1 year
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
    "death_benefit_premium_multiple": 1.05,
    "lapses_after_payment_term": 1.0,
    "renewal_premium_expense_after_payment_term": 0.0,
}
# Guaranteed maturity benefit: annual premiums accumulated to maturity at this invented rate.
MATURITY_ACCUMULATION = 1.03
DEATH_PREMIUM_MULTIPLE = 10  # guaranteed death sum assured per unit of annual premium


def surrender_rate(year: int) -> float:
    """Invented annual surrender rate by policy year (channel 0)."""
    return (
        0.08
        if year == 1
        else 0.06
        if year == 2
        else 0.05
        if year == 3
        else (0.04 if year <= 5 else 0.03)
    )


def commission_rate(year: int) -> float:
    """Invented commission rate by policy year (channel 0)."""
    return 0.15 if year == 1 else 0.075 if year == 2 else 0.05 if year == 3 else 0.03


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
    put(
        SURRENDER_RATES,
        [
            {"year": y, "channel": c, "value": surrender_rate(y) + 0.005 * c}
            for y in range(1, YEARS + 1)
            for c in (0, 1)
        ],
        "lapse",
    )
    put(
        COMMISSIONS,
        [
            {"year": y, "channel": c, "value": commission_rate(y) + 0.005 * c}
            for y in range(1, YEARS + 1)
            for c in (0, 1)
        ],
        "commission",
    )
    put(
        SURRENDER_VALUES,
        [
            {
                "year": y,
                "key": k,
                "field": "surrender_value_factor",
                "value": surrender_value_factor(y, k),
            }
            for y in range(1, YEARS + 1)
            for k in range(1, MAX_PAYMENT_TERM + 1)
        ],
        "ul_year_key",
    )
    initial = [
        {"section": "initial", "index": sa, "field": field, "value": value}
        for sa in (0.0, 1000000.0)
        for field, value in (("sa", sa), ("of_prem", 0.05), ("fixed", 150.0), ("of_sa", 0.0002))
    ]
    renewal = [
        {"section": "renewal", "index": 0.0, "field": field, "value": value}
        for field, value in (("fixed_expenses", 36.0), ("claim_expenses", 0.002), ("of_prem", 0.01))
    ]
    put(EXPENSES, initial + renewal, "expenses")


def frequency_rows() -> list[dict[str, Any]]:
    """The endowment's modal factors, as rows of the shared premium frequency table."""
    return [
        {"frequency": frequency, "field": ENDOWMENT.lower(), "value": factor}
        for frequency, factor in MODAL_FACTORS.items()
    ]


def parameter_rows() -> list[dict[str, Any]]:
    return [
        {"product": ENDOWMENT, "parameter": key, "value": value}
        for key, value in PARAMETERS.items()
    ]


def instalments_paid(
    duration: np.ndarray, frequency: np.ndarray, payment_term: np.ndarray
) -> np.ndarray:
    """Instalments paid from issue to the valuation month: every one that fell due."""
    period = 12 // frequency
    last = np.minimum(duration, payment_term * 12)
    return np.where(last >= 1, (last - 1) // period + 1, 0)


def endowment_book(count: int, seed: int) -> pl.DataFrame:
    """Prefix-stable independent random streams, with no loop over policies."""
    if count <= 0:
        raise ValueError("require a positive policy count")
    streams = [np.random.default_rng(s) for s in np.random.SeedSequence([seed, 9]).spawn(9)]
    ages = streams[0].integers(20, 56, count)
    terms = streams[1].integers(10, 26, count)
    choice = np.arange(count) % 5
    payment_terms = np.where(
        choice == 0, terms, np.minimum(terms, np.take([0, 5, 7, 10, 12], choice))
    )
    premium = streams[2].choice([6000.0, 12000.0, 24000.0, 48000.0], count)
    frequency = streams[3].choice([1, 2, 4, 12], count, p=[0.5, 0.1, 0.15, 0.25])
    gender = streams[4].choice(["M", "F"], count)
    channel = streams[5].integers(0, 2, count)
    # Months in force at the valuation date (the valuation month counts): from 1 to one month
    # before maturity, at most 15 years; 5% are new business issued after the valuation date.
    elapsed = 1 + np.floor(streams[6].random(count) * np.minimum(terms * 12 - 1, 180)).astype(int)
    future = streams[7].random(count) < 0.05
    duration = np.where(future, -1, elapsed)
    months = VALUATION.year * 12 + VALUATION.month - duration  # zero-based month of issue
    starts = pl.DataFrame({"year": months // 12, "month": months % 12 + 1}).select(
        pl.date("year", "month", 1).dt.strftime("%Y-%m-%d")
    )
    # Each annual premium k (k = 0 .. payment term - 1) accumulates for (term - k) years.
    growth = np.cumsum(np.concatenate([[0.0], MATURITY_ACCUMULATION ** np.arange(40.0)]))
    accumulation = growth[terms + 1] - growth[terms - payment_terms + 1]
    maturity = np.round(premium * accumulation, -1)
    modal = np.zeros(13)
    for frequency_key, factor in MODAL_FACTORS.items():
        modal[frequency_key] = factor
    paid = instalments_paid(duration, frequency, payment_terms) * np.round(
        premium * modal[frequency], 2
    )
    ids = np.char.add("SAV", np.arange(count).astype(str))
    return pl.DataFrame(
        {
            "Policy Number": ids,
            "Policy Start Date": starts.to_series(),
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


def own_tables(
    folder: Path,
    locations: dict[str, dict[str, str]],
    write: Callable[[Put], None],
    parameters: list[dict[str, Any]],
    frequencies: list[dict[str, Any]],
) -> dict[str, dict[str, str]]:
    """Write a savings product's own tables into its demo folder and append its column to
    the shared parameter and modal factor tables there; other products' folders never hold
    them. Returns the run file's input locations."""
    tables = dict(locations)
    basis = folder / "basis"

    def put(name: str, rows: list[dict[str, Any]], fmt: str) -> None:
        path = basis / f"{name}.csv"
        pl.DataFrame(rows).write_csv(path)
        tables[name] = {"Path": str(path), "Format": f"avk_{fmt}_v1"}

    write(put)
    for name, rows in (
        ("product_parameters", parameters),
        ("premium_frequency_factors", frequencies),
    ):
        path = Path(locations[name]["Path"])
        pl.concat([pl.read_csv(path), pl.DataFrame(rows)]).write_csv(path)
    return tables


def generate_endowment(
    folder: Path, count: int, seed: int, locations: dict[str, dict[str, str]], horizon: int
) -> Path:
    """Write the endowment's tables, the book and the Valuation and Cases run files."""
    locations = own_tables(folder, locations, savings_basis, parameter_rows(), frequency_rows())
    endowment_book(count, seed).write_csv(folder / "policies.csv")
    config = {
        "Valuation_Date": VALUATION.isoformat(),
        "fiscal_start_month": 1,
        "Projection_Term": horizon,
        "Run_Type": "Valuation",
        "Products_to_run": [ENDOWMENT],
        "Output_path": str(folder / "output/valuation"),
        "Output_seriatim_cf_flag": 0,
        "Batch_Size": 8192,
        "Inputs": {
            "Replace": {**locations, ENDOWMENT_POLICY_TABLE: {"Path": str(folder / "policies.csv")}}
        },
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
    return result
