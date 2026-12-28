"""Background jobs: every job ends in the state its work reached, and its record says so once."""

import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from avk import api  # noqa: E402
from avk.review.finished import file_digest  # noqa: E402
from avk.ui.studio import jobs as module  # noqa: E402
from avk.ui.studio import worker  # noqa: E402
from avk.ui.studio.jobs import Job, JobManager, reason  # noqa: E402
from avk.ui.studio.server import create_app  # noqa: E402
from avk.ui.studio.store import RunMeta, Store, now  # noqa: E402

pytestmark = pytest.mark.ui

START = "import pathlib, sys, time; folder = pathlib.Path(sys.argv[1]); "
FINISH = "(folder / 'result.json').write_text('{\"ok\": true}'); "
SLEEP = "(folder / 'started').touch(); time.sleep(60)"


@pytest.fixture
def workers(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Small programs that stand in for the worker, by job label."""
    programs: dict[str, str] = {}
    popen = subprocess.Popen

    def start(command: list[str], **options: Any) -> subprocess.Popen[bytes]:
        folder = Path(command[-1])
        program = programs[folder.name]
        if not program:
            raise OSError("not enough memory")
        return popen([sys.executable, "-c", START + program, str(folder)], **options)

    monkeypatch.setattr(module.subprocess, "Popen", start)
    return programs


class Desk:
    """A job manager and the outcomes its bookkeeping was told."""

    def __init__(self, root: Path, programs: dict[str, str]) -> None:
        self.root, self.programs = root, programs
        self.manager = JobManager(root)
        self.told: list[tuple[str, str, bool]] = []

    def submit(self, name: str, program: str) -> Job:
        self.programs[name] = program

        def finished(job: Job, result: dict[str, Any]) -> None:
            self.told.append((job.label, job.status, bool(result.get("ok"))))

        return self.manager.submit(
            "run", {}, label=name, folder=self.root / name, on_finish=finished
        )


@pytest.fixture
def desk(tmp_path: Path, workers: dict[str, str]) -> Desk:
    return Desk(tmp_path, workers)


def _until(condition: Callable[[], bool], limit: float = 20.0) -> None:
    started = time.monotonic()
    while not condition():
        assert time.monotonic() - started < limit
        time.sleep(0.02)


def test_a_running_job_stops_once(desk: Desk) -> None:
    job = desk.submit("long", SLEEP)
    _until((desk.root / "long" / "started").exists)
    assert desk.manager.stop(job.id).status == "stopped"
    assert job.message == "Stopped by the user"
    assert not job.error
    assert desk.told == [("long", "stopped", False)]
    desk.manager.stop(job.id)
    assert len(desk.told) == 1


def test_finished_work_stays_completed_when_the_stop_comes_late(desk: Desk) -> None:
    job = desk.submit("done", FINISH + SLEEP)
    _until((desk.root / "done" / "started").exists)
    assert desk.manager.stop(job.id).status == "completed"
    assert desk.manager.stop(job.id).status == "completed"
    assert desk.told == [("done", "completed", True)]


def test_a_queued_job_stops_and_is_recorded(desk: Desk) -> None:
    first, second = desk.submit("first", SLEEP), desk.submit("second", FINISH)
    _until((desk.root / "first" / "started").exists)
    assert desk.manager.stop(second.id).status == "stopped"
    assert desk.told == [("second", "stopped", False)]
    desk.manager.stop(first.id)
    third = desk.submit("third", FINISH)
    _until(lambda: third.status == "completed")
    assert second.status == "stopped"
    assert not (desk.root / "second" / "result.json").exists()


def test_a_worker_that_cannot_start_does_not_block_the_next_job(desk: Desk) -> None:
    refused, after = desk.submit("refused", ""), desk.submit("after", FINISH)
    _until(lambda: after.status == "completed")
    assert (refused.status, refused.error) == ("failed", "OSError")
    assert "not enough memory" in refused.message
    assert desk.told == [("refused", "failed", False), ("after", "completed", True)]


@pytest.mark.parametrize(
    ("recorded", "expected"),
    [("completed", "completed"), ("failed", "failed"), ("running", "stopped")],
)
def test_stopping_a_run_keeps_the_outcome_it_reached(
    tmp_path: Path, recorded: str, expected: str
) -> None:
    store = Store(tmp_path)
    run_id, _ = store.new_run_dir()
    store.save_meta(
        RunMeta(
            id=run_id,
            label="Run",
            workspace="w",
            run_file="valuation.json",
            created=now(),
            run_type="valuation",
            products=["TERM"],
            valuation_date="2025-12-31",
            status=recorded,
        )
    )
    with TestClient(create_app(tmp_path)) as client:
        assert client.post(f"/api/runs/{run_id}/stop").json()["status"] == expected
        assert client.get(f"/api/runs/{run_id}").json()["run"]["status"] == expected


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
        # A stop waits for the outcome, so another request makes it, as in Studio.
        threading.Thread(target=lambda: waiting.append(manager.stop(job.id))).start()
        while job.id not in manager.stopping:
            time.sleep(0.01)
        wait = ["ping", "-n", "30", "127.0.0.1"] if module.os.name == "nt" else ["sleep", "30"]
        return start(wait, creationflags=kwargs["creationflags"])

    monkeypatch.setattr(module.subprocess, "Popen", slow)
    with manager.lock:
        job = manager.submit("unknown", {}, label="stopped at once")
    begun = time.monotonic()
    assert _wait(manager, job, "stopped", "failed", "completed").status == "stopped"
    while job.id in manager.processes:
        assert time.monotonic() - begun < 20, "the worker went on after the stop"
        time.sleep(0.05)
    limit = time.monotonic() + 20
    while not waiting:
        assert time.monotonic() < limit, "the stop never answered"
        time.sleep(0.05)
    assert [stopped.status for stopped in waiting] == ["stopped"]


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
    monkeypatch.setattr(module.JobManager, "_loop", lambda self, lane: None)  # nothing starts
    monkeypatch.setattr("avk.ui.studio.server.time.strftime", lambda *_: "20261223-120000")
    http, store = TestClient(create_app(tmp_path)), Store(tmp_path)
    run_id, _ = store.new_run_dir()
    meta = RunMeta(run_id, "A", "w", "run.json", now(), "Valuation", ["TERM"], "2020-12-31")
    meta.status = "completed"
    store.save_meta(meta)
    ids = [http.post(f"/api/runs/{run_id}/audit", json={"first": 1}).json()["id"] for _ in "ab"]
    assert ids == ["20261223-120000", "20261223-120000-2"]
    assert len(http.get(f"/api/runs/{run_id}").json()["audits"]) == 2


@pytest.mark.parametrize(
    ("result", "says"),
    [
        ({"error": "InputError", "message": "Row 3 has no date."}, "Row 3 has no date."),
        ({"error": "MemoryError", "message": ""}, "ran out of memory"),
        ({"error": "WorkerExit", "message": "The worker ended"}, "Close other programs"),
        ({"error": "KeyError", "message": "'x'", "traceback": "..."}, "(KeyError: 'x')"),
        ({}, "Run it again"),
    ],
)
def test_a_failed_job_says_what_to_do(result, says):
    said = reason(result)
    assert says in said and "InputError" not in said
