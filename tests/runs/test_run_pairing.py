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


def test_identical_old_records_agree_except_the_unrecorded_aspects():
    checks = by_aspect(record(), record())
    assert {name for name, c in checks.items() if c.status != SAME} == {
        "Currency",
        "Policies · TERM",
        "Run scope",
    }
    assert checks["Policies · TERM"].effect == REVIEW
    assert checks["Run scope"].effect == INFO
    assert "Currency" in checks["Currency"].detail
    assert checks["Currency"].status == UNKNOWN and checks["Currency"].effect == REVIEW
    assert checks["Input contents"].a == "2 files"


def test_pair_identity_and_currency():
    from avk import api

    a = record(scope_digest="a" * 64, currency="GBP")
    b = record(scope_digest="b" * 64, currency="EUR")
    checks = by_aspect(a, b)
    assert next(iter(checks)) == "Run scope"
    assert checks["Run scope"].status == DIFFERS and checks["Run scope"].effect == INFO
    assert checks["Currency"].status == DIFFERS and checks["Currency"].effect == "block"
    assert by_aspect(a, a)["Currency"].status == SAME
    assert by_aspect(a, a)["Run scope"].status == SAME
    assert by_aspect(a, record())["Currency"].status == UNKNOWN
    assert api.pair_digest(a, record()) is None
    assert len(api.pair_digest(a, b)) == 64
    assert api.pair_digest(a, b) != api.pair_digest(b, a)


def test_policy_changes_are_expected_only_across_dates():
    def scoped(digest, count=40, date="2025-12-31"):
        return record(
            settings={"Valuation_Date": date},
            scope={
                "policies": {"TERM": count},
                "inputs": {"policies_term": {"role": "policies", "sha256": digest}},
            },
        )

    a = scoped("a" * 64)
    aspect = "Policies · TERM"
    assert by_aspect(a, a)[aspect].status == SAME
    for b in (scoped("b" * 64), scoped("a" * 64, 39)):
        check = by_aspect(a, b)[aspect]
        assert check.status == DIFFERS and check.effect == REVIEW
        assert "40" in check.a and "a" * 12 in check.a
    later = scoped("b" * 64, date="2026-01-31")
    assert by_aspect(a, later)[aspect].effect == INFO


def test_the_run_file_is_compared_by_its_settings_and_not_as_an_input():
    def run(sha: str, **changes: Any) -> dict[str, Any]:
        path = rf"C:\runs\{sha}\run.json"
        inputs = record()["inputs"] | {path: {"path": path, "sha256": sha}}
        return record(inputs=inputs, **changes)

    a, b = run("r1"), run("r2")
    assert "run.json" in by_aspect(a, b)["Input contents"].detail
    a["run_file"], b["run_file"] = r"C:\runs\r1\run.json", r"C:\runs\r2\run.json"
    assert by_aspect(a, b)["Input contents"].status == SAME
    assert by_aspect(a, b)["Input contents"].a == "2 files"
    # An older record cannot say which of its files is the run file.
    del a["run_file"]
    assert "run.json" in by_aspect(a, b)["Input contents"].detail


def test_currency_is_compared_by_product_and_case():
    def mixed(base: str | None, case: str = "EUR") -> dict[str, Any]:
        cases = {"Rebased": {"currencies": {"TERM": case}}}
        scope = {"currency": None, "currencies": {"TERM": base}, "case_inputs": cases}
        return record(scope=scope, currency=None)

    check = by_aspect(mixed("GBP"), mixed("USD"))["Currency"]
    assert check.status == DIFFERS and check.effect == "block"
    assert "TERM" in check.detail and "Rebased" not in check.detail
    assert "GBP" in check.a and "USD" in check.b
    check = by_aspect(mixed("GBP"), mixed("GBP", "USD"))["Currency"]
    assert check.effect == "block" and "Rebased" in check.detail
    assert by_aspect(mixed("GBP"), mixed("GBP"))["Currency"].status == SAME
    assert by_aspect(mixed("GBP"), mixed(None))["Currency"].status == UNKNOWN
    # A known mismatch blocks even when another part of the run is unknown.
    assert by_aspect(mixed(None), mixed(None, "USD"))["Currency"].effect == "block"
    assert by_aspect(mixed("GBP"), record(currency="GBP"))["Currency"].status == SAME


def test_settings_show_only_changed_keys():
    aspect = "Cases and settings"
    a = record(settings={"Batch_Size": 32, "Output_path": "private/a"})
    b = record(settings={"Batch_Size": 64, "Output_path": "private/b", "Currency": "USD"})
    assert by_aspect(a, b)[aspect].status == SAME
    b["settings"]["Cases"] = [{"Name": "private"}]
    check = by_aspect(a, b)[aspect]
    assert check.status == DIFFERS and check.effect == REVIEW
    assert "Cases" in check.detail and "private" not in repr(check)
    assert by_aspect({}, b)[aspect].status == UNKNOWN
    a["scope"] = {"settings": {"Device": "cpu"}}
    b["scope"] = {"settings": {"Device": "gpu"}}
    assert "Device" in by_aspect(a, b)[aspect].detail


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
        assert pair["review"] == 3  # engine version, unrecorded currency and policies
        store.update_meta("b", status="failed")
        assert client.get("/api/runs/a/pair", params={"other": "b"}).status_code == 409
