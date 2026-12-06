from itertools import pairwise, product

import numba
import numpy as np
import polars as pl
import pytest

from avk.api import check, run
from avk.assumptions.lowering import lower
from avk.cli import main
from avk.model.emit.common import BLOCK
from avk.model.executor import OutputRequest, project
from avk.products.participating.actions_report import ActionsReport
from avk.runs.cases import case_parameters
from avk.runs.valuation import REPORT_GRID_BYTES, report_batch_size

from .p2a_parity import parity_check


def test_generated_actions_report(tmp_path, par_kernel):
    demo = tmp_path / "demo"
    assert (
        main(
            [
                "demo",
                "generate",
                str(demo),
                "--product",
                "PARTICIPATING",
                "--count",
                "200",
                "--seed",
                "209",
            ]
        )
        == 0
    )
    report = check(demo / "participating_dynamic.json")
    static = tmp_path / "static"
    run(demo / "participating_static_paths.json", output=static)
    filename = "PARTICIPATING_actions.csv"
    assert not (static / filename).exists()

    previous_threads = numba.get_num_threads()
    baseline = tmp_path / "default"
    try:
        numba.set_num_threads(1)
        result = run(report.config, output=baseline)
        assert baseline / filename in result.files
        expected_bytes = (baseline / filename).read_bytes()
        for batch, threads in product((1, report.config.batch_size), (1, 4)):
            if (batch, threads) == (report.config.batch_size, 1):
                continue
            numba.set_num_threads(threads)
            destination = tmp_path / f"batch-{batch}-threads-{threads}"
            run(report.config.model_copy(update={"batch_size": batch}), output=destination)
            assert (destination / filename).read_bytes() == expected_bytes
    finally:
        numba.set_num_threads(previous_threads)

    frame = pl.read_csv(baseline / filename, schema_overrides={"Scenario": pl.String})
    scenario_ids = [str(i) for i in range(1, 9)]
    years = list(range(1, report.config.projection_term + 1))
    assert frame.select("Scenario", "Projection_Year").rows() == list(product(scenario_ids, years))
    assert frame.filter(pl.col("Projection_Year") == years[-1])["base_bonus_rate"].null_count() == 8
    row = frame.filter((pl.col("Scenario") == "4") & (pl.col("Projection_Year") == 1))

    assert report.scenarios is not None and report.points is not None
    # Project the checked book with only the columns needed to hand-reconcile crash path year 1.
    columns = (
        ("in_force_begin", "be"),
        ("in_force_end", "be"),
        ("active_begin", "be"),
        ("active_end", "be"),
        ("rb_rate_basis", "be"),
        ("rb_rate_held", "be"),
        ("rb_open", "be"),
        ("rb_vested", "be"),
        ("pup_rb_stock", "be"),
        ("bonus_experience", "be"),
        ("bonus_vests", None),
        ("lapse_dyn_mult", "be"),
        ("policy_month", None),
        ("ppt_months", None),
    )
    labels = tuple(par_kernel.columns[par_kernel.layout.keys.index(key)] for key in columns)
    months = report.config.projection_term * 12
    inputs = lower(
        report.contexts, report.points, report.scenarios, par_kernel, case_parameters(None, months)
    )
    grids = project(par_kernel, inputs, OutputRequest(grids=labels)).grids
    assert grids is not None
    (
        bop,
        eop,
        active_bop,
        active_eop,
        base,
        held,
        open_bonus,
        close_bonus,
        pu_stock,
        experience,
        anniversary,
        lapse,
        policy_month,
        ppt,
    ) = grids[3, :, :, 1:13]

    assure = report.points.frame["Sum_Assured"].to_numpy()
    eligible = (active_eop[:, -1] > 0) & (policy_month[:, -1] <= ppt[:, -1])
    exposure = active_eop[eligible, -1] * (assure[eligible] + close_bonus[eligible, -1])
    declarations = (anniversary > 0) & (active_bop > 0)
    guarantees = (assure[:, None] + open_bonus)[declarations]
    assert (held[eligible, -1] < base[eligible, -1]).any()
    assert np.any(lapse > 1)
    expected = {
        "be_lives_in_force": eop[:, -1].sum(),
        "base_bonus_rate": np.average(base[eligible, -1], weights=exposure),
        "held_bonus_rate": np.average(held[eligible, -1], weights=exposure),
        "contracts_below_base": (held[eligible, -1] < base[eligible, -1]).sum(),
        "contracts_above_base": (held[eligible, -1] > base[eligible, -1]).sum(),
        "investment_experience": np.average(experience[declarations], weights=guarantees),
        "lapse_multiplier": np.average(lapse, weights=bop),
        "be_vested_bonus": np.dot(close_bonus[:, -1], active_eop[:, -1]) + pu_stock[:, -1].sum(),
    }
    classes = {
        "be_lives_in_force": "decrement",
        "base_bonus_rate": "rate",
        "held_bonus_rate": "rate",
        "contracts_below_base": "identifier",
        "contracts_above_base": "identifier",
        "investment_experience": "rate",
        "lapse_multiplier": "rate",
        "be_vested_bonus": "value",
    }
    parity_check(
        tmp_path,
        row.select(*expected).to_dict(as_series=False),
        {name: [value] for name, value in expected.items()},
        classes,
    ).assert_ok()


def _random_grids(paths: int, policies: int, months: int) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(7)
    shape = (paths, policies, months)
    grids = {name: rng.uniform(0.0, 2.0, shape) for name in ActionsReport.columns}
    grids["bonus_vests"] = (rng.uniform(size=shape) < 0.1).astype(np.float64)
    grids["policy_month"] = np.broadcast_to(np.arange(months, dtype=np.float64), shape).copy()
    grids["ppt_months"] = rng.integers(1, months, shape[:2])[:, :, None] * np.ones(shape)
    return grids


def test_actions_report_bytes_ignore_batch_splits():
    paths, policies, months = 3, 2 * BLOCK + 77, 37
    grids = _random_grids(paths, policies, months)

    def table(cuts: tuple[int, ...]) -> bytes:
        report = ActionsReport(tuple(str(p + 1) for p in range(paths)), months)
        bounds = (0, *cuts, policies)
        for lo, hi in pairwise(bounds):
            report.add({name: grid[:, lo:hi] for name, grid in grids.items()})
        return report.tables()["PARTICIPATING_actions"].write_csv().encode()

    whole = table(())
    assert table((1,)) == whole
    assert table((5, BLOCK - 3, BLOCK + 1, 2 * BLOCK)) == whole
    assert table(tuple(range(197, policies, 197))) == whole


@pytest.mark.parametrize(
    ("configured", "paths", "expected"),
    [(8192, 8, 749), (8192, 1000, 5), (8192, 100_000, 1), (3, 2, 3), (8192, 2, BLOCK)],
)
def test_report_batch_size_bounds_grid_memory(configured, paths, expected):
    size = report_batch_size(configured, paths, 15, 373)
    assert size == expected
    assert size == 1 or paths * 15 * 373 * 8 * size <= REPORT_GRID_BYTES
