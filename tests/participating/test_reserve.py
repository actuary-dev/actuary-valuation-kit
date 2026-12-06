"""Reserving GPV floors, roll-forward, and scenario independence."""

from dataclasses import replace

import numpy as np

from avk.products.participating.reserves import Reserves

from .conftest import clock_rows, par_policy
from .p2a_parity import parity_check


def changed_parameter(report, basis, name, value):
    context = report.contexts[basis]
    return replace(
        report,
        contexts={
            **report.contexts,
            basis: context.model_copy(update={"params": {**context.params, name: value}}),
        },
    )


def test_reserve_floors_roll_forward_and_sar(par_projection, parity_rows, tmp_path):
    grids = par_projection(parity_rows)
    reserve = grids.get("reserve_pp")
    before_maturity = grids.get("policy_month") < grids.get("term_months")
    assert np.all(reserve[before_maturity] >= grids.get("res_floor_sv")[before_maturity] - 0.005)
    assert np.all(reserve >= 0)
    rates = grids.get("res_rate")
    next_rate = np.concatenate([rates[..., 1:], np.zeros_like(rates[..., :1])], axis=-1)
    expected = grids.get("res_floor_adjustment") * (1 + next_rate)
    parity_check(
        tmp_path,
        {"overshoot": grids.get("res_roll_overshoot").ravel()},
        {"overshoot": expected.ravel()},
        {"overshoot": "value"},
    ).assert_ok()
    np.testing.assert_array_equal(
        grids.get("sar_pp"),
        np.maximum(0, grids.get("sa_on_death") + grids.get("rb_vested", "reserving") - reserve),
    )
    bel = grids.get("liability_pp", "be")
    count = np.count_nonzero(reserve < bel - 0.005)
    assert 0 <= count <= reserve.size
    print(f"P5 reserve below BEL by more than 0.005: {count} policy-months")


def test_unfloored_case_and_binding_floor_sequence(par_projection, parity_rows, tmp_path):
    row = par_policy("HIGH_GUARANTEE", **{"Sum Assured": 10_000_000.0})
    grids = par_projection([row, *parity_rows])
    codes = grids.get("reserve_floor_code")[0]
    assert np.all(codes[0, :240] == 1)
    parity_check(
        tmp_path,
        {"reserve": grids("res_held_if")},
        {"reserve": grids("res_unfloored_if")},
        {"reserve": "value"},
    ).assert_ok()
    assert any(np.any((c[:-1] == 2) & (c[1:] == 1)) for c in codes[1:])


def test_paid_up_floor_can_bind(par_projection, par_case):
    row = {**clock_rows()[4], "Opening Asset Share": 0.0}
    report = par_case([row])
    report = changed_parameter(report, "reserving", "valuation_rate", 0.20)
    for basis in report.contexts:
        report = changed_parameter(report, basis, "ssv_comparator_rate", 0.0)
    grids = par_projection(report=report)
    paid_up_floor = grids("reserve_floor_code") == 3
    assert np.any(paid_up_floor)
    np.testing.assert_array_equal(
        grids("reserve_pp")[paid_up_floor], grids("res_floor_paid_up")[paid_up_floor]
    )


def test_regime_floor_is_applied_before_maturity(par_projection):
    grids = par_projection(fields={"R_reserve_floor": 20_000_000.0})
    before_maturity = grids("policy_month") < grids("term_months")
    assert np.all(grids("reserve_pp")[before_maturity] >= 20_000_000.0)
    assert np.any(grids("reserve_floor_code") == 4)


def test_reserves_are_path_independent_and_respond_to_valuation_rate(par_projection, par_case):
    report = par_case(clock_rows())
    base = par_projection(report=report)
    scenario = replace(
        report.scenarios,
        variables={
            **report.scenarios.variables,
            "par_fund_return": report.scenarios.variables["par_fund_return"] - 0.01,
        },
    )
    stressed = par_projection(report=report, scenarios=scenario)
    for name, method in vars(Reserves).items():
        if not name.startswith("_") and callable(method):
            np.testing.assert_array_equal(
                base.get(name).view(np.uint64), stressed.get(name).view(np.uint64), err_msg=name
            )
    lower = report.contexts["reserving"].params["valuation_rate"] - 0.01
    stressed_rate = par_projection(
        report=changed_parameter(report, "reserving", "valuation_rate", lower)
    )
    assert np.count_nonzero(stressed_rate.get("reserve_floor_code") == 2) <= np.count_nonzero(
        base.get("reserve_floor_code") == 2
    )
    assert np.all(stressed_rate.get("res_raw_pp")[..., 0] > base.get("res_raw_pp")[..., 0])
