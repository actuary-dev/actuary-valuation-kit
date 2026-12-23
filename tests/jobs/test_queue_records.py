"""What the queue does when its records are locked, reused, or read for an earlier moment."""

import json
import os
import shutil
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from threading import Event

import pytest

from avk import api
from avk.runs.jobs import queue, service
from avk.runs.jobs import store as records
from avk.runs.jobs.queue_report import queue_report
from avk.runs.jobs.store import Job, JobError, now

from .test_queue import run_file, store  # noqa: F401  (fixtures)


def take(store, leases, group=None):  # noqa: F811
    got = queue._next(store / "queue", None, leases, Event(), group)
    return got[0].id if got else None


def plan(store, **groups):  # noqa: F811
    capacity_plan = {"schema": "avk.queue.capacity/1", "Groups": groups}
    queue.set_capacity_plan(capacity_plan, store=store)


def test_nothing_starts_beside_a_running_job_that_cannot_be_read(run_file, store, monkeypatch):  # noqa: F811
    for name in ("a", "b"):
        api.enqueue(run_file, store=store, job_id=name, memory_mib=150)
    real = queue._entry_bytes

    def held(path):
        if path.stem == "a":
            raise PermissionError(13, "in use")
        return real(path)

    with ExitStack() as leases:
        assert take(store, leases) == "a"
        assert take(store, leases) is None  # 150 of 200 MiB are taken
        monkeypatch.setattr(queue, "_entry_bytes", held)
        assert take(store, leases) is None
    # The worker of `a` has gone, so its entry holds nobody up.
    with ExitStack() as leases:
        assert take(store, leases) == "b"


@pytest.mark.parametrize("record", ["job.json", "000001.json"])
def test_a_running_job_with_one_locked_record_keeps_its_place(run_file, store, monkeypatch, record):  # noqa: F811
    for name in ("a", "b"):
        api.enqueue(run_file, store=store, job_id=name, memory_mib=150)
    real = Path.read_text

    def locked(self, *args, **more):
        if self.name == record and self.parent.name == "a":
            raise PermissionError(13, "in use")
        return real(self, *args, **more)

    with ExitStack() as leases:
        assert take(store, leases) == "a"
        monkeypatch.setattr(Path, "read_text", locked)
        monkeypatch.setattr(records.time, "sleep", lambda seconds: None)
        assert take(store, leases) is None  # 150 of 200 MiB are taken
    # The worker of `a` has gone, so its locked record holds nobody up.
    with ExitStack() as leases:
        assert take(store, leases) == "b"


def test_a_child_that_outlives_its_worker_keeps_its_place(run_file, store, monkeypatch):  # noqa: F811
    for name in ("a", "b"):
        api.enqueue(run_file, store=store, job_id=name, memory_mib=150)
    real = Path.read_text

    def locked(self, *args, **more):
        if self.name == "job.json" and self.parent.name == "a":
            raise PermissionError(13, "in use")
        return real(self, *args, **more)

    with ExitStack() as child, ExitStack() as leases:
        with ExitStack() as worker:
            assert take(store, worker) == "a"
            assert Job(store, "a").claim_next(os.getpid(), queue_reservation=1, lease=child)
        monkeypatch.setattr(Path, "read_text", locked)
        monkeypatch.setattr(records.time, "sleep", lambda seconds: None)
        assert take(store, leases) is None


def test_a_job_that_never_started_and_cannot_be_read_holds_nobody_up(run_file, store, monkeypatch):  # noqa: F811
    for name in ("a", "b"):
        api.enqueue(run_file, store=store, job_id=name, memory_mib=150)
    real = Path.read_text

    def broken(self, *args, **more):
        if self.name == "job.json" and self.parent.name == "a":
            raise OSError(5, "input/output error")
        return real(self, *args, **more)

    monkeypatch.setattr(Path, "read_text", broken)
    with ExitStack() as leases:
        assert take(store, leases) == "b"


def test_an_entry_held_for_a_moment_is_read_again(tmp_path, monkeypatch):
    path = tmp_path / "entry.json"
    path.write_bytes(b"{}")
    refusals = iter([True, True])
    real = type(path).read_bytes

    def read_bytes(self):
        if next(refusals, False):
            raise PermissionError(13, "in use")
        return real(self)

    monkeypatch.setattr(type(path), "read_bytes", read_bytes)
    assert queue._entry_bytes(path) == b"{}"


def test_another_spelling_of_an_id_does_not_pass_the_queue(run_file, store):  # noqa: F811
    api.enqueue(run_file, store=store, job_id="late", start_by=now() - timedelta(days=1))
    for alias in ("late.", "late ", "late.."):
        with pytest.raises(JobError):
            service.resume(alias, store=store)
    assert service.status("late", store=store).state == "queued"
    # A folder that holds the record of another job is not that job.
    shutil.copytree(store / "jobs" / "late", store / "jobs" / "copy")
    with pytest.raises(JobError, match="does not exist"):
        Job(store, "copy").file()


def test_an_id_with_old_queue_records_is_refused(run_file, store):  # noqa: F811
    api.enqueue(
        run_file, store=store, job_id="late", start_by=now() - timedelta(days=1), max_attempts=1
    )
    api.work_queue(store=store)
    assert service.status("late", store=store).state == "cancelled"
    (store / "jobs" / "late").rename(store / "old")
    with pytest.raises(JobError, match="earlier job late"):
        api.enqueue(run_file, store=store, job_id="late")
    assert not (store / "jobs" / "late").exists()
    (store / "queue" / "entries" / "late.json").unlink()
    job = service.create_job(run_file, store=store, job_id="late")
    with pytest.raises(JobError, match="earlier job late"):
        api.enqueue_job(job.id, store=store)


def test_the_worker_of_a_group_keeps_the_order_of_the_lane(run_file, store):  # noqa: F811
    api.set_queue_limits(
        store=store, interactive_slots=1, interactive_memory=100, batch_slots=2, batch_memory=100
    )
    plan(store, big={}, small={})
    with ExitStack() as leases:
        api.enqueue(run_file, store=store, job_id="busy", memory_mib=30)
        assert take(store, leases) == "busy"
        api.enqueue(run_file, store=store, job_id="urgent", priority=9, group="big", memory_mib=80)
        api.enqueue(run_file, store=store, job_id="tiny", group="small", memory_mib=10)
        assert take(store, leases) is None
        assert take(store, leases, "small") is None
        assert take(store, leases, "big") is None
    service.cancel("busy", store=store)
    with ExitStack() as leases:
        assert take(store, leases, "big") == "urgent"
        assert take(store, leases, "small") == "tiny"


def test_a_group_at_its_limit_leaves_the_lane_to_the_others(run_file, store):  # noqa: F811
    api.set_queue_limits(
        store=store, interactive_slots=1, interactive_memory=100, batch_slots=3, batch_memory=100
    )
    plan(store, a={"Most_Memory_MiB": 30}, b={})
    with ExitStack() as leases:
        api.enqueue(run_file, store=store, job_id="live", memory_mib=20, group="a")
        assert take(store, leases) == "live"
        for name, memory, group in (("a1", 20, "a"), ("a2", 5, "a"), ("b1", 5, "b")):
            api.enqueue(run_file, store=store, job_id=name, group=group, memory_mib=memory)
        states = {e.job_id: e.state for e in api.queue_status(store=store).batch.entries}
        assert states["a1"] == states["a2"] == "waiting"
        assert take(store, leases) == "b1"


def test_a_report_shows_the_period_as_it_ended(run_file, store):  # noqa: F811
    since = now() - timedelta(hours=1)
    api.enqueue(run_file, store=store, job_id="fail")
    until = now()
    before = queue_report(since, until, store=store).groups[0]
    run_file.write_text(run_file.read_text() + " ")  # the run is refused: its file changed
    with ExitStack() as leases:
        got = queue._next(store / "queue", None, leases, Event())
        assert queue._resume_reserved(got[0], str(got[1].number), None).state == "failed"
    after = queue_report(since, until, store=store)
    assert after.groups[0] == before
    assert (before.states, before.not_started, before.running) == ({"queued": 1}, 1, None)
    today = queue_report(since, store=store).groups[0]
    assert today.states == {"failed": 1} and today.running.count == 1


def test_retries_keep_their_order_when_the_clock_goes_back(run_file, store):  # noqa: F811
    begin = now() - timedelta(minutes=20)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(queue, "now", lambda: begin)
        api.enqueue(run_file, store=store, job_id="back")
    job = Job(store, "back")
    for seconds in (120, 60):
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(records, "now", lambda at=begin + timedelta(seconds=seconds): at)
            attempt = job.claim_next(0)
            job.mark_abandoned(attempt, f"lost {attempt.id}", os.getpid())
    (retry,) = queue_report(begin - timedelta(hours=1), store=store).retries
    assert (retry.start, retry.at, retry.reason) == (2, begin + timedelta(minutes=1), "lost a001")


def test_a_damaged_entry_holds_nobody_up(run_file, store):  # noqa: F811
    for name in ("a", "b"):
        api.enqueue(run_file, store=store, job_id=name, memory_mib=150)
    entry = store / "queue" / "entries" / "a.json"
    entry.write_text(json.dumps({"job_id": "a"}))
    with ExitStack() as leases:
        assert take(store, leases) == "b"
