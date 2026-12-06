"""Hand-calculated declarations, timing and isolation of the bonus rule."""

import json
from dataclasses import replace

import numpy as np
import pytest

from avk.runs.cases import Case, Shock

from .conftest import clock_rows, par_policy
from .p5_fingerprint import FIXTURE, hashes, single_path
from .test_reserve import changed_parameter

RULE_ON = {"B_dynamic_bonus": 1}


def hand_path(report, funds):
    variables = {
        name: values[:, : len(funds)] for name, values in report.scenarios.variables.items()
    }
    return replace(report.scenarios, variables={**variables, "par_fund_return": funds[None, :]})


def with_experience(par_projection, report, fields, anniversaries, opening_guarantee):
    """Set one month's investment return at a time to produce known experience."""
    fund = report.scenarios.variables["par_fund_return"][0, :27].copy()
    tax = report.contexts["be"].params["tax_rate"]
    for anniversary, experience, prior in anniversaries:
        month = anniversary - 1
        base = par_projection(report=report, fields=fields, scenarios=hand_path(report, fund))
        guarantee = opening_guarantee if anniversary == 12 else opening_guarantee * (1 + prior)
        before_return = base("as_before_return", "be")[month]
        expected = base("as_expected", "be")[month]
        close = expected + experience * guarantee
        fund[month] = (close - before_return) / (before_return * (1 - tax))
    return par_projection(report=report, fields=fields, scenarios=hand_path(report, fund))


@pytest.mark.parametrize(
    ("base", "cap", "first_experience", "first", "second_experience", "second"),
    [
        (0.040, 0.06, -0.030, 0.030, None, None),
        (0.040, 0.06, -0.030, 0.030, 0.004, 0.035),
        (0.040, 0.06, -0.0035, 0.038, None, None),
        (0.010, 0.06, -0.012, 0.004, -0.040, 0.0),
        (0.050, 0.055, 0.008, 0.054, 0.020, 0.055),
        (0.040, 0.06, 0.0008, 0.040, None, None),
    ],
)
def test_hand_declarations(
    par_case, par_projection, base, cap, first_experience, first, second_experience, second
):
    row = par_policy(start="2015-12-31")
    report = par_case([row])
    fields = {
        **RULE_ON,
        "B_rate_be": base,
        "B_rule_rate_cap": cap,
        "B_rule_max_cut": 0.01,
        "B_rule_max_rise": 0.005,
    }
    events = [(12, first_experience, base)]
    if second_experience is not None:
        events.append((24, second_experience, first))
    guarantee = row["Sum Assured"] + row["Vested Reversionary Bonus"]
    grids = with_experience(par_projection, report, fields, events, guarantee)
    for step, experience, prior in events:
        assert grids("bonus_experience", "be")[step] == pytest.approx(experience, rel=1e-12)
        assert grids("rb_rate_held", "be")[step - 1] == pytest.approx(prior, rel=1e-12)
    assert grids("rb_rate_declared", "be")[12] == pytest.approx(first, rel=1e-12)
    if second is not None:
        assert grids("rb_rate_declared", "be")[24] == pytest.approx(second, rel=1e-12)
    else:
        assert grids("rb_rate_held", "be")[12] == grids("rb_rate_held", "be")[13]
    assert grids("rb_rate", "be")[12] == grids("rb_rate_declared", "be")[12]
    vested = grids("rb_open", "be")[14]
    assert grids("interim_bonus", "be")[14] == pytest.approx(
        first * (row["Sum Assured"] + vested) / 12, rel=1e-12
    )
    if first_experience == 0.0008:
        assert grids("rb_rate_declared", "be")[12] == base


def test_rule_inert_on_central_and_when_sensitivity_is_zero(
    action_paths, par_projection, parity_rows
):
    report = action_paths(parity_rows)
    # The fixture supplies only the P4 column labels. Both projections run here,
    # so the bitwise comparison holds on every platform.
    baseline = json.loads(FIXTURE.read_text(encoding="utf-8"))["central"]
    old_columns = {label.partition("@")[0] for label in baseline}
    central = single_path(report.scenarios, "1")
    off = hashes(par_projection(report=report, scenarios=central))
    on = hashes(par_projection(report=report, scenarios=central, fields=RULE_ON))
    changed = {key for key, value in off.items() if on[key] != value}
    assert {key for key in changed if key.partition("@")[0] in old_columns} == set()
    for scenario in report.scenarios.ids:
        path = single_path(report.scenarios, scenario)
        off = hashes(par_projection(report=report, scenarios=path))
        on = hashes(par_projection(report=report, scenarios=path, fields=RULE_ON))
        assert all(
            on[key] == value for key, value in off.items() if key.endswith(("@reserving", "@mc"))
        )
        if scenario == "4":
            zero = hashes(
                par_projection(
                    report=report, scenarios=path, fields={**RULE_ON, "B_rule_sensitivity": 0}
                )
            )
            assert all(
                zero[key] == value
                for key, value in off.items()
                if key.partition("@")[0] in old_columns
            )


def test_dynamic_vesting_tracks_path_and_compound_growth(action_paths, par_projection):
    rows = [par_policy(start="2015-12-31"), clock_rows()[4]]
    report = action_paths(rows)
    on = par_projection(report=report, fields=RULE_ON)
    off = par_projection(report=report)
    base = on("rb_rate_basis", "be")[0]
    maturity = np.flatnonzero(on("maturity")).item()
    for scenario in ("4", "5"):
        path = report.scenarios.ids.index(scenario)
        assert (on("rb_rate_held", "be", path=path) < base).any()
        assert (
            on("rb_vested", "be", path=path)[maturity] < off("rb_vested", "be", path=path)[maturity]
        )
    up = on("rb_rate_held", "be", path=report.scenarios.ids.index("2"))
    assert base < up.max() <= 0.0385
    assert np.all(on.get("rb_rate_held", "be")[:, 1] == base)
    assert np.all(on.get("rb_rate", "be")[:, 0, maturity + 1 :] == 0)
    np.testing.assert_allclose(
        on.get("rb_closed_form_dynamic", "be"), on.get("rb_vested", "be"), rtol=1e-12, atol=1e-5
    )


def test_reference_asset_share_uses_actual_movements_and_reference_interest(
    par_case, par_projection
):
    row = par_policy(start="2015-12-31", **{"Opening Asset Share": 1000.0})
    report = par_case([row])
    for name, value in (
        ("mortality_experience_pct", 0),
        ("maintenance_expense_pa", 0),
        ("hurdle_rate", 0),
        ("tax_rate", 0.1),
    ):
        for basis in report.contexts:
            report = changed_parameter(report, basis, name, value)
    fields = {
        **RULE_ON,
        "F_expected_return": 1.005**12 - 1 + report.contexts["be"].params["investment_expense"],
        "Instalment_Premium": 90 / (1 - 0.04),
    }
    grids = par_projection(
        report=report,
        fields=fields,
        scenarios=hand_path(report, np.array([0, 0.002, 0.002])),
        case=Case("no lapses", {"lapse": Shock(0, 0)}),
    )
    np.testing.assert_allclose(
        grids("as_expected", "be"), [1000, 1094.905, 1094.905 * 1.0045], rtol=0, atol=1e-5
    )
    np.testing.assert_allclose(
        grids("as_close", "be"), [1000, 1091.962, 1091.962 * 1.0018], rtol=0, atol=1e-5
    )
