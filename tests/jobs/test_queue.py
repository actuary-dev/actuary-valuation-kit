"""Local admission, worker recovery and result parity on a tiny TERM book."""

import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest

from avk import api
from avk.cli import main
from avk.runs.jobs import service
from avk.runs.jobs.store import Job, JobError, job_ids, lease_held

AT = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def run_file(book):
    raw = json.loads(book.read_text())
    raw["Projection_Term"] = 1
    book.write_text(json.dumps(raw))
    return book


@pytest.fixture
def store(tmp_path, monkeypatch):
    from avk.runs import machine

    monkeypatch.setattr(machine, "total_memory", lambda: 4096 * 1024**2)
    monkeypatch.setattr(machine, "available_memory", lambda: 4096 * 1024**2)
    monkeypatch.setattr(machine, "free_disk", lambda folder: 4096 * 1024**2)
    folder = tmp_path / "store"
    api.set_queue_limits(
        store=folder, interactive_slots=1, interactive_memory=100, batch_slots=2, batch_memory=200
    )
    return folder


@pytest.mark.parametrize("lane", ["interactive", "batch"])
@pytest.mark.parametrize(
    "case, expected, reason",
    [
        ("slots", ["wait", "wait", "start"], "slot"),
        ("memory", ["wait", "wait", "start"], "lane"),
        ("free-memory", ["wait", "wait", "start"], "free memory"),
        ("free-disk", ["wait", "wait", "start"], "free disk"),
        ("held-expired", ["held", "expired", "start", "start"], ""),
        ("several", ["start", "start", "wait"], "free memory"),
    ],
)
def test_admit(lane, case, expected, reason):
    assert hasattr(api, "admit"), "The pure queue admission API is missing"
    from avk.runs.jobs.queue import LaneLimits, QueueEntry, QueueLanes, QueueLimits

    other = "batch" if lane == "interactive" else "interactive"

    def entry(job_id, memory, disk=1, *, in_lane=lane, deadline=None):
        return QueueEntry(
            job_id=job_id,
            lane=in_lane,
            queued_at=AT,
            memory_mib=memory,
            disk_mib=disk,
            start_by=deadline,
        )

    slots = 1 if case == "slots" else 4
    limits = QueueLimits(
        schema="avk.queue/1",
        Lanes=QueueLanes(
            interactive=LaneLimits(Slots=slots, Memory_MiB=100),
            batch=LaneLimits(Slots=slots, Memory_MiB=100),
        ),
    )
    running = [entry("running", 60)] if case in {"slots", "memory"} else []
    waiting = [entry("a", 50, 50), entry("b", 1), entry("c", 1, in_lane=other)]
    if case == "held-expired":
        waiting = [
            entry("a", 101),
            entry("b", 1, deadline=AT - timedelta(seconds=1)),
            entry("c", 20),
            entry("d", 20),
        ]
    if case == "several":
        waiting = [entry("a", 20), entry("b", 20), entry("c", 20, in_lane=other)]
    memory = {"free-memory": 20, "several": 55}.get(case)
    disk = 20 if case == "free-disk" else 100
    decisions = api.admit(reversed(waiting), running, limits, memory, disk, AT)
    assert [decision.state for decision in decisions] == expected
    if reason:
        assert reason in next(decision.reason for decision in decisions if decision.state == "wait")


def test_unknown_need():
    assert hasattr(api, "admit"), "The pure queue admission API is missing"
    from avk.runs.jobs.queue import LaneLimits, QueueEntry, QueueLanes, QueueLimits

    lane = LaneLimits(Slots=3, Memory_MiB=100)
    limits = QueueLimits(schema="avk.queue/1", Lanes=QueueLanes(interactive=lane, batch=lane))
    unknown = QueueEntry(job_id="a", lane="batch", queued_at=AT)
    known = QueueEntry(job_id="b", lane="batch", queued_at=AT, memory_mib=5)
    interactive = QueueEntry(job_id="c", lane="interactive", queued_at=AT, memory_mib=5)
    for running, states in [
        ([], ["start", "wait", "start"]),
        ([known.model_copy(update={"job_id": "d"})], ["wait", "wait", "start"]),
    ]:
        assert [
            d.state
            for d in api.admit([unknown, known, interactive], running, limits, None, None, AT)
        ] == states


def reserve(store, job_id, pid):
    from avk.runs.jobs.queue import _reserve

    return _reserve(Job(store, job_id), 1, pid=pid)


def test_live_batch_leaves_interactive_lane_and_parity(run_file, store):
    batch = api.enqueue(run_file, store=store)
    interactive = api.enqueue(run_file, store=store, lane="interactive", memory_mib=24)
    with reserve(store, batch.job_id, os.getpid()):
        status = api.queue_status(store=store)
        assert status.batch.entries[0].state == "running"
        assert api.work_queue(store=store) == 0
        assert api.job_status(batch.job_id, store=store).state == "queued"
    assert api.job_status(interactive.job_id, store=store).state == "succeeded"
    direct = api.submit_job(run_file, store=store)
    queued = api.job_result(interactive.job_id, store=store)
    expected = api.job_result(direct.job_id, store=store)
    assert queued.names == expected.names
    for table in queued.manifest.results:
        for file in (table.csv.file, table.parquet.file):
            assert (queued.folder / file).read_bytes() == (expected.folder / file).read_bytes()


def test_two_workers_claim_each_job_once(run_file, store):
    entries = [api.enqueue(run_file, store=store, memory_mib=20) for _ in range(3)]
    together = Barrier(2)

    def worker():
        def progress(event):
            if not getattr(progress, "started", False) and event["event"] == "started":
                progress.started = True
                together.wait(timeout=30)

        return api.work_queue(store=store, progress=progress)

    with ThreadPoolExecutor(2) as pool:
        workers = [pool.submit(worker) for _ in range(2)]
        assert [worker.result(timeout=80) for worker in workers] == [0, 0]
    for entry in entries:
        status = api.job_status(entry.job_id, store=store)
        assert [attempt.state for attempt in status.attempts] == ["succeeded"]


def test_dead_worker_is_ignored(run_file, store):
    entry = api.enqueue(run_file, store=store)
    job = Job(store, entry.job_id)
    with reserve(store, job.id, 0):
        assert job.claim_next(0, queue_reservation=1)
        assert api.work_queue(store=store) == 0
    assert [a.state for a in job.status().attempts] == ["abandoned", "succeeded"]


def test_attempt_ceiling_and_requeue(run_file, store):
    entry = api.enqueue(run_file, store=store, max_attempts=2)
    job = Job(store, entry.job_id)
    assert job.claim_next(0)
    assert job.claim_next(0)
    held = api.queue_status(store=store).batch.entries[0]
    assert held.state == "held" and "attempt" in held.reason
    assert api.work_queue(store=store) == 0
    api.requeue(job.id, store=store, max_attempts=3)
    assert api.queue_status(store=store).batch.entries[0].state == "waiting"
    assert api.work_queue(store=store) == 0
    assert job.status().state == "succeeded"


def test_manual_claim_is_serialized_with_enqueue(run_file, store, monkeypatch):
    from avk.runs.jobs import queue
    from avk.runs.jobs.store import locked

    job = service.create_job(run_file, store=store)
    claim = Job.claim_next
    projected = []

    def run_attempt(job, record, attempt, progress, verified):
        with locked(store / "queue" / ".lock", blocking=False):
            projected.append(attempt.id)
        return job.status()

    def interleave(self, pid, **kwargs):
        monkeypatch.setattr(Job, "claim_next", claim)
        try:
            with locked(store / "queue" / ".lock", blocking=False):
                pass
        except BlockingIOError:
            assert kwargs["after"] == 0
        else:
            api.enqueue_job(job.id, store=store, max_attempts=1)
            with reserve(store, job.id, os.getpid()):
                queue._resume_reserved(job, "1", None)
        return claim(self, pid, **kwargs)

    monkeypatch.setattr(service, "_run_attempt", run_attempt)
    monkeypatch.setattr(Job, "claim_next", interleave)
    service.resume(job.id, store=store)
    api.enqueue_job(job.id, store=store, max_attempts=1)
    assert api.work_queue(store=store) == 0
    assert projected == ["a001"]
    assert len(job.status().attempts) == 1


def test_queue_entry_crash_never_publishes_empty_record(run_file, store, monkeypatch):
    from pathlib import Path

    def no_links(*args):
        raise OSError

    def interrupt_fdopen(*args, **kwargs):
        os.close(args[0])
        raise InterruptedError

    replace = Path.replace

    def interrupt_replace(self, target):
        if target.parent.name == "entries":
            raise InterruptedError
        return replace(self, target)

    job = service.create_job(run_file, store=store)
    with monkeypatch.context() as patch:
        patch.setattr(os, "link", no_links)
        patch.setattr(os, "fdopen", interrupt_fdopen)
        patch.setattr(Path, "replace", interrupt_replace)
        with pytest.raises(InterruptedError):
            api.enqueue_job(job.id, store=store)
    assert not (store / "queue" / "entries" / f"{job.id}.json").exists()
    assert api.enqueue_job(job.id, store=store).job_id == job.id


def test_malformed_entry_does_not_stop_either_lane(run_file, store, monkeypatch):
    from avk.runs.jobs import queue

    entries = store / "queue" / "entries"
    entries.mkdir()
    (entries / "interrupted.json").touch()
    batch = api.enqueue(run_file, store=store)
    interactive = api.enqueue(run_file, store=store, lane="interactive", memory_mib=20)
    selected = []

    def run_child(job, reservation, stop, progress):
        selected.append(job.id)
        stop.set()
        return True

    monkeypatch.setattr(queue, "_run_child", run_child)
    assert api.work_queue(store=store, lane="interactive") == 0
    assert api.work_queue(store=store, lane="batch") == 0
    assert selected == [interactive.job_id, batch.job_id]


@pytest.mark.parametrize("tamper", [False, True], ids=["matching", "changed-run-file"])
def test_queue_retry_reuses_published_snapshot(run_file, store, tmp_path, monkeypatch, tamper):
    from avk.runs.jobs import queue

    class Crash(BaseException):
        pass

    def crash(*args):
        raise Crash

    destination = tmp_path / "snapshots"
    entry = api.enqueue(run_file, store=store, snapshot=destination)
    job = Job(store, entry.job_id)
    with monkeypatch.context() as patch, reserve(store, job.id, os.getpid()):
        patch.setattr(service, "_end", crash)
        with pytest.raises(Crash):
            queue._resume_reserved(job, "1", None)
    index = destination / job.id / "snapshot.json"
    original = index.read_bytes()
    assert job.outcome() is None
    if tamper:
        portable = index.with_name("run.json")
        portable.write_text(json.dumps(json.loads(portable.read_text()) | {"Projection_Term": 2}))
    assert job.mark_abandoned(job.attempt("a001"), "worker stopped", os.getpid())
    with queue._reserve(job, 2, pid=os.getpid()):
        result = queue._resume_reserved(job, "2", None)
    if tamper:
        assert result.state == "failed"
        assert "does not match its inputs" in result.error
    else:
        assert result.state == "succeeded"
    assert index.read_bytes() == original


def test_crash_between_job_and_entry_and_waiting_cancel(run_file, store, monkeypatch):
    from avk.runs.jobs import queue

    def crash(*args):
        raise InterruptedError

    with monkeypatch.context() as patch:
        patch.setattr(queue, "write_atomic", crash)
        with pytest.raises(InterruptedError):
            api.enqueue(run_file, store=store, memory_mib=20)
    (job_id,) = job_ids(store)
    entry = api.enqueue_job(job_id, store=store, memory_mib=20)
    assert api.enqueue_job(job_id, store=store, memory_mib=20) == entry
    with pytest.raises(JobError, match="different"):
        api.enqueue_job(job_id, store=store, memory_mib=21)
    assert api.cancel_job(job_id, store=store).state == "cancelled"
    assert api.work_queue(store=store) == 0
    assert api.queue_status(store=store).batch.entries == ()
    assert api.queue_status(store=store, finished=True).batch.entries[0].state == "finished"
    assert Job(store, job_id).status().attempts == ()


def test_expiry(run_file, store):
    entry = api.enqueue(run_file, store=store, start_by=AT)
    assert api.queue_status(store=store).batch.entries[0].state == "expired"
    assert api.work_queue(store=store) == 0
    job = Job(store, entry.job_id)
    assert job.status().state == "cancelled" and job.status().attempts == ()
    assert api.queue_status(store=store).batch.entries[0].state == "expired"


def test_killed_child_does_not_stop_worker(run_file, store, monkeypatch):
    first = api.enqueue(run_file, store=store, max_attempts=1)
    second = api.enqueue(run_file, store=store)
    command = service._command

    def killed(job):
        if job.id == first.job_id:
            return [sys.executable, "-c", "import os; os._exit(9)"]
        return command(job)

    monkeypatch.setattr(service, "_command", killed)
    assert api.work_queue(store=store) == 1
    assert api.queue_status(store=store).batch.entries[0].state == "held"
    assert api.job_status(second.job_id, store=store).state == "succeeded"


def test_limits_and_declared_needs(run_file, store, monkeypatch):
    from avk.runs import machine

    raw = json.loads(run_file.read_text())
    raw["Output_Request"] = {"Memory_Budget_MiB": 50, "Disk_Budget_MiB": 20}
    run_file.write_text(json.dumps(raw))
    entry = api.enqueue(run_file, store=store, memory_mib=40, disk_mib=30)
    assert (entry.memory_mib, entry.disk_mib) == (50, 30)
    with pytest.raises(JobError, match="lane"):
        api.enqueue(run_file, store=store, memory_mib=201)
    with pytest.raises(JobError, match="5000.*4096"):
        api.set_queue_limits(store=store, interactive_memory=2500, batch_memory=2500)
    with pytest.raises(JobError, match="valid"):
        api.set_queue_limits(store=store, interactive_slots=True)
    second = api.enqueue(run_file, store=store, memory_mib=60)
    api.set_queue_limits(store=store, batch_memory=55)
    assert [(e.job_id, e.state) for e in api.queue_status(store=store).batch.entries] == [
        (entry.job_id, "waiting"),
        (second.job_id, "held"),
    ]
    del raw["Output_Request"]
    run_file.write_text(json.dumps(raw))
    with pytest.raises(JobError, match="declare memory or use batch"):
        api.enqueue(run_file, store=store, lane="interactive")
    with pytest.raises(JobError, match="must be set"):
        monkeypatch.setattr(machine, "total_memory", lambda: None)
        api.queue_limits(store.parent / "unset")
    path = store / "queue" / "limits.json"
    invalid = json.loads(path.read_text())
    invalid["Lanes"]["extra"] = invalid["Lanes"]["batch"]
    path.write_text(json.dumps(invalid))
    with pytest.raises(JobError, match="valid"):
        api.queue_limits(store)


def test_cli(run_file, store, capsys):
    def command(*args):
        return main(["job", "queue", *args, "--store", str(store)])

    assert command("limits") == 0
    assert command("limits", "--interactive-slots", "2", "--batch-memory", "220") == 0
    assert api.queue_limits(store).interactive.slots == 2
    assert command("add", str(run_file), "--lane", "interactive", "--memory", "24") == 0
    capsys.readouterr()
    assert command("status", "--json") == 0
    entry = json.loads(capsys.readouterr().out)["interactive"]["entries"][0]
    assert entry["state"] == "waiting" and str(store) not in json.dumps(entry)
    assert command("work", "--lane", "interactive") == 0
    capsys.readouterr()
    assert command("status", "--json", "--finished") == 0
    entry = json.loads(capsys.readouterr().out)["interactive"]["entries"][0]
    assert entry["state"] == "finished"
    assert command("requeue", entry["job_id"]) == 1


def test_deadline_passes_during_child_startup(run_file, store, monkeypatch):
    from avk.runs.jobs import queue
    from avk.runs.jobs.store import now

    deadline = now() + timedelta(hours=1)
    entry = api.enqueue(run_file, store=store, start_by=deadline)
    job = Job(store, entry.job_id)
    with reserve(store, job.id, os.getpid()):
        monkeypatch.setattr(queue, "now", lambda: deadline + timedelta(seconds=1))
        assert queue._resume_reserved(job, "1", None).state == "cancelled"
    assert job.status().attempts == ()


def test_limits_file_requires_documented_keys(store):
    path = store / "queue" / "limits.json"
    limits = json.loads(path.read_text())
    lane = limits["Lanes"]["batch"]
    lane["memory_mib"] = lane.pop("Memory_MiB")
    path.write_text(json.dumps(limits))
    with pytest.raises(JobError, match="valid"):
        api.queue_limits(store)


@pytest.mark.parametrize("signal_name", ["SIGINT", "SIGTERM"])
def test_interrupted_worker_releases_child_for_retry(run_file, store, monkeypatch, signal_name):
    import signal
    import time

    entry = api.enqueue(run_file, store=store)
    job = Job(store, entry.job_id)
    command = service._command
    child = """
import threading
from avk.runs.jobs import service

def hold(*args):
    threading.Event().wait()

service._run_attempt = hold
from avk.cli import main
raise SystemExit(main())
"""

    def progress(event):
        if event["event"] != "started":
            return
        deadline = time.monotonic() + 25
        while not job.attempt("a001").claim_path.exists():
            assert time.monotonic() < deadline, "Child never claimed the job"
            time.sleep(0.02)
        signal.raise_signal(getattr(signal, signal_name))

    with monkeypatch.context() as patch:
        patch.setattr(
            service, "_command", lambda job: [sys.executable, "-c", child, *command(job)[3:]]
        )
        assert api.work_queue(store=store, progress=progress) == 1
    assert job.status().state == "interrupted"
    assert api.work_queue(store=store) == 0
    assert [attempt.state for attempt in job.status().attempts] == ["abandoned", "succeeded"]


def test_released_reservation_cannot_start_with_a_live_pid(run_file, store):
    from avk.runs.jobs import queue

    entry = api.enqueue(run_file, store=store)
    job = Job(store, entry.job_id)
    with reserve(store, job.id, os.getpid()):
        assert api.queue_status(store=store).batch.entries[0].state == "running"
    assert api.queue_status(store=store).batch.entries[0].state == "waiting"
    with pytest.raises(JobError, match="no longer available"):
        queue._resume_reserved(job, "1", None)
    assert job.status().attempts == ()


def test_legacy_attempt_uses_heartbeat(run_file, store):
    job = service.create_job(run_file, store=store)
    attempt = job.claim_next(os.getpid())
    assert not (attempt.folder / ".queue-live").exists()
    assert job.status().state == "running"
    os.utime(attempt.heartbeat_path, (1, 1))
    assert job.status().state == "interrupted"


def test_suspended_direct_attempt_refuses_resume(run_file, store, monkeypatch):
    job = service.create_job(run_file, store=store)

    def project(job, record, attempt, progress, verified):
        os.utime(attempt.heartbeat_path, (1, 1))
        assert job.status().state == "running"
        with pytest.raises(JobError, match="already running"):
            service.resume(job.id, store=store)
        return job.status()

    monkeypatch.setattr(service, "_run_attempt", project)
    assert service.work(job).state == "running"
    assert job.status().state == "interrupted"
    assert len(job.attempts()) == 1


def test_a_worker_that_was_suspended_keeps_its_job(run_file, store, monkeypatch):
    from avk.runs.jobs import queue

    entry = api.enqueue(run_file, store=store)
    job = Job(store, entry.job_id)
    states = []

    def project(job, record, attempt, progress, verified):
        # After a computer sleeps, every heartbeat is old although the process still runs.
        for beat in (*store.rglob("*.active"), *store.rglob("heartbeat")):
            os.utime(beat, (1, 1))
        assert lease_held(attempt.folder / ".queue-live")
        assert job.status().state == "running"
        states.append(api.queue_status(store=store).batch.entries[0].state)
        states.append(api.work_queue(store=store))
        return job.status()

    monkeypatch.setattr(service, "_run_attempt", project)
    monkeypatch.setattr(queue.Heartbeat, "_beat", lambda self: None)
    with reserve(store, job.id, os.getpid()):
        queue._resume_reserved(job, "1", None)
    assert states == ["running", 0]
    assert len(job.attempts()) == 1


def test_failed_attempt_is_final(run_file, store):
    entry = api.enqueue(run_file, store=store)
    run_file.write_text(run_file.read_text() + "\n")
    job = Job(store, entry.job_id)
    assert api.work_queue(store=store) == 1
    assert api.work_queue(store=store) == 0
    assert [attempt.state for attempt in job.status().attempts] == ["failed"]
    with pytest.raises(JobError, match="held"):
        api.requeue(job.id, store=store)


def test_a_start_deadline_does_not_cancel_a_job_that_started_in_time(run_file, store, monkeypatch):
    from avk.runs.jobs import queue
    from avk.runs.jobs.store import now

    deadline = now() + timedelta(hours=1)
    entry = api.enqueue(run_file, store=store, start_by=deadline)
    assert Job(store, entry.job_id).claim_next(0)  # started, then its process ended
    monkeypatch.setattr(queue, "now", lambda: deadline + timedelta(hours=1))
    assert api.queue_status(store=store).batch.entries[0].state == "waiting"
    assert api.work_queue(store=store) == 0
    assert api.job_status(entry.job_id, store=store).state == "succeeded"


def test_a_successful_retry_is_a_success(run_file, store, monkeypatch):
    api.enqueue(run_file, store=store)
    command = service._command
    killed = [sys.executable, "-c", "import os; os._exit(9)"]
    commands = iter([lambda job: killed, command])
    monkeypatch.setattr(service, "_command", lambda job: next(commands)(job))
    assert api.work_queue(store=store) == 0
