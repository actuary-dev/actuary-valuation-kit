"""The local job contract: equivalent entry points, typed results, failures, verification
and replay from a relocated snapshot."""

import json
import shutil
from pathlib import Path

import polars as pl
import pytest

from avk.api import (
    JobError,
    cancel_job,
    job_manifest,
    job_result,
    job_status,
    replay_job,
    resume_job,
    submit_job,
    verify_job,
)
from avk.cli import main
from avk.outputs.sinks import CsvSink
from avk.outputs.typed import TypedResults, read_labels, typed_results
from avk.runs.jobs import JobCancelled
from avk.testing.demo import column_class
from avk.testing.parity import compare

from .checks import consistent

VOLATILE = {"job_id", "attempt_id", "timings", "submitted_at", "started_at", "finished_at"}


def _stable(manifest: dict) -> dict:
    return {key: value for key, value in manifest.items() if key not in VOLATILE}


def _classes(path: Path) -> dict[str, str]:
    return {name: column_class(name, dtype) for name, dtype in pl.read_parquet_schema(path).items()}


def test_cli_and_python_jobs_agree(book, tmp_path, capsys):
    python_store, cli_store = tmp_path / "python-store", tmp_path / "cli-store"
    status = submit_job(book, store=python_store)
    assert status.state == "succeeded", status.error
    assert main(["job", "submit", str(book), "--store", str(cli_store)]) == 0
    printed = capsys.readouterr().out
    cli_id = printed.split()[1]
    assert f"job {cli_id} succeeded (attempt a001)" in printed

    left = job_manifest(status.job_id, store=python_store)
    exported = tmp_path / "manifest.json"
    command = ["job", "manifest", cli_id, "--store", str(cli_store), "--output", str(exported)]
    assert main(command) == 0
    right = json.loads(exported.read_text(encoding="utf-8"))
    assert _stable(left) == _stable(right)
    assert left["state"] == "succeeded" and left["schema"] == "avk.job-manifest/1"
    assert left["products"]["TERM"]["kernel_identity"]
    assert left["inputs"]["policies_term"]["role"] == "table"
    assert left["inputs"]["run_file"]["role"] == "run_file"
    assert left["paths"]["Base"] == [
        "TERM_Base_aggregate_output.csv",
        "TERM_Base_aggregate_output.parquet",
        "TERM_Base_seriatim_output.csv",
        "TERM_Base_seriatim_output.parquet",
    ]
    for text in (json.dumps(left), exported.read_text(encoding="utf-8")):
        assert str(tmp_path) not in text and tmp_path.as_posix() not in text

    python, cli = job_result(status.job_id, store=python_store), job_result(cli_id, store=cli_store)
    assert python.names == cli.names == ("TERM_Base_aggregate_output", "TERM_Base_seriatim_output")
    for name in python.names:
        typed = python.folder / python.entry(name).parquet.file
        # Keyed output agrees between the entry points and between each CSV and its typed copy.
        compare(
            cli.folder / cli.entry(name).parquet.file, typed, classes=_classes(typed)
        ).assert_ok()
        # The CSV writes NaN as an empty field; the typed copy keeps NaN.
        frame = pl.read_parquet(typed)
        floats = [c for c, dtype in frame.schema.items() if dtype.is_float()]
        as_written = tmp_path / f"{name}-as-written.parquet"
        frame.with_columns(pl.col(floats).fill_nan(None)).write_parquet(as_written)
        compare(python.csv(name), as_written, classes=_classes(typed)).assert_ok()
        labels = read_labels(typed)
        assert labels["schema_version"] == "1" and labels["table"] == name
        assert "job_id" not in labels  # typed copies of equal results are byte-equal
        assert labels["product"] == "TERM" and labels["scenario"] == "Base"
        assert labels["run_type"] == "Valuation"
    seriatim = python.table("TERM_Base_seriatim_output")
    assert seriatim.schema["Policy_Number"] == pl.String
    assert python.table("TERM_Base_aggregate_output").schema["Projection_Step"] == pl.Int64

    for command in ("status", "result", "verify"):
        assert main(["job", command, cli_id, "--store", str(cli_store)]) == 0
    assert verify_job(status.job_id, store=python_store).ok
    consistent(status.job_id, python_store)
    consistent(cli_id, cli_store)


def test_read_error_names_its_logical_source(book, tmp_path):
    mortality = book.parent / "basis" / "mortality.csv"
    mortality.unlink()
    mortality.mkdir()  # reading it fails at the operating system
    store = tmp_path / "store"
    status = submit_job(book, store=store)
    assert status.state == "failed"
    assert [a.state for a in status.attempts] == ["failed"]
    assert "mortality" in status.error and "<input:mortality>" in status.error
    assert str(tmp_path) not in status.error and tmp_path.as_posix() not in status.error
    with pytest.raises(JobError, match="failed: InputError: mortality"):
        job_result(status.job_id, store=store)
    manifest = job_manifest(status.job_id, store=store)
    assert manifest["state"] == "failed" and manifest["results"] == []
    assert manifest["error"] == status.error
    consistent(status.job_id, store)


def test_write_failure_fails_the_job(book, tmp_path):
    store = tmp_path / "store"

    def block_seriatim_table(event):
        # Before the run opens any table: a folder where the seriatim CSV belongs.
        if event.get("event") == "claimed":
            attempt = store / "jobs" / event["job_id"] / "attempts" / event["attempt_id"]
            (attempt / "staging" / "TERM_Base_seriatim_output.csv").mkdir(parents=True)

    status = submit_job(book, store=store, progress=block_seriatim_table)
    assert status.state == "failed"
    assert "OutputError: Cannot write <attempt>" in status.error
    assert str(tmp_path) not in status.error and tmp_path.as_posix() not in status.error
    consistent(status.job_id, store)


def test_cancel_after_the_first_table(book, tmp_path):
    """A request stops the attempt at its next checkpoint: no table opens after it, whatever
    order the run writes its tables in, and nothing is published."""
    store = tmp_path / "store"
    open_at_request: list[str] = []

    def cancel_after_first_table(event):
        if event.get("event") == "table" and not open_at_request:
            attempt = store / "jobs" / event["job_id"] / "attempts" / event["attempt_id"]
            open_at_request.extend(sorted(p.name for p in (attempt / "staging").glob("*.csv")))
            assert cancel_job(event["job_id"], store=store).state == "running"

    status = submit_job(book, store=store, progress=cancel_after_first_table)
    assert open_at_request, "the run wrote no table"
    assert status.state == "cancelled"
    assert [a.state for a in status.attempts] == ["cancelled"]
    staging = store / "jobs" / status.job_id / "attempts" / "a001" / "staging"
    assert sorted(p.name for p in staging.glob("*.csv")) == open_at_request
    with pytest.raises(JobError, match="cancelled"):
        job_result(status.job_id, store=store)
    assert job_manifest(status.job_id, store=store)["state"] == "cancelled"
    consistent(status.job_id, store)


def test_cancel_between_sequential_tables_stops_before_the_next(tmp_path):
    """At the sink: once a table is finished, a request stops the next before it is created."""
    folder = tmp_path / "out"
    requested: list[str] = []

    def checkpoint() -> None:
        if requested:
            raise JobCancelled("cancelled")

    typed = TypedResults(folder, checkpoint=checkpoint, written=lambda t: requested.append(t.name))
    frame = pl.DataFrame({"Policy_Number": ["0001"], "value": [1.5]})
    with typed_results(typed), pytest.raises(JobCancelled):
        sink = CsvSink(folder)
        sink.write_table("first", frame)
        sink.write_table("second", frame)
    assert requested == ["first"]
    assert sorted(p.name for p in folder.iterdir()) == ["first.csv", "first.parquet"]
    assert pl.read_parquet(folder / "first.parquet").schema["Policy_Number"] == pl.String


def test_cancel_before_any_attempt_is_immediate(book, tmp_path):
    store = tmp_path / "store"
    pending = _submit_only(book, store)
    assert job_status(pending, store=store).state == "queued"
    cancelled = cancel_job(pending, store=store)
    assert cancelled.state == "cancelled" and cancelled.attempts == ()
    # A worker started afterwards finds the outcome and runs nothing.
    assert resume_job(pending, store=store).state == "cancelled"
    assert job_status(pending, store=store).attempts == ()
    consistent(pending, store)


def _submit_only(book: Path, store: Path) -> str:
    """Record a job without running it (as a detached submission does before its worker)."""
    from unittest import mock

    from avk.runs.jobs import service

    with mock.patch.object(service, "_spawn", lambda job: None):
        return submit_job(book, store=store, detach=True).job_id


def test_removed_output_and_one_byte_input_change_are_detected(book, tmp_path, capsys):
    store = tmp_path / "store"
    status = submit_job(book, store=store)
    assert verify_job(status.job_id, store=store).ok
    result = job_result(status.job_id, store=store)
    (result.folder / "TERM_Base_seriatim_output.parquet").unlink()
    policies = book.parent / "policies.csv"
    content = bytearray(policies.read_bytes())
    content[-2] = ord("7") if content[-2] != ord("7") else ord("8")
    policies.write_bytes(bytes(content))
    problems = verify_job(status.job_id, store=store).problems
    assert problems == (
        "result TERM_Base_seriatim_output.parquet is missing",
        f"input policies_term has changed since job {status.job_id} read it",
    )
    assert main(["job", "verify", status.job_id, "--store", str(store)]) == 1
    printed = capsys.readouterr().out
    assert "policies_term" in printed and str(tmp_path) not in printed


def test_replay_from_a_relocated_snapshot(book, tmp_path):
    store, custody = tmp_path / "store", tmp_path / "custody"
    original = submit_job(book, store=store, snapshot=custody)
    assert original.state == "succeeded", original.error
    moved = tmp_path / "elsewhere" / "vault"
    moved.parent.mkdir()
    shutil.move(custody / original.job_id, moved)
    shutil.rmtree(book.parent)  # the replay needs nothing but the snapshot
    replay = replay_job(moved, store=store)
    assert replay.identical, replay.differences
    manifest = job_manifest(replay.status.job_id, store=store)
    assert manifest["replay_of"] == original.job_id
    first = job_manifest(original.job_id, store=store)
    assert {k: v for k, v in manifest["inputs"].items() if k != "run_file"} == {
        k: v for k, v in first["inputs"].items() if k != "run_file"
    }
    consistent(replay.status.job_id, store)

    # The failing example: one changed byte in the custodian copy stops the replay.
    mortality = moved / "inputs" / "basis" / "mortality.csv"
    content = bytearray(mortality.read_bytes())
    content[-2] = ord("1") if content[-2] != ord("1") else ord("2")
    mortality.write_bytes(bytes(content))
    with pytest.raises(JobError) as caught:
        replay_job(moved, store=store)
    message = str(caught.value)
    assert f"input mortality differs from the copy job {original.job_id} read" in message
    assert str(tmp_path) not in message
    assert main(["job", "replay", str(moved), "--store", str(store)]) == 1


def test_status_lists_jobs(book, tmp_path, capsys):
    store = tmp_path / "store"
    status = submit_job(book, store=store)
    assert main(["job", "status", "--store", str(store)]) == 0
    assert f"{status.job_id} succeeded" in capsys.readouterr().out
    assert main(["job", "status", status.job_id, "--json", "--store", str(store)]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["state"] == "succeeded" and shown["attempts"][0]["state"] == "succeeded"
    assert (
        job_status(status.job_id, store=store).result
        == store.resolve() / "jobs" / (status.job_id) / "result"
    )
