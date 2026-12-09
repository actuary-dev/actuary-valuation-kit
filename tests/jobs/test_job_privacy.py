"""Nothing secret or local leaves a job: a rejected value, a credential or a local path."""

import json
import subprocess
import sys

import pytest

from avk.api import JobError, job_manifest, job_result, submit_job
from avk.cli import main
from avk.runs.jobs.manifest import Scrubber

from .checks import scan

MARKER = "AVK-INVENTED-SECRET-7731"


def _chain(error: BaseException) -> str:
    texts = []
    seen: BaseException | None = error
    while seen is not None:
        texts.append(f"{type(seen).__name__}: {seen}")
        seen = seen.__cause__ or seen.__context__
    return "\n".join(texts)


def test_rejected_configuration_leaves_no_trace_of_its_password(book, tmp_path):
    cfg = json.loads(book.read_text())
    cfg["Inputs"]["Connections"] = {
        "warehouse": {
            "Kind": "postgresql",
            "Host": "db.invalid",
            "Database": "avk",
            "Password": MARKER,
        }
    }
    book.write_text(json.dumps(cfg))
    store, custody = tmp_path / "store", tmp_path / "custody"

    status = submit_job(book, store=store, snapshot=custody)
    assert status.state == "failed"
    assert "Inputs.Connections.warehouse.Password" in status.error
    assert MARKER not in status.error and str(tmp_path) not in status.error
    with pytest.raises(JobError) as caught:
        job_result(status.job_id, store=store)
    assert MARKER not in _chain(caught.value)

    command = [sys.executable, "-c", "from avk.cli import main; raise SystemExit(main())"]
    cli = subprocess.run(
        [*command, "job", "submit", str(book), "--store", str(store), "--snapshot", str(custody)],
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert cli.returncode == 1, cli.stdout + cli.stderr
    assert MARKER not in cli.stdout + cli.stderr
    assert "Inputs.Connections.warehouse.Password" in cli.stderr
    assert str(tmp_path) not in cli.stderr

    exported = tmp_path / "exported.json"
    cli_job = cli.stdout.split()[1]
    assert main(["job", "manifest", cli_job, "--store", str(store), "--output", str(exported)]) == 0
    for manifest in (
        exported.read_text(encoding="utf-8"),
        json.dumps(job_manifest(status.job_id, store=store)),
    ):
        assert MARKER not in manifest
        assert json.loads(manifest)["state"] == "failed"

    # Logs, audit records, outcomes and job files: nothing in the store holds the marker,
    # and no snapshot of the rejected file was made.
    assert scan(store, MARKER) == []
    assert not custody.exists() or not any(custody.iterdir())
    for job_id in (status.job_id, cli_job):
        attempt = store / "jobs" / job_id / "attempts" / "a001"
        record = json.loads((attempt / "staging" / "run_record.json").read_text())
        assert record["status"] == "failed" and record["settings"] == {}
        assert "failed" in (store / "jobs" / job_id / "job.log").read_text(encoding="utf-8")
        assert (attempt / "staging" / "error.log").read_text(encoding="utf-8")


def test_scrubber_removes_local_paths_and_credentials():
    scrub = Scrubber({r"C:\Store\jobs\j1": "<job>"})
    text = (
        r"Cannot write C:\Store\jobs\j1\attempts\a001\staging\x.csv: denied; "
        r"read C:\Users\Some One\data\book.csv and '/home/someone/data/book.csv' "
        r"or \\server\share\book.csv via postgresql://user:hunter2@db/avk "
        "with password=hunter2, 1/12 of TERM_Base_output"
    )
    clean = scrub(text)
    for secret in ("Store", "Some One", "someone", "server", "hunter2"):
        assert secret not in clean, clean
    assert "<job>" in clean and "1/12" in clean and "TERM_Base_output" in clean
