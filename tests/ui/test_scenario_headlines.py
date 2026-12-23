"""Studio headlines must match the run's path IDs and probability measure."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest

from avk import api
from avk.esg.library import write_parquet
from avk.ui.studio.results import headline, list_outputs

pytestmark = pytest.mark.ui

PRODUCTS = {"TERM": {"headline_metrics": ["value"], "headline_step": 1}}
FILENAME = "TERM_Base_aggregate_output.csv"


def _headline(tmp_path: Path, rows: str, **changes: Any) -> dict[str, Any]:
    (tmp_path / FILENAME).write_text(f"Scenario,Projection_Step,value\n{rows}\n", encoding="utf-8")
    paths = {
        "ids": ["2", "10", "20"],
        "weights": [0.5, 0.25, 0.25],
        "measure": "risk_neutral",
        **changes,
    }
    record = {"scenario_sets": {"TERM": paths}}
    [item] = headline(tmp_path, list_outputs(tmp_path, PRODUCTS), PRODUCTS, record)
    return item


def test_boolean_cells_do_not_become_monetary_amounts(tmp_path: Path) -> None:
    item = _headline(tmp_path, "2,1,true\n10,1,false\n20,1,false")
    assert item["values"]["value"] is None


def test_one_supplied_path_keeps_its_measure_and_checks_id(tmp_path: Path) -> None:
    item = _headline(tmp_path, "01,1,23", ids=["01"], weights=[1])
    assert item["statistic"] == "single" and item["measure"] == "risk_neutral"
    assert item["values"]["value"] == 23
    mismatch = _headline(tmp_path, "1,1,23", ids=["01"], weights=[1])
    assert mismatch["statistic"] == "unavailable"


def test_weighted_mean_uses_ids_and_reporting_step_even_after_reordering(tmp_path: Path) -> None:
    item = _headline(tmp_path, "10,1,20\n2,0,5000\n20,1,100\n2,1,0")
    assert item["values"] == {"value": 30.0}
    assert item["statistic"] == "weighted" and item["scenarios"] == 3
    assert item["measure"] == "risk_neutral" and item["reason"] is None


def test_only_zero_weight_paths_can_be_ignored_when_a_value_is_missing(tmp_path: Path) -> None:
    rows = "2,1,\n10,1,20\n20,1,100"
    assert _headline(tmp_path, rows)["values"]["value"] is None
    assert _headline(tmp_path, rows, weights=[0, 0.25, 0.75])["values"]["value"] == 80.0


@pytest.mark.parametrize(
    "rows",
    [
        "2,0,0\n10,0,20\n20,0,100",
        "2,1,0",
        "2,1,0\n20,1,100",
        "2,1,0\n2,1,20\n20,1,100",
        "2,1,0\n10,1,20\n21,1,100",
    ],
)
def test_incomplete_or_ambiguous_path_sets_have_no_headline(tmp_path: Path, rows: str) -> None:
    item = _headline(tmp_path, rows)
    assert item["values"]["value"] is None
    assert item["statistic"] == "unavailable" and item["reason"]


@pytest.mark.parametrize(
    "changes",
    [
        {"ids": ["2", "10", "10"]},
        {"weights": [0, 0, 0]},
        {"weights": [0.5, 0.5]},
        {"weights": [1, 1, -1]},
        {"weights": [True, False, False]},
        {"weights": [float("nan"), 0.5, 0.5]},
        {"measure": None},
    ],
)
def test_invalid_record_cannot_supply_a_weighted_mean(tmp_path: Path, changes: dict) -> None:
    item = _headline(tmp_path, "2,1,0\n10,1,20\n20,1,100", **changes)
    assert item["values"]["value"] is None
    assert item["statistic"] == "unavailable" and item["reason"]


def test_deterministic_single_result_preserves_zero(tmp_path: Path) -> None:
    pl.DataFrame({"Projection_Step": [0, 1], "value": [1.0, 0.0]}).write_csv(tmp_path / FILENAME)
    [item] = headline(tmp_path, list_outputs(tmp_path, PRODUCTS), PRODUCTS)
    assert item["values"] == {"value": 0.0}
    assert item["statistic"] == "single" and item["scenarios"] == 1
    assert item["measure"] is None and item["reason"] is None


@pytest.mark.parametrize("rows", ["2,1,0\n10,1,20\n20,1,100", "2,0,0\n10,1,20\n20,0,100"])
def test_legacy_paths_without_probabilities_do_not_assume_equal_weights(
    tmp_path: Path, rows: str
) -> None:
    (tmp_path / FILENAME).write_text(f"Scenario,Projection_Step,value\n{rows}\n", encoding="utf-8")
    [item] = headline(tmp_path, list_outputs(tmp_path, PRODUCTS), PRODUCTS)
    assert item["values"]["value"] is None
    assert item["statistic"] == "unavailable" and item["reason"]


def test_legacy_single_path_remains_readable(tmp_path: Path) -> None:
    (tmp_path / FILENAME).write_text(
        "Scenario,Projection_Step,value\n10,0,5\n10,1,20\n", encoding="utf-8"
    )
    [item] = headline(tmp_path, list_outputs(tmp_path, PRODUCTS), PRODUCTS)
    assert item["statistic"] == "single" and item["values"]["value"] == 20.0


@pytest.mark.parametrize("count", [1, 3])
def test_run_records_the_path_set_needed_to_replay_a_headline(tmp_path: Path, count: int) -> None:
    file = api.generate_demo(tmp_path, "TERM", 4)
    base = api.check(file).scenarios
    assert base is not None
    paths = replace(
        base,
        variables={name: np.repeat(v, count, axis=0) for name, v in base.variables.items()},
        ids=("2", "10", "20")[:count],
        weights=np.array([0.5, 0.25, 0.25] if count == 3 else [1.0]),
        measure="real_world",
        seeds=(17, 18, 19)[:count],
    )
    config = json.loads(file.read_text(encoding="utf-8"))
    config["Inputs"]["Scenarios"] = {
        "Source": "parquet",
        "Path": str(write_parquet(paths, tmp_path / "paths.parquet")),
        "Settings": {"Measure": "real_world"},
    }
    file.write_text(json.dumps(config), encoding="utf-8")
    output = tmp_path / "run"
    api.run(file, output=output)
    record = json.loads((output / "run_record.json").read_text(encoding="utf-8"))
    assert record.get("scenario_sets", {}).get("TERM") == {
        "ids": ["2", "10", "20"][:count],
        "weights": [0.5, 0.25, 0.25] if count == 3 else [1.0],
        "measure": "real_world",
    }


def test_run_detail_uses_saved_probabilities_and_exact_scenario_ids(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from avk.ui.studio.server import create_app
    from avk.ui.studio.store import RunMeta, Store, now

    store = Store(tmp_path)
    store.save_meta(
        RunMeta(
            "demo",
            "Demo",
            "term",
            "run.json",
            now(),
            "Valuation",
            ["TERM"],
            "2025-12-31",
            status="completed",
        )
    )
    output = store.run_dir("demo") / "output"
    output.mkdir()
    paths = {
        "ids": ["1", "01", "3"],
        "weights": [0.5, 0.25, 0.25],
        "measure": "real_world",
    }
    record = {"scenario_sets": {"TERM": paths}}
    (output / "run_record.json").write_text(json.dumps(record), encoding="utf-8")
    (output / FILENAME).write_text(
        "Scenario,Projection_Step,MCEV_BEL_BE,MCEV_PVFP_BE\n3,1,100,0\n01,1,20,inf\n1,1,0,10\n",
        encoding="utf-8",
    )
    with TestClient(create_app(tmp_path)) as client:
        [item] = client.get("/api/runs/demo").json()["headline"]
    assert item["statistic"] == "weighted" and item["measure"] == "real_world"
    assert item["values"] == {"MCEV_BEL_BE": 30.0, "MCEV_PVFP_BE": None}
