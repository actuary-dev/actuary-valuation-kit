"""One terminal outcome under races: cancellation against completion, a killed worker,
and two attempts aiming at the same published destination."""

import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from avk.api import cancel_job, job_status, resume_job, submit_job, wait_job
from avk.cli import main
from avk.runs.jobs import service
from avk.runs.jobs.records import CancelRequest
from avk.runs.jobs.store import Job, create_exclusive, job_ids, now, pid_alive, store_folder

from .checks import consistent


class Silent:
    """A heartbeat that beats once and then stops, as a hung worker's would."""

    def __init__(self, path: Path, interval: float) -> None:
        self.path = path

    def __enter__(self) -> "Silent":
        self.path.touch()
        return self

    def __exit__(self, *exc: object) -> None:
        return None


def _race(target: Path, barrier: threading.Barrier, wins: list[int], pid: int) -> None:
    barrier.wait()
    if create_exclusive(target, CancelRequest(requested_at=now(), by_pid=pid)):
        wins.append(pid)


def test_exclusive_create_has_exactly_one_winner(tmp_path):
    for round_ in range(50):
        target = tmp_path / f"outcome-{round_}.json"
        barrier = threading.Barrier(4)
        wins: list[int] = []
        threads = [
            threading.Thread(target=_race, args=(target, barrier, wins, pid)) for pid in range(4)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert len(wins) == 1
        assert CancelRequest.model_validate_json(target.read_text()).by_pid == wins[0]


def test_interrupted_fallback_leaves_no_record(tmp_path, monkeypatch):
    target = tmp_path / "publication.json"
    record = CancelRequest(requested_at=now(), by_pid=1)

    def no_links(*args):
        raise OSError

    def interrupt_write(fd, *args, **kwargs):
        os.close(fd)
        raise InterruptedError

    def interrupt_rename(*args):
        raise InterruptedError

    monkeypatch.setattr(os, "link", no_links)
    with monkeypatch.context() as patch:
        patch.setattr(os, "fdopen", interrupt_write)
        patch.setattr(Path, "replace", interrupt_rename)
        with pytest.raises(InterruptedError):
            create_exclusive(target, record)
    assert not target.exists()
    barrier = threading.Barrier(4)
    wins = []
    threads = [
        threading.Thread(target=_race, args=(target, barrier, wins, pid)) for pid in range(4)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert wins == [CancelRequest.model_validate_json(target.read_bytes()).by_pid]


def test_process_liveness():
    assert pid_alive(os.getpid())
    finished = subprocess.run([sys.executable, "-c", "pass"], check=True)
    assert finished.returncode == 0
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    assert not pid_alive(child.pid)


def test_cancel_after_the_final_checkpoint_leaves_the_success(book, tmp_path, monkeypatch):
    store = tmp_path / "store"
    real_end = service._end

    def end(job, attempt, state, manifest, error):
        if state == "succeeded":
            assert cancel_job(job.id, store=store).state == "running"  # only a request
        return real_end(job, attempt, state, manifest, error)

    monkeypatch.setattr(service, "_end", end)
    status = submit_job(book, store=store)
    assert status.state == "succeeded" and status.cancel_requested
    assert cancel_job(status.job_id, store=store).state == "succeeded"
    consistent(status.job_id, store)


def test_cancel_before_the_final_checkpoint_wins(book, tmp_path):
    store = tmp_path / "store"

    def cancel_when_projected(event):
        if event.get("stage") == "completed":
            cancel_job(event["job_id"], store=store)

    status = submit_job(book, store=store, progress=cancel_when_projected)
    assert status.state == "cancelled"
    assert [a.state for a in status.attempts] == ["cancelled"]
    consistent(status.job_id, store)


@pytest.mark.parametrize("round_", range(3))
def test_cancel_racing_a_successful_finish_has_one_outcome(book, tmp_path, monkeypatch, round_):
    """A canceller that sees no live attempt commits at the same instant as the worker."""
    store = tmp_path / "store"
    real_end = service._end
    barrier = threading.Barrier(2)
    canceller_result = {}

    def end(job, attempt, state, manifest, error):
        if state == "succeeded":

            def cancel() -> None:
                barrier.wait()
                service._commit_cancel(job, job.file())
                canceller_result["outcome"] = job.outcome()

            thread = threading.Thread(target=cancel)
            thread.start()
            barrier.wait()
            status = real_end(job, attempt, state, manifest, error)
            thread.join()
            return status
        return real_end(job, attempt, state, manifest, error)

    monkeypatch.setattr(service, "_end", end)
    status = submit_job(book, store=store)
    outcome = consistent(status.job_id, store)
    assert canceller_result["outcome"] == outcome  # both parties read the same outcome
    expected = "succeeded" if outcome.state == "succeeded" else "superseded"
    assert [a.state for a in job_status(status.job_id, store=store).attempts] == [expected]


KILLED_WORKER = """
import sys, time
from pathlib import Path
from avk.runs.jobs import service

def stop_before_publication(job, attempt, state, manifest, error):
    Path(sys.argv[3]).write_text(job.id)
    time.sleep(600)

service._end = stop_before_publication
service.submit(sys.argv[1], store=sys.argv[2])
"""


def test_killed_before_publication_then_restarted(book, tmp_path):
    store, signal = tmp_path / "store", tmp_path / "ready"
    worker = subprocess.Popen(
        [sys.executable, "-c", KILLED_WORKER, str(book), str(store), str(signal)]
    )
    try:
        deadline = time.monotonic() + 600
        while not signal.exists():
            assert worker.poll() is None, "the worker ended before publication"
            assert time.monotonic() < deadline, "the worker never reached publication"
            time.sleep(0.2)
    finally:
        worker.kill()
        worker.wait()
    job_id = signal.read_text()
    status = job_status(job_id, store=store)
    assert status.state == "interrupted"
    assert [(a.attempt_id, a.state) for a in status.attempts] == [("a001", "abandoned")]
    job = Job(store_folder(store), job_id)
    assert job.outcome() is None and not job.result.exists()
    # The killed attempt had verified its inventory; it is never published.
    assert (job.attempt("a001").staging / "manifest.json").is_file()

    restarted = resume_job(job_id, store=store)
    assert restarted.state == "succeeded"
    assert [(a.attempt_id, a.state) for a in restarted.attempts] == [
        ("a001", "abandoned"),
        ("a002", "succeeded"),
    ]
    assert consistent(job_id, store).attempt_id == "a002"
    assert "attempt a001 abandoned: process" in job.log_path.read_text(encoding="utf-8")


def _wait_stale(store: Path, monkeypatch) -> str:
    from avk.runs.jobs import store as records

    # Another host cannot rely on the stalled worker's local lease.
    monkeypatch.setattr(records, "host", lambda: "other-host")
    (job_id,) = job_ids(store_folder(store))
    os.utime(Job(store, job_id).attempt("a001").heartbeat_path, (1, 1))
    assert job_status(job_id, store=store).attempts[0].state == "abandoned"
    return job_id


def test_restart_beside_a_stalled_attempt_publishes_the_restart(book, tmp_path, monkeypatch):
    """The stalled attempt wakes after the restart published: it records superseded."""
    store = tmp_path / "store"
    monkeypatch.setattr(service, "Heartbeat", Silent)
    real_end = service._end
    stalled, release = threading.Event(), threading.Event()

    def end(job, attempt, state, manifest, error):
        if attempt.id == "a001":
            stalled.set()
            release.wait(300)
        return real_end(job, attempt, state, manifest, error)

    monkeypatch.setattr(service, "_end", end)
    first = threading.Thread(
        target=submit_job, args=(book,), kwargs={"store": store, "stale_after": 1}
    )
    first.start()
    assert stalled.wait(600)
    job_id = _wait_stale(store, monkeypatch)
    assert resume_job(job_id, store=store).state == "succeeded"
    release.set()
    first.join(300)
    states = {a.attempt_id: a.state for a in job_status(job_id, store=store).attempts}
    assert states == {"a001": "superseded", "a002": "succeeded"}
    assert consistent(job_id, store).attempt_id == "a002"
    assert Job(store_folder(store), job_id).attempt("a001").staging.is_dir()  # not published


def test_stalled_attempt_finishing_first_supersedes_the_restart(book, tmp_path, monkeypatch):
    """The stalled attempt commits while the restart runs: the restart stops unpublished."""
    store = tmp_path / "store"
    monkeypatch.setattr(service, "Heartbeat", Silent)
    real_end = service._end
    stalled, release = threading.Event(), threading.Event()
    restart_running, restart_go = threading.Event(), threading.Event()

    def end(job, attempt, state, manifest, error):
        if attempt.id == "a001":
            stalled.set()
            release.wait(300)
        return real_end(job, attempt, state, manifest, error)

    def hold_restart(event):
        if event.get("event") == "table":
            restart_running.set()
            restart_go.wait(300)

    monkeypatch.setattr(service, "_end", end)
    first = threading.Thread(
        target=submit_job, args=(book,), kwargs={"store": store, "stale_after": 1}
    )
    first.start()
    assert stalled.wait(600)
    job_id = _wait_stale(store, monkeypatch)
    restart = threading.Thread(
        target=resume_job, args=(job_id,), kwargs={"store": store, "progress": hold_restart}
    )
    restart.start()
    assert restart_running.wait(600)
    release.set()
    first.join(300)
    restart_go.set()
    restart.join(300)
    states = {a.attempt_id: a.state for a in job_status(job_id, store=store).attempts}
    assert states == {"a001": "succeeded", "a002": "superseded"}
    assert consistent(job_id, store).attempt_id == "a001"


def test_detached_job_is_followed_to_its_terminal_state(book, tmp_path, capsys):
    store = tmp_path / "store"
    submitted = submit_job(book, store=store, detach=True)
    assert submitted.state in ("queued", "running")
    assert wait_job(submitted.job_id, store=store, timeout=600).state == "succeeded"
    assert main(["job", "status", submitted.job_id, "--wait", "--store", str(store)]) == 0
    assert f"job {submitted.job_id} succeeded (attempt a001)" in capsys.readouterr().out
    consistent(submitted.job_id, store)


def test_attempt_being_claimed_does_not_interrupt_the_job(book, tmp_path, monkeypatch):
    # A worker creates the attempt folder, then writes its claim: a status read between the
    # two must not report the job interrupted (a waiting caller would stop there).
    store = tmp_path / "store"
    monkeypatch.setattr(service, "_spawn", lambda job: None)
    submitted = submit_job(book, store=store, detach=True)
    job = Job(store_folder(store), submitted.job_id)
    (job.folder / "attempts" / "a001").mkdir(parents=True)
    status = job_status(submitted.job_id, store=store)
    assert status.state == "queued" and status.attempts == ()
    finished = resume_job(submitted.job_id, store=store)
    assert finished.state == "succeeded"
    assert [a.attempt_id for a in finished.attempts] == ["a001"]
    consistent(submitted.job_id, store)


def test_an_exclusive_record_leaves_no_other_file(tmp_path):
    record = CancelRequest(requested_at=now(), by_pid=1)
    assert create_exclusive(tmp_path / "d000001.json", record)
    assert not create_exclusive(tmp_path / "d000001.json", record)
    assert [path.name for path in tmp_path.iterdir()] == ["d000001.json"]


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows opens a terminal for a program")
def test_a_background_job_opens_no_terminal_window():
    """Nor does a program that it starts: the interpreter of a virtual environment is one."""
    window = "import ctypes; print(ctypes.windll.kernel32.GetConsoleWindow())"
    nested = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {window!r}])"
    for code in (window, nested):
        done = subprocess.run(
            [sys.executable, "-c", code], capture_output=True, text=True, **service._spawn_options()
        )
        assert done.stdout.strip() == "0", done.stderr
