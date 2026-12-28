"""Invented deferred annuity demo: the product's basis tables, its guaranteed annuity factors,
parameters, a seeded book (policies in deferral, in payment and in their guaranteed period
only) and the Valuation and Cases run files.

Every value is invented for teaching (see demo/README.md and docs/products/savings.md). The
tables are written only into the deferred annuity's own demo folder. The book is drawn with
prefix-stable random streams and no loop over policies; amounts are rounded to cents.
"""

from pathlib import Path

import numpy as np
import polars as pl

from avk.demo.common import (
    CURRENCY,
    Locations,
    Put,
    channel_rows,
    issue_dates,
    modal_instalment,
    own_tables,
    save_valuation_and_cases,
    step,
    streams,
    valuation_config,
    year_key_rows,
)
from avk.demo.immediate_annuity import annuitant_mortality, mortality_rows
from avk.products.immediate_annuity.bindings import MORTALITY_TABLE
from avk.products.savings.bindings import (
    ANNUITY_FACTORS,
    DEFERRED,
    DEFERRED_COMMISSIONS,
    DEFERRED_POLICY_TABLE,
    DEFERRED_SURRENDER_CHARGES,
    DEFERRED_SURRENDER_RATES,
)
from avk.products.savings.preparation import instalments_due

TERMINAL_AGE = 110
# Entry ages from 50 reach the terminal age within 61 years, new business included.
HORIZON = 61
YEARS = 16  # policy-year rows of the surrender, charge and commission tables
FACTOR_AGES = 100  # annuity factor rows: ages at vesting 1 to 100
GUARANTEES = (0, 60, 120)  # guaranteed periods offered, in months
# The invented conversion basis: 90% of the male annuitant table and 2% a year interest.
CONVERSION_MORTALITY = 0.9
CONVERSION_INTEREST = 0.02
PARAMETERS = {
    "Inflation": 0.025,
    "prudent_margin_mortality": -0.10,
    "prudent_margin_lapse": -0.10,
    "prudent_margin_expense": 0.10,
    "expense_per_payment": 2.5,
    "annuity_terminal_age": float(TERMINAL_AGE),
    "annual_management_charge": 0.0075,
    "monthly_policy_fee": 2.0,
    "initial_expense": 250.0,
    "deferral_expense": 60.0,
}
STREAM = 110  # the deferred book's random stream, apart from the other demo products


# Invented annual rates of channel 0 by the policy year they start in. The charge is the share
# of the account kept on surrender: 5% in year 1, one point less each year, none from year 6.
SURRENDERS = {1: 0.06, 2: 0.05, 3: 0.04, 6: 0.03}
CHARGES = {year: max(0.0, 0.06 - 0.01 * year) for year in range(1, 7)}
COMMISSION = {1: 0.05, 2: 0.02}


def annuity_factor(age: int, guarantee: int) -> float:
    """The guaranteed price of an income of 1 a month, paid monthly in arrears from the
    month after vesting at `age` to the terminal age, every payment in the first
    `guarantee` months certain; rounded to 4 decimals."""
    months = np.arange(1, (TERMINAL_AGE - age) * 12 + 1)
    annual = np.array(
        [CONVERSION_MORTALITY * annuitant_mortality(age + int(m)) for m in (months - 1) // 12]
    )
    survival = np.cumprod((1 - annual) ** (1 / 12))
    discount = (1 + CONVERSION_INTEREST) ** (-months / 12)
    paid = np.where(months <= guarantee, 1.0, survival)
    return round(float(np.sum(discount * paid)), 4)


def deferred_basis(put: Put) -> None:
    """Write the deferred annuity's tables (only its demo folders hold them)."""
    put(MORTALITY_TABLE, mortality_rows(), "mortality")
    for name, rates, fmt in (
        (DEFERRED_SURRENDER_RATES, SURRENDERS, "lapse"),
        (DEFERRED_SURRENDER_CHARGES, CHARGES, "lapse"),
        (DEFERRED_COMMISSIONS, COMMISSION, "commission"),
    ):

        def rate(year: int, channel: int, rates: dict[int, float] = rates) -> float:
            base = step(rates, year)
            return round(base + 0.005 * channel * (base > 0), 4)

        put(name, channel_rows(YEARS, rate), fmt)
    factors = year_key_rows(
        range(1, FACTOR_AGES + 1),
        GUARANTEES,
        lambda age, guarantee: {"annuity_factor": annuity_factor(age, guarantee)},
    )
    put(ANNUITY_FACTORS, factors, "ul_year_key")


def book(count: int, seed: int) -> pl.DataFrame:
    """Policies in deferral (70%, a twentieth of them issued after the valuation date), in
    payment (25%) and in their guaranteed period after the annuitant's death (5%)."""
    draws = streams(count, seed, STREAM, 13)
    slot = np.arange(count) % 20
    status = np.where(slot < 14, "Deferred", np.where(slot < 19, "In Payment", "Guarantee Only"))
    ages = draws[0].integers(50, 65, count)
    years = draws[1].integers(5, 16, count)
    vesting = years * 12
    single = draws[2].random(count) < 0.2
    frequency = np.where(single, 1, draws[3].choice([1, 12], count, p=[0.4, 0.6]))
    payment_term = np.where(single, 1, years)
    premium = np.where(
        single,
        draws[4].choice([50000.0, 100000.0, 200000.0], count),
        draws[5].choice([2400.0, 6000.0, 12000.0, 24000.0], count),
    )
    crediting = draws[6].choice([0.01, 0.015, 0.02, 0.025], count)
    guarantee = np.where(
        status == "Guarantee Only", 120, draws[7].choice(GUARANTEES, count, p=[0.4, 0.35, 0.25])
    )
    timing = np.where(draws[8].random(count) < 0.3, "Advance", "Arrears")
    channel = draws[9].integers(0, 2, count)
    draw = draws[10].random(count)
    future = (status == "Deferred") & (draws[11].random(count) < 0.05)
    # Months in force at the valuation date, the valuation month counting: in deferral from
    # 1 to the vesting month; in payment 1 to 180 months past vesting; in the guaranteed
    # period only, inside the 120 guaranteed months.
    duration = np.where(
        status == "Deferred",
        np.where(future, -1, 1 + np.floor(draw * vesting).astype(int)),
        vesting + 1 + np.floor(draw * np.where(status == "In Payment", 180, 119)).astype(int),
    )
    instalment = modal_instalment(premium, frequency)
    paid = instalments_due(np.minimum(duration, vesting), frequency, payment_term) * instalment
    # An invented account: the premiums grown at the crediting rate less the management
    # charge, over the whole time in force for a single premium and half of it otherwise.
    growth = (1 + crediting - PARAMETERS["annual_management_charge"]) ** (
        np.minimum(duration, vesting).clip(0) / 12 * np.where(single, 1.0, 0.5)
    )
    account = np.round(paid * growth, 2)
    factors = np.array([[annuity_factor(a, g) for g in GUARANTEES] for a in range(50, 80)])
    factor = factors[ages + years - 50, np.searchsorted(GUARANTEES, guarantee)]
    deferred = status == "Deferred"
    return pl.DataFrame(
        {
            "Policy Number": np.char.add("DEF", np.arange(count).astype(str)),
            "Policy Start Date": issue_dates(duration)[1],
            "Age at Policy Start": ages,
            "Gender": draws[12].choice(["M", "F"], count),
            "Distribution Channel": channel,
            "Deferral Period (Years)": years,
            "Premium Amount": premium,
            "Premium Frequency": frequency,
            "Premium Payment Term": payment_term,
            "Guaranteed Crediting Rate": crediting,
            "Account Value": np.where(deferred, account, 0.0),
            "Premiums Paid to Date": np.round(paid, 2),
            "Guarantee Period (Months)": guarantee,
            "Payment Timing": timing,
            "Policy Status": status,
            "Monthly Income": np.where(deferred, 0.0, np.round(account / factor, 2)),
        }
    )


def generate_deferred(
    folder: Path, count: int, seed: int, locations: Locations, horizon: int
) -> Path:
    """Write the deferred annuity's tables, the book and the Valuation and Cases run files."""
    locations = own_tables(folder, locations, deferred_basis, DEFERRED, PARAMETERS)
    book(count, seed).with_columns(CURRENCY).write_csv(folder / "policies.csv")
    books = {DEFERRED_POLICY_TABLE: "policies.csv"}
    return save_valuation_and_cases(
        folder,
        valuation_config(folder, DEFERRED, horizon, locations, **books),
        {
            "mortality decrease": ("mortality", {"Multiplicative": 0.85}),
            "surrender increase": ("lapse", {"Multiplicative": 1.5}),
        },
    )
