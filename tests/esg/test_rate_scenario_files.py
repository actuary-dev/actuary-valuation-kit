import json

import numpy as np
import polars as pl
import pytest
from polars.testing import assert_frame_equal

from avk.api import check, run
from avk.assumptions.context import ScenarioVariable
from avk.cli import main
from avk.demo.generate import generate
from avk.esg.library import write_parquet
from avk.esg.supplied import MEASURE_METADATA, SuppliedScenarios
from avk.model.data import ScenarioSet
from avk.runtime.errors import InputError

ROI = [ScenarioVariable("roi", "curve", "roi", "lag")]
RATES = {
    "Source": "generator",
    "Generator": "HullWhiteRatesESG",
    "Settings": {
        "Scenarios": 4,
        "Seed": 2026,
        "Measure": "risk_neutral",
        "Mean_Reversion": 0.05,
        "Volatility": 0.01,
    },
}


def _paths(measure, weights=(0.5, 0.5)):
    return ScenarioSet(
        {"roi": [[0.0, 0.01], [0.0, -0.002]]}, ("1", "2"), np.array(weights), measure, {}, (3, 3)
    )


@pytest.mark.parametrize("measure", ["risk_neutral", "real_world", "deterministic"])
def test_exported_files_carry_the_measure_label(tmp_path, measure):
    path = write_parquet(_paths(measure), tmp_path / "paths.parquet")
    assert pl.read_parquet_metadata(path)[MEASURE_METADATA] == measure
    loaded = SuppliedScenarios(path, ROI, {"Measure": measure}).generate({}, 2)
    assert loaded.measure == measure


@pytest.mark.parametrize(
    ("written", "read"),
    [
        ("risk_neutral", "real_world"),
        ("real_world", "risk_neutral"),
        ("risk_neutral", "deterministic"),
    ],
)
def test_a_stochastic_label_must_match_the_receiving_measure(tmp_path, written, read):
    path = write_parquet(_paths(written), tmp_path / "paths.parquet")
    with pytest.raises(InputError, match=f"generated under {written}, but Settings name {read}"):
        SuppliedScenarios(path, ROI, {"Measure": read}).generate({}, 2)


def test_a_deterministic_or_unlabelled_file_reads_under_any_measure(tmp_path):
    path = write_parquet(_paths("deterministic"), tmp_path / "paths.parquet")
    frame = pl.read_parquet(path)
    unlabelled = tmp_path / "unlabelled.parquet"
    frame.write_parquet(unlabelled)
    for file in (path, unlabelled):
        for measure in ("real_world", "risk_neutral", "deterministic"):
            assert SuppliedScenarios(file, ROI, {"Measure": measure}).generate({}, 2).ids


def test_equal_weights_with_or_without_the_weight_column(tmp_path):
    implicit = write_parquet(_paths("real_world"), tmp_path / "implicit.parquet")
    assert "Weight" not in pl.read_parquet(implicit).columns
    explicit = tmp_path / "explicit.parquet"
    pl.read_parquet(implicit).with_columns(pl.lit(0.5).alias("Weight")).write_parquet(
        explicit, metadata={MEASURE_METADATA: "real_world"}
    )
    first, second = (
        SuppliedScenarios(file, ROI, {"Measure": "real_world"}).generate({}, 2)
        for file in (implicit, explicit)
    )
    np.testing.assert_array_equal(first.weights, second.weights)
    np.testing.assert_array_equal(first.variables["roi"], second.variables["roi"])


@pytest.mark.parametrize("weights", [(1.0, 0.0), (0.25, 0.75 + 5e-13)])
def test_zero_weights_and_the_declared_total_tolerance_are_accepted(tmp_path, weights):
    path = tmp_path / "weighted.parquet"
    pl.DataFrame(
        {
            "Scenario": [1, 1, 2, 2],
            "Seed": [3, 3, 3, 3],
            "Month": [0, 1, 0, 1],
            "Weight": np.repeat(weights, 2),
            "roi": [0.0, 0.01, 0.0, -0.002],
        }
    ).write_parquet(path)
    loaded = SuppliedScenarios(path, ROI, {"Measure": "real_world"}).generate({}, 2)
    np.testing.assert_array_equal(loaded.weights, weights)


@pytest.fixture
def book(tmp_path):
    file = generate(tmp_path / "book", "TERM", 20, 209)
    config = json.loads(file.read_text(encoding="utf-8"))
    config["Inputs"]["Scenarios"] = RATES
    file.write_text(json.dumps(config), encoding="utf-8")
    return file


def _supply(book, path, measure="risk_neutral"):
    config = json.loads(book.read_text(encoding="utf-8"))
    config["Inputs"]["Scenarios"] = {
        "Source": "parquet",
        "Path": str(path),
        "Settings": {"Measure": measure},
    }
    book.write_text(json.dumps(config), encoding="utf-8")


def _aggregate(result):
    path = next(file for file in result.files if file.name.endswith("_aggregate_output.csv"))
    return pl.read_csv(path)


def test_generated_paths_export_and_resupply_reproduce_ids_and_results(book, tmp_path):
    generated = check(book).scenarios
    assert generated is not None and generated.measure == "risk_neutral"
    direct = _aggregate(run(book, output=tmp_path / "direct"))

    exported = tmp_path / "rates.parquet"
    assert main(["scenarios", "generate", str(book), str(exported)]) == 0
    assert pl.read_parquet_metadata(exported)[MEASURE_METADATA] == "risk_neutral"
    frame = pl.read_parquet(exported)
    assert frame["Scenario"].unique().sort().to_list() == [1, 2, 3, 4]
    assert frame["Seed"].unique().to_list() == [2026]

    # Shuffle the rows: the reader restores scenario and month order.
    shuffled = tmp_path / "shuffled.parquet"
    frame.sample(fraction=1.0, shuffle=True, seed=5).write_parquet(
        shuffled, metadata={MEASURE_METADATA: "risk_neutral"}
    )
    for file in (exported, shuffled):
        _supply(book, file)
        supplied = check(book).scenarios
        assert supplied is not None
        assert supplied.ids == generated.ids and supplied.seeds == generated.seeds
        np.testing.assert_array_equal(supplied.weights, generated.weights)
        for name, values in generated.variables.items():
            np.testing.assert_array_equal(supplied.variables[name], values)
    resupplied = _aggregate(run(book, output=tmp_path / "supplied"))
    assert direct["Scenario"].unique().sort().to_list() == [1, 2, 3, 4]
    # Identical inputs give identical results.
    assert_frame_equal(direct, resupplied, check_exact=True)

    _supply(book, exported, "real_world")
    with pytest.raises(InputError, match="generated under risk_neutral"):
        check(book)
