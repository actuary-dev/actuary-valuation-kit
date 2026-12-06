"""Reconcile the kernel on the invented book, two supplied paths, and the equity shock."""

import numpy as np
import polars as pl
import pytest

from avk.runs.cases import Case, Shock

from .conftest import VALUATION
from .oracle import scenario_options
from .oracle_inputs import oracle_basis


def supplied_scenarios(path, scenarios, basis):
    months = scenarios.variables["par_fund_return"].shape[1]
    frames = []
    for number in (3, 4):
        options = scenario_options(basis, months - 1, number)
        frames.append(
            pl.DataFrame(
                {
                    "Scenario": [number] * months,
                    "Seed": [0] * months,
                    "Month": np.arange(months),
                    **{name: values[0] for name, values in scenarios.variables.items()},
                    "par_fund_return": options.fund_returns,
                    "expense_inflation_add": np.zeros(months),
                }
            )
        )
    pl.concat(frames).write_parquet(path)
    return {"Source": "parquet", "Path": str(path), "Settings": {"Measure": "real_world"}}


@pytest.mark.parametrize("economy", ["central", "supplied", "equity"])
def test_kernel_agrees_with_scalar_oracle(
    par_run, par_case, par_projection, parity_rows, tmp_path, economy
):
    from .p2a_parity import compare_book
    from .parity_map import ifrs17_label, p5_label, supportability_label, valuation_label

    folder = par_run.parent / "basis"
    basis = oracle_basis(folder, parity_rows[0], VALUATION)
    report = par_case(parity_rows)
    if economy == "supplied":
        supplied = supplied_scenarios(tmp_path / "paths.parquet", report.scenarios, basis)
        report = par_case(parity_rows, supplied=supplied)
    stress = 7 if economy == "equity" else 0
    case = Case("equity", {"equity": Shock(basis.stress_sizes[6], 1)}) if stress else None
    grids = par_projection(report=report, case=case)
    for path in range(len(report.scenarios.ids)):
        maxima = compare_book(
            tmp_path, grids, parity_rows, folder, VALUATION, report.scenarios, path, stress=stress
        )
        assert set(maxima) == {
            label
            for label in grids.columns
            if not valuation_label(label)
            and not supportability_label(label)
            and not ifrs17_label(label)
            and not p5_label(label)
        }
