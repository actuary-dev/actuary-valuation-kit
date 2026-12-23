"""Slots shared between groups of jobs: admission order, limits under load, and the report."""

import json
import subprocess
import sys
import time
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from avk import api
from avk.cli import main
from avk.runs import machine
from avk.runs.jobs import capacity
from avk.runs.jobs.queue import LaneLimits, QueueEntry, QueueLanes, QueueLimits
from avk.runs.jobs.queue_report import _slot_use, _spread
from avk.runs.jobs.store import Job, JobError, now, write_atomic

AT = datetime(2026, 1, 1, tzinfo=UTC)
SCHEMA = "avk.queue.capacity/1"


def plan(step=24.0, **groups):
    return {"schema": SCHEMA, "Priority_Step_Hours": step, "Groups": groups}


def limits(slots=2, memory=100.0):
    lane = LaneLimits(Slots=slots, Memory_MiB=memory)
    return QueueLimits(schema="avk.queue/1", Lanes=QueueLanes(interactive=lane, batch=lane))


def entry(job_id, memory=10.0, *, group=None, priority=0, minutes=0.0, start_by=None):
    return QueueEntry(
        job_id=job_id,
        queued_at=AT + timedelta(minutes=minutes),
        memory_mib=memory,
        group=group,
        priority=priority,
        start_by=start_by,
    )


def decide(waiting, running=(), at=AT + timedelta(hours=1), *, given, limit=None, **more):
    parsed = capacity.parse_plan(given)
    found = api.admit(waiting, running, limit or limits(), None, None, at, plan=parsed, **more)
    return {d.job_id: (d.state, d.reason) for d in found}


@pytest.fixture
def store(tmp_path, monkeypatch):
    for name in ("total_memory", "available_memory"):
        monkeypatch.setattr(machine, name, lambda: 4096 * 1024**2)
    monkeypatch.setattr(machine, "free_disk", lambda folder: 4096 * 1024**2)
    folder = tmp_path / "store"
    api.set_queue_limits(
        store=folder, interactive_slots=1, interactive_memory=100, batch_slots=3, batch_memory=300
    )
    return folder


def test_a_reserved_slot_waits_for_its_group():
    given = plan(close={"Reserved_Slots": 1})
    states = decide(
        [entry("a"), entry("b", minutes=1), entry("c", group="close", minutes=2)], given=given
    )
    assert states["a"][0] == "start"
    assert states["b"] == ("wait", "The free slots in this lane are reserved for another group.")
    assert states["c"][0] == "start"
    # A slot that the group already uses is not held twice.
    states = decide([entry("a")], [entry("c", group="close")], given=given)
    assert states["a"][0] == "start"


def test_a_group_at_its_limit_leaves_the_lane_to_others():
    given = plan(adhoc={"Most_Slots": 1, "Most_Memory_MiB": 30.0})
    waiting = [
        entry("first", group="adhoc"),
        entry("second", group="adhoc", minutes=1),
        entry("third", group="adhoc", minutes=2),
        entry("other", minutes=3),
    ]
    states = decide(waiting, given=given)
    assert states["second"] == ("wait", "The group has all the slots it may use.")
    assert states["third"] == ("wait", "An earlier job in this group is waiting.")
    assert states["other"][0] == "start"
    given = plan(adhoc={"Most_Memory_MiB": 30.0})
    states = decide([entry("big", 25.0, group="adhoc")], [entry("r", group="adhoc")], given=given)
    assert states["big"] == ("wait", "The group has too little memory left.")


def test_reserved_memory_is_kept_until_the_slot_is_used():
    given = plan(close={"Reserved_Slots": 1, "Reserved_Memory_MiB": 60.0})
    other = entry("b", 30.0, minutes=1)
    assert decide([other], [entry("a", 20.0)], given=given)["b"][0] == "wait"
    running = [entry("c", 40.0, group="close")]
    assert decide([other], running, given=given)["b"][0] == "start"


def test_only_a_reservation_overtakes_a_waiting_job():
    given = plan(close={"Reserved_Slots": 1, "Reserved_Memory_MiB": 20.0})
    waiting = [
        entry("large", 70.0),
        entry("small", 5.0, minutes=1),
        entry("within", 20.0, group="close", minutes=2),
        entry("beyond", 5.0, group="close", minutes=3),
    ]
    states = decide(waiting, [entry("r", 30.0)], given=given, limit=limits(4))
    assert states["large"] == ("wait", "There is too little memory left in this lane.")
    assert states["small"] == ("wait", "An earlier job in this lane is waiting.")
    assert states["within"][0] == "start"
    assert states["beyond"][0] == "wait"


def test_priority_then_deadline_then_age():
    given = plan(close={}, step=2.0)
    soon, later = AT + timedelta(hours=5), AT + timedelta(hours=9)
    waiting = [
        entry("old"),
        entry("due-later", minutes=1, start_by=later),
        entry("due-soon", minutes=2, start_by=soon),
        entry("urgent", minutes=3, priority=2),
        entry("newer", minutes=4),
    ]
    order = ["urgent", "due-soon", "due-later", "old", "newer"]
    assert list(decide(waiting, given=given)) == order
    # Each two hours of waiting are worth one step, so nothing waits for ever.
    fresh = entry("fresh", minutes=300, priority=2)
    at = AT + timedelta(minutes=301)
    assert list(decide([entry("old"), fresh], at=at, given=given)) == ["old", "fresh"]
    assert list(decide([entry("old", minutes=70), fresh], at=at, given=given)) == ["fresh", "old"]


def test_a_retry_keeps_its_place_after_its_start_deadline():
    late = entry("late", start_by=AT + timedelta(minutes=5))
    given = plan(close={})
    assert decide([late], given=given)["late"][0] == "expired"
    assert decide([late], given=given, started={"late"})["late"][0] == "start"


@pytest.mark.parametrize(
    "job, groups, reason",
    [
        (entry("a", group="none"), {"close": {}}, "has no group none"),
        (entry("a", group="quick"), {"quick": {"Lane": "interactive"}}, "interactive lane"),
        (entry("a"), {"close": {"Reserved_Slots": 2}}, "Every slot"),
        (entry("a", None), {"close": {"Reserved_Slots": 1}}, "Declare memory"),
        (entry("a", None, group="x"), {"x": {"Most_Memory_MiB": 50.0}}, "Declare memory"),
        (entry("a", 60.0, group="x"), {"x": {"Most_Memory_MiB": 50.0}}, "limit of group x"),
        (
            entry("a", 60.0),
            {"close": {"Reserved_Slots": 1, "Reserved_Memory_MiB": 50.0}},
            "beside the reservations",
        ),
    ],
)
def test_a_job_that_can_never_start_is_held(job, groups, reason):
    states = decide([job, entry("next", minutes=1, group=None)], given=plan(**groups))
    assert states["a"][0] == "held" and reason in states["a"][1]


@pytest.mark.parametrize(
    "groups, reason",
    [
        ({}, "Groups"),
        ({"Close!": {}}, "Groups"),
        ({"close": {"Reserved": 1}}, "Reserved"),
        ({"close": {"Reserved_Slots": 2, "Most_Slots": 1}}, "exceeds Most_Slots"),
        ({"close": {"Reserved_Memory_MiB": 5.0}}, "needs Reserved_Slots"),
        ({"close": {"Reserved_Slots": 2}, "ad": {"Reserved_Slots": 2}}, "reserves 4 slots"),
        ({"close": {"Reserved_Slots": 1, "Reserved_Memory_MiB": 301.0}}, "reserves 301 MiB"),
        ({"close": {"Most_Slots": 4}}, "group close may use exceeds"),
    ],
)
def test_an_impossible_plan_is_refused(store, groups, reason):
    with pytest.raises(JobError, match=reason):
        api.set_capacity_plan(plan(**groups), store=store)
    assert api.capacity_plan(store) is None
    assert not (store / "queue" / "capacity").exists()


def test_without_a_plan_nothing_changes(book, store):
    with pytest.raises(JobError, match="capacity plan before"):
        api.enqueue(book, store=store, group="close")
    with pytest.raises(JobError, match="capacity plan before"):
        api.enqueue(book, store=store, priority=1)
    found = api.enqueue(book, store=store, memory_mib=10)
    path = store / "queue" / "entries" / f"{found.job_id}.json"
    assert not {"group", "priority"} & set(json.loads(path.read_text()))
    status = api.queue_status(store=store).as_dict()
    assert set(status) == {"interactive", "batch"}
    assert not {"group", "priority"} & set(status["batch"]["entries"][0])


def test_a_plan_change_keeps_every_job_and_every_decision(book, store, tmp_path):
    file = tmp_path / "plan.json"
    file.write_text(json.dumps(plan(close={"Reserved_Slots": 1}, quick={"Lane": "interactive"})))
    api.set_capacity_plan(file, store=store)
    close = api.enqueue(book, store=store, group="close", memory_mib=10, priority=3)
    assert close.lane == "batch"
    assert api.enqueue(book, store=store, group="quick", memory_mib=10).lane == "interactive"
    with pytest.raises(JobError, match="runs in the batch lane"):
        api.enqueue(book, store=store, group="close", lane="interactive", memory_mib=10)
    with pytest.raises(JobError, match="priority from 0 to 9"):
        api.enqueue(book, store=store, priority=10)
    with pytest.raises(JobError, match="1 unfinished"):
        api.set_capacity_plan(plan(quick={"Lane": "interactive"}), store=store)
    api.set_capacity_plan(
        plan(close={"Reserved_Slots": 3}, quick={"Lane": "interactive"}), store=store
    )
    with pytest.raises(JobError, match="reserves 3 slots"):
        api.set_queue_limits(store=store, batch_slots=2)
    status = api.queue_status(store=store)
    assert {g.name: (g.slots_used, g.waiting) for g in status.groups} == {
        "close": (0, 1),
        "quick": (0, 1),
    }
    assert api.set_capacity_plan(None, store=store) is None
    # Without the plan the group no longer matters, and the job is still there.
    assert [e.state for e in api.queue_status(store=store).batch.entries] == ["waiting"]
    versions = list(capacity.plan_versions(store / "queue"))
    assert [v.number for v in versions] == [1, 2, 3] and versions[-1].plan is None


def test_a_damaged_plan_stops_admission(book, store):
    api.set_capacity_plan(plan(close={"Reserved_Slots": 1}), store=store)
    api.set_capacity_plan(plan(close={"Reserved_Slots": 2}), store=store)
    (store / "queue" / "capacity" / "000002.json").write_text("{")
    with pytest.raises(JobError, match="not a valid PlanVersion"):
        api.queue_status(store=store)


# Several worker processes ---------------------------------------------------------------------

STUB = """
import json, os, sys, time
from pathlib import Path
from avk.api import ConfigError
from avk.runs import registry
from avk.cli import main

def stub(run_file, **settings):
    log = Path(sys.argv[1]) / f"{os.getpid()}.json"
    start = time.time()
    time.sleep(0.4)
    log.write_text(json.dumps([sys.argv[2], start, time.time()]))
    raise ConfigError("stub: no projection")

registry.run = stub
raise SystemExit(main(["job", "resume", sys.argv[2], "--store", sys.argv[3]]))
"""
WORKER = """
import sys
from avk.runs import machine
from avk.runs.jobs import queue, service
log, store, stub, group = sys.argv[1:5]
machine.available_memory = machine.total_memory = machine.free_disk = lambda *_: 4096 * 1024**2
service._command = lambda job: [sys.executable, "-c", stub, log, job.id, str(job.store)]
queue.work_queue(store=store, group=group or None, wait=True, poll=0.1)
"""


def spans(log):
    return [json.loads(path.read_text()) for path in log.glob("*.json")]


def at_once(intervals):
    changes = sorted([(s, 1) for s, _ in intervals] + [(e, -1) for _, e in intervals])
    level = most = 0
    for _, change in changes:
        level += change
        most = max(most, level)
    return most


def test_workers_keep_the_close_slot_free_and_lose_no_job(book, store, tmp_path):
    log = tmp_path / "log"
    log.mkdir()
    api.set_capacity_plan(plan(close={"Reserved_Slots": 1}), store=store)
    batch = [api.enqueue(book, store=store, memory_mib=10).job_id for _ in range(5)]
    since = now() - timedelta(minutes=1)
    workers = [
        subprocess.Popen([sys.executable, "-c", WORKER, str(log), str(store), STUB, ""])
        for _ in range(4)
    ]
    try:
        limit = time.monotonic() + 60
        while not spans(log):
            assert time.monotonic() < limit
            time.sleep(0.05)
        close = [
            api.enqueue(book, store=store, memory_mib=10, group="close").job_id for _ in range(2)
        ]
        # The job of a killed worker stays with its own process or returns to the queue.
        workers[0].kill()
        jobs = [Job(store, job_id) for job_id in batch + close]
        while not all(job.status().terminal for job in jobs):
            assert time.monotonic() < limit
            time.sleep(0.1)
    finally:
        for worker in workers:
            worker.kill()
            worker.wait()
    ran = spans(log)
    assert Counter(job_id for job_id, *_ in ran) == Counter(batch + close)
    assert at_once([(s, e) for job_id, s, e in ran if job_id in batch]) <= 2
    assert at_once([(s, e) for _, s, e in ran]) <= 3
    starts = {job_id: start for job_id, start, _ in ran}
    assert starts[close[0]] < max(starts[job_id] for job_id in batch)
    report = api.queue_report(since, store=store)
    groups = {group.group: group for group in report.groups}
    assert groups[None].jobs == 5 and groups[None].busiest_slots <= 2
    assert groups["close"].jobs == 2 and groups["close"].states == {"failed": 2}
    assert groups["close"].waiting.count == 2 and groups["close"].over_target is None


def test_a_worker_for_one_group_leaves_the_rest(book, store, monkeypatch):
    api.set_capacity_plan(plan(close={"Reserved_Slots": 1}), store=store)
    other = api.enqueue(book, store=store, memory_mib=10)
    close = api.enqueue(book, store=store, memory_mib=10, group="close")
    from avk.runs.jobs import service

    monkeypatch.setattr(service, "_command", lambda job: [sys.executable, "-c", "pass"])
    assert api.work_queue(store=store, group="close") == 1
    used = {e.job_id: e.state for e in api.queue_status(store=store).batch.entries}
    assert used == {other.job_id: "waiting", close.job_id: "held"}
    with pytest.raises(JobError, match="no group none"):
        api.work_queue(store=store, group="none")
    with pytest.raises(JobError, match="batch lane"):
        api.work_queue(store=store, group="close", lane="interactive")
    # Both starts ended before a claim; the report states why the job was started again.
    [retry] = api.queue_report(now() - timedelta(hours=1), store=store).retries
    assert (retry.job_id, retry.start) == (close.job_id, 2)
    assert retry.reason == "a worker stopped before the job began"


# Report ---------------------------------------------------------------------------------------


def test_report_counts_recorded_facts(book, store):
    api.set_capacity_plan(plan(close={"Target_Wait_Minutes": 30.0}), store=store)
    start = now() - timedelta(hours=3)

    def queued(minutes, **settings):
        found = api.enqueue(book, store=store, memory_mib=10, **settings)
        path = store / "queue" / "entries" / f"{found.job_id}.json"
        moved = found.model_copy(update={"queued_at": start + timedelta(minutes=minutes)})
        write_atomic(path, moved)
        return Job(store, found.job_id)

    dead = queued(60, group="close")
    assert dead.claim_next(0) and dead.claim_next(0)
    queued(170, group="close")
    queued(-10, group="close")
    report = api.queue_report(start, store=store)
    [group] = report.groups
    assert (group.group, group.jobs, group.not_started, group.retries) == ("close", 2, 1, 1)
    assert group.waiting.count == 1 and 7100 < group.waiting.longest < 7300
    assert group.over_target == 1 and group.running is None
    assert report.attempts_without_end == 2
    [retry] = report.retries
    assert "process" in retry.reason or "heartbeat" in retry.reason
    assert json.loads(json.dumps(report.as_dict()))["groups"][0]["plan"]["Lane"] == "batch"
    assert api.queue_report(start - timedelta(hours=1), store=store).groups[0].jobs == 3
    for bad in [("tomorrow",), (now() + timedelta(hours=1),), (start, start)]:
        with pytest.raises(JobError):
            api.queue_report(*bad, store=store)


def test_spread_and_slot_use():
    spread = _spread(range(1, 21))
    assert (spread.count, spread.median, spread.percentile_95, spread.longest) == (20, 10.5, 19, 20)
    assert _spread([]) is None

    def hour(value):
        return AT + timedelta(hours=value)

    used = [(hour(-1), hour(1)), (hour(1), hour(3)), (hour(2), hour(9))]
    assert _slot_use(used, hour(0), hour(4)) == (2, 1.25)


def test_cli(book, store, tmp_path, capsys):
    def command(*args):
        code = main(["job", "queue", *map(str, args), "--store", str(store)])
        return code, capsys.readouterr().out

    assert command("plan") == (0, "No capacity plan is in force.\n")
    file = tmp_path / "plan.json"
    file.write_text(json.dumps(plan(close={"Reserved_Slots": 1, "Target_Wait_Minutes": 60.0})))
    assert json.loads(command("plan", file)[1])["Groups"]["close"]["Reserved_Slots"] == 1
    assert command("add", book, "--group", "close", "--priority", 2, "--memory", 10)[0] == 0
    assert "group close (batch) uses 0 slot(s), 1 reserved" in command("status")[1]
    shown = json.loads(command("status", "--json")[1])["batch"]["entries"][0]
    assert (shown["group"], shown["priority"]) == ("close", 2)
    since = (now() - timedelta(hours=1)).isoformat()
    text = command("report", "--since", since)[1]
    assert "close (batch): 1 job(s), 1 queued" in text and "target of 60 minutes" in text
    assert "the capacity plan changed 1 time(s)" in text
    assert json.loads(command("report", "--since", since, "--json")[1])["groups"][0]["jobs"] == 1
    assert command("plan", file, "--clear")[0] == 1
    assert command("plan", "--clear") == (0, "No capacity plan is in force.\n")
