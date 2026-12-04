"""Competing decrements, status transitions and actuarial rate adjustments."""

import numpy as np

from .conftest import clock_rows, par_policy


def test_decrements_exhaustively_allocate_each_opening_policy(par_projection):
    grid = par_projection(clock_rows())
    for basis in ("reserving", "be", "mc"):
        np.testing.assert_allclose(grid.get("decrement_identity", basis), 1, atol=0, rtol=1e-9)
        closed = grid.get("in_force_end", basis)
        expired = grid.get("policy_month") >= grid.get("term_months")
        assert np.all(closed[expired] == 0)
    decrement_columns = (
        "active_begin",
        "paid_up_begin",
        "deaths_active",
        "deaths_paid_up",
        "q_annual",
        "q_monthly",
        "lapse_annual",
        "lapse_per_instalment",
        "pup_surrender_monthly",
        "discontinuing",
        "lapses_nv",
        "surrenders_active",
        "conversions",
        "surrenders_paid_up",
        "maturities_active",
        "maturities_paid_up",
        "active_end",
        "paid_up_end",
        "in_force_end",
        "exits",
        "exits_cumulative",
        "decrement_identity",
        "active_share",
    )
    for name in decrement_columns:
        np.testing.assert_array_equal(grid.get(name, "mc"), grid.get(name, "be"), err_msg=name)


def test_discontinuance_changes_at_paid_up_threshold_and_payment_term(par_projection):
    grid = par_projection(clock_rows())
    basis = "be"
    assert grid("deaths_active", basis)[0] == 0
    assert grid("q_annual", "reserving")[1] > grid("q_annual", basis)[1]
    assert grid("lapse_annual", "reserving")[1] < grid("lapse_annual", basis)[1]
    for step in (1, 13):
        assert grid("lapses_nv", basis)[step] == grid("discontinuing", basis)[step] > 0
        assert grid("surrenders_active", basis)[step] == grid("conversions", basis)[step] == 0
    discontinuing = grid("discontinuing", basis)[25]
    assert discontinuing > 0
    assert grid("lapses_nv", basis)[25] == 0
    assert grid("surrenders_active", basis)[25] == discontinuing * 0.4
    assert grid("conversions", basis)[25] == discontinuing * 0.6
    limited = 2
    assert grid("premium_due", policy=limited)[1] == 0
    assert grid("conversions", basis, policy=limited)[1] == 0
    survivor = 1 - grid("deaths_active", basis, policy=limited)[1]
    rate = grid("pup_surrender_monthly", basis, policy=limited)[1]
    assert grid("surrenders_active", basis, policy=limited)[1] == survivor * rate > 0


def test_mortality_age_and_flat_extra(par_projection, par_case):
    row = par_policy(
        **{
            "Gender": "F",
            "Smoking Status": "S",
            "EMR": 1.5,
            "Flat Extra": 2.5,
            "Flat Extra Term (Years)": 2,
        }
    )
    report = par_case([row])
    grid = par_projection(report=report)
    no_extra = par_projection(report=report, fields={"Flat_Extra": 0})
    np.testing.assert_array_equal(grid("mortality_age")[:25], grid("age")[:25] - 2)
    for basis in ("reserving", "be", "mc"):
        delta = grid("q_annual", basis)[:25] - no_extra("q_annual", basis)[:25]
        np.testing.assert_allclose(delta, [0.0025] * 24 + [0], rtol=1e-12, atol=0)

    for age, expected in ((1, 1), (120, 115)):
        test = par_projection(report=report, fields={"Age_at_Entry": age})
        assert test("mortality_age")[0] == expected
