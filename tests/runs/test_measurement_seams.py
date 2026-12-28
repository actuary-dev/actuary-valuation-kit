"""Float64 IFRS measurement and recognition; policy/month arrays only, no definition layer."""

import numpy as np
import pytest

from avk.model.measures.ifrs17 import measurement
from avk.model.measures.stress import Array
from avk.model.regimes import VariableFeeApproach
from avk.products.registry import ProductRegistry
from avk.runs.cases import Case, Shock, case_report
from avk.runtime.errors import ConfigError


def pv(cashflow: Array, rates: Array, *, start: bool = False) -> Array:
    """End-of-month remaining PV, with start- or end-of-month cashflow timing.

    Inputs contain the zero valuation instant. The last result is zero. Rates may be
    shared (M,) or policy-specific (N,M); no mutation of kernel-owned arrays.
    """
    result = np.zeros_like(cashflow)
    carry = np.zeros(cashflow.shape[0])
    for t in range(cashflow.shape[-1] - 1, -1, -1):
        rate = rates[..., t]
        carry = (
            cashflow[:, t] + carry / (1 + rate) if start else (cashflow[:, t] + carry) / (1 + rate)
        )
        if t:
            result[:, t - 1] = carry
    return result


def _frozen_measurement(
    grid: dict[str, Array], current: Array, locked: Array, ratio: float, ri_ratio: float
) -> dict[str, Array]:
    premium, claim = grid["premiums"], grid["claims"]
    acquisition, maintenance = grid["acquisition"], grid["maintenance"]
    ri_premium, recovery = grid["ri_premiums"], grid["ri_recoveries"]
    expenses = acquisition + maintenance
    result = {
        "premiums": premium,
        "claims": claim,
        "acquisition": acquisition,
        "maintenance": maintenance,
        "claim_expense": grid["claim_expense"],
        "coverage_units": grid["coverage"],
        "ri_premiums": ri_premium,
        "ri_recoveries": recovery,
        "fulfilment_cashflow": claim + expenses + grid["claim_expense"] - premium,
        "ri_cashflow": ri_premium - recovery,
    }
    for basis, rates in (("current", current), ("locked", locked)):
        claims = pv(claim, rates)
        result[f"bel_{basis}"] = pv(claim + grid["claim_expense"], rates) + pv(
            expenses - premium, rates, start=True
        )
        result[f"ra_{basis}"] = ratio * claims
        result[f"ri_bel_{basis}"] = pv(ri_premium - recovery, rates)
        result[f"ri_ra_{basis}"] = ri_ratio * pv(recovery, rates)
    result.update(
        {
            "pv_claims": pv(claim, locked),
            "pv_premiums": pv(premium, locked, start=True),
            "pv_acquisition": pv(acquisition, locked, start=True),
            "pv_maintenance": pv(maintenance, locked, start=True),
            "pv_recoveries": pv(recovery, locked),
            "pv_coverage_units": pv(grid["coverage"], locked),
        }
    )
    return result


def test_default_measurement_identical():
    rng = np.random.default_rng(37)
    grid = {
        name: rng.normal(size=(7, 33))
        for name in (
            "premiums",
            "claims",
            "acquisition",
            "maintenance",
            "ri_premiums",
            "ri_recoveries",
            "claim_expense",
            "coverage",
        )
    }
    current, locked = rng.uniform(-0.1, 0.1, size=(2, 7, 33))
    expected = _frozen_measurement(grid, current, locked, 0.19, -0.11)
    actual = measurement(grid, current, locked, 0.19, -0.11)
    assert actual.keys() == expected.keys()
    for key in expected:
        assert np.array_equal(actual[key], expected[key])
        assert np.array_equal(np.signbit(actual[key]), np.signbit(expected[key]))


@pytest.mark.parametrize("extension", ["claims_start", "risk_outflows", "vfa"])
def test_optional_measurement_grid(extension):
    zeros = np.zeros((1, 3))
    grid = dict.fromkeys(
        (
            "premiums",
            "acquisition",
            "maintenance",
            "ri_premiums",
            "ri_recoveries",
            "claim_expense",
            "coverage",
        ),
        zeros,
    )
    grid["claims"] = np.array([[0.0, 55.0, 0.0]])
    rates = np.array([0.0, 0.1, 0.1])
    if extension == "claims_start":
        grid["claims_start"] = np.array([[0.0, 17.0, 0.0]])
    elif extension == "risk_outflows":
        grid["risk_outflows"] = np.array([[0.0, 11.0, 0.0]])
    else:
        grid["underlying_items"] = np.array([[125.0, 0.0, 0.0]])
        grid["charges_start"] = np.array([[0.0, 6.0, 0.0]])
        grid["charges_end"] = np.array([[0.0, 11.0, 0.0]])
    actual = measurement(grid, rates, rates, 0.2, 0.0)
    if extension == "claims_start":
        assert actual["bel_current"][0, 0] == pytest.approx(67.0)
        assert actual["pv_claims"][0, 0] == pytest.approx(67.0)
    elif extension == "risk_outflows":
        assert actual["ra_current"][0, 0] == pytest.approx(2.0)
    else:
        assert actual["entity_share"][0, 0] == pytest.approx(16.0)
        assert actual["variable_fee"][0, 0] == pytest.approx(65.0)


def test_projected_fulfilment_and_risk_adjustment():
    zeros = np.zeros((1, 3))
    grid = dict.fromkeys(
        (
            "premiums",
            "acquisition",
            "maintenance",
            "ri_premiums",
            "ri_recoveries",
            "claim_expense",
            "coverage",
        ),
        zeros,
    )
    grid.update(
        claims=np.array([[0.0, 55.0, 0.0]]),
        fcf_end=np.array([[0.0, 110.0, -12.1]]),
        risk_adjustment=np.array([[8.0, 5.0, 0.0]]),
        csm_accretion_rate=np.array([[0.0, 0.2, 0.1]]),
    )
    rates = np.array([0.0, 0.1, 0.1])
    actual = measurement(grid, rates, rates, 0.2, 0.0)
    assert actual["bel_current"][0, 0] == pytest.approx(90.0)
    np.testing.assert_array_equal(actual["ra_current"], grid["risk_adjustment"])
    np.testing.assert_array_equal(actual["ra_locked"], grid["risk_adjustment"])
    np.testing.assert_array_equal(actual["csm_accretion_rate"], grid["csm_accretion_rate"])


def test_vfa_ports():
    result = VariableFeeApproach().applicability(frozenset({"premium_income"}))
    assert result.unsupported == (
        "acquisition_cost",
        "charge_income",
        "coverage_units",
        "expense_outgo",
        "non_unit_benefit_outgo",
        "unit_reserve",
    )


def test_capital_defaults():
    factory = ProductRegistry.default().for_code("TERM")
    assert factory.capital_sources() == {"policy_month": ("policy_month", None)} | {
        name: (name, "be")
        for name in (
            "bel_pp",
            "bel",
            "premium_income",
            "lives_end",
            "lives_begin",
            "maturities",
            "sum_assured",
            "reins_sum_assured",
            "claim_stock",
            "sv",
        )
    }


def test_equity_unsupported_for_term():
    from types import SimpleNamespace

    report = SimpleNamespace(
        config=SimpleNamespace(products_to_run=("TERM",), run_type="StressCapital")
    )
    with pytest.raises(ConfigError, match="^Market: equity shock is not supported by TERM$"):
        case_report(report, Case("Market", {"equity": Shock(0.3, 1.0)}))
