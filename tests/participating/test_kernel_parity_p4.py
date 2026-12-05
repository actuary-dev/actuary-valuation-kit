"""Monthly IFRS 17 parity on both coverage bases."""

from dataclasses import replace

import numpy as np
import pytest

from avk.model.data import ModelPoints

from .conftest import VALUATION, ParGrids
from .oracle import project
from .oracle_inputs import oracle_basis, oracle_options, oracle_policy, oracle_switches
from .p2a_parity import compare_book
from .test_reserve import changed_parameter


def project_oracle_book(
    rows, folder, valuation, scenarios, *, coverage=None, correlations=None, scenario_basis=None
):
    results = []
    for index, row in enumerate(rows):
        policy = oracle_policy(row, valuation, reference=index + 1)
        basis = oracle_basis(folder, row, valuation)
        if scenario_basis is not None:
            basis = scenario_basis(basis)
        if correlations is not None:
            basis = replace(basis, correlations=correlations)
        switches = oracle_switches(folder, row)
        if coverage is not None:
            switches["coverage_basis"] = coverage
        result = project(
            policy,
            basis,
            oracle_options(
                scenarios,
                0,
                observation_months=policy.term_years * 12 - policy.duration + 1,
                **switches,
            ),
        )
        results.append(result)
    return results


@pytest.mark.parametrize("coverage", [0, 1])
def test_ifrs17_live_parity(par_run, par_case, par_projection, parity_rows, tmp_path, coverage):
    folder = par_run.parent / "basis"
    report = par_case(parity_rows)
    fields = {"B_coverage_unit_basis": coverage}
    results = project_oracle_book(
        parity_rows, folder, VALUATION, report.scenarios, coverage=coverage
    )
    ratio = par_projection(report=report, fields=fields)
    ratio_folder = tmp_path / "ratio"
    ratio_folder.mkdir()
    compare_book(
        ratio_folder,
        ratio,
        parity_rows,
        folder,
        VALUATION,
        report.scenarios,
        0,
        ifrs17="ratio",
        reference_results=results,
    )

    points = report.points
    runs = []
    for index, result in enumerate(results):
        flat = replace(report, points=ModelPoints(points.frame.slice(index, 1), points.fields))
        for basis in report.contexts:
            flat = changed_parameter(
                flat, basis, "nf_capital_flat", result.risk_capital["nonfinancial"]
            )
            flat = changed_parameter(flat, basis, "nf_capital_ratio", 0.0)
        runs.append(par_projection(report=flat, fields=fields))
    absolute = ParGrids(
        {
            name: np.concatenate([run.columns[name] for run in runs], axis=1)
            for name in ratio.columns
        }
    )
    compare_book(
        tmp_path,
        absolute,
        parity_rows,
        folder,
        VALUATION,
        report.scenarios,
        0,
        ifrs17="absolute",
        reference_results=results,
    )
