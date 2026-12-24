"""The downloaded run record holds no local path, credential or raw policy row, and the
progress of a job can be read from the store."""

import json
from datetime import date

import pytest

from avk.api import (
    approve_assumption_set,
    compare_jobs,
    job_progress,
    run_record,
    submit_governed_job,
    submit_job,
    trace_amount,
)
from avk.cli import main
from avk.runs.operator.report import private_text

from .conftest import cases_book, csv_rows


def private_markers(book) -> list[str]:
    """Strings that would show raw policy rows: identifiers and their field values."""
    rows = csv_rows(book.parent / "policies.csv")
    markers = [row["Policy Number"] for row in rows]
    markers += ["Policy Start Date", "Sum Assured", "Premium Amount"]
    return markers


def test_the_record_holds_no_paths_or_policy_rows(book, tmp_path):
    store, register = tmp_path / "store", tmp_path / "approvals"
    run_file = cases_book(book)
    approve_assumption_set(
        run_file,
        by="A. Approver",
        products=["TERM"],
        bases=["be"],
        effective_from=date(2025, 1, 1),
        name="term-basis",
        register=register,
    )
    job = submit_governed_job(run_file, basis="be", register=register, store=store).status
    comparison = compare_jobs(job.job_id, store=store)
    trace = trace_amount(
        job.job_id, store=store, product="TERM", measure="CASHFLOWS_BE_RESERVES_BE"
    )
    assert trace.policies is not None  # the trace shows policies; the record must not
    record = run_record(
        job.job_id, store=store, register=register, comparison=comparison, trace=trace
    )
    text = json.dumps(record)
    assert private_text(text) == []
    for marker in (
        str(tmp_path),
        str(tmp_path).replace("\\", "/"),
        "Users",
        *private_markers(book),
    ):
        assert marker not in text, marker
    assert record["governance"]["at_submission"]["decision"] == "d000001"
    assert record["governance"]["now"]["state"] == "approved"
    assert record["governance"]["inputs_match_set"] is True
    assert record["verification"] == {"ok": True, "problems": []}
    assert {r["name"] for r in record["results"]} >= {"TERM_Base_aggregate_output", "cases_impact"}
    assert record["comparison"]["shock"]["scenario"] == "mortality increase"
    assert record["comparison"]["change_metric"] == "change_over_absolute_base"
    assert record["comparison"]["change_definition"] == "(value - base) / |base|"
    assert "policies" not in record["trace"] and record["trace"]["policy_count"] == 8


def test_private_text_finds_paths():
    assert private_text(r"read C:\data\book.csv") == ["C:\\"]
    assert private_text("from /home/actuary/book.csv") == ["/home/"]
    assert private_text(r"\\server\share\x") == ["\\\\server\\"]
    assert private_text("TERM_Base_aggregate_output.parquet <input:mortality>") == []


def test_report_command_and_progress(book, tmp_path, capsys):
    store = tmp_path / "store"
    job = submit_job(cases_book(book, detail=False), store=store)
    progress = job_progress(job.job_id, store=store)
    assert (progress.state, progress.stage, progress.attempt_id) == (
        "succeeded",
        "completed",
        "a001",
    )
    assert progress.tables_written == 5 and progress.elapsed is not None
    target = tmp_path / "record.json"
    code = main(
        [
            "report",
            job.job_id,
            "--store",
            str(store),
            "--output",
            str(target),
            "--case",
            "mortality increase",
            "--register",
            str(tmp_path / "none"),
        ]
    )
    assert code == 0
    record = json.loads(target.read_text(encoding="utf-8"))
    assert record["governance"]["summary"].startswith("no assumption-set check")
    assert record["comparison"]["rows"] and private_text(target.read_text()) == []


def test_unfinished_job_has_no_record(book, tmp_path):
    from avk.api import JobError
    from avk.runs.jobs.records import JobFile
    from avk.runs.jobs.store import Job, now, store_folder, write_atomic

    job = Job(store_folder(tmp_path / "store"), "j20261209-000000-123456")
    write_atomic(
        job.file_path,
        JobFile(
            job_id=job.id,
            submitted_at=now(),
            engine_version="0",
            run_file=str(book),
            run_file_sha256="0" * 64,
            stale_after=300.0,
        ),
    )
    with pytest.raises(JobError, match="has not finished"):
        run_record(job.id, store=tmp_path / "store")
    assert job_progress(job.id, store=tmp_path / "store").state == "queued"
