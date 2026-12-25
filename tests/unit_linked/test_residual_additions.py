"""The additions of a whole book equal those of one life at a time in every bit."""

import numpy as np
import polars as pl
import pytest

from avk.products.unit_linked import residual_additions as module
from avk.products.unit_linked.bindings import MAX_FUND_SLOTS
from avk.products.unit_linked.compliance_inputs import SCALE_FIELDS
from avk.products.unit_linked.illustration import FEATURES, Case, ChargeSchedule, Gross, project

POLICIES = 400


def _floats(values):
    """Python floats, as `schedule_for` gives: `sum` rounds NumPy numbers another way."""
    return tuple(values.tolist())


@pytest.fixture(scope="module")
def book():
    """Invented policies over every payment pattern, feature and number of funds."""
    r = np.random.default_rng(7)
    n = POLICIES
    single = r.random(n) < 0.2
    frequency = np.where(single, 0, r.choice([1, 2, 4, 12], n))
    term = r.integers(6, 31, n)
    paying = np.where(single, 1, np.minimum(term, r.integers(5, 31, n)))
    premium = r.uniform(20_000, 200_000, n).round(2)
    shares = r.random((MAX_FUND_SLOTS, n)) * (r.random((MAX_FUND_SLOTS, n)) < 0.6)
    shares[r.integers(0, MAX_FUND_SLOTS, n), np.arange(n)] = 0.35
    columns = {
        "Policy_Term": term,
        "Premium_Payment_Term": paying,
        "Premium_Frequency": frequency,
        "Instalment_Premium": premium / np.maximum(frequency, 1),
        "Annualised_Premium": premium,
        "Instalments_Payable": np.where(single, 1, frequency * paying),
        "Variant_Id": r.integers(0, 3, n),
        "Regime_Id": r.integers(0, 2, n),
    }
    for k in range(MAX_FUND_SLOTS):
        columns[f"Fund_{k + 1}_Allocation"] = shares[k]
        columns[f"Fund_{k + 1}_FMC"] = r.choice([0.0, 0.009, 0.0125, 0.0135], n)
    features = {name: np.zeros(n) for name in FEATURES} | {
        "single_premium": single * 1.0,
        "riy_additions_on": np.ones(n),
        "auto_rebalance": r.integers(0, 2, n) * 1.0,
        "loyalty_on": r.integers(0, 2, n) * 1.0,
        "loyalty_basis": r.integers(1, 3, n) * 1.0,
        "loyalty_start_year": r.integers(4, 12, n) * 1.0,
        "loyalty_requires_full_premiums": r.integers(0, 2, n) * 1.0,
        "guaranteed_addition_rate": r.choice([0.0, 0.01], n),
        "admin_escalation": r.choice([0.0, 0.03, 0.05], n),
    }
    frame = pl.DataFrame(columns | {f"V_{name}": values for name, values in features.items()})
    schedules = {}
    for variant in range(3):
        for regime in range(2):
            scales = {name: _floats(r.uniform(0, 0.02, 12)) for name in SCALE_FIELDS}
            schedules[variant, regime] = ChargeSchedule(
                pac_rate=_floats(r.uniform(0.0, 0.09, 8)),
                # The heavy charge empties small funds.
                admin=_floats(r.uniform(100, 6_000 if variant == 2 else 900, 9)),
                riy_cap=_floats(np.linspace(0.03, 0.012, 15) + 0.004 * regime),
                mortality_per_mille=(0.0,),
                loyalty_rate=scales["loyalty_rate"],
                booster_rate=scales["booster_rate"],
                **{name: scales[name] for name in SCALE_FIELDS if name.startswith("disc")},
            )
    return frame, schedules


def _case(row, schedule):
    slots = range(1, MAX_FUND_SLOTS + 1)
    used = [k for k in slots if row[f"Fund_{k}_Allocation"] > 0]
    return Case(
        term_years=row["Policy_Term"],
        payment_years=row["Premium_Payment_Term"],
        frequency=row["Premium_Frequency"],
        instalment=row["Instalment_Premium"],
        annualised_premium=row["Annualised_Premium"],
        instalments_payable=row["Instalments_Payable"],
        sum_assured=0.0,
        entry_age=30,
        emr=1.0,
        flat_extra=0.0,
        flat_extra_months=0,
        features={name: row[f"V_{name}"] for name in FEATURES},
        allocations=tuple(row[f"Fund_{k}_Allocation"] for k in used),
        fmcs=tuple(row[f"Fund_{k}_FMC"] for k in used),
        schedule=schedule,
    )


@pytest.mark.parametrize("annual", [0.04, 0.08])
def test_the_book_equals_one_life_at_a_time(book, monkeypatch, annual):
    frame, schedules = book
    monkeypatch.setattr(
        module, "schedule_for", lambda _, variant, regime, charge: schedules[variant, regime]
    )
    gross = Gross.of(annual)
    additions = module.residual_additions(frame, {}, gross)
    expected = np.zeros_like(additions)
    for k, row in enumerate(frame.iter_rows(named=True)):
        case = _case(row, schedules[row["Variant_Id"], row["Regime_Id"]])
        rolled = project(case, gross, risk_charges=False, residual=True)
        expected[k, : case.term_years] = rolled.year_end(rolled.residual)
    assert 0.1 < (expected > 0).mean() < 0.9
    assert additions.tobytes() == expected.tobytes()
