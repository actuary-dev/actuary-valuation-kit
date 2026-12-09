"""Invented immediate annuity demo: annuitant mortality, product parameters, a seeded book
of annuities in payment and the valuation and cases run files.

Every value is invented for teaching; the formulas are listed in `demo/README.md`. The book
is drawn with prefix-stable random streams and no loop over policies.
"""

import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from avk.products.immediate_annuity.bindings import CODE, MORTALITY_TABLE, POLICY_TABLE

VALUATION = "2025-12-31"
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


def mortality_rows() -> list[dict[str, Any]]:
    return [
        {"age": age, "field": field, "value": annuitant_mortality(age) * factor}
        for age in range(121)
        for field, factor in (("male", 1.0), ("female", 0.75))
    ]


def parameter_rows() -> list[dict[str, Any]]:
    return [
        {"product": CODE, "parameter": key, "value": value} for key, value in PARAMETERS.items()
    ]


def book(count: int, seed: int) -> pl.DataFrame:
    """Annuities in payment issued from January 2006 to December 2025."""
    if count <= 0:
        raise ValueError("require a positive policy count")
    streams = [np.random.default_rng(s) for s in np.random.SeedSequence([seed, STREAM]).spawn(7)]
    ages = streams[0].integers(55, 76, count)
    gender = streams[1].choice(["M", "F"], count)
    issued = streams[2].integers(0, 240, count)  # months after January 2006
    start = pl.DataFrame({"m": issued}).select(
        pl.date(2006 + pl.col("m") // 12, pl.col("m") % 12 + 1, 1)
        .dt.strftime("%Y-%m-%d")
        .alias("m")
    )["m"]
    guarantee = streams[3].choice([0, 60, 120], count, p=[0.4, 0.35, 0.25])
    timing = np.where(streams[4].random(count) < 0.3, "Advance", "Arrears")
    premium = streams[5].choice([50000.0, 100000.0, 200000.0, 400000.0], count)
    # An invented annual payout rate: higher at older ages, lower for a longer guarantee.
    rate = 0.045 + 0.0015 * (ages - 55) - 0.0005 * guarantee / 12
    income = np.round(premium * rate / 12, 2)
    in_force = (2025 - 2006) * 12 + 12 - issued  # months in force at the valuation date
    deceased = (in_force < guarantee) & (streams[6].random(count) < 0.08)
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
    folder: Path, count: int, seed: int, locations: dict[str, dict[str, str]]
) -> Path:
    """Write the annuity tables, the book and the valuation and cases run files."""
    basis = folder / "basis"
    path = basis / f"{MORTALITY_TABLE}.csv"
    pl.DataFrame(mortality_rows()).write_csv(path)
    tables = {
        MORTALITY_TABLE: {"Path": str(path), "Format": "avk_mortality_v1"},
        "interest_rates": locations["interest_rates"],
    }
    # The shared parameter table, with the annuity's own column appended.
    parameters = Path(locations["product_parameters"]["Path"])
    pl.concat([pl.read_csv(parameters), pl.DataFrame(parameter_rows())]).write_csv(parameters)
    tables["product_parameters"] = locations["product_parameters"]
    book(count, seed).write_csv(folder / "policies.csv")
    tables[POLICY_TABLE] = {"Path": str(folder / "policies.csv")}
    config = {
        "Valuation_Date": VALUATION,
        "fiscal_start_month": 1,
        "Projection_Term": HORIZON,
        "Run_Type": "Valuation",
        "Products_to_run": [CODE],
        "Output_path": str(folder / "output/valuation"),
        "Output_seriatim_cf_flag": 0,
        "Batch_Size": 8192,
        "Inputs": {"Replace": tables},
    }
    result = folder / "valuation.json"
    result.write_text(json.dumps(config, indent=2) + "\n")
    cases = {
        **config,
        "Output_path": str(folder / "output/cases"),
        "Cases": [
            {"Name": "mortality decrease", "Shocks": {"mortality": {"Multiplicative": 0.85}}},
            {"Name": "interest down", "Shocks": {"interest": {"Additive": -0.01}}},
        ],
    }
    (folder / "cases.json").write_text(json.dumps(cases, indent=2) + "\n")
    return result
