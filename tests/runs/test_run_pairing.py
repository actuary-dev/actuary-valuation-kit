"""A run pair reports what the two records share and what a reviewer must accept first."""

from pathlib import Path
from typing import Any

import pytest

from avk.api import pair_checks
from avk.runs.pairing import DIFFERS, INFO, REVIEW, SAME, UNKNOWN


def record(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "settings": {
            "Run_Type": "Valuation",
            "Valuation_Date": "2025-12-31",
            "Projection_Term": 30,
        },
        "engine_version": "0.9.0",
        "kernel_identities": {"TERM": "a" * 64},
        "inputs": {
            r"C:\runs\a\inputs\policies.csv": {
                "path": r"C:\runs\a\inputs\policies.csv",
                "sha256": "p1",
            },
            "/data/basis/lapse.csv": {"path": "/data/basis/lapse.csv", "sha256": "l1"},
        },
    }
    for key, value in changes.items():
        if key == "settings":
            base["settings"] = base["settings"] | value
        else:
            base[key] = value
    return base


def by_aspect(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    return {check.aspect: check for check in pair_checks(a, b, ["TERM"])}


def test_identical_records_agree_except_the_unrecorded_currency():
    checks = by_aspect(record(), record())
    assert {name for name, c in checks.items() if c.status != SAME} == {"Currency"}
    assert checks["Currency"].status == UNKNOWN and checks["Currency"].effect == REVIEW
    assert checks["Input contents"].a == "2 files"


def test_a_later_valuation_date_is_information_and_a_new_engine_needs_review():
    later = record(settings={"Valuation_Date": "2026-03-31"}, engine_version="0.9.1")
    checks = by_aspect(record(), later)
    assert (checks["Valuation date"].status, checks["Valuation date"].effect) == (DIFFERS, INFO)
    assert (checks["AVK version"].status, checks["AVK version"].effect) == (DIFFERS, REVIEW)


def test_changed_formulas_and_inputs_are_named_without_paths():
    changed = record(
        kernel_identities={"TERM": "b" * 64},
        inputs={
            r"D:\elsewhere\policies.csv": {"path": r"D:\elsewhere\policies.csv", "sha256": "p1"},
            "/data/basis/lapse.csv": {"path": "/data/basis/lapse.csv", "sha256": "l2"},
            "/data/basis/expenses.csv": {"path": "/data/basis/expenses.csv", "sha256": "e1"},
        },
    )
    checks = by_aspect(record(), changed)
    formulas = checks["Compiled formulas · TERM"]
    assert formulas.status == DIFFERS and formulas.effect == REVIEW
    assert (formulas.a, formulas.b) == ("a" * 12, "b" * 12)
    inputs = checks["Input contents"]
    assert inputs.status == DIFFERS and inputs.effect == REVIEW
    assert "1 identical" in inputs.detail
    assert "changed: lapse.csv" in inputs.detail and "only in B: expenses.csv" in inputs.detail
    text = repr(pair_checks(record(), changed, ["TERM"]))
    assert "C:\\" not in text and "/data/" not in text and "elsewhere" not in text


@pytest.mark.parametrize(
    ("right", "problem"),
    [
        ({"ids": ["1", "2"], "weights": [0.5, 0.5], "measure": "real-world"}, "measures"),
        (
            {"ids": ["1", "3"], "weights": [0.5, 0.5], "measure": "risk-neutral"},
            "Path IDs differ (1 only in A",
        ),
        ({"ids": ["2", "1"], "weights": [0.25, 0.75], "measure": "risk-neutral"}, "probabilit"),
        (None, "Only one run"),
    ],
)
def test_matching_path_ids_alone_do_not_make_paths_equivalent(right, problem):
    left = {"ids": ["1", "2"], "weights": [0.5, 0.5], "measure": "risk-neutral"}
    a = record(scenario_sets={"TERM": left})
    b = record(scenario_sets={"TERM": right} if right else {})
    check = by_aspect(a, b)["Economic paths · TERM"]
    assert check.status == DIFFERS and check.effect == REVIEW
    assert problem in check.detail


def test_reordered_paths_with_the_same_probabilities_agree():
    left = {"ids": ["1", "2"], "weights": [0.25, 0.75], "measure": "risk-neutral"}
    right = {"ids": ["2", "1"], "weights": [0.75, 0.25], "measure": "risk-neutral"}
    a, b = record(scenario_sets={"TERM": left}), record(scenario_sets={"TERM": right})
    assert by_aspect(a, b)["Economic paths · TERM"].status == SAME


def test_missing_records_are_unknown_not_equal():
    checks = by_aspect({}, {})
    assert checks["AVK version"].status == UNKNOWN
    assert checks["Input contents"].status == UNKNOWN
    assert checks["Compiled formulas · TERM"].status == UNKNOWN


@pytest.mark.ui
def test_studio_reports_the_pair_for_two_completed_runs(tmp_path: Path) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    import json

    from fastapi.testclient import TestClient

    from avk.ui.studio.server import create_app
    from avk.ui.studio.store import RunMeta, Store, now

    store = Store(tmp_path)
    for run, value in (("a", record()), ("b", record(engine_version="1.0.0"))):
        store.save_meta(
            RunMeta(
                run,
                run,
                "book",
                "run.json",
                now(),
                "Valuation",
                ["TERM"],
                "2025-12-31",
                status="completed",
            )
        )
        output = store.run_dir(run) / "output"
        output.mkdir()
        (output / "run_record.json").write_text(json.dumps(value), encoding="utf-8")
    with TestClient(create_app(tmp_path)) as client:
        pair = client.get("/api/runs/a/pair", params={"other": "b"}).json()
        names = {c["aspect"]: c for c in pair["checks"]}
        assert names["AVK version"]["status"] == DIFFERS
        assert pair["review"] == 2  # the engine version and the unrecorded currency
        store.update_meta("b", status="failed")
        assert client.get("/api/runs/a/pair", params={"other": "b"}).status_code == 409
