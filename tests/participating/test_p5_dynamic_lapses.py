"""Bonus-cut behaviour, including next-month timing and stress compounding."""

import numpy as np
import pytest

from avk.products.participating.formulas import Participating
from avk.runs.cases import Case, Shock
from avk.runs.compile import product_ir

from .conftest import par_policy
from .test_p5_bonus_rule import RULE_ON, hand_path, with_experience
from .test_p5_static_sources import DECREMENTS
from .test_reserve import changed_parameter

ACTIONS_ON = {**RULE_ON, "B_dynamic_lapses": 1}


def test_actions_share_a_forward_pass_with_asset_share_and_decrements():
    ir = product_ir(Participating)
    coupled = {
        (name, "be") for name in ("as_close", "rb_rate_held", "in_force_end", "lapse_dyn_mult")
    }
    assert any(
        stage.direction == "forward" and coupled <= set(stage.members) for stage in ir.passes
    )


@pytest.mark.parametrize(
    ("base", "experience", "cut", "multiplier"),
    [(0.04, -0.020, 0.01, 1.2), (0.08, -0.120, 0.06, 2.0), (0.04, 0.100, -0.05, 0.8)],
)
def test_lapse_response_and_annual_payment_probability(
    par_case, par_projection, base, experience, cut, multiplier
):
    row = par_policy(start="2022-12-31")
    fields = {
        **ACTIONS_ON,
        "B_rate_be": base,
        "B_rule_rate_cap": 0.12,
        "B_rule_max_cut": 0.07,
        "B_rule_max_rise": 0.06,
    }
    grids = with_experience(
        par_projection,
        par_case([row]),
        fields,
        [(12, experience, base)],
        row["Sum Assured"] + row["Vested Reversionary Bonus"],
    )
    assert grids("lapse_dyn_mult", "be")[12] == 1
    assert grids("bonus_cut", "be")[13] == pytest.approx(cut, rel=1e-12)
    assert grids("lapse_dyn_mult", "be")[13] == pytest.approx(multiplier, rel=1e-12)
    assert grids("lapse_per_instalment", "be")[13] == pytest.approx(0.05 * multiplier, rel=1e-12)
    assert grids("pup_surrender_monthly", "be")[13] == pytest.approx(
        1 - (1 - 0.025 * multiplier) ** (1 / 12), rel=1e-12
    )


def test_lapse_stress_compounds_before_paid_up_cap(par_case, par_projection):
    report = par_case([par_policy(start="2022-12-31")])
    for basis in report.contexts:
        report = changed_parameter(report, basis, "paid_up_surrender_rate", 0.95)
    funds = report.scenarios.variables["par_fund_return"][0, :27].copy()
    funds[11] = -0.4
    grids = par_projection(
        report=report,
        fields={**ACTIONS_ON, "B_rate_be": 0.04, "B_rule_max_cut": 0.01, "B_rule_rate_cap": 0.06},
        scenarios=hand_path(report, funds),
        case=Case("lapse up", {"lapse": Shock(0, 1.2)}),
    )
    assert grids("lapse_dyn_mult", "be")[13] == pytest.approx(1.2, rel=1e-12)
    assert grids("lapse_annual", "be")[13] == pytest.approx(0.05 * 1.2 * 1.2, rel=1e-12)
    assert grids("pup_surrender_monthly", "be")[13] == pytest.approx(
        1 - 0.01 ** (1 / 12), rel=1e-12
    )


def test_lapse_actions_follow_paths_and_keep_static_decrements(action_paths, par_projection):
    report = action_paths([par_policy(start="2015-12-31")])
    off = par_projection(report=report)
    rule = par_projection(report=report, fields=RULE_ON)
    on = par_projection(report=report, fields=ACTIONS_ON)
    zero = changed_parameter(report, "be", "dyn_lapse_cut_slope", 0)
    zero = changed_parameter(zero, "be", "dyn_lapse_rise_slope", 0)
    static = par_projection(report=zero, fields=ACTIONS_ON)
    for name in DECREMENTS:
        for basis in ("reserving", "be", "mc"):
            expected = off.get(name, basis).view(np.uint64)
            np.testing.assert_array_equal(rule.get(name, basis).view(np.uint64), expected)
            np.testing.assert_array_equal(static.get(name, basis).view(np.uint64), expected)
            if basis != "be":
                np.testing.assert_array_equal(on.get(name, basis).view(np.uint64), expected)
    for name, values in off.columns.items():
        if name.endswith(("@reserving", "@mc")) or name in (
            "reserve_pp",
            "mcev_capital",
            "vif_before_tvog",
            "mcev_before_tvog",
        ):
            np.testing.assert_array_equal(on.columns[name].view(np.uint64), values.view(np.uint64))
    for scenario in ("3", "4", "5"):
        path = report.scenarios.ids.index(scenario)
        assert np.any(on("lapse_dyn_mult", "be", path=path) > 1)
    np.testing.assert_array_equal(on("lapse_dyn_mult", "be", path=0), 1.0)
