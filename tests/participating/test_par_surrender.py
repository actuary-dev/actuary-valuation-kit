"""Guaranteed and special surrender values use independent scales and floors."""

import numpy as np
import pytest

from .conftest import par_policy


@pytest.mark.parametrize("term", [10, 12, 15, 20, 30])
def test_premium_surrender_scale_grades_to_the_final_two_years(par_projection, term):
    grid = par_projection(
        [par_policy(**{"Policy Term (Years)": term, "Premium Payment Term (Years)": term})]
    )
    years = np.arange(1, term + 1)
    expected = [0.0, 0.30, 0.35, 0.50, 0.50, 0.50, 0.50]
    expected += np.linspace(0.50, 0.90, term - 8)[1:].tolist()
    expected += [0.90, 0.90]
    np.testing.assert_allclose(grid("gsv_premium_scale")[years * 12], expected, atol=0, rtol=1e-12)


def test_bonus_surrender_scale_and_paid_up_comparator(par_projection):
    grid = par_projection()
    years = np.arange(0, 21)
    expected = [0] * 5 + np.linspace(0.25, 0.85, 16).tolist()
    np.testing.assert_allclose(grid("gsv_bonus_scale")[years * 12], expected, atol=0, rtol=1e-12)
    q = grid("q_monthly", "be")
    value = grid("unit_pup_pv")
    for step in range(240):
        remaining = q[step + 1 : 241]
        survival = np.r_[1.0, np.cumprod(1 - remaining)]
        factors = 1.06 ** (-np.arange(1, len(survival)) / 12)
        expected_pv = np.sum(survival[:-1] * remaining * factors) + survival[-1] * factors[-1]
        assert value[step] == pytest.approx(expected_pv, abs=1e-5, rel=0)
    assert np.all(value[240:] == 1)


def test_surrender_switch_and_first_special_step(par_projection, par_case):
    report = par_case([par_policy(start="2020-12-31")])
    for mode in (0, 1, 2):
        grid = par_projection(report=report, fields={"V_ssv_basis": mode})
        for basis in ("reserving", "be", "mc"):
            claim, pv = grid("as_claim", basis), grid("ssv_comparator", basis)
            gsv = grid("gsv_pp", basis)
            ssv = (claim, pv, np.maximum(claim, pv))[mode]
            np.testing.assert_array_equal(grid("ssv_pp", basis), ssv)
            np.testing.assert_array_equal(grid("sv_pp", basis), np.maximum(gsv, ssv))
            code = np.where(grid("in_projection"), np.where(gsv > ssv + 0.005, 1, 2), 0)
            np.testing.assert_array_equal(grid("sv_binding", basis), code)
            assert not np.any(grid("ssv_below_paid_up_pv", basis))
            first = np.flatnonzero(code == 2)
            assert grid("ssv_first_special_step", basis)[0] == (first[0] if len(first) else 0)
