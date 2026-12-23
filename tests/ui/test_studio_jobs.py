"""The studio's background jobs: stopping, and what an unusual end of a job leaves behind."""

import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from avk import api
from avk.review.finished import file_digest
from avk.ui.studio import jobs as job_module
from avk.ui.studio import worker
from avk.ui.studio.jobs import Job, JobManager
from avk.ui.studio.server import create_app
from avk.ui.studio.store import RunMeta, Store, now


def _wait(manager: JobManager, job: Job, *states: str) -> Job:
    limit = time.monotonic() + 60
    while manager.get(job.id).status not in states:
        assert time.monotonic() < limit, f"{job.kind} job stayed {job.status}"
        time.sleep(0.05)
    return manager.get(job.id)


def test_a_job_whose_folder_is_gone_does_not_stop_the_later_ones(tmp_path: Path) -> None:
    """Ending a session removes its checks, also one that is still waiting."""
    manager = JobManager(tmp_path / "jobs")
    ended: list[dict[str, Any]] = []
    with manager.lock:  # the lane cannot start the job before its folder is gone
        lost = manager.submit("unknown", {}, label="lost", on_finish=lambda _, r: ended.append(r))
        shutil.rmtree(lost.folder)
    assert _wait(manager, lost, "failed").error == "FileNotFoundError"
    assert [result["ok"] for result in ended] == [False]
    later = manager.submit("unknown", {}, label="later")
    assert "unknown job kind" in _wait(manager, later, "failed").message


def test_a_stop_while_the_worker_starts_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = JobManager(tmp_path / "jobs")
    start, waiting = subprocess.Popen, []

    def slow(*args: Any, **kwargs: Any) -> Any:
        waiting.append(manager.stop(job.id))
        return start(
            ["ping", "-n", "30", "127.0.0.1"] if job_module.os.name == "nt" else ["sleep", "30"]
        )

    monkeypatch.setattr(job_module.subprocess, "Popen", slow)
    with manager.lock:
        job = manager.submit("unknown", {}, label="stopped at once")
    begun = time.monotonic()
    assert _wait(manager, job, "stopped", "failed", "completed").status == "stopped"
    while job.id in manager.processes:
        assert time.monotonic() - begun < 20, "the worker went on after the stop"
        time.sleep(0.05)
    assert len(waiting) == 1


@pytest.mark.parametrize("state", ["completed", "failed"])
def test_stopping_a_finished_run_changes_nothing(tmp_path: Path, state: str) -> None:
    http, store = TestClient(create_app(tmp_path)), Store(tmp_path)
    run_id, _ = store.new_run_dir()
    meta = RunMeta(run_id, "A", "w", "run.json", now(), "Valuation", ["TERM"], "2020-12-31")
    meta.status = meta.stage = state
    store.save_meta(meta)
    assert http.post(f"/api/runs/{run_id}/stop").json()["status"] == state
    assert store.meta(run_id).status == state


def test_a_job_stopped_in_the_queue_still_cleans_up(tmp_path: Path) -> None:
    """A check removes its composed folder, which holds policy data, when it ends."""
    manager, ended = JobManager(tmp_path / "jobs"), []
    with manager.lock:
        job = manager.submit("check", {}, label="x", on_finish=lambda j, r: ended.append(j.status))
        assert manager.stop(job.id).status == "stopped"
        assert ended == ["stopped"]
    assert manager.stop(job.id).status == "stopped" and ended == ["stopped"]


def test_a_workbook_is_refused_when_an_input_changed(tmp_path: Path) -> None:
    kept, edited = tmp_path / "kept.csv", tmp_path / "edited.csv"
    for path in (kept, edited):
        path.write_text("a\n1\n", encoding="utf-8")
    inputs = {str(path): file_digest(path) for path in (kept, edited)}
    worker._unchanged(inputs)
    edited.write_text("a\n2\n", encoding="utf-8")
    with pytest.raises(api.InputError, match="since this run: edited.csv, gone.csv"):
        worker._unchanged({**inputs, str(tmp_path / "gone.csv"): "0" * 64})


def test_two_workbooks_of_one_second_have_their_own_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(job_module.JobManager, "_loop", lambda self, lane: None)  # nothing starts
    monkeypatch.setattr("avk.ui.studio.server.time.strftime", lambda *_: "20261223-120000")
    http, store = TestClient(create_app(tmp_path)), Store(tmp_path)
    run_id, _ = store.new_run_dir()
    meta = RunMeta(run_id, "A", "w", "run.json", now(), "Valuation", ["TERM"], "2020-12-31")
    meta.status = "completed"
    store.save_meta(meta)
    ids = [http.post(f"/api/runs/{run_id}/audit", json={"first": 1}).json()["id"] for _ in "ab"]
    assert ids == ["20261223-120000", "20261223-120000-2"]
    assert len(http.get(f"/api/runs/{run_id}").json()["audits"]) == 2
