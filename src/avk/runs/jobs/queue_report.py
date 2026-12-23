"""How the queue served each group of jobs in a period, from recorded facts only."""

import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

from avk.runs.jobs import capacity
from avk.runs.jobs.capacity import CapacityPlan, GroupPlan, Lane
from avk.runs.jobs.queue import (
    LANES,
    _folder,
    _jobs,
    _past_deadline,
    _QueuedJob,
    _records,
    _Reservation,
    _reservation_path,
)
from avk.runs.jobs.store import JobError, locked, now

_NEVER_BEGAN = "a worker stopped before the job began"


@dataclass(frozen=True)
class Spread:
    """Seconds over `count` cases. The 95th percentile is the smallest recorded value that
    at least 95% of the cases do not exceed."""

    count: int
    median: float
    percentile_95: float
    longest: float


@dataclass(frozen=True)
class JobRetry:
    job_id: str
    start: int  # 2 for the first retry
    at: datetime
    reason: str  # why the start before it ended


@dataclass(frozen=True)
class GroupReport:
    lane: Lane
    group: str | None  # None for the jobs of the lane without a group
    jobs: int
    states: dict[str, int]
    waiting: Spread | None  # from joining the queue to the first start
    running: Spread | None  # each finished attempt
    not_started: int
    longest_not_started: float | None
    missed_deadlines: int
    retries: int
    busiest_slots: int
    average_slots: float
    plan: GroupPlan | None
    over_target: int | None  # None when the plan states no target


@dataclass(frozen=True)
class QueueReport:
    since: datetime
    until: datetime
    groups: tuple[GroupReport, ...]
    retries: tuple[JobRetry, ...]
    attempts_without_end: int  # interrupted: their slot use is not known, so not counted
    plan_changes: tuple[datetime, ...]  # in the period; the last plan before `until` applies

    def as_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        for shown, group in zip(raw["groups"], self.groups, strict=True):
            shown["plan"] = (
                group.plan.model_dump(mode="json", by_alias=True, exclude_none=True)
                if group.plan is not None
                else None
            )
        for retry in raw["retries"]:
            retry["at"] = retry["at"].isoformat()
        return raw | {
            "since": self.since.isoformat(),
            "until": self.until.isoformat(),
            "plan_changes": [at.isoformat() for at in self.plan_changes],
        }


def _spread(values: Iterable[float]) -> Spread | None:
    ordered = sorted(values)
    if not ordered:
        return None
    rank = math.ceil(0.95 * len(ordered)) - 1
    return Spread(len(ordered), median(ordered), ordered[rank], ordered[-1])


def _when(value: str | datetime, name: str) -> datetime:
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else value
        return moment.astimezone(UTC)  # a time without an offset is local time
    except (ValueError, OverflowError, OSError):
        raise JobError(f"Give {name} as an ISO date or time.") from None


def _retries(item: _QueuedJob) -> list[JobRetry]:
    attempts = {attempt.attempt_id: attempt for attempt in item.status.attempts}
    claims = [claim for a in item.job.attempts() if (claim := a.claim()) is not None]
    by_reservation = {c.queue_reservation: c for c in claims if c.queue_reservation is not None}
    # In the order of the numbers, which a clock set back does not change. Attempts from
    # before the job joined the queue have no reservation and come first.
    numbered = [
        (c.queue_reservation or 0, c.attempt_id, c.claimed_at, attempts.get(c.attempt_id))
        for c in claims
    ]
    folder = _reservation_path(item.job, 1).parent
    numbered += [
        (r.number, "", r.reserved_at, None)
        for r in _records(folder, _Reservation)
        if r.number not in by_reservation
    ]
    numbered.sort(key=lambda start: start[:2])
    starts = [(at, attempt) for _, _, at, attempt in numbered]
    return [
        JobRetry(
            item.entry.job_id,
            number,
            at,
            (before.detail or before.state) if before is not None else _NEVER_BEGAN,
        )
        for number, ((_, before), (at, _)) in enumerate(
            zip(starts, starts[1:], strict=False), start=2
        )
    ]


def _state(item: _QueuedJob, until: datetime) -> str:
    """The job's state at the end of the period."""
    status = item.status
    if status.finished_at is not None and status.finished_at < until:
        expired = item.expired_at is not None and status.state == "cancelled"
        return "expired" if expired else status.state
    begun = [a for a in status.attempts if a.claimed_at is not None and a.claimed_at < until]
    if not begun:
        return "queued"
    last = begun[-1]
    if last.finished_at is not None:
        return "running" if last.finished_at >= until else "interrupted"
    # Without a recorded end, the attempt is known only as it stands now.
    return "running" if last.state == "running" else "interrupted"


def _slot_use(
    spans: Sequence[tuple[datetime, datetime]], since: datetime, until: datetime
) -> tuple[int, float]:
    """The most slots in use at once, and the average over the period."""
    clipped = [(max(start, since), min(end, until)) for start, end in spans]
    clipped = [(start, end) for start, end in clipped if end > start]
    changes = sorted([(start, 1) for start, _ in clipped] + [(end, -1) for _, end in clipped])
    busiest = level = 0
    for _, change in changes:  # an end sorts before a start at the same moment
        level += change
        busiest = max(busiest, level)
    seconds = sum((end - start).total_seconds() for start, end in clipped)
    return busiest, seconds / (until - since).total_seconds()


def _group(
    lane: Lane,
    name: str | None,
    items: list[_QueuedJob],
    plan: CapacityPlan | None,
    retries: list[JobRetry],
    since: datetime,
    until: datetime,
) -> GroupReport | None:
    spans = [
        (attempt.claimed_at, end)
        for item in items
        for attempt in item.status.attempts
        if attempt.claimed_at is not None
        and (end := attempt.finished_at or (until if attempt.state == "running" else None))
        is not None
    ]
    busiest, average = _slot_use(spans, since, until)
    own = [item for item in items if since <= item.entry.queued_at < until]
    group = plan.groups.get(name) if plan is not None and name is not None else None
    if not own and not busiest and group is None:
        return None
    waited, unstarted, states, missed = [], [], Counter[str](), 0
    for item in own:
        first = item.status.attempts[0].claimed_at if item.status.attempts else None
        # A start after the period is still to come, seen from its end.
        if first is not None and first < until:
            waited.append((first - item.entry.queued_at).total_seconds())
            missed += _past_deadline(item.entry, first)
        elif item.status.finished_at is None or item.status.finished_at >= until:
            unstarted.append((until - item.entry.queued_at).total_seconds())
            missed += _past_deadline(item.entry, until)
        else:
            missed += item.expired_at is not None
        states[_state(item, until)] += 1
    finished = [
        (attempt.finished_at - attempt.claimed_at).total_seconds()
        for item in own
        for attempt in item.status.attempts
        if attempt.claimed_at is not None
        and attempt.finished_at is not None
        and attempt.finished_at < until
    ]
    target = group.target_wait_minutes if group is not None else None
    ids = {item.entry.job_id for item in own}
    return GroupReport(
        lane,
        name,
        len(own),
        dict(sorted(states.items())),
        _spread(waited),
        _spread(finished),
        len(unstarted),
        max(unstarted, default=None),
        missed,
        sum(retry.job_id in ids for retry in retries),
        busiest,
        average,
        group,
        sum(seconds > target * 60 for seconds in (*waited, *unstarted))
        if target is not None
        else None,
    )


def queue_report(
    since: str | datetime,
    until: str | datetime | None = None,
    *,
    store: str | Path | None = None,
) -> QueueReport:
    """Waiting and running times, deadlines, retries and slot use per group, for the jobs that
    joined the queue from `since` up to `until` (by default, now)."""
    folder = _folder(store)
    with locked(folder / ".lock"):
        at = now()
        start = _when(since, "since")
        end = min(_when(until, "until"), at) if until is not None else at
        if start >= end:
            raise JobError("The period must begin before it ends, and before now.")
        items = _jobs(folder, at)
        versions = [version for version in capacity.plan_versions(folder) if version.at < end]
        plan = versions[-1].plan if versions else None
        chosen = [item for item in items if start <= item.entry.queued_at < end]
        retries = [retry for item in chosen for retry in _retries(item) if retry.at < end]
        named: dict[tuple[Lane, str | None], list[_QueuedJob]] = {
            (group.lane, name): [] for name, group in (plan.groups.items() if plan else ())
        }
        named |= {(lane, None): [] for lane in LANES}
        for item in items:
            named.setdefault((item.entry.lane, item.entry.group), []).append(item)
        reports = [
            _group(lane, name, own, plan, retries, start, end)
            for (lane, name), own in sorted(named.items(), key=lambda g: (g[0][0], g[0][1] or ""))
        ]
        return QueueReport(
            start,
            end,
            tuple(report for report in reports if report is not None),
            tuple(sorted(retries, key=lambda retry: (retry.at, retry.job_id))),
            sum(
                attempt.finished_at is None
                and attempt.state != "running"
                and attempt.claimed_at is not None
                and attempt.claimed_at < end
                for item in chosen
                for attempt in item.status.attempts
            ),
            tuple(version.at for version in versions if version.at >= start),
        )
