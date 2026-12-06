"""Cashflow timing, liability algorithms and basis isolation."""

from dataclasses import replace

import numpy as np
import pytest

from avk.runs.cases import Case, Shock

from .p2a_parity import parity_check

BASES = ("reserving", "be", "mc")


def test_cashflow_timing_and_liability_algorithms(par_projection, parity_rows, tmp_path):
    grids = par_projection(parity_rows)
    for basis in BASES:
        net = grids.get("net_outgo", basis)
        np.testing.assert_array_equal(
            net,
            grids.get("start_net", basis)
            + grids.get("start_interest", basis)
            + grids.get("end_net", basis),
        )
        liability = grids.get("liability_if", basis)
        summed = grids.get("liability_summed", basis)
        steps = np.arange(net.shape[-1])
        factors = (
            grids.get("discount_factor", basis)
            if basis == "mc"
            else (1 + grids.get("annual_discount_rate", basis)) ** (-steps / 12)
        )
        independent = np.sum(net * factors, axis=-1)
        parity_check(
            tmp_path,
            {"monthly": liability.ravel()},
            {"monthly": summed.ravel()},
            {"monthly": "value"},
        ).assert_ok()
        parity_check(
            tmp_path,
            {"opening": liability[..., 0].ravel()},
            {"opening": independent.ravel()},
            {"opening": "value"},
        ).assert_ok()


def test_due_month_and_maturity_cashflows(par_projection):
    grids = par_projection()

    def be(name):
        return grids(name, "be")

    mat = np.flatnonzero(grids("maturity")).item()
    inflation = 1.045 ** (1 / 12)
    expected = {
        "premium_income": 100_000,
        "commission": 20_000,
        "acquisition_expense": 15_000 * inflation,
        "maintenance_expense": 1_000 / 12 * inflation,
        "claim_expense_outgo": 2_000 * inflation * be("deaths_active")[1],
        "death_outgo": be("deaths_active")[1] * be("death_benefit")[1],
        "maturity_outgo": 0,
        "surrender_outgo": 0,
        "bonus_vesting_if": 0,
        "sh_transfer_if": 0,
    }
    for column, value in expected.items():
        assert be(column)[0] == 0
        assert be(column)[1] == pytest.approx(value, abs=1e-5, rel=0)
    assert be("maturity_outgo")[mat] == pytest.approx(
        be("maturities_active")[mat] * be("maturity_benefit")[mat]
        + be("maturities_paid_up")[mat] * be("pup_maturity_payable")[mat],
        abs=1e-5,
        rel=0,
    )
    assert be("claim_expense_outgo")[mat] == pytest.approx(
        2_000 * 1.045 ** (mat / 12) * be("lives_serviced")[mat], abs=1e-5, rel=0
    )


def test_expense_level_shock_cashflow_multipliers(par_projection, par_case):
    report = par_case()
    base = par_projection(report=report)
    shocked = par_projection(report=report, case=Case("expense", {"expense": Shock(0, 1.1)}))
    for name in ("acquisition_expense", "maintenance_expense", "claim_expense_outgo"):
        np.testing.assert_array_equal(base(name, "mc"), shocked(name, "mc"))
        np.testing.assert_allclose(shocked(name, "be"), 1.1 * base(name, "be"), atol=1e-5, rtol=0)


def test_reserving_surrender_outgo_reads_central_path(par_case, par_projection):
    report = par_case()
    scenario = replace(
        report.scenarios,
        variables={
            **report.scenarios.variables,
            "par_fund_return": report.scenarios.variables["par_fund_return"] - 0.02,
        },
    )
    central = par_projection(report=report)
    shocked = par_projection(report=report, scenarios=scenario)
    np.testing.assert_array_equal(
        central("surrender_outgo", "reserving"), shocked("surrender_outgo", "reserving")
    )
    assert np.any(central("surrender_outgo", "be") != shocked("surrender_outgo", "be"))
