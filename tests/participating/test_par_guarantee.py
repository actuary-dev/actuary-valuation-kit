"""Discounting, unit exit benefits, and the contractual surplus split."""

from dataclasses import replace

import numpy as np

from .conftest import clock_rows


def test_unit_guarantee_matches_discounted_exit_payments(par_projection):
    grid = par_projection(clock_rows())
    for basis in ("reserving", "be", "mc"):
        for policy in range(len(clock_rows())):

            def column(name, basis=basis, policy=policy):
                return grid(name, basis, policy=policy)

            final = np.flatnonzero(column("maturity")).item()
            flow = (
                column("deaths_active")
                + column("deaths_paid_up")
                + column("maturities_active")
                + column("maturities_paid_up")
                + (column("surrenders_active") + column("surrenders_paid_up"))
                * column("gsv_bonus_scale")
            )
            discount = column("discount_factor")
            remaining = np.cumsum((flow * discount)[::-1])[::-1][1 : final + 1]
            conditional = remaining / (discount[:final] * column("in_force_end")[:final])
            np.testing.assert_allclose(column("unit_pv")[:final], conditional, atol=1e-5, rtol=0)
            assert np.all(column("unit_pv")[final:] == 1)


def test_discount_factors_reproduce_reserving_rate_and_mc_spots(par_projection, par_case):
    report = par_case()
    grid = par_projection(report=report)
    t = np.arange(grid("discount_factor", "reserving").size)
    expected = 1.055 ** (-t / 12)
    np.testing.assert_allclose(grid("discount_factor", "reserving"), expected, atol=0, rtol=1e-12)

    table = report.tables["par_spot_rates"]
    years = np.arange(1, len(table.values) + 1)
    spot = np.interp(t / 12, years, table.values[:, table.axes[1].keys.index("risk_free")])
    factor = (1 + spot) ** (-t / 12)
    np.testing.assert_allclose(grid("discount_factor", "mc"), factor, atol=0, rtol=1e-12)
    np.testing.assert_allclose(
        grid("disc_rate", "mc")[1:], factor[:-1] / factor[1:] - 1, atol=0, rtol=1e-12
    )


def test_shares_of_the_declaration_cost(par_projection):
    grid = par_projection(clock_rows())
    for basis in ("reserving", "be", "mc"):
        cost = grid.get("bonus_cost_pp", basis)
        assert np.any(cost > 0)
        for column, divisor in (("sh_transfer_pp", 9), ("fund_cost_pp", 0.9), ("ten_pct_gap", 90)):
            np.testing.assert_allclose(grid.get(column, basis), cost / divisor, atol=0, rtol=1e-12)


def test_reserving_rate_change_preserves_be_and_mc(par_projection, par_case):
    report = par_case()
    original = par_projection(report=report)
    context = report.contexts["reserving"]
    contexts = {
        **report.contexts,
        "reserving": context.model_copy(
            update={"params": {**context.params, "valuation_rate": 0.08}}
        ),
    }
    revised = par_projection(report=replace(report, contexts=contexts))
    assert not np.array_equal(original("unit_pv", "reserving"), revised("unit_pv", "reserving"))
    for basis in ("be", "mc"):
        np.testing.assert_array_equal(
            original("discount_factor", basis), revised("discount_factor", basis)
        )
        np.testing.assert_array_equal(original("unit_pv", basis), revised("unit_pv", basis))
