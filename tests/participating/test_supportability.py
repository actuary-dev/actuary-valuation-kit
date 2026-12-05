import numpy as np
import pytest

from avk.model.data import ScenarioSet

from .conftest import VALUATION
from .oracle import project
from .oracle_inputs import oracle_basis, oracle_options, oracle_policy, oracle_switches
from .p2a_parity import parity_check
from .p3_diagnostics import supportability_comparisons


def test_maturity_and_guarantee_cost(par_projection, par_case):
    report = par_case()
    base = report.scenarios
    returns = np.full_like(base.variables["par_fund_return"], -0.003)
    returns[:, 0] = 0
    adverse = ScenarioSet(
        {**base.variables, "par_fund_return": returns},
        ("adverse",),
        np.ones(1),
        "deterministic",
        {},
    )
    grids = par_projection(report=report, scenarios=adverse)
    maturity = np.flatnonzero(grids("maturity"))[0]
    guarantee = 1_000_000 * 1.02**20
    terminal_rate = 0.5 * (0.08 + 10 * 0.025)
    payout = guarantee + terminal_rate * (guarantee - 1_000_000)
    asset_share = grids("as_claim", "be")[maturity]
    target = float(report.points.frame["B_payout_target"][0])
    base_multiple = (
        (target * asset_share - 1_000_000) / (1 + terminal_rate) + 1_000_000
    ) / 1_000_000
    expected_rate = base_multiple ** (1 / 20) - 1 if base_multiple > 0 else 0

    assert grids("guarantee_at_maturity", "be")[0] == pytest.approx(guarantee)
    assert grids("payout_at_maturity", "be")[0] == pytest.approx(payout)
    assert grids("as_claim_at_maturity", "be")[0] == asset_share
    assert grids("payout_ratio", "be")[0] == pytest.approx(payout / asset_share)
    assert 0 < grids("cost_of_guarantee", "be")[0] == pytest.approx(guarantee - asset_share)
    assert grids("supportable_rate_closed_form", "be")[0] == pytest.approx(expected_rate)
    assert grids("payout_at_maturity", "be")[maturity + 1] == 0


def test_supportability_oracle_parity(par_run, par_case, par_projection, parity_rows, tmp_path):
    folder = par_run.parent / "basis"
    report = par_case(parity_rows)
    grids = par_projection(report=report)
    expected, actual, classes = {}, {}, {}
    include = []
    for index, row in enumerate(parity_rows):
        basis = oracle_basis(folder, row, VALUATION)
        policy = oracle_policy(row, VALUATION)
        options = oracle_options(
            report.scenarios,
            0,
            fixed_stress_liabilities=(0.0,) * 10,
            **oracle_switches(folder, row),
        )
        result = project(policy, basis, options)
        for (name, layer), (value, kind) in supportability_comparisons(result).items():
            label = f"{name}@{layer}"
            expected.setdefault(label, []).append(value)
            actual.setdefault(label, []).append(grids(name, layer, policy=index)[0])
            classes[label] = kind
        include.append(result.bonus["target_check"] == "OK")
    parity_check(tmp_path, actual, expected, classes).assert_ok()
    assert grids.get("payout_within_target", "be")[0, :, 0].sum() == sum(include)
