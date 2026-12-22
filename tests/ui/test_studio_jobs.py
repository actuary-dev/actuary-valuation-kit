"""Background jobs: every job ends in the state its work reached, and its record says so once."""

import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from avk.ui.studio import jobs as module  # noqa: E402
from avk.ui.studio.jobs import Job, JobManager  # noqa: E402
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
    assert (refused.status, refused.error) == ("failed", "WorkerExit")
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
