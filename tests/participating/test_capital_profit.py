"""Factor-based capital, shareholder profit and the tax loss account."""

from dataclasses import replace

import numpy as np
import pytest

from .p2a_parity import parity_check
from .test_par_fund import biting_guarantee


def test_held_capital_and_discounted_profit(par_projection, par_case, parity_rows, tmp_path):
    report = par_case(parity_rows)
    grids = par_projection(report=report)
    policy = report.points.frame
    reserve = grids.get("reserve_pp")
    sar = grids.get("sar_pp")
    expected = (
        policy["R_control_level"].to_numpy()[:, None]
        * (
            policy["R_solvency_factor_reserve"].to_numpy()[:, None] * reserve
            + policy["R_solvency_factor_sum_at_risk"].to_numpy()[:, None] * sar
        )
        * grids.get("pf_in_force")
    )
    np.testing.assert_array_equal(grids.get("capital_if"), expected)
    assert np.all(grids.get("shareholder_tax") >= 0)
    loss = (
        grids.get("tax_loss_bf")
        - grids.get("tax_relief_used")
        + np.maximum(0, -grids.get("profit_before_tax"))
    )
    np.testing.assert_array_equal(grids.get("tax_loss_cf"), loss)
    profit = grids.get("distributable_profit")
    hurdle = report.contexts["be"].params["hurdle_rate"]
    vif = (profit * (1 + hurdle) ** (-np.arange(profit.shape[-1]) / 12)).sum(axis=-1)
    parity_check(
        tmp_path,
        {"vif_traditional": grids.get("vif_traditional")[..., 0].ravel()},
        {"vif_traditional": vif.ravel()},
        {"vif_traditional": "value"},
    ).assert_ok()


def test_tax_loss_is_relieved_across_two_months_without_credit(par_projection, par_case):
    report = par_case()
    returns = report.scenarios.variables["par_fund_return"].copy()
    returns[0, 1:4] = [-0.10, 0.04, 0.20]
    path = replace(
        report.scenarios, variables={**report.scenarios.variables, "par_fund_return": returns}
    )
    grids = par_projection(report=report, scenarios=path)
    first, second, third = grids("capital_if")[:3] * returns[0, 1:4]
    assert first < 0 < second < -first
    remaining = -first - second
    assert third > remaining
    assert grids("contingency_appropriation")[1] == 0
    np.testing.assert_array_equal(grids("shareholder_tax")[1:3], [0.0, 0.0])
    np.testing.assert_allclose(
        grids("tax_relief_used")[1:4], [0, second, remaining], atol=1e-5, rtol=0
    )
    assert grids("tax_loss_cf")[3] == 0
    rate = report.contexts["be"].params["tax_rate"]
    assert grids("shareholder_tax")[3] == pytest.approx((third - remaining) * rate, rel=0, abs=1e-5)


def test_guarantee_contribution_reduces_shareholder_profit(par_projection, par_case):
    report = par_case([biting_guarantee()])
    base = par_projection(report=report)
    shareholder = par_projection(report=report, fields={"B_estate_absorbs": 0.0})
    np.testing.assert_allclose(
        base("profit_before_tax") - shareholder("profit_before_tax"),
        shareholder("shareholder_guarantee_cost"),
        atol=1e-5,
        rtol=0,
    )
