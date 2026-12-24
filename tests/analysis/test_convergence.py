"""Sampling precision and identity from finished stochastic valuations."""

import hashlib
import json
import math
import re
from statistics import NormalDist
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

import avk.analysis.convergence as analysis
from avk.api import ConfigError, InputError, convergence, run
from avk.cli import main
from avk.demo.generate import generate
from avk.esg.base import DeferredScenarios
from avk.model.data import ScenarioSet
from avk.runs.config import RunConfig
from avk.runtime.errors import OutputError

CODE = "UNIVERSAL_LIFE"
STEP = "Projection_Step"
PAIR_VALUES = [1, 8, 2, 6, 3, 5, 4, 7]
PAIR_UNITS = (0, 0, 1, 1, 2, 2, 3, 3)


@pytest.fixture
def finished(tmp_path, monkeypatch):
    def prepare(values, units, weights=None):
        count = len(values)
        ids = tuple(f"{i + 1:02d}" for i in range(count))
        scenarios = ScenarioSet(
            {"rate": np.zeros((count, 1))},
            ids,
            np.full(count, 1 / count) if weights is None else np.array(weights),
            "real_world",
            {"source": "parquet", "path": r"C:\Users\invented\rates.parquet", "sha256": "abc"},
            units=units,
        )
        config = RunConfig.model_construct(run_type="Valuation", products_to_run=(CODE,))
        monkeypatch.setattr(
            analysis,
            "check",
            lambda *args, **kwargs: SimpleNamespace(
                config=config,
                scenarios=scenarios,
                points=None,
                inputs=SimpleNamespace(locations={}),
                products={},
                case_reports={},
            ),
        )
        monkeypatch.setattr(
            analysis,
            "run_factory",
            lambda config: SimpleNamespace(
                code=CODE,
                case_impact_step=1,
                output_schema=lambda run_type: SimpleNamespace(step=STEP),
            ),
        )
        file = tmp_path / f"{CODE}_Base_aggregate_output.csv"
        rows = pl.DataFrame({"Scenario": ids, STEP: [1] * count, "value": values})
        rows.write_csv(file)
        return file, rows

    return prepare


def _analyze(file, **kwargs):
    return convergence("valuation.json", file.parent, measures=("value",), **kwargs)


def _statistic(result, statistic, paths=8):
    return result.panel.filter((pl.col("Statistic") == statistic) & (pl.col("Paths") == paths)).row(
        0, named=True
    )


@pytest.mark.parametrize(("paths", "level", "tail_units"), [(35, 0.60, 14), (50, 0.82, 9)])
def test_exact_tail_boundary_excludes_the_next_path(finished, paths, level, tail_units):
    file, _ = finished(list(range(1, paths + 1)), tuple(range(paths)))
    result = _analyze(file, cte_levels=(level,))
    assert result.efficiency[f"Tail_Units_{level}"].item() == tail_units


def test_convergence_refuses_to_overwrite_its_run_file(finished):
    file, _ = finished(PAIR_VALUES, PAIR_UNITS)
    config = file.parent / "scenario_identity.json"
    config.write_text("{}", encoding="utf-8")
    with pytest.raises(OutputError, match="scenario_identity.json.*input"):
        convergence(config, file.parent, measures=["value"], output=file.parent)
    assert config.read_text(encoding="utf-8") == "{}"
    assert not (file.parent / "convergence.csv").exists()


def test_antithetic_pair_prefixes_and_intervals(finished):
    file, _ = finished(PAIR_VALUES, PAIR_UNITS)
    result = _analyze(file, percentiles=(0.75,), cte_levels=(0.5,), confidence=0.8)
    assert result.panel["Step"].unique().to_list() == [1]
    assert result.panel.select("Units", "Paths").unique(maintain_order=True).rows() == [
        (2, 4),
        (4, 8),
    ]
    # The first two pairs have means 4.5 and 4.0.
    assert _statistic(result, "Mean", paths=4)["Estimate"] == 4.25
    # The four pair means are 4.5, 4, 4 and 5.5. They average 4.5 and the
    # squared deviations sum to 1.5, giving SE sqrt(1.5 / (3 * 4)).
    mean = _statistic(result, "Mean")
    assert mean["Estimate"] == 4.5
    assert mean["Standard_Error"] == pytest.approx(math.sqrt(0.125))
    z = NormalDist().inv_cdf(0.9)
    half_width = z * math.sqrt(0.125)
    assert (mean["Lower"], mean["Upper"]) == pytest.approx((4.5 - half_width, 4.5 + half_width))

    # P_0.75 is the sixth ordered value, 6. The pair indicator means are .5, 1, 1, .5.
    # SE sqrt(.25 / (3 * 4)) at z=1.28155 gives levels .5650 and .9350 (ranks 5 and 8).
    quantile = _statistic(result, "P_0.75")
    assert quantile["Estimate"] == 6
    assert quantile["Standard_Error"] is None
    assert (quantile["Lower"], quantile["Upper"]) == (5, 8)
    wide = _statistic(_analyze(file, percentiles=(0.75,), cte_levels=()), "P_0.75")
    assert wide["Lower"] == 4 and wide["Upper"] is None
    assert "too small" in wide["Reason"]

    # CTE averages 5, 6, 7, 8. At q=4 the influence pair means are 8, 6, 5, 7.
    # Their squared deviations sum to 5, so the influence SE is sqrt(5 / (3 * 4)).
    cte = _statistic(result, "CTE_0.5")
    assert cte["Estimate"] == 6.5
    assert cte["Standard_Error"] == pytest.approx(math.sqrt(5 / 12))
    half_width = z * math.sqrt(5 / 12)
    assert (cte["Lower"], cte["Upper"]) == pytest.approx((6.5 - half_width, 6.5 + half_width))
    efficiency = result.efficiency.row(0, named=True)
    assert efficiency["Tail_Units_0.5"] == 4
    assert efficiency["Largest_Path_Share_Of_Tail_0.5"] == 0.25
    assert efficiency["Effective_Independent_Paths"] == pytest.approx(48)

    lower = _statistic(_analyze(file, percentiles=(), cte_levels=(0.5,), tail="lower"), "CTE_0.5")
    # The four lowest values average 2.5. The lower influence means are 1, 2, 3 and 4.
    assert lower["Estimate"] == 2.5
    assert lower["Standard_Error"] == pytest.approx(math.sqrt(5 / 12))


def test_independent_paths_and_perfect_pairs(finished):
    values = np.arange(1.0, 9.0)
    file, _ = finished(values, tuple(range(8)))
    independent = _analyze(file, cte_levels=(0.5, 0.8))
    efficiency = independent.efficiency.row(0, named=True)
    assert efficiency["Path_Standard_Deviation"] == pytest.approx(math.sqrt(6))
    assert efficiency["Standard_Error"] == pytest.approx(math.sqrt(6 / 8))
    assert efficiency["Effective_Independent_Paths"] == pytest.approx(8)
    influence = 4 + 2 * np.maximum(values - 4, 0)
    assert _statistic(independent, "CTE_0.5")["Standard_Error"] == pytest.approx(
        influence.std(ddof=1) / math.sqrt(8)
    )
    # The top 20% uses one whole path and 0.6 of the next path.
    assert efficiency["Tail_Units_0.8"] == 2
    assert efficiency["Largest_Path_Share_Of_Tail_0.8"] == pytest.approx(0.625)
    file, _ = finished([1, 8, 2, 7, 3, 6, 4, 5], PAIR_UNITS)
    perfect = _analyze(file)
    assert _statistic(perfect, "Mean")["Standard_Error"] == 0
    assert perfect.efficiency["Effective_Independent_Paths"].item() is None


def test_quantile_endpoint_bounds_and_exact_tail_boundary(finished):
    file, _ = finished([float(i) for i in range(1, 21)], tuple(range(20)))
    result = _analyze(file, percentiles=(0.0, 0.5), cte_levels=(0.95,))
    # P_0 is path 1. One indicator in 20 is set: s = sqrt(0.05 * 0.95 / 19) = 0.05, and the
    # upper bound is the quantile at 1.96 * 0.05 = 0.098, the second path.
    minimum = _statistic(result, "P_0.0", paths=20)
    assert (minimum["Estimate"], minimum["Lower"], minimum["Upper"]) == (1, None, 2)
    # P_0.5 is path 10: s = sqrt(0.25 / 19) = 0.1147, levels 0.275 and 0.725, paths 6 and 15.
    middle = _statistic(result, "P_0.5", paths=20)
    assert (middle["Estimate"], middle["Lower"], middle["Upper"]) == (10, 6, 15)
    assert result.efficiency["Tail_Units_0.95"].item() == 1
    assert result.efficiency["Largest_Path_Share_Of_Tail_0.95"].item() == 1


def test_a_quantile_or_tail_at_the_largest_path_has_no_interval(finished):
    """With 8 paths P_0.95 is the largest one and CTE_0.95 only repeats it. Every path is at or
    below it, which says nothing on its error: a zero error would call it exact."""
    file, _ = finished([5.0, 1.0, 4.0, 2.0, 8.0, 3.0, 7.0, 6.0], tuple(range(8)))
    result = _analyze(file, percentiles=(0.95,), cte_levels=(0.95,))
    for paths in (2, 4, 8):
        for name in ("P_0.95", "CTE_0.95"):
            row = _statistic(result, name, paths=paths)
            assert row["Estimate"] == (5 if paths < 8 else 8)
            assert row["Standard_Error"] is row["Lower"] is row["Upper"] is None
            assert row["Reason"]
        assert _statistic(result, "Mean", paths=paths)["Standard_Error"] > 0


def test_a_tail_of_one_path_has_no_error(finished):
    """20 paths leave the largest one alone above P_0.95. The textbook error is then the gap
    between the two largest values, here a millionth, which is not the precision of the tail."""
    file, _ = finished([0.0] * 18 + [99.999999, 100.0], tuple(range(20)))
    row = _statistic(_analyze(file, cte_levels=(0.95,)), "CTE_0.95", paths=20)
    assert row["Estimate"] == pytest.approx(100, rel=1e-15)
    assert row["Standard_Error"] is row["Lower"] is row["Upper"] is None and row["Reason"]


def test_normal_interval_coverage():
    paths = np.random.default_rng(209).standard_normal((400, 200))
    normal = NormalDist()
    z = normal.inv_cdf(0.975)
    truth = (0, normal.pdf(normal.inv_cdf(0.9)) / 0.1)
    covered = np.zeros(2)
    for values in paths:
        statistics = analysis._statistics(
            values, np.full(200, 0.005), tuple(range(200)), (), (0.9,), "upper", z
        )
        bounds = [(row.lower, row.upper) for row in statistics]
        covered += [low <= value <= high for (low, high), value in zip(bounds, truth, strict=True)]
    assert ((0.90 <= covered / 400) & (covered / 400 <= 0.99)).all()


def test_reordered_rows_and_unselected_steps_are_ignored(finished):
    file, rows = finished(PAIR_VALUES, PAIR_UNITS)
    expected = _analyze(file)
    other_step = rows.with_columns(pl.lit(2).alias(STEP).cast(pl.Int64))
    pl.concat([other_step, rows.reverse()]).write_csv(file)
    actual = convergence("valuation.json", file.parent, measures=("value",), step=1)
    assert actual.panel.equals(expected.panel)
    assert actual.efficiency.equals(expected.efficiency)


@pytest.mark.parametrize(
    ("problem", "id_"), [("missing", "01"), ("extra", "09"), ("repeated", "01")]
)
def test_invalid_path_ids(finished, problem, id_):
    file, rows = finished(PAIR_VALUES, PAIR_UNITS)
    if problem == "missing":
        changed = rows.slice(1)
    else:
        changed = pl.concat([rows, rows.head(1).with_columns(pl.lit(id_).alias("Scenario"))])
    changed.write_csv(file)
    with pytest.raises(InputError, match=rf"(?i){problem}.*{id_}"):
        _analyze(file)


@pytest.mark.parametrize(
    ("units", "weights", "reason"),
    [(PAIR_UNITS, [0.3] + [0.1] * 7, "unequal path weights"), ((), None, "sampling design")],
)
def test_design_with_no_sampling_error(finished, units, weights, reason):
    file, _ = finished(PAIR_VALUES, units, weights)
    result = _analyze(file)
    assert result.panel["Paths"].unique().to_list() == [8]
    for name in ("Standard_Error", "Lower", "Upper"):
        assert result.panel[name].null_count() == result.panel.height
    assert all(reason in note for note in result.panel["Reason"])
    assert result.efficiency["Effective_Independent_Paths"].item() is None
    if weights:
        assert result.efficiency["Weight_Effective_Paths"].item() == pytest.approx(6.25)
    else:
        assert result.identity["units"] is None
    assert result.identity["provenance"] == {"path": "rates.parquet", "sha256": "abc"}


def test_nonfinite_path_blanks_only_its_measure(finished):
    values = np.array(PAIR_VALUES, dtype=float)
    values[1] = np.nan
    file, rows = finished(values, PAIR_UNITS)
    rows.with_columns(pl.lit(2.0).alias("other")).write_csv(file)
    result = convergence("valuation.json", file.parent, measures=("value", "other"))
    bad = result.panel.filter(pl.col("Measure") == "VALUE")
    assert bad["Estimate"].null_count() == bad.height
    assert all("02" in note for note in bad["Reason"])
    assert result.panel.filter(pl.col("Measure") == "OTHER")["Estimate"].to_list() == [2.0] * 10


def test_single_path_is_refused(finished):
    file, _ = finished([1], (0,))
    with pytest.raises(ConfigError, match="multiple.*paths"):
        _analyze(file)


def test_universal_life_summary_and_panel_bytes_at_two_tile_sizes(tmp_path, monkeypatch):
    config = generate(tmp_path / "demo", CODE, 3, 209)
    settings = json.loads(config.read_text(encoding="utf-8"))
    settings["Inputs"]["Scenarios"] = {
        "Source": "generator",
        "Generator": "HullWhiteRatesESG",
        "Settings": {
            "Scenarios": 16,
            "Seed": 7,
            "Measure": "risk_neutral",
            "Mean_Reversion": 0.05,
            "Volatility": 0.03,
        },
    }
    settings["Scenario_Summary"] = {
        "Percentiles": [0.5, 0.75],
        "CTE_Levels": [0.9],
        "Tail": "upper",
    }
    files_by_budget = []
    tile_sizes = []
    monkeypatch.setattr(
        DeferredScenarios, "variables", property(lambda self: pytest.fail("paths materialised"))
    )
    measure = "MCEV_BEL_BE"
    for budget in (524, 1024):
        settings["Output_Request"] = {"Memory_Budget_MiB": budget, "Aggregate_Only": True}
        config.write_text(json.dumps(settings), encoding="utf-8")
        results = tmp_path / f"run-{budget}"
        run(config, output=results)
        record = json.loads((results / "run_record.json").read_text(encoding="utf-8"))
        tile_sizes.extend(plan["path_tile"] for plan in record["resources"]["products"])
        output = tmp_path / f"panel-{budget}"
        assert (
            main(
                [
                    "convergence",
                    str(config),
                    str(results),
                    "--measure",
                    measure,
                    "--step",
                    "0",
                    "--percentile",
                    "0.5",
                    "--percentile",
                    "0.75",
                    "--cte",
                    "0.9",
                    "--output",
                    str(output),
                ]
            )
            == 0
        )
        summary = (
            pl.read_csv(results / f"{CODE}_Base_scenario_summary.csv")
            .filter((pl.col(STEP) == 0) & (pl.col("Output_Column") == measure))
            .row(0, named=True)
        )
        panel = pl.read_csv(output / "convergence.csv").filter(pl.col("Paths") == 16)
        assert panel["Estimate"].to_list() == [
            summary[name] for name in ("Mean", "P_0.5", "P_0.75", "CTE_0.9")
        ]
        files_by_budget.append({path.name: path.read_bytes() for path in output.iterdir()})
    assert min(tile_sizes) < max(tile_sizes) == 16
    assert files_by_budget[0] == files_by_budget[1]
    identity_bytes = files_by_budget[0]["scenario_identity.json"]
    assert not re.search(rb"[A-Za-z]:[\\/]|users|home", identity_bytes, re.IGNORECASE)
    identity = json.loads(identity_bytes)
    assert (identity["generator"], identity["version"], identity["measure"]) == (
        "HullWhiteRatesESG",
        "1",
        "risk_neutral",
    )
    assert identity["settings"]["Volatility"] == 0.03
    assert identity["root_seed"] == 7 and identity["path_own_stream"] is True
    assert (identity["paths"], identity["units"], identity["first_id"], identity["last_id"]) == (
        16,
        16,
        "1",
        "16",
    )
    header = {
        "ids": [str(i) for i in range(1, 17)],
        "seeds": [7] * 16,
        "units": list(range(16)),
        "weights": ["0x1.0000000000000p-4"] * 16,
    }
    digest = hashlib.sha256(json.dumps(header, sort_keys=True, separators=(",", ":")).encode())
    assert identity["sha256"] == digest.hexdigest()
