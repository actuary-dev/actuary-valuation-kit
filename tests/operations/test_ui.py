"""The operator app's logic without a browser, and one headless run of the app itself."""

import json
from pathlib import Path

import polars as pl
import pytest

from avk.api import compare_jobs, submit_job, trace_amount, wait_job
from avk.runs.operator.report import private_text
from avk.ui import logic

from .conftest import cases_book

APP = Path(logic.__file__).with_name("app.py")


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


def test_the_app_runs_headless(cases_job, monkeypatch):
    testing = pytest.importorskip("streamlit.testing.v1")
    job_id, store = cases_job
    monkeypatch.setenv("AVK_JOB_STORE", store)
    monkeypatch.setenv("AVK_OPERATOR_VISIBILITY", "aggregate")
    app = testing.AppTest.from_file(str(APP), default_timeout=120)
    app.session_state["job_id"] = job_id
    app.run()
    assert not app.exception, [e.value for e in app.exception]
    shown = " ".join(str(m.value) for m in app.markdown)
    assert f"Base: job {job_id}" in shown
    assert "aggregate visibility: policy rows are not shown" in shown
    assert app.metric[0].label == logic.FIRST_MEASURE
