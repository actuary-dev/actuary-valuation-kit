"""Live oracle parity for participating valuation and opening book amounts."""

import numpy as np
import pytest

from avk.runs.cases import Case, Shock

from .conftest import VALUATION
from .oracle import project
from .oracle_inputs import oracle_basis, oracle_options, oracle_policy, oracle_switches
from .p2a_parity import compare_book, parity_check
from .test_kernel_parity_p2a import supplied_scenarios
from .test_reserve import changed_parameter


@pytest.mark.parametrize("economy", ["central", "equity_down", "equity_stress"])
def test_valuation_matches_oracle(
    par_run, par_case, par_projection, parity_rows, tmp_path, economy
):
    folder = par_run.parent / "basis"
    basis = oracle_basis(folder, parity_rows[0], VALUATION)
    report = par_case(parity_rows)
    if economy == "equity_down":
        supplied = supplied_scenarios(tmp_path / "valuation-paths.parquet", report.scenarios, basis)
        report = par_case(parity_rows, supplied=supplied)
    stress = 7 if economy == "equity_stress" else 0
    case = Case("equity", {"equity": Shock(basis.stress_sizes[6], 1)}) if stress else None
    grids = par_projection(report=report, case=case)
    maxima = compare_book(
        tmp_path,
        grids,
        parity_rows,
        folder,
        VALUATION,
        report.scenarios,
        0,
        stress=stress,
        valuation=True,
    )
    assert {
        "net_outgo@be",
        "reserve_pp",
        "estate",
        "capital_if",
        "mcev_before_tvog",
    } <= maxima.keys()


def test_flat_nonhedgeable_capital_matches_oracle(
    par_run, par_case, par_projection, parity_rows, tmp_path
):
    folder = par_run.parent / "basis"
    for row in parity_rows[:3]:
        report = par_case([row])
        policy = oracle_policy(row, VALUATION)
        basis = oracle_basis(folder, row, VALUATION)
        options = oracle_options(report.scenarios, 0, **oracle_switches(folder, row))
        oracle = project(policy, basis, options)
        amount = oracle.risk_capital["nonhedgeable"]
        for name, value in (("nh_capital_flat", amount), ("nh_capital_ratio", 0.0)):
            for layer in report.contexts:
                report = changed_parameter(report, layer, name, value)
        grids = par_projection(report=report)
        requirement = np.asarray(oracle.monthly["mcev"]["nonhedgeable_requirement"])
        actual = {"nh_requirement": grids("nh_requirement")[: requirement.size]}
        expected = {"nh_requirement": requirement}
        for name, value in (
            ("crnhr", oracle.mcev["crnhr"]),
            ("vif_before_tvog", oracle.mcev["vif"] + oracle.mcev["tvog"]),
            ("mcev_before_tvog", oracle.mcev["value"] + oracle.mcev["tvog"]),
        ):
            actual[name] = np.r_[grids(name)[0], np.full(requirement.size - 1, np.nan)]
            expected[name] = np.r_[value, np.full(requirement.size - 1, np.nan)]
        parity_check(tmp_path, actual, expected, dict.fromkeys(actual, "value")).assert_ok()
