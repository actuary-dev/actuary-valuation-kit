"""Shared measurement components, checked against independent hand calculations."""

import numpy as np
import pytest

from avk.model.measures.ifrs17 import measurement
from avk.model.measures.ifrs17_rollforward import MOVEMENT_STEPS, rollforward
from avk.model.measures.technical_provisions import (
    allocate,
    best_estimate,
    projected_capital,
    risk_margin,
)
from avk.runs.cases import Case
from avk.runs.measurement import Declaration, movement_residuals, risk_capital
from avk.runs.stages import clocked, projected, stage
from avk.runs.stresses import Stress
from avk.runs.technical_provisions import provision_settings
from avk.runtime.errors import ConfigError

BALANCES = ("csm", "loss_component", "ri_csm", "loss_recovery_component")


def discount_factors(rates):
    """v(t): the value at time 0 of 1 paid at month end t, from the monthly rates."""
    factors = np.ones(len(rates))
    for t in range(1, len(rates)):
        factors[t] = factors[t - 1] / (1 + rates[t])
    return factors


def test_net_liability_matches_independently_discounted_cashflows():
    rng = np.random.default_rng(11)
    months = 25
    names = (
        "premiums",
        "claims",
        "acquisition",
        "maintenance",
        "claim_expense",
        "ri_premiums",
        "ri_recoveries",
        "coverage",
    )
    grid = {name: rng.uniform(0, 100, size=(3, months)) for name in names}
    rates = rng.uniform(0.001, 0.01, size=months)
    values = best_estimate(grid, rates)
    v = discount_factors(rates)
    for i in range(3):
        end = grid["claims"][i] + grid["claim_expense"][i]
        start = grid["acquisition"][i] + grid["maintenance"][i] - grid["premiums"][i]
        # Month-end amounts discount over months 1..t; month-start amounts over 1..t-1.
        gross = sum(end[t] * v[t] + start[t] * v[t - 1] for t in range(1, months))
        recoverable = sum(
            (grid["ri_recoveries"][i, t] - grid["ri_premiums"][i, t]) * v[t]
            for t in range(1, months)
        )
        assert values["gross_best_estimate"][i, 0] == pytest.approx(gross, rel=1e-12)
        assert values["reinsurance_recoverables"][i, 0] == pytest.approx(recoverable, rel=1e-12)
        net = values["gross_best_estimate"][i, 0] - values["reinsurance_recoverables"][i, 0]
        assert net == pytest.approx(gross - recoverable, rel=1e-12)
    # On the same rates the gross best estimate is the IFRS 17 current-rate BEL, bit for bit.
    ifrs = measurement(grid, rates, rates, 0.0, 0.0)
    np.testing.assert_array_equal(values["gross_best_estimate"], ifrs["bel_current"])
    np.testing.assert_array_equal(values["reinsurance_recoverables"], -ifrs["ri_bel_current"])


def test_two_period_cost_of_capital_margin():
    capital = np.array([500.0, 1200.0, 800.0])
    rates = np.array([0.0, 0.004, 0.006])
    cost_rate, loading = 0.06, 1.25
    values = risk_margin(capital, rates, cost_rate, loading)
    monthly = cost_rate * loading / 12
    # Capital held at the end of months 1 and 2 costs `monthly` of it at that month end.
    expected = monthly * (1200.0 / 1.004 + 800.0 / (1.004 * 1.006))
    assert values["risk_margin"][0] == pytest.approx(expected, rel=1e-14)
    assert values["risk_margin"][1] == pytest.approx(monthly * 800.0 / 1.006, rel=1e-14)
    assert values["risk_margin"][2] == 0.0
    np.testing.assert_allclose(values["cost_of_capital"], capital * monthly, rtol=1e-15)


def test_zero_risk_group_has_no_margin_and_no_pooled_share():
    months = 4
    zero = np.zeros((months, 2))
    capital = projected_capital(
        zero, np.eye(2), 0.0, np.zeros(months), np.zeros(months), 0.02, 0.01
    )
    assert not capital["total"].any()
    margin = risk_margin(capital["total"], np.full(months, 0.01), 0.06, 1.0)["risk_margin"]
    assert not margin.any()
    shares = allocate(90.0, np.array([0.0, 30.0, 60.0]))
    np.testing.assert_allclose(shares, [0.0, 30.0, 60.0])
    assert not allocate(5.0, np.zeros(2)).any()


def test_pooling_capital_before_diversification_lowers_the_margin():
    """Two groups' mortality and lapse requirements, combined per group or pooled first."""
    correlation = np.array([[1.0, 0.25], [0.25, 1.0]])
    months = 3
    rates = np.full(months, 0.005)
    mortality_heavy = np.array([[100.0, 10.0], [80.0, 8.0], [0.0, 0.0]])
    lapse_heavy = np.array([[5.0, 90.0], [4.0, 70.0], [0.0, 0.0]])
    zero = np.zeros(months)

    def margin(risks):
        total = projected_capital(risks, correlation, 0.0, zero, zero, 0.0, 0.0)["total"]
        return risk_margin(total, rates, 0.06, 1.0)["risk_margin"][0]

    standalone = margin(mortality_heavy) + margin(lapse_heavy)
    pooled = margin(mortality_heavy + lapse_heavy)
    assert pooled < standalone
    # Each month the pooled requirement is the square-root formula on the summed risks.
    combined = mortality_heavy + lapse_heavy
    month_one = np.sqrt(combined[1] @ correlation @ combined[1])
    assert pooled == pytest.approx(0.06 / 12 * month_one / 1.005, rel=1e-14)
    # With perfectly correlated risks pooling gives no benefit.
    ones = np.ones((2, 2))
    a = projected_capital(mortality_heavy, ones, 0.0, zero, zero, 0.0, 0.0)["total"]
    b = projected_capital(lapse_heavy, ones, 0.0, zero, zero, 0.0, 0.0)["total"]
    c = projected_capital(combined, ones, 0.0, zero, zero, 0.0, 0.0)["total"]
    np.testing.assert_allclose(a + b, c, rtol=1e-14)


def _movement_inputs(groups: int) -> dict[str, np.ndarray]:
    """Two groups: an onerous group, and a zero-risk group whose assumptions change."""
    values = {
        "csm": np.array([0.0, 50.0]),
        "loss_component": np.array([30.0, 0.0]),
        "ri_csm": np.array([-4.0, 0.0]),
        "loss_recovery_component": np.array([6.0, 0.0]),
        "csm_new_business": np.array([0.0, 12.0]),
        "loss_component_new_business": np.array([5.0, 0.0]),
        "ri_csm_new_business": np.array([-1.0, 0.0]),
        "loss_recovery_component_new_business": np.array([1.0, 0.0]),
        "csm_interest": np.array([0.0, 0.7]),
        "loss_component_interest": np.array([0.4, 0.0]),
        "ri_csm_interest": np.array([-0.05, 0.0]),
        "loss_recovery_component_interest": np.array([0.08, 0.0]),
        "expected_fcf": np.array([100.0, -50.0]),
        "prior_existing_fcf": np.array([108.0, -50.0]),
        "expected_ri_fcf": np.array([-10.0, 0.0]),
        "prior_existing_ri_fcf": np.array([-11.0, 0.0]),
        "prior_fcf": np.array([120.0, -62.0]),
        "prior_ri_fcf": np.array([-12.0, 0.0]),
        # The zero-risk group carries no risk adjustment; its assumptions worsen by 70.
        "closing_fcf": np.array([115.0, 8.0]),
        "closing_ri_fcf": np.array([-11.5, 0.0]),
        "prior_fraction": np.array([0.2, 0.0]),
        "closing_fraction": np.array([0.25, 0.0]),
        "opening_policies": np.array([10.0, 20.0]),
        "release_fraction": np.array([0.1, 0.1]),
        "loss_release_fraction": np.array([0.15, 0.15]),
    }
    return {name: value[:groups] for name, value in values.items()}


def test_opening_plus_movements_equals_closing_for_both_groups_and_total():
    result = rollforward(_movement_inputs(2))
    for balance in BALANCES:
        keys = [key for key in result if key.startswith(f"{balance}_")]
        assert keys == [f"{balance}_{step}" for step in MOVEMENT_STEPS]
    residuals = movement_residuals(result, BALANCES)
    for balance in BALANCES:
        np.testing.assert_allclose(residuals[balance], 0.0, atol=1e-12)
    total = {key: np.array([value.sum()]) for key, value in result.items()}
    for balance, residual in movement_residuals(total, BALANCES).items():
        np.testing.assert_allclose(residual, 0.0, atol=1e-12, err_msg=balance)
    # The onerous group stays onerous; the zero-risk group's worse assumptions exhaust its
    # margin and make it onerous.
    assert result["loss_component_closing"][0] > 0 and result["csm_closing"][0] == 0
    assert result["csm_assumptions"][1] < 0 and result["loss_component_assumptions"][1] > 0
    assert result["csm_closing"][1] == 0 and result["loss_component_closing"][1] > 0


def test_movement_residuals_detect_a_break():
    result = rollforward(_movement_inputs(2))
    result["csm_release"] = result["csm_release"] + 1.0
    assert movement_residuals(result, ("csm",))["csm"].tolist() == [1.0, 1.0]


def test_risk_capital_keeps_the_larger_requirement_and_combines_lapse():
    stresses = (
        Stress("up", "lapse up", "revaluation"),
        Stress("down", "lapse down", "revaluation"),
        Stress("mass", "mass lapse", "mass_lapse", 0.4),
        Stress("cat", "catastrophe", "catastrophe", 0.002),
        Stress("mort1", "mortality", "revaluation"),
        Stress("mort2", "mortality", "revaluation"),
    )
    cases = tuple(Case(s.name, {}) for s in stresses)
    liability = np.array([[10.0, 8.0]])
    grid = {
        "sv": np.array([[12.0, 9.0]]),
        "sum_assured": np.array([[1000.0, 1000.0]]),
        "reins_sum_assured": np.array([[400.0, 400.0]]),
    }
    covered = np.array([[2.0, 1.0]])
    stressed = {
        "up": np.array([[11.0, 8.5]]),
        "down": np.array([[10.5, 9.0]]),
        "mort1": np.array([[13.0, 8.0]]),
        "mort2": np.array([[12.0, 9.5]]),
    }
    capital = risk_capital(stresses, cases, grid, liability, covered, stressed)
    np.testing.assert_allclose(capital["lapse up"], [[2.0, 0.5]])
    np.testing.assert_allclose(capital["lapse down"], [[1.0, 1.0]])
    np.testing.assert_allclose(capital["mass lapse"], [[0.4 * 2 * 2, 0.4 * 1 * 1]])
    np.testing.assert_allclose(capital["lapse"], [[2.0, 1.0]])
    np.testing.assert_allclose(capital["catastrophe"], [[0.002 * 590 * 2, 0.002 * 592]])
    np.testing.assert_allclose(capital["mortality"], [[6.0, 1.5]])
    assert "lapse" not in risk_capital(
        stresses, cases, grid, liability, covered, stressed, lapse=False
    )


def test_stage_clock_charges_nested_time_once_and_counts_projections():
    with stage("projection"):  # without a clock every helper is a no-op
        projected("k", 10)
    with clocked() as clock:
        with stage("validation"):
            with stage("projection"):
                projected("kernel-a", 100)
            projected("kernel-b", 50)
            projected("kernel-a", 25)
        timings = clock.timings()
    assert timings["count_projections"] == 3
    assert timings["count_projected_policies"] == 175
    assert timings["count_kernels"] == 2
    assert all(value >= 0 for value in timings.values())
    with clocked(), pytest.raises(ValueError, match="Unknown run stage"), stage("thinking"):
        pass


def test_declaration_admits_only_eligible_products():
    from datetime import date

    declaration = Declaration(
        "Example", ("TERM",), ("Product",), "INR", date(2025, 12, 31), ("1",), "v1"
    )
    declaration.admit(["TERM"])
    with pytest.raises(ConfigError, match="does not measure UNIT_LINKED"):
        declaration.admit(["TERM", "UNIT_LINKED"])
    assert declaration.record()["basis_version"] == "v1"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (None, "requires"),
        ({"Basis_Version": "v1", "Currency": "INR"}, "requires"),
        ({"Basis_Version": "v1", "Currency": "INR", "Current_Curve": "c", "Extra": 1}, "requires"),
        ({"Basis_Version": " ", "Currency": "INR", "Current_Curve": "c"}, "nonempty"),
        (
            {
                "Basis_Version": "v1",
                "Currency": "INR",
                "Current_Curve": "c",
                "Capital_Pooling": "x",
            },
            "group or pooled",
        ),
    ],
)
def test_provision_settings_are_strict(raw, message):
    with pytest.raises(ConfigError, match=message):
        provision_settings(raw)
