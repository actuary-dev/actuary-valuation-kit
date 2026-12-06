"""Independent checks of the participating IFRS 17 roll-forward."""

import numpy as np
import pytest

from .conftest import par_policy
from .p2a_parity import parity_check


@pytest.mark.parametrize("basis", [0, 1])
def test_three_month_rollforward(par_projection, tmp_path, basis):
    row = par_policy("SHORT", start="2006-03-31", birth="1975-05-01", **{"Sum Assured": 500_000.0})
    grids = par_projection([row], fields={"B_coverage_unit_basis": basis})
    assert grids("maturity")[3] == 1
    steps = slice(0, 4)
    outgo = grids("net_outgo", "be")[steps]
    discount = grids("discount_factor", "mc")[steps]
    rf = grids("disc_rate", "mc")[steps]
    risk_rate = grids("ra_monthly_rate")[0]
    driver = grids("nh_driver")[steps]
    requirement = grids("nf_capital_t1")[0] * driver / driver[1]
    charge = np.r_[0, requirement[:-1] * 0.06 / 12]
    benefit = (
        grids("maturity_benefit", "be")
        if basis
        else grids("sa_on_death", "be") + grids("rb_vested", "be")
    )[steps]
    units = benefit * grids("lives_serviced", "be")[steps]
    risk_discount = (1 + risk_rate) ** -np.arange(4, dtype=float)

    def future_value(flow, factors):
        return np.array([sum(flow[i + 1 :] * factors[i + 1 :]) / factors[i] for i in range(4)])

    fcf = future_value(outgo, discount)
    ra = future_value(charge, risk_discount)
    units_pv = future_value(units, discount)
    fraction = units / (units + units_pv)
    margin = -(fcf + ra)
    fund_return = grids("fund_return", "be")[steps]
    opening_csm, csm, release, before, fee, opening_loss, loss = np.zeros((7, 4))
    before[0] = csm[0] = max(0, margin[0])
    loss[0] = max(0, -margin[0])
    for t in range(1, 4):
        opening_csm[t], opening_loss[t] = csm[t - 1], loss[t - 1]
        fee[t] = opening_csm[t] * fund_return[t]
        before[t] = opening_csm[t] + fee[t]
        release[t] = before[t] * fraction[t]
        csm[t] = before[t] - release[t]
        loss[t] = opening_loss[t] * (1 + fund_return[t]) * (1 - fraction[t])
    claims = sum(
        grids(name, "be")[steps]
        for name in (
            "death_outgo",
            "maturity_outgo",
            "surrender_outgo",
            "maintenance_expense",
            "claim_expense_outgo",
        )
    )
    surrender = grids("surrender_outgo", "be")[steps]
    fcf_unwind = np.r_[0, fcf[:-1] * rf[1:]]
    ra_unwind = np.r_[0, ra[:-1] * risk_rate]
    expected = {
        "i17_outgo": outgo,
        "i17_rf": rf,
        "i17_fcf": fcf,
        "i17_fcf_direct": fcf,
        "i17_fcf_unwind": fcf_unwind,
        "nf_requirement": requirement,
        "ra_charge": charge,
        "risk_adjustment": ra,
        "ra_unwind": ra_unwind,
        "ra_release": charge,
        "benefit_measure": benefit,
        "coverage_units": units,
        "remaining_units_pv": units_pv,
        "release_fraction": fraction,
        "recognition_margin": margin,
        "opening_csm": opening_csm,
        "variable_fee_change": fee,
        "csm_before_release": before,
        "csm_release": release,
        "csm": csm,
        "opening_loss": opening_loss,
        "loss_component": loss,
        "lrc": fcf + ra + csm,
        "investment_component": surrender,
        "claims_and_expenses": claims,
        "claims_in_revenue": claims - surrender,
        "insurance_revenue": claims - surrender + charge + release,
        "service_expense": claims - surrender,
        "service_result": charge + release,
        "finance_expense": fcf_unwind + ra_unwind,
    }
    parity_check(
        tmp_path,
        {name: grids(name)[steps] for name in expected},
        expected,
        dict.fromkeys(expected, "value"),
    ).assert_ok()
    if basis:
        np.testing.assert_array_equal(units[:3], 0)
        assert fraction[3] == 1


def test_ifrs17_identities(par_projection, parity_rows, tmp_path):
    rows = [
        *parity_rows,
        par_policy("ONEROUS", **{"Sum Assured": 10_000_000.0}),
        par_policy("LOW_RISK", **{"Annualised Premium": 500_000.0}),
    ]
    grids = par_projection(rows)

    def values(name):
        return grids.get(name).ravel()

    actual = {
        "fcf": values("i17_fcf"),
        "release": values("ra_release"),
        "service_result": values("service_result"),
    }
    expected = {
        "fcf": values("i17_fcf_direct"),
        "release": values("ra_charge"),
        "service_result": values("ra_release") + values("csm_release"),
    }
    parity_check(tmp_path, actual, expected, dict.fromkeys(expected, "value")).assert_ok()
    np.testing.assert_array_equal(values("csm") * values("loss_component"), 0)
    after_maturity = grids.get("policy_month") > grids.get("term_months")
    np.testing.assert_array_equal(grids.get("csm")[after_maturity], 0)
    for index, bucket in ((len(rows) - 2, 0), (len(rows) - 1, 1)):
        assert grids("profitability_code", policy=index)[0] == bucket
        assert grids("lrc", policy=index)[0] == pytest.approx(
            grids("loss_component", policy=index)[0], rel=0, abs=1e-5
        )
