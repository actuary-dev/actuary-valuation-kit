"""The operator app's logic without a browser, and one headless run of the app itself."""

import json

import polars as pl
import pytest

from avk.api import compare_jobs, submit_job, trace_amount, wait_job
from avk.runs.operator import compare
from avk.runs.operator.report import private_text
from avk.ui import logic

from .conftest import cases_book, with_settings


@pytest.fixture
def cases_job(book, tmp_path):
    store = tmp_path / "store"
    status = submit_job(cases_book(book), store=store)
    assert status.state == "succeeded", status.error
    return status.job_id, str(store)


def test_settings_from_the_environment():
    assert logic.settings({}) == logic.Settings("avk-jobs", "avk-approvals", "policy")
    chosen = logic.settings(
        {"AVK_JOB_STORE": "s", "AVK_APPROVALS": "r", "AVK_OPERATOR_VISIBILITY": "aggregate"}
    )
    assert chosen == logic.Settings("s", "r", "aggregate")
    assert logic.settings({"AVK_OPERATOR_VISIBILITY": "everything"}).visibility == "aggregate"


def test_validate_and_launch(book, tmp_path):
    store, register = str(tmp_path / "store"), str(tmp_path / "approvals")
    assert not logic.validate(str(tmp_path / "missing.json")).ok
    checked = logic.validate(str(book))
    assert checked.ok and checked.lines[0] == "Input check passed"
    lines = logic.assumption_lines(str(book), register)
    assert "not registered" in lines[0] and "unapproved" in lines[1]

    job_id, message = logic.launch(
        str(book), mode="governed", basis="be", store=store, register=register
    )
    assert job_id is None and "has never been approved" in message
    assert logic.jobs(store).height == 0

    job_id, message = logic.launch(
        str(book), mode="research", basis="be", store=store, register=register
    )
    assert job_id is not None and "RESEARCH" in message
    assert wait_job(job_id, store=store, timeout=600).state == "succeeded"
    progress = logic.progress(job_id, store)
    assert progress.done and progress.fraction == 1.0 and "succeeded" in progress.text
    assert logic.jobs(store)["Job"].to_list() == [job_id]
    assert logic.governance_lines(job_id, store, register)[0].startswith("RESEARCH run on")


def test_comparison_views(cases_job):
    job_id, store = cases_job
    comparison = compare_jobs(job_id, store=store)
    assert logic.first_measure(comparison.rows) == logic.FIRST_MEASURE
    table = logic.comparison_table(comparison, changed_only=True)
    assert "both zero" not in table["Status"].to_list()
    assert table.columns[:3] == ["Product", "Measure", "Kind"] and "Change_%" in table.columns
    lines = logic.side_lines(comparison)
    assert lines[0].startswith(f"Base: job {job_id}, scenario Base, ungoverned")

    rows = pl.DataFrame(
        {
            "Measure": ["a", "b", "c"],
            "Kind": ["flow", "closing stock", "closing stock"],
            "Change": [1.0, 0.0, 2.0],
        }
    )
    assert logic.first_measure(rows) == "c"  # a stock that moved comes first

    trace = trace_amount(job_id, store=store, product="TERM", measure=logic.FIRST_MEASURE)
    assert any(line.startswith("Formula ProfitSignature:") for line in logic.trace_lines(trace))
    data = logic.record_bytes(
        job_id, store=store, register=store + "-r", comparison=comparison, trace=trace
    )
    record = json.loads(data)
    assert record["job"]["job_id"] == job_id and private_text(data.decode()) == []
    assert logic.history_table(store + "-r").height == 0


def test_the_studio_serves_the_operator_screens(cases_job, tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from avk.ui.studio.server import create_app

    job_id, store = cases_job
    monkeypatch.setenv("AVK_JOB_STORE", store)
    monkeypatch.setenv("AVK_APPROVALS", store + "-r")
    monkeypatch.setenv("AVK_OPERATOR_VISIBILITY", "aggregate")
    client = TestClient(create_app(tmp_path / "home"))

    settings = client.get("/api/operator/settings").json()
    assert settings["store"] == store and settings["visibility"] == "aggregate"
    jobs = client.get("/api/operator/jobs").json()
    assert jobs["columns"] == ["Job", "State", "Submitted"] and jobs["rows"][0][:2] == [
        job_id,
        "succeeded",
    ]
    job = client.get(f"/api/operator/jobs/{job_id}").json()
    assert job["done"] and job["fraction"] == 1.0 and job["products"] == ["TERM"]
    assert job["governance"] == ["Submitted without an assumption-set check"]

    compared = client.post("/api/operator/compare", json={"job_id": job_id}).json()
    assert compared["lines"][0].startswith(f"Base: job {job_id}")
    assert compared["headline"]["measure"] == logic.FIRST_MEASURE
    assert "both zero" not in [row[-2] for row in compared["table"]["rows"]]

    measures = client.get("/api/operator/measures", params={"product": "TERM"}).json()
    assert measures["default"] == logic.FIRST_MEASURE
    trace = {"job_id": job_id, "product": "TERM", "measure": logic.FIRST_MEASURE}
    traced = client.post("/api/operator/trace", json=trace).json()
    assert any(line.startswith("Formula ProfitSignature:") for line in traced["lines"])
    assert traced["trace"]["measure"] == logic.FIRST_MEASURE and traced["trace"]["value"] > 0
    assert traced["policies"] is None  # aggregate visibility, whatever the request asks
    assert "aggregate visibility: policy rows are not shown" in " ".join(traced["lines"])

    record = client.post("/api/operator/record", json={"job_id": job_id, "trace": trace})
    assert record.status_code == 200 and private_text(record.text) == []
    assert record.json()["job"]["job_id"] == job_id
    assert client.get("/api/operator/approvals").json()["rows"] == []
    refused = client.post(
        "/api/operator/approvals/revoke", json={"decision_id": "D-1", "by": "a", "reason": "b"}
    )
    assert refused.status_code == 422


def test_amounts_of_a_job_are_in_its_recorded_currency(book, tmp_path, monkeypatch):
    store = str(tmp_path / "store")
    jobs = {}
    for name in ("GBP", "INR"):
        path = cases_book(book)
        inputs = json.loads(path.read_text(encoding="utf-8"))["Inputs"]
        policies = book.with_name(f"policies_{name}.csv")
        text = book.with_name("policies.csv").read_text(encoding="utf-8")
        policies.write_text(text.replace("INR", name), encoding="utf-8")
        inputs["Replace"]["policies_term"]["Path"] = str(policies)
        path = with_settings(path, f"{name}.json", Inputs=inputs)
        status = submit_job(path, store=store)
        assert status.state == "succeeded", status.error
        jobs[name] = status.job_id

    def units(*ids):
        found = logic.comparison_table(compare_jobs(*ids, store=store))
        return " ".join(found["Units"].drop_nulls().unique())

    one = units(jobs["INR"])
    assert "INR" in one and "$" not in one
    assert "GBP (base), INR (shock)" in units(jobs["GBP"], jobs["INR"])

    asked = {"store": store, "product": "TERM", "measure": logic.FIRST_MEASURE}
    trace = trace_amount(jobs["INR"], **asked)
    assert trace.currency == trace.as_dict()["currency"] == "INR"
    assert any("units INR" in line for line in logic.trace_lines(trace))
    assert trace.policy_count == 8 and trace.policies_missing == 0

    read = compare.drilldown

    def one_blank(*args, **kwargs):
        frame = read(*args, **kwargs)
        blank = pl.when(pl.int_range(pl.len()) > 0).then(pl.col(logic.FIRST_MEASURE))
        return frame.with_columns(blank.alias(logic.FIRST_MEASURE))

    monkeypatch.setattr(compare, "drilldown", one_blank)
    assert trace_amount(jobs["INR"], **asked).policies_missing == 1
