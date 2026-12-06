"""Issue premiums and benefits in the invented participating book."""

import math

import polars as pl
import pytest

from avk.demo.generate import generate
from avk.demo.participating import (
    CHANNEL_COMMISSION,
    PARAMETERS,
    VARIANTS,
    commission_rate,
    declared_rate,
    terminal_rates,
)


def issue_values(row, mortality):
    """Scalar expected present values for one issued contract, before any lapse."""
    variant = row["Product Variant"]
    term = row["Policy Term (Years)"]
    ppt = row["Premium Payment Term (Years)"]
    ap, sa = row["Annualised Premium"], row["Sum Assured"]
    frequency = row["Premium Frequency"]
    mode = {1: "annual", 2: "half_yearly", 4: "quarterly", 12: "monthly"}[frequency]
    instalment = ap * VARIANTS[variant][f"modal_factor_{mode}"] / frequency
    acquisition = (
        PARAMETERS["acquisition_expense_fixed"] + ap * PARAMETERS["acquisition_expense_pct_ap"]
    )
    net_premiums = -acquisition
    benefits, survive, paid, vested = 0.0, 1.0, 0.0, 0.0
    for month in range(1, term * 12 + 1):
        elapsed = (month - 1) // 12
        age = row["Age at Policy Start"] + elapsed
        if row["Gender"] == "F":
            age -= int(PARAMETERS["female_setback_years"])
        annual_q = mortality[age] * PARAMETERS["mortality_experience_pct"] * row["EMR"]
        if row["Smoking Status"] == "S":
            annual_q *= PARAMETERS["smoker_loading"]
        if month // 12 < row["Flat Extra Term (Years)"]:
            annual_q += row["Flat Extra"] / 1000
        q = 1 - (1 - annual_q) ** (1 / 12)
        discount = 1.05 ** (-(month - 1) / 12)
        if month <= ppt * 12 and (month - 1) % (12 // frequency) == 0:
            paid += instalment
            commission = (
                commission_rate(elapsed + 1) * CHANNEL_COMMISSION[row["Distribution Channel"]]
            )
            net_premiums += survive * discount * instalment * (1 - commission)
        discount = 1.05 ** (-month / 12)
        expense = (
            PARAMETERS["maintenance_expense_pa"] / 12 * 1.045 ** (month / 12)
            + q * PARAMETERS["claim_expense"]
        )
        net_premiums -= survive * discount * expense
        terminal = terminal_rates(variant, month // 12)[0]
        death = max(sa, 7 * ap, 1.05 * paid) + vested * (1 + terminal)
        death += 0.0375 * (sa + vested) * ((month - 1) % 12) / 12
        benefits += survive * q * discount * death
        survive *= 1 - q
        if month % 12 == 0:
            vested += 0.0375 * (sa + vested)
    benefits += survive * discount * (sa + (1 + terminal) * vested)
    return net_premiums, benefits


def test_random_demo_contracts_are_priced_on_their_own_premium_and_benefit_terms(demo):
    folder = demo.parent
    mortality = pl.read_csv(folder / "basis/mortality.csv").filter(pl.col("field") == "male")[
        "value"
    ]
    book = (
        pl.read_csv(folder / "policies.csv")
        .slice(20)
        .filter(pl.col("Annualised Premium") >= 100000)
    )
    assert book["Premium Frequency"].n_unique() == 4
    assert (book["Premium Payment Term (Years)"] < book["Policy Term (Years)"]).any()
    for row in book.iter_rows(named=True):
        premiums, benefits = issue_values(row, mortality)
        # The price allows a seeded +/-3% on SA and rounding within INR 5,000.
        ratio = benefits / premiums
        assert math.isfinite(ratio) and abs(ratio - 1) < 0.05, (row["Policy Number"], ratio)


def test_first_renewal_asset_share_funds_net_death_cost_from_the_instalment(demo):
    folder = demo.parent
    row = pl.read_csv(folder / "policies.csv").row(1, named=True)
    mortality = pl.read_csv(folder / "basis/mortality.csv")
    annual_q = mortality.filter((pl.col("age") == 40) & (pl.col("field") == "male"))["value"].item()
    q = 1 - (1 - annual_q * PARAMETERS["mortality_experience_pct"]) ** (1 / 12)
    ap, sa = row["Annualised Premium"], row["Sum Assured"]
    rate = declared_rate(row["Product Variant"], 2025)
    asset = ap * (1 - commission_rate(1) - PARAMETERS["acquisition_expense_pct_ap"])
    asset -= PARAMETERS["acquisition_expense_fixed"]
    for month in range(1, 13):
        asset -= PARAMETERS["maintenance_expense_pa"] / 12 * 1.045 ** (month / 12)
        death = max(sa, 7 * ap, 1.05 * ap) + rate * sa * (month - 1) / 12
        asset = (asset - q * (death + PARAMETERS["claim_expense"])) / (1 - q) * 1.06 ** (1 / 12)
    assert row["Opening Asset Share"] == round(asset, 2)
    assert row["Vested Reversionary Bonus"] == round(rate * sa, 2)


def test_five_pay_quarterly_archetype_is_funded_on_the_issue_basis(demo):
    folder = demo.parent
    row = pl.read_csv(folder / "policies.csv").row(17, named=True)
    mortality = pl.read_csv(folder / "basis/mortality.csv").filter(pl.col("field") == "male")[
        "value"
    ]
    assert row["Premium Payment Term (Years)"] == 5 and row["Premium Frequency"] == 4
    premiums, benefits = issue_values(row, mortality)
    assert round(benefits / premiums, 2) == 1.00


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    return generate(tmp_path_factory.mktemp("par-pricing"), "PARTICIPATING", 200, 209)
