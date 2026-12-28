"""Invented immediate annuity demo: annuitant mortality, product parameters, a seeded book
of annuities in payment and the valuation and cases run files.

Every value is invented for teaching; the formulas are listed in `demo/README.md`. The book
is drawn with prefix-stable random streams and no loop over policies.
"""

from pathlib import Path

import numpy as np
import polars as pl

from avk.demo.common import (
    CURRENCY,
    Locations,
    Put,
    Rows,
    own_tables,
    save_valuation_and_cases,
    streams,
    valuation_config,
)
from avk.products.immediate_annuity.bindings import CODE, MORTALITY_TABLE, POLICY_TABLE

# Entry ages 55 to 75 reach the terminal age within the projection: 55 years from age 55.
TERMINAL_AGE = 110
HORIZON = 55
PARAMETERS = {
    "Inflation": 0.025,
    "prudent_margin_mortality": -0.10,
    "prudent_margin_expense": 0.10,
    "expense_per_payment": 2.5,
    "annuity_terminal_age": float(TERMINAL_AGE),
}
STREAM = 100  # the annuity book's random stream, apart from the other demo products


def annuitant_mortality(age: int) -> float:
    """Invented male annuitant mortality: Gompertz-Makeham from about 0.8% at age 65."""
    return float(min(0.65, 0.0002 + 0.0078 * np.exp(0.1085 * (age - 65))))


def mortality_rows() -> Rows:
    return [
        {"age": age, "field": field, "value": annuitant_mortality(age) * factor}
        for age in range(121)
        for field, factor in (("male", 1.0), ("female", 0.75))
    ]


def annuity_basis(put: Put) -> None:
    put(MORTALITY_TABLE, mortality_rows(), "mortality")


def book(count: int, seed: int) -> pl.DataFrame:
    """Annuities in payment issued from January 2006 to December 2025."""
    draws = streams(count, seed, STREAM, 7)
    ages = draws[0].integers(55, 76, count)
    gender = draws[1].choice(["M", "F"], count)
    issued = draws[2].integers(0, 240, count)  # months after January 2006
    start = pl.DataFrame({"m": issued}).select(
        pl.date(2006 + pl.col("m") // 12, pl.col("m") % 12 + 1, 1)
        .dt.strftime("%Y-%m-%d")
        .alias("m")
    )["m"]
    guarantee = draws[3].choice([0, 60, 120], count, p=[0.4, 0.35, 0.25])
    timing = np.where(draws[4].random(count) < 0.3, "Advance", "Arrears")
    premium = draws[5].choice([50000.0, 100000.0, 200000.0, 400000.0], count)
    # An invented annual payout rate: higher at older ages, lower for a longer guarantee.
    rate = 0.045 + 0.0015 * (ages - 55) - 0.0005 * guarantee / 12
    income = np.round(premium * rate / 12, 2)
    in_force = (2025 - 2006) * 12 + 12 - issued  # months in force at the valuation date
    deceased = (in_force < guarantee) & (draws[6].random(count) < 0.08)
    return pl.DataFrame(
        {
            "Policy Number": np.char.add("ANN", np.arange(count).astype(str)),
            "Policy Start Date": start,
            "Age at Policy Start": ages,
            "Gender": gender,
            "Single Premium": premium,
            "Monthly Income": income,
            "Guarantee Period (Months)": guarantee,
            "Payment Timing": timing,
            "Annuitant Status": np.where(deceased, "Deceased", "Alive"),
        }
    )


def generate_annuity(
    folder: Path, count: int, seed: int, locations: Locations, horizon: int
) -> Path:
    """Write the annuity tables, the book and the valuation and cases run files."""
    tables = own_tables(folder, locations, annuity_basis, CODE, PARAMETERS, modal_factors=False)
    used = {n: tables[n] for n in (MORTALITY_TABLE, "interest_rates", "product_parameters")}
    book(count, seed).with_columns(CURRENCY).write_csv(folder / "policies.csv")
    books = {POLICY_TABLE: "policies.csv"}
    return save_valuation_and_cases(
        folder,
        valuation_config(folder, CODE, horizon, used, **books),
        {
            "mortality decrease": ("mortality", {"Multiplicative": 0.85}),
            "interest down": ("interest", {"Additive": -0.01}),
        },
    )
