"""Generated rate paths are produced tile by tile and keep the one-tile bytes.

A Hull-White path depends only on the seed and its number, so a valuation can generate
each path tile when it projects it. The files must not depend on the tile size, and the
run must never hold the whole scenario set.
"""

import copy
import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

import avk.model.executor as executor
import avk.runs.valuation as valuation
from avk.api import check, run
from avk.demo.generate import generate
from avk.esg.base import DeferredScenarios
from avk.esg.short_rate import HullWhiteRatesESG

PATHS = 5
RATES = {
    "Source": "generator",
    "Generator": "HullWhiteRatesESG",
    "Settings": {
        "Scenarios": PATHS,
        "First_Scenario": 21,
        "Seed": 2026,
        "Measure": "risk_neutral",
        "Mean_Reversion": 0.05,
        "Volatility": 0.01,
    },
}
SUMMARY = {"Percentiles": [0.5, 0.95], "CTE_Levels": [0.8], "Tail": "upper"}


def _book(folder: Path, *, streamed: bool) -> tuple[Path, dict]:
    file = generate(folder, "TERM", 1100, 209)
    config = json.loads(file.read_text())
    config["Projection_Term"] = 2
    config["Inputs"]["Scenarios"] = copy.deepcopy(RATES)
    config["Scenario_Summary"] = SUMMARY
    config["Output_seriatim_cf_flag"] = 1
    if streamed:
        location = next(v for k, v in config["Inputs"]["Replace"].items() if "polic" in k)
        source = Path(location["Path"])
        target = source.with_suffix(".parquet")
        pl.read_csv(source, infer_schema_length=None).write_parquet(target, row_group_size=300)
        location.update(Path=str(target), Source="parquet")
    return file, config


def _valued(file: Path, config: dict, folder: Path) -> dict[str, bytes]:
    file.write_text(json.dumps(config))
    run(file, output=folder)
    return {path.name: path.read_bytes() for path in sorted(folder.glob("*.csv"))}


def _force_tiles(monkeypatch: pytest.MonkeyPatch, size: int) -> None:
    monkeypatch.setattr(
        valuation, "path_tiles", lambda paths, _size=None: executor.path_tiles(paths, size)
    )


@pytest.mark.parametrize("streamed", [False, True])
def test_generated_tiles_keep_the_one_tile_bytes(tmp_path, monkeypatch, streamed):
    file, config = _book(tmp_path, streamed=streamed)
    # A run never reads the whole generated set: each tile is generated on its own.
    monkeypatch.setattr(
        DeferredScenarios,
        "variables",
        property(lambda self: pytest.fail("the valuation materialised every path")),
    )
    calls: list[tuple[int, int]] = []
    original = HullWhiteRatesESG.generate_paths

    def counted(self, curves, horizon, start, stop):
        calls.append((start, stop))
        return original(self, curves, horizon, start, stop)

    monkeypatch.setattr(HullWhiteRatesESG, "generate_paths", counted)
    expected = _valued(file, {**config, "Batch_Size": 1024}, tmp_path / "one-tile")
    assert set(expected) == {
        "TERM_Base_output.csv",
        "TERM_Base_aggregate_output.csv",
        "TERM_Base_scenario_summary.csv",
        "TERM_Base_seriatim_output.csv",
    }
    aggregate = pl.read_csv(tmp_path / "one-tile" / "TERM_Base_aggregate_output.csv")
    assert aggregate["Scenario"].unique(maintain_order=True).to_list() == list(range(21, 26))
    for size, tiles in (
        (1, [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)]),
        (2, [(0, 2), (2, 4), (4, 5)]),
        (3, [(0, 3), (3, 5)]),
    ):
        _force_tiles(monkeypatch, size)
        calls.clear()
        folder = tmp_path / f"tiles-{size}"
        assert _valued(file, {**config, "Batch_Size": 700}, folder) == expected, size
        # Validation generates every path once up front, then each tile is generated.
        assert calls == [(0, PATHS), (0, 1), *tiles], size


def test_the_generated_set_is_validated_before_projecting(tmp_path, monkeypatch):
    file, config = _book(tmp_path, streamed=False)
    config["Inputs"]["Scenarios"]["Settings"]["Volatility"] = 1e5
    file.write_text(json.dumps(config))
    projected = []
    monkeypatch.setattr(valuation, "project", lambda *args, **kwargs: projected.append(1))
    with pytest.raises(Exception, match="not finite or not above -1 in scenario 21"):
        run(file, output=tmp_path / "out")
    assert not projected


def test_a_deferred_set_is_complete_for_any_reader(tmp_path):
    file, config = _book(tmp_path, streamed=False)
    file.write_text(json.dumps(config))
    deferred = check(file).scenarios
    assert isinstance(deferred, DeferredScenarios)
    assert deferred.ids == tuple(str(path) for path in range(21, 26))
    assert deferred.seeds == (2026,) * PATHS and deferred.measure == "risk_neutral"
    np.testing.assert_array_equal(deferred.weights, np.full(PATHS, 0.2))
    tile = deferred.tile(1, 4)
    assert tile.ids == ("22", "23", "24")
    for name, values in deferred.variables.items():
        np.testing.assert_array_equal(tile.variables[name], values[1:4])
    with pytest.raises(ValueError, match="outside the scenario set"):
        deferred.tile(3, 6)
