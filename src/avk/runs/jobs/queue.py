"""Admit and run jobs from a local store with two independent lanes."""

import math
import os
import signal
import subprocess
import threading
import time
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, get_args

from pydantic import AwareDatetime, ConfigDict, Field, ValidationError

from avk.runs import machine
from avk.runs.config import load_run_config
from avk.runs.jobs import capacity, service
from avk.runs.jobs.capacity import HIGHEST_PRIORITY, CapacityPlan, GroupPlan, Lane
from avk.runs.jobs.manifest import digest
from avk.runs.jobs.records import Governance, Record
from avk.runs.jobs.store import (
    DEFAULT_STALE_AFTER,
    Heartbeat,
    Job,
    JobError,
    JobStatus,
    create_exclusive,
    host,
    lease_held,
    locked,
    now,
    pid_alive,
    read,
    store_folder,
    write_atomic,
)

LANES: tuple[Lane, ...] = get_args(Lane)
MIB = 1024**2
_UNREADABLE = (JobError, OSError, UnicodeError, ValidationError)
_EXPIRED = "The start deadline has passed."
_TOO_LARGE = "The memory need exceeds the lane limit."
_ATTEMPTS = "Use requeue to raise the exhausted attempt limit."


class LaneLimits(Record):
    model_config = ConfigDict(validate_by_name=False, validate_by_alias=True)

    slots: int = Field(alias="Slots", strict=True, ge=1)
    memory_mib: float = Field(alias="Memory_MiB", strict=True, gt=0, allow_inf_nan=False)


class QueueLanes(Record):
    interactive: LaneLimits
    batch: LaneLimits

    def for_lane(self, lane: Lane) -> LaneLimits:
        return self.interactive if lane == "interactive" else self.batch


class QueueLimits(Record):
    model_config = ConfigDict(validate_by_name=False, validate_by_alias=True)

    schema_: Literal["avk.queue/1"] = Field(alias="schema")
    lanes: QueueLanes = Field(alias="Lanes")

    @property
    def interactive(self) -> LaneLimits:
        return self.lanes.interactive

    @property
    def batch(self) -> LaneLimits:
        return self.lanes.batch

    def by_lane(self) -> dict[Lane, LaneLimits]:
        return {lane: self.lanes.for_lane(lane) for lane in LANES}

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True)


class _Request(Record):
    lane: Lane = "batch"
    start_by: AwareDatetime | None = None
    max_attempts: int = Field(default=2, strict=True, ge=1)
    declared_memory_mib: float | None = Field(default=None, strict=True, gt=0, allow_inf_nan=False)
    declared_disk_mib: float | None = Field(default=None, strict=True, ge=0, allow_inf_nan=False)
    # Left out of the record when unused, so entries made without a plan keep their form.
    group: str | None = Field(default=None, exclude_if=lambda value: value is None)
    priority: int = Field(
        default=0, strict=True, ge=0, le=HIGHEST_PRIORITY, exclude_if=lambda value: value == 0
    )


class QueueEntry(_Request):
    """An immutable enqueue request with its effective needs in MiB."""

    job_id: str
    queued_at: AwareDatetime
    memory_mib: float | None = Field(default=None, strict=True, gt=0, allow_inf_nan=False)
    disk_mib: float | None = Field(default=None, strict=True, ge=0, allow_inf_nan=False)


class _Reservation(Record):
    job_id: str
    number: int = Field(ge=1)
    pid: int
    host: str
    reserved_at: AwareDatetime


class _Requeue(Record):
    number: int = Field(ge=1)
    max_attempts: int = Field(strict=True, ge=1)
    at: AwareDatetime


class _Expiry(Record):
    at: AwareDatetime


def _folder(store: str | Path | None) -> Path:
    return store_folder(store) / "queue"


def _configured(folder: Path) -> QueueLimits | None:
    path = folder / "limits.json"
    return read(path, QueueLimits)


def _make_limits(
    interactive_slots: int, interactive_memory: float, batch_slots: int, batch_memory: float
) -> QueueLimits:
    try:
        return QueueLimits(
            schema="avk.queue/1",
            Lanes=QueueLanes(
                interactive=LaneLimits(Slots=interactive_slots, Memory_MiB=interactive_memory),
                batch=LaneLimits(Slots=batch_slots, Memory_MiB=batch_memory),
            ),
        )
    except ValidationError:
        raise JobError("Queue limits must have valid positive slot counts and memory.") from None


def _defaults(total: float | None) -> QueueLimits:
    if total is None or total <= 0:
        raise JobError("Queue limits must be set because total memory is unknown.")
    return _make_limits(1, total / 4, 1, total / 2)


def _mib(size: int | None) -> float | None:
    return size / MIB if size is not None else None


def queue_limits(store: str | Path | None = None) -> QueueLimits:
    """Read the two lane limits or derive defaults from total memory."""
    configured = _configured(_folder(store))
    total = _mib(machine.total_memory())
    return _check_total(configured, total) if configured is not None else _defaults(total)


def _check_total(limits: QueueLimits, total: float | None) -> QueueLimits:
    combined = limits.interactive.memory_mib + limits.batch.memory_mib
    if total is not None and combined > total:
        raise JobError(f"The queue requests {combined} MiB, but the computer has {total} MiB.")
    return limits


def set_queue_limits(
    *,
    store: str | Path | None = None,
    interactive_slots: int | None = None,
    interactive_memory: float | None = None,
    batch_slots: int | None = None,
    batch_memory: float | None = None,
) -> QueueLimits:
    """Update the given limits and atomically publish them."""
    folder = _folder(store)
    with locked(folder / ".lock"):
        total = _mib(machine.total_memory())
        current = _configured(folder)
        if current is None and (interactive_memory is None or batch_memory is None):
            current = _defaults(total)
        lanes = _make_limits(
            interactive_slots
            if interactive_slots is not None
            else (current.interactive.slots if current else 1),
            interactive_memory
            if interactive_memory is not None
            else (current.interactive.memory_mib if current else 0),
            batch_slots if batch_slots is not None else (current.batch.slots if current else 1),
            batch_memory
            if batch_memory is not None
            else (current.batch.memory_mib if current else 0),
        )
        _check_total(lanes, total)
        _plan(folder, lanes)
        write_atomic(folder / "limits.json", lanes)
        return lanes


def _plan(folder: Path, limits: QueueLimits) -> CapacityPlan | None:
    plan = capacity.current_plan(folder)
    return capacity.check_plan(plan, limits.by_lane()) if plan is not None else None


def capacity_plan(store: str | Path | None = None) -> CapacityPlan | None:
    """The plan that shares the slots between groups, or None when the lanes apply alone."""
    return capacity.current_plan(_folder(store))


def set_capacity_plan(
    plan: str | Path | Mapping[str, Any] | None, *, store: str | Path | None = None
) -> CapacityPlan | None:
    """Record a new plan from a JSON file or its content; None returns to the lanes alone.
    Running jobs keep their slots."""
    folder = _folder(store)
    parsed = capacity.parse_plan(plan) if plan is not None else None
    with locked(folder / ".lock"):
        if parsed is not None:
            capacity.check_plan(parsed, queue_limits(folder.parent).by_lane())
            unfinished = [i.entry for i in _jobs(folder, now()) if not i.status.terminal]
            capacity.check_waiting(parsed, unfinished)
        capacity.record_plan(folder, parsed)
    return parsed


def _request(
    lane: Lane | None,
    memory: float | None,
    disk: float | None,
    start_by: str | datetime | None,
    max_attempts: int,
    group: str | None,
    priority: int,
    plan: CapacityPlan | None,
) -> _Request:
    if plan is None and (group is not None or priority):
        raise JobError("Set a capacity plan before you choose a group or a priority.")
    own = plan.groups.get(group) if plan is not None and group is not None else None
    if lane is None:
        lane = own.lane if own is not None else "batch"
    try:
        deadline = datetime.fromisoformat(start_by) if isinstance(start_by, str) else start_by
        if deadline is not None:
            deadline = deadline.astimezone(UTC)
        return _Request(
            lane=lane,
            start_by=deadline,
            max_attempts=max_attempts,
            declared_memory_mib=memory,
            declared_disk_mib=disk,
            group=group,
            priority=priority,
        )
    except (ValueError, OverflowError, OSError):
        raise JobError(
            "Give a valid lane, memory, disk, ISO start deadline and positive attempt limit"
            + (f", and a priority from 0 to {HIGHEST_PRIORITY}." if plan is not None else ".")
        ) from None


def _larger(first: float | None, second: float | None) -> float | None:
    return max((need for need in (first, second) if need is not None), default=None)


def _needs(
    config: str | Path, request: _Request, limits: QueueLimits, plan: CapacityPlan | None
) -> tuple[float | None, float | None]:
    output = load_run_config(config).output_request
    memory = _larger(request.declared_memory_mib, output.memory_budget_mib if output else None)
    disk = _larger(request.declared_disk_mib, output.disk_budget_mib if output else None)
    if memory is None and request.lane == "interactive":
        raise JobError("For the interactive lane, declare memory or use batch.")
    limit = limits.lanes.for_lane(request.lane)
    if memory is not None and memory > limit.memory_mib:
        raise JobError(_TOO_LARGE)
    if plan is not None:
        refusal = capacity.problem(plan, request.group, request.lane, memory, limit)
        if refusal is not None:
            raise JobError(refusal)
    return memory, disk


def _entry_path(job: Job) -> Path:
    return _folder(job.store) / "entries" / f"{job.id}.json"


def _write_entry(
    job: Job, request: _Request, needs: tuple[float | None, float | None]
) -> QueueEntry:
    memory, disk = needs
    entry = QueueEntry.model_validate(
        request.model_dump()
        | dict(job_id=job.id, queued_at=now(), memory_mib=memory, disk_mib=disk)
    )
    write_atomic(_entry_path(job), entry)
    return entry


def enqueue(
    config: str | Path,
    *,
    store: str | Path | None = None,
    lane: Lane | None = None,
    memory_mib: float | None = None,
    disk_mib: float | None = None,
    start_by: str | datetime | None = None,
    max_attempts: int = 2,
    group: str | None = None,
    priority: int = 0,
    root: str | Path | None = None,
    snapshot: str | Path | None = None,
    job_id: str | None = None,
    frozen_sha256: str | None = None,
    stale_after: float | None = None,
    replay_of: str | None = None,
    input_names: Mapping[str, str] | None = None,
    governance: Governance | None = None,
) -> QueueEntry:
    """Create a job and its immutable queue entry.

    Without a lane the job goes to its group's lane, or to batch. A group and a priority
    (0 to 9, higher first) need a capacity plan."""
    folder = store_folder(store)
    with locked(_folder(folder) / ".lock"):
        limits = queue_limits(folder)
        plan = _plan(_folder(folder), limits)
        request = _request(
            lane, memory_mib, disk_mib, start_by, max_attempts, group, priority, plan
        )
        if job_id is not None:
            _refuse_used(Job(folder, job_id))
        run_file = Path(config).resolve()
        if not run_file.is_file():
            raise JobError(f"Run file {run_file.name} does not exist")
        expected = digest(run_file)
        needs = _needs(run_file, request, limits, plan)
        job = service.create_job(
            run_file,
            store=folder,
            root=root,
            snapshot=snapshot,
            job_id=job_id,
            frozen_sha256=frozen_sha256,
            stale_after=stale_after,
            replay_of=replay_of,
            input_names=input_names,
            governance=governance,
        )
        if job.file().run_file_sha256 != expected:
            raise JobError("The run file changed during enqueue. Submit the completed file again.")
        return _write_entry(job, request, needs)


def enqueue_job(
    job_id: str,
    *,
    store: str | Path | None = None,
    lane: Lane | None = None,
    memory_mib: float | None = None,
    disk_mib: float | None = None,
    start_by: str | datetime | None = None,
    max_attempts: int = 2,
    group: str | None = None,
    priority: int = 0,
) -> QueueEntry:
    """Add a previously created job, or return its matching entry."""
    job = Job(store_folder(store), job_id)
    with locked(_folder(job.store) / ".lock"):
        limits = queue_limits(job.store)
        plan = _plan(_folder(job.store), limits)
        request = _request(
            lane, memory_mib, disk_mib, start_by, max_attempts, group, priority, plan
        )
        existing = read(_entry_path(job), QueueEntry)
        if existing is not None:
            if existing.model_dump(include=set(_Request.model_fields)) != request.model_dump():
                raise JobError("The job already has a different queue request.")
            return existing
        _refuse_used(job)
        if (job.folder / "shards" / "plan.json").exists():
            raise JobError("A split job has its own workers.")
        if job.status().terminal:
            raise JobError("A finished job cannot be added to the queue.")
        needs = _needs(job.file().run_file, request, limits, plan)
        return _write_entry(job, request, needs)


@dataclass(frozen=True)
class Admission:
    job_id: str
    state: Literal["start", "wait", "expired", "held"]
    reason: str


def _refuse_used(job: Job) -> None:
    """Refuse an ID under which the queue still has records of an earlier job: its expiry,
    attempts or limits would apply to the new one."""
    folder = _folder(job.store)
    records = [folder / "expired" / f"{job.id}.json"]
    records += [folder / name / job.id for name in ("reservations", "requeues")]
    if _entry_path(job).exists() or any(path.exists() for path in records):
        raise JobError(f"The queue has records of an earlier job {job.id}. Choose another ID.")


def _order(entry: QueueEntry) -> tuple[datetime, str]:
    return entry.queued_at, entry.job_id


def _in_order(
    entries: Iterable[QueueEntry], plan: CapacityPlan | None, at: datetime
) -> list[QueueEntry]:
    if plan is None:
        return sorted(entries, key=_order)
    return sorted(entries, key=lambda entry: capacity.order(plan, entry, at))


def _memory(entry: QueueEntry, limits: LaneLimits) -> float:
    return entry.memory_mib if entry.memory_mib is not None else limits.memory_mib


def _wait_reason(
    entry: QueueEntry,
    busy: list[QueueEntry],
    limit: LaneLimits,
    free_memory: float | None,
    free_disk: float | None,
    held_slots: int = 0,
    held_memory: float = 0.0,
) -> str | None:
    if entry.memory_mib is None and busy:
        return "A job with unknown memory needs an empty batch lane."
    if any(other.memory_mib is None for other in busy):
        return "A job with unknown memory has the batch lane to itself."
    if len(busy) >= limit.slots:
        return "All slots in this lane are occupied."
    if len(busy) + held_slots >= limit.slots:
        return "The free slots in this lane are reserved for another group."
    taken = sum(_memory(other, limit) for other in busy) + held_memory
    if taken + _memory(entry, limit) > limit.memory_mib:
        return "There is too little memory left in this lane."
    if free_memory is not None and (entry.memory_mib or 0) > free_memory:
        return "There is too little free memory on the computer."
    if entry.disk_mib and (free_disk is None or entry.disk_mib > free_disk):
        return (
            "There is too little free disk space."
            if free_disk is not None
            else ("Free disk space could not be measured.")
        )
    return None


def admit(
    waiting: Iterable[QueueEntry],
    running: Iterable[QueueEntry],
    limits: QueueLimits,
    free_memory: float | None,
    free_disk: float | None,
    at: datetime,
    *,
    plan: CapacityPlan | None = None,
    started: Collection[str] = (),
) -> tuple[Admission, ...]:
    """Decide in enqueue order using the given resource measurements in MiB.

    With a capacity plan the order is by priority, start deadline and age. A job then waits
    behind an earlier one, except where it fits in an unused reservation of its own group.
    The start deadline does not apply to the jobs in `started`."""
    busy: dict[Lane, list[QueueEntry]] = defaultdict(list)
    for entry in running:
        busy[entry.lane].append(entry)
    blocked: set[Lane] = set()
    blocked_groups: set[str] = set()
    decisions = []
    for entry in _in_order(waiting, plan, at):
        lane = entry.lane
        limit = limits.lanes.for_lane(lane)
        refusal = (
            capacity.problem(plan, entry.group, lane, entry.memory_mib, limit)
            if plan is not None
            else None
        )
        if entry.job_id not in started and _past_deadline(entry, at):
            decision = Admission(entry.job_id, "expired", _EXPIRED)
        elif entry.memory_mib is None and lane == "interactive":
            decision = Admission(entry.job_id, "held", "Declare memory or use batch.")
        elif entry.memory_mib is not None and entry.memory_mib > limit.memory_mib:
            decision = Admission(entry.job_id, "held", _TOO_LARGE)
        elif refusal is not None:
            decision = Admission(entry.job_id, "held", refusal)
        else:
            share = capacity.share(plan, entry, busy[lane], limit) if plan is not None else None
            group_reason = share.group_reason if share is not None else None
            behind = entry.group is not None and entry.group in blocked_groups
            if behind:
                reason: str | None = "An earlier job in this group is waiting."
            elif lane in blocked and not (share is not None and share.inside):
                reason = "An earlier job in this lane is waiting."
            elif group_reason is not None:
                reason = group_reason
            else:
                reason = _wait_reason(
                    entry,
                    busy[lane],
                    limit,
                    free_memory,
                    free_disk,
                    share.held_slots if share is not None else 0,
                    share.held_memory_mib if share is not None else 0.0,
                )
            if reason:
                if plan is not None and entry.group is not None:
                    blocked_groups.add(entry.group)
                # A group at its own limit leaves the lane open to the other groups. A job
                # behind one of its group adds nothing: that one closed the lane, or did not.
                if group_reason is None and not behind:
                    blocked.add(lane)
                decision = Admission(entry.job_id, "wait", reason)
            else:
                busy[lane].append(entry)
                if free_memory is not None:
                    free_memory -= entry.memory_mib or 0
                if free_disk is not None:
                    free_disk -= entry.disk_mib or 0
                decision = Admission(entry.job_id, "start", "Resources are available.")
        decisions.append(decision)
    return tuple(decisions)


def _reservation_path(job: Job, number: int) -> Path:
    return _folder(job.store) / "reservations" / job.id / f"{number:06d}.json"


def _records[T: Record](folder: Path, model: type[T]) -> Iterator[T]:
    for path in folder.glob("*.json"):
        record = read(path, model)
        if record is not None:
            yield record


@contextmanager
def _reserve(job: Job, number: int, *, pid: int) -> Iterator[_Reservation]:
    path = _reservation_path(job, number)
    heartbeat = path.with_suffix(".active")
    stale_after = job.file().stale_after
    if path.exists():
        raise JobError("Another worker already made this reservation.")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Nothing waits for the lease. The system drops it when this process ends, so it still
        # shows a worker that was suspended for longer than its heartbeat allows.
        with (
            locked(path.with_suffix(".lease")),
            Heartbeat(heartbeat, min(5.0, stale_after / 4)),
        ):
            reservation = _Reservation(
                job_id=job.id, number=number, pid=pid, host=host(), reserved_at=now()
            )
            write_atomic(path, reservation)
            yield reservation
    finally:
        heartbeat.unlink(missing_ok=True)


def _live(job: Job, reservation: _Reservation, stale_after: float, at: datetime) -> bool:
    path = _reservation_path(job, reservation.number)
    # Older workers lock and touch one heartbeat file.
    if reservation.host == host():
        return pid_alive(reservation.pid) and any(
            lease_held(path.with_suffix(suffix)) for suffix in (".lease", ".heartbeat")
        )
    for suffix in (".active", ".heartbeat"):
        with suppress(FileNotFoundError):
            age = at.timestamp() - path.with_suffix(suffix).stat().st_mtime
            return age <= stale_after
    return False


@dataclass(frozen=True)
class _QueuedJob:
    entry: QueueEntry
    job: Job
    status: JobStatus
    attempts_used: int
    max_attempts: int
    last_reservation: int
    reserved: bool
    executing: bool
    expired_at: datetime | None

    @property
    def active(self) -> bool:
        return self.reserved or self.executing

    def late(self, at: datetime) -> bool:
        """The start deadline passed before any attempt began; a retry has no deadline."""
        return not self.status.attempts and _past_deadline(self.entry, at)


def _inspect(entry: QueueEntry, job: Job, at: datetime) -> _QueuedJob:
    status = job.status()
    stale_after = job.file().stale_after
    reservations = sorted(
        _records(_reservation_path(job, 1).parent, _Reservation), key=lambda r: r.number
    )
    latest = reservations[-1] if reservations else None
    attempts = job.attempts()
    claims = [claim for attempt in attempts if (claim := attempt.claim()) is not None]
    reserved = latest is not None and _live(job, latest, stale_after, at)
    executing = status.state == "running" or any(
        claim.queue_reservation is not None
        and claim.host == host()
        and lease_held(job.attempt(claim.attempt_id).lease_path)
        for claim in claims[-1:]
    )
    decisions = _records(_folder(job.store) / "requeues" / job.id, _Requeue)
    requeue = max(decisions, key=lambda decision: decision.number, default=None)
    expiry = read(_folder(job.store) / "expired" / f"{job.id}.json", _Expiry)
    # Count a reservation that never reached a claim, as well as claims made before enqueue.
    used = len(reservations) + sum(claim.queue_reservation is None for claim in claims)
    return _QueuedJob(
        entry,
        job,
        status,
        used,
        requeue.max_attempts if requeue else entry.max_attempts,
        latest.number if latest else 0,
        reserved,
        executing,
        expiry.at if expiry else None,
    )


def _entry_bytes(path: Path) -> bytes:
    """An entry's content. Another program may hold the file for a moment."""
    for pause in (0.02, 0.1):
        try:
            return path.read_bytes()
        except PermissionError:
            time.sleep(pause)
    return path.read_bytes()


def _scan(folder: Path, at: datetime) -> tuple[list[_QueuedJob], bool]:
    """The queued jobs, and whether a job may be running that could not be read."""
    queued = []
    hidden = False
    for path in (folder / "entries").glob("*.json"):
        try:
            entry = QueueEntry.model_validate_json(_entry_bytes(path))
            if path.stem != entry.job_id:
                continue
            job = Job(folder.parent, entry.job_id)
            if job.file_path.is_file():
                queued.append(_inspect(entry, job, at))
        except _UNREADABLE:
            # Leave damaged records in place for inspection.
            hidden = hidden or _may_run(folder, path.stem, at)
    return sorted(queued, key=lambda item: _order(item.entry)), hidden


def _may_run(folder: Path, job_id: str, at: datetime) -> bool:
    """Whether a worker still holds a job whose records cannot all be read.

    An unreadable record says nothing about that, so the leases and heartbeats beside the
    records decide: a running job is never overlooked, and one that never started holds nobody up.
    """
    try:
        job = Job(folder.parent, job_id)
    except JobError:
        return False
    try:
        stale_after = job.file().stale_after
    except _UNREADABLE:
        stale_after = DEFAULT_STALE_AFTER
    try:
        return any(
            _holds(job, path, stale_after, at)
            for path in _reservation_path(job, 1).parent.glob("*.json")
        ) or any(
            lease_held(path.with_name(".queue-live"))
            for path in job.folder.glob("attempts/*/claim.json")
        )
    except OSError:
        return True


def _holds(job: Job, path: Path, stale_after: float, at: datetime) -> bool:
    """Whether the worker of one reservation is there, read from its record if possible."""
    try:
        reservation = read(path, _Reservation)
        return reservation is not None and _live(job, reservation, stale_after, at)
    except _UNREADABLE:
        if any(lease_held(path.with_suffix(suffix)) for suffix in (".lease", ".heartbeat")):
            return True
        # The host is not known, so a recent heartbeat counts.
        for suffix in (".active", ".heartbeat"):
            with suppress(FileNotFoundError):
                if at.timestamp() - path.with_suffix(suffix).stat().st_mtime <= stale_after:
                    return True
        return False


def _jobs(folder: Path, at: datetime) -> list[_QueuedJob]:
    return _scan(folder, at)[0]


def _past_deadline(entry: QueueEntry, at: datetime) -> bool:
    return entry.start_by is not None and at > entry.start_by


def _chosen(entry: QueueEntry, lane: Lane | None, group: str | None) -> bool:
    return (lane is None or lane == entry.lane) and (group is None or group == entry.group)


def _decide(
    items: list[_QueuedJob],
    limits: QueueLimits,
    folder: Path,
    at: datetime,
    lane: Lane | None,
    plan: CapacityPlan | None = None,
) -> dict[str, Admission]:
    waiting = []
    decisions = {}
    for item in items:
        entry = item.entry
        if item.active or item.status.terminal or not _chosen(entry, lane, None):
            continue
        if item.expired_at is not None:
            decisions[entry.job_id] = Admission(entry.job_id, "expired", _EXPIRED)
        elif not item.status.cancel_requested:
            if item.late(at):
                decisions[entry.job_id] = Admission(entry.job_id, "expired", _EXPIRED)
            elif item.attempts_used >= item.max_attempts:
                decisions[entry.job_id] = Admission(entry.job_id, "held", _ATTEMPTS)
            else:
                waiting.append(entry)
    memory = _mib(machine.available_memory())
    disk = _mib(machine.free_disk(folder))
    # The machine samples do not yet reflect children that have not claimed their jobs.
    pending = [item.entry for item in items if item.reserved and not item.executing]
    if memory is not None:
        memory = max(0.0, memory - sum(entry.memory_mib or 0 for entry in pending))
    if disk is not None:
        disk = max(0.0, disk - sum(entry.disk_mib or 0 for entry in pending))
    decisions.update(
        (decision.job_id, decision)
        for decision in admit(
            waiting,
            (item.entry for item in items if item.active),
            limits,
            memory,
            disk,
            at,
            plan=plan,
            started={item.entry.job_id for item in items if item.status.attempts},
        )
    )
    return decisions


def requeue(
    job_id: str, *, store: str | Path | None = None, max_attempts: int | None = None
) -> None:
    """Record a higher absolute attempt limit for an exhausted job."""
    job = Job(store_folder(store), job_id)
    folder = _folder(job.store)
    with locked(folder / ".lock"):
        entry = read(_entry_path(job), QueueEntry)
        if entry is None:
            raise JobError("The job is not in the queue.")
        at = now()
        item = _inspect(entry, job, at)
        if (
            item.status.terminal
            or item.status.cancel_requested
            or item.active
            or item.expired_at is not None
            or item.late(at)
            or item.attempts_used < item.max_attempts
        ):
            raise JobError("Only a job held at its attempt limit can be requeued.")
        decisions = folder / "requeues" / job_id
        number = max((r.number for r in _records(decisions, _Requeue)), default=0) + 1
        maximum = item.attempts_used + 1 if max_attempts is None else max_attempts
        if type(maximum) is not int or maximum <= item.attempts_used:
            raise JobError(
                f"Set max_attempts above the {item.attempts_used} attempts already used."
            )
        if not create_exclusive(
            decisions / f"{number:06d}.json",
            _Requeue(number=number, max_attempts=maximum, at=at),
        ):
            raise JobError("Another operator already recorded this requeue decision.")


QueueState = Literal["waiting", "running", "held", "expired", "finished"]


@dataclass(frozen=True)
class QueueEntryStatus:
    job_id: str
    state: QueueState
    position: int | None
    memory_mib: float | None
    disk_mib: float | None
    reason: str
    queued_at: datetime
    started_at: datetime | None
    seconds_waited: float
    group: str | None = None
    priority: int | None = None  # None without a capacity plan

    def as_dict(self) -> dict[str, Any]:
        planned = {} if self.priority is None else dict(group=self.group, priority=self.priority)
        return {
            "job_id": self.job_id,
            "state": self.state,
            "position": self.position,
            "memory_mib": self.memory_mib,
            "disk_mib": self.disk_mib,
            "reason": self.reason,
            "queued_at": self.queued_at.isoformat(),
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "seconds_waited": self.seconds_waited,
            **planned,
        }


@dataclass(frozen=True)
class QueueLaneStatus:
    limits: LaneLimits
    memory_reserved_mib: float
    entries: tuple[QueueEntryStatus, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "limits": self.limits.model_dump(mode="json", by_alias=True),
            "memory_reserved_mib": self.memory_reserved_mib,
            "entries": [entry.as_dict() for entry in self.entries],
        }


@dataclass(frozen=True)
class QueueGroupStatus:
    name: str
    plan: GroupPlan
    slots_used: int
    memory_used_mib: float
    waiting: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "plan": self.plan.model_dump(mode="json", by_alias=True, exclude_none=True),
            "slots_used": self.slots_used,
            "memory_used_mib": self.memory_used_mib,
            "waiting": self.waiting,
        }


@dataclass(frozen=True)
class QueueStatus:
    interactive: QueueLaneStatus
    batch: QueueLaneStatus
    groups: tuple[QueueGroupStatus, ...] = ()  # empty without a capacity plan

    def as_dict(self) -> dict[str, Any]:
        lanes = {"interactive": self.interactive.as_dict(), "batch": self.batch.as_dict()}
        return lanes | ({"groups": [g.as_dict() for g in self.groups]} if self.groups else {})


def _state(item: _QueuedJob, decision: Admission | None) -> tuple[QueueState, str]:
    if item.status.terminal:
        if item.status.state == "cancelled" and item.expired_at is not None:
            return "expired", _EXPIRED
        return "finished", f"The job {item.status.state}."
    if item.active:
        return "running", (
            "An attempt is running." if item.executing else "A worker has reserved the job."
        )
    if decision is not None:
        if decision.state in ("held", "expired"):
            return decision.state, decision.reason
        return "waiting", decision.reason
    return "waiting", "Cancellation was requested."


def _lane_status(
    lane: Lane,
    items: list[_QueuedJob],
    limits: LaneLimits,
    decisions: dict[str, Admission],
    at: datetime,
    finished: bool,
    planned: bool = False,
) -> QueueLaneStatus:
    reserved = 0.0
    position = 0
    entries = []
    for item in items:
        entry = item.entry
        if entry.lane != lane:
            continue
        if item.active:
            reserved += _memory(entry, limits)
        state, reason = _state(item, decisions.get(entry.job_id))
        if state == "finished" and not finished:
            continue
        if state == "waiting":
            position += 1
        started = item.status.attempts[0].claimed_at if item.status.attempts else None
        deadline = entry.start_by if state == "expired" else None
        end = started or deadline or item.status.finished_at or at
        entries.append(
            QueueEntryStatus(
                entry.job_id,
                state,
                position if state == "waiting" else None,
                entry.memory_mib,
                entry.disk_mib,
                reason,
                entry.queued_at,
                started,
                max(0.0, (end - entry.queued_at).total_seconds()),
                entry.group,
                entry.priority if planned else None,
            )
        )
    return QueueLaneStatus(limits, reserved, tuple(entries))


def queue_status(*, store: str | Path | None = None, finished: bool = False) -> QueueStatus:
    """Describe queue activity without exposing private job records."""
    folder = _folder(store)
    with locked(folder / ".lock"):
        at = now()
        limits = queue_limits(folder.parent)
        plan = _plan(folder, limits)
        items = _jobs(folder, at)
        if plan is not None:
            items.sort(key=lambda item: capacity.order(plan, item.entry, at))
        decisions = _decide(items, limits, folder, at, None, plan)
        interactive, batch = (
            _lane_status(lane, items, limit, decisions, at, finished, plan is not None)
            for lane, limit in limits.by_lane().items()
        )
        groups = _group_status(plan, items, limits) if plan is not None else ()
        return QueueStatus(interactive, batch, groups)


def _group_status(
    plan: CapacityPlan, items: list[_QueuedJob], limits: QueueLimits
) -> tuple[QueueGroupStatus, ...]:
    groups = []
    for name, group in plan.groups.items():
        own = [item for item in items if item.entry.group == name]
        active = [item.entry for item in own if item.active]
        limit = limits.lanes.for_lane(group.lane)
        groups.append(
            QueueGroupStatus(
                name,
                group,
                len(active),
                sum(_memory(entry, limit) for entry in active),
                sum(not item.active and not item.status.terminal for item in own),
            )
        )
    return tuple(groups)


def _expire(job: Job, at: datetime) -> JobStatus:
    create_exclusive(_folder(job.store) / "expired" / f"{job.id}.json", _Expiry(at=at))
    return service.cancel(job.id, store=job.store)


def _resume_reserved(job: Job, number: str | None, progress: service.Progress) -> JobStatus:
    """Hand a worker reservation to its child under the same admission lock."""
    record = job.file()
    with ExitStack() as lease:
        with locked(_folder(job.store) / ".lock"):
            current = job.status()
            if current.terminal:
                service.publish(job)
                return current
            if number is None or not number.isascii() or not number.isdecimal():
                raise JobError("Use a queue worker to start this job.")
            entry = read(_entry_path(job), QueueEntry)
            reservation = read(_reservation_path(job, int(number)), _Reservation)
            if entry is None or reservation is None:
                raise JobError("The queue reservation is missing.")
            at = now()
            item = _inspect(entry, job, at)
            consumed = any(
                claim.queue_reservation == reservation.number
                for attempt in job.attempts()
                if (claim := attempt.claim()) is not None
            )
            if (
                item.last_reservation != reservation.number
                or not item.reserved
                or item.executing
                or consumed
            ):
                raise JobError("The queue reservation is no longer available.")
            if not item.status.cancel_requested and item.late(at):
                return _expire(job, at)
            claimed = service._claim(job, record, lease, reservation=reservation.number)
            if isinstance(claimed, JobStatus):
                return claimed
            attempt, verified = claimed
        return service._run_attempt(job, record, attempt, progress, verified)


@contextmanager
def _interruptions() -> Iterator[threading.Event]:
    stop = threading.Event()
    previous = {}
    if threading.current_thread() is threading.main_thread():

        def interrupt(signum: int, frame: Any) -> None:
            stop.set()

        for signum in (signal.SIGINT, signal.SIGTERM):
            previous[signum] = signal.signal(signum, interrupt)
    try:
        yield stop
    finally:
        for signum, handler in previous.items():
            signal.signal(signum, handler)


def _run_child(
    job: Job, reservation: _Reservation, stop: threading.Event, progress: service.Progress
) -> bool:
    child = None
    try:
        with (job.folder / "worker.log").open("ab") as log:
            child = subprocess.Popen(
                service._command(job),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                close_fds=True,
                env=os.environ | {"AVK_QUEUE_RESERVATION": str(reservation.number)},
                **service._spawn_options(),
            )
        if progress is not None:
            progress({"job_id": job.id, "event": "started"})
        while not stop.is_set():
            try:
                child.wait(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                continue
    except OSError:
        if child is not None:
            raise
        job.log("queue worker could not start the child process")
    finally:
        if child is not None and child.poll() is None:
            child.kill()
            child.wait()
    return job.status().state == "succeeded"


def _next(
    folder: Path,
    lane: Lane | None,
    lease: ExitStack,
    stop: threading.Event,
    group: str | None = None,
) -> tuple[Job, _Reservation] | None:
    with locked(folder / ".lock"):
        if stop.is_set():
            return None
        at = now()
        items, hidden = _scan(folder, at)
        limits = queue_limits(folder.parent)
        plan = _plan(folder, limits)
        if group is not None:
            lane = _group_lane(plan, group, lane)
        # Jobs of the other groups in the lane keep their place in the order.
        decisions = _decide(items, limits, folder, at, lane, plan)
        own = {item.entry.job_id for item in items if _chosen(item.entry, lane, group)}
        # The decisions are in the order in which the jobs may start. What an unreadable job
        # uses is unknown, so nothing starts beside it.
        first = next(
            (d.job_id for d in decisions.values() if d.state == "start" and d.job_id in own), None
        )
        if hidden:
            first = None
        ready = None
        for item in items:
            if item.active or item.status.terminal or not _chosen(item.entry, lane, group):
                continue
            decision = decisions.get(item.entry.job_id)
            if decision is not None and decision.state == "expired":
                _expire(item.job, at)
            elif item.status.cancel_requested:
                service.cancel(item.job.id, store=item.job.store)
            elif item.entry.job_id == first:
                ready = item
        if ready is None or stop.is_set():
            return None
        reservation = lease.enter_context(
            _reserve(ready.job, ready.last_reservation + 1, pid=os.getpid())
        )
        return ready.job, reservation


def _group_lane(plan: CapacityPlan | None, group: str, lane: Lane | None) -> Lane:
    own = plan.groups.get(group) if plan is not None else None
    if own is None:
        raise JobError(f"The capacity plan has no group {group}.")
    if lane is not None and lane != own.lane:
        raise JobError(f"Group {group} runs in the {own.lane} lane.")
    return own.lane


def work_queue(
    *,
    store: str | Path | None = None,
    lane: Lane | None = None,
    group: str | None = None,
    wait: bool = False,
    poll: float = 5.0,
    progress: service.Progress = None,
) -> int:
    """Run one child at a time, returning 1 if a job it ran has not succeeded by the end.
    With a lane or a group the worker takes only those jobs."""
    if poll <= 0 or not math.isfinite(poll):
        raise JobError("The poll interval must be positive and finite.")
    if lane is not None and lane not in LANES:
        raise JobError("Choose the interactive or batch lane.")
    folder = _folder(store)
    succeeded: dict[str, bool] = {}
    with _interruptions() as stop:
        while not stop.is_set():
            with ExitStack() as lease:
                selected = _next(folder, lane, lease, stop, group)
                if selected is not None and not stop.is_set():
                    job, reservation = selected
                    succeeded[job.id] = _run_child(job, reservation, stop, progress)
                    if progress is not None:
                        progress({"job_id": job.id, "event": "ended", "state": job.status().state})
                    continue
            if not wait:
                break
            stop.wait(poll)
    return int(not all(succeeded.values()))
