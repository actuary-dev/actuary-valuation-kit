"""The three participating asset-share ladders and their settlement timing."""

from dataclasses import replace

import numpy as np
import pytest

from avk.runs.cases import Case, Shock

from .conftest import clock_rows, par_policy


def test_ladders_close_and_reconcile_on_all_bases(par_projection, par_case):
    rows = clock_rows()
    grid = par_projection(report=par_case(rows))
    for basis in ("reserving", "be", "mc"):
        assert np.max(np.abs(grid.get("as_recon", basis))) < 1e-5
        for i, row in enumerate(rows):
            mat = np.flatnonzero(grid("maturity", policy=i)).item()
            closing = grid("as_close", basis, policy=i)
            assert closing[0] == row["Opening Asset Share"]
            assert np.all(closing[mat:] == 0)
            assert grid("as_spread", basis, policy=i)[0] == 1
            assert np.flatnonzero(grid("as_estate_absorbs", basis, policy=i)).tolist() == [mat]
    for name in ("as_death_benefit", "as_guarantee", "as_sh_transfer"):
        np.testing.assert_array_equal(grid.get(name, "reserving"), grid.get(name, "be"))
    assert np.all(grid("as_cost_lapse", "be", policy=1) <= 0)


def test_cost_of_capital_and_bonus_transfer_in_a_zero_decrement_ladder(par_projection, par_case):
    row = par_policy()
    report = par_case([row])
    zeros = {
        "mortality_experience_pct",
        "paid_up_surrender_rate",
        "acquisition_expense_fixed",
        "acquisition_expense_pct_ap",
        "maintenance_expense_pa",
        "claim_expense",
    }
    contexts = {}
    for basis, context in report.contexts.items():
        params = {**context.params, **{name: 0.0 for name in zeros if name in context.params}}
        if "tax_rate" in params:
            params["tax_rate"] = 0.2
        tables = context.tables.copy()
        for name in ("lapse_rates_par", "commissions_par"):
            if name in tables:
                assumption = tables[name]
                table = replace(assumption.table, values=np.zeros_like(assumption.table.values))
                tables[name] = assumption.model_copy(update={"table": table})
        contexts[basis] = context.model_copy(update={"params": params, "tables": tables})
    report = replace(report, contexts=contexts)
    monthly_return = 0.005
    scenario = replace(
        report.scenarios,
        variables={
            **report.scenarios.variables,
            "par_fund_return": np.full_like(
                report.scenarios.variables["par_fund_return"], monthly_return
            ),
        },
    )
    grid = par_projection(report=report, scenarios=scenario)
    assert grid("as_spread", "be")[240] == 0
    closing = 0
    guarantee = 1_000_000
    for step in range(1, 15):
        premium = 100_000 if step in (1, 13) else 0
        claim = closing + premium
        transfer = 0
        if step == 12:
            added = report.points.frame["B_rate_be"][0] * guarantee
            guarantee += added
            net_return = (
                report.points.frame["F_expected_return"][0]
                - contexts["be"].params["investment_expense"]
            )
            transfer = added * (1 + net_return) ** (-19) / 9
        capital = 1.5 * (0.04 * max(claim, 0) + 0.003 * max(guarantee - claim, 0))
        closing = (claim - transfer - 0.11 / 12 * capital) * (1 + monthly_return * 0.8)
        assert grid("as_close", "be")[step] == pytest.approx(closing, abs=1e-5, rel=0)


def test_selected_return_and_equity_stress_are_isolated(par_projection, par_case):
    report = par_case(clock_rows())
    original = par_projection(report=report)
    shifted = replace(
        report.scenarios,
        variables={
            **report.scenarios.variables,
            "par_fund_return": report.scenarios.variables["par_fund_return"] - 0.002,
        },
    )
    revised = par_projection(report=report, scenarios=shifted)
    for label, value in original.columns.items():
        if label.endswith(("@reserving", "@mc")):
            np.testing.assert_array_equal(value, revised.columns[label], err_msg=label)
    assert np.any(original.get("as_close", "be") != revised.get("as_close", "be"))

    stressed = par_projection(report=report, case=Case("equity", {"equity": Shock(0.3, 1)}))
    for basis in ("reserving", "be", "mc"):
        expected = np.zeros_like(original("fund_return", basis))
        expected[1] = -0.3 * 0.25 if basis != "mc" else 0
        np.testing.assert_allclose(
            stressed("fund_return", basis) - original("fund_return", basis),
            expected,
            atol=0,
            rtol=1e-12,
        )


def test_paid_up_surrender_uses_its_own_claim_point(par_projection):
    row = clock_rows()[4]
    grid = par_projection([row])
    for basis in ("reserving", "be", "mc"):
        expected = np.maximum(
            grid("gsv_premium_scale") * grid("pup_premiums_open", basis)
            + grid("gsv_bonus_scale") * grid("pup_rb_open", basis),
            grid("as_claim", basis) * (grid("pup_sa_open", basis) / row["Sum Assured"]),
        )
        np.testing.assert_allclose(grid("pup_sv_payable", basis), expected, rtol=0, atol=1e-5)
