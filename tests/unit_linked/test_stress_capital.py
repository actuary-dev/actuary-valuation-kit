"""UNIT_LINKED capital uses the non-unit liability in the stress loss."""

import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from numba import get_num_threads, set_num_threads

from avk.api import check, run
from avk.demo.generate import generate
from avk.products.registry import ProductRegistry
from avk.runs.cases import case_parameters
from avk.runs.compile import product_kernel
from avk.runs.stress_capital import _columns, _grids, _lower_batch

PRESETS = Path(__file__).resolve().parents[2] / "src/avk/presets"


def capital_config(folder, count=1000, preset="solvency_ii_unit_linked.yaml"):
    path = generate(folder, "UNIT_LINKED", count, 209)
    return {
        **json.loads(path.read_text()),
        "Run_Type": "StressCapital",
        "Stress_Set": str(PRESETS / preset),
        "Output_path": str(folder / "output/capital"),
    }


def test_unit_linked_accepts_life_stresses(tmp_path):
    config = capital_config(tmp_path, 8, "solvency_ii_life.yaml")
    path = tmp_path / "capital.json"
    path.write_text(json.dumps(config))
    assert len(check(path).stresses) == 6


def test_capital_sources(ul_projection):
    projected, _ = ul_projection()
    mc = projected["mc"]
    pp = mc("gf_bel_pp")
    eligible = mc("eligible_reserve_lives")
    np.testing.assert_allclose(
        pp[eligible > 0] * eligible[eligible > 0], mc("gf_bel")[eligible > 0], atol=1e-5
    )
    assert np.isnan(pp[eligible == 0]).all()
    np.testing.assert_allclose(mc("capital_bel_total"), -mc("unit_reserve") - mc("gf_bel"))


@pytest.fixture
def projection_threads():
    original = get_num_threads()
    yield original
    set_num_threads(original)


def test_stress_capital_run(tmp_path, projection_threads):
    set_num_threads(1)
    config = capital_config(tmp_path)
    path = tmp_path / "capital.json"
    path.write_text(json.dumps(config))
    report = check(path)
    result = run(path)
    set_num_threads(min(4, projection_threads))  # for all that follows, the second run too
    by_name = {p.name: p for p in result.files}
    aggregate = pl.read_csv(by_name["UNIT_LINKED_StressCapital_aggregate_output.csv"])
    seriatim_path = by_name["UNIT_LINKED_StressCapital_seriatim_output.csv"]
    assert pl.read_csv(seriatim_path).height == 1000
    assert pl.read_csv(by_name["cases_impact.csv"]).height == 2
    step1 = aggregate.row(1, named=True)
    for risk in ("mortality", "expense", "lapse up", "equity", "interest"):
        assert step1[f"CAPITAL_{risk}".upper()] > 0

    factory = ProductRegistry.default().for_code("UNIT_LINKED")
    kernel = product_kernel(factory.definition())
    names = _columns(kernel, factory, True)
    names["unit_reserve"] = "unit_reserve@mc"
    months = report.config.projection_term * 12

    def grids(child, case):
        return _grids(
            kernel,
            _lower_batch(child, kernel, case_parameters(case, months), 0, 1000),
            names,
            batch_size=1024,
        )

    base = grids(report, None)
    inforce = base["lives_end"]

    def expected(case_name):
        case = next(c for c in report.cases if c.name == case_name)
        shocked = grids(report.case_reports[case_name], case)
        amount = np.maximum(shocked["bel_pp"] - base["bel_pp"], 0) * inforce
        return shocked, amount

    mass = 0.40 * np.maximum(base["sv"] - base["bel_pp"], 0) * inforce
    assert step1["CAPITAL_MASS LAPSE"] == pytest.approx(np.nansum(mass[:, 1]))
    _, lapse_up = expected("Lapse up")
    _, lapse_down = expected("Lapse down")
    assert step1["CAPITAL_LAPSE"] == pytest.approx(
        np.nansum(np.maximum.reduce([mass, lapse_up, lapse_down])[:, 1])
    )
    eq1, equity_core = expected("Equity core")
    eq2, equity_other = expected("Equity other")
    assert step1["CAPITAL_EQUITY"] == pytest.approx(
        np.nansum(np.maximum(equity_core, equity_other)[:, 1])
    )
    assert np.sum(eq2["bel"][:, 1]) > np.sum(base["bel"][:, 1])
    up, capital_up = expected("Interest up")
    down, capital_down = expected("Interest down")
    for stressed in (up, down):
        assert np.array_equal(stressed["unit_reserve"][:, 0], base["unit_reserve"][:, 0])
    assert step1["CAPITAL_INTEREST"] == pytest.approx(
        np.nansum(np.maximum(capital_up, capital_down)[:, 1])
    )
    config.update(Batch_Size=253, Output_path=str(tmp_path / "batch"))
    path.write_text(json.dumps(config))
    rerun = run(path)
    for actual in rerun.files:
        assert actual.read_bytes() == by_name[actual.name].read_bytes()
