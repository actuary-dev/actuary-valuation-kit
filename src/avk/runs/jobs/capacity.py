"""An optional plan that shares the queue's slots and memory between named groups of jobs."""

import json
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, Self

from pydantic import (
    AwareDatetime,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from avk.runs.jobs.records import Record
from avk.runs.jobs.store import JobError, create_exclusive, now, read

Lane = Literal["interactive", "batch"]
GroupName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9_-]{0,31}$")]
HIGHEST_PRIORITY = 9
_NO_DEADLINE = datetime.max.replace(tzinfo=UTC)


class GroupPlan(Record):
    model_config = ConfigDict(validate_by_name=False, validate_by_alias=True)

    lane: Lane = Field(default="batch", alias="Lane")
    reserved_slots: int = Field(default=0, alias="Reserved_Slots", strict=True, ge=0)
    most_slots: int | None = Field(default=None, alias="Most_Slots", strict=True, ge=1)
    reserved_memory_mib: float = Field(
        default=0.0, alias="Reserved_Memory_MiB", strict=True, ge=0, allow_inf_nan=False
    )
    most_memory_mib: float | None = Field(
        default=None, alias="Most_Memory_MiB", strict=True, gt=0, allow_inf_nan=False
    )
    target_wait_minutes: float | None = Field(
        default=None, alias="Target_Wait_Minutes", strict=True, gt=0, allow_inf_nan=False
    )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.most_slots is not None and self.reserved_slots > self.most_slots:
            raise ValueError("Reserved_Slots exceeds Most_Slots")
        if self.most_memory_mib is not None and self.reserved_memory_mib > self.most_memory_mib:
            raise ValueError("Reserved_Memory_MiB exceeds Most_Memory_MiB")
        if self.reserved_memory_mib and not self.reserved_slots:
            raise ValueError("Reserved_Memory_MiB needs Reserved_Slots")
        return self


class CapacityPlan(Record):
    model_config = ConfigDict(validate_by_name=False, validate_by_alias=True)

    schema_: Literal["avk.queue.capacity/1"] = Field(alias="schema")
    groups: dict[GroupName, GroupPlan] = Field(alias="Groups", min_length=1)
    # A waiting job gains one priority step for each period of this length, so that a
    # stream of more urgent jobs cannot hold it back for ever.
    step_hours: float = Field(
        default=24.0, alias="Priority_Step_Hours", strict=True, gt=0, allow_inf_nan=False
    )

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json", by_alias=True, exclude_none=True)

    def in_lane(self, lane: Lane) -> dict[str, GroupPlan]:
        return {name: group for name, group in self.groups.items() if group.lane == lane}


class PlanVersion(Record):
    """`queue/capacity/<number>.json`: one decision on the plan; the highest number applies.
    An empty plan is a decision to work without one."""

    number: int = Field(ge=1)
    at: AwareDatetime
    plan: CapacityPlan | None


class LaneLimit(Protocol):
    @property
    def slots(self) -> int: ...
    @property
    def memory_mib(self) -> float: ...


class Entry(Protocol):
    """What the plan needs to know of a queued job."""

    @property
    def job_id(self) -> str: ...
    @property
    def lane(self) -> Lane: ...
    @property
    def group(self) -> str | None: ...
    @property
    def priority(self) -> int: ...
    @property
    def queued_at(self) -> datetime: ...
    @property
    def start_by(self) -> datetime | None: ...
    @property
    def memory_mib(self) -> float | None: ...


def parse_plan(source: str | Path | Mapping[str, Any]) -> CapacityPlan:
    """A plan from a JSON file or its content."""
    try:
        raw = source
        if not isinstance(source, Mapping):
            raw = json.loads(Path(source).read_text(encoding="utf-8"))
        return CapacityPlan.model_validate(raw)
    except OSError as exc:
        reason = exc.strerror or type(exc).__name__
        raise JobError(f"The capacity plan cannot be read ({reason}).") from None
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'plan'}: {error['msg']}"
            for error in exc.errors(include_input=False, include_url=False)
        )
        raise JobError(f"The capacity plan is not valid. {details}") from None
    except ValueError:
        raise JobError("The capacity plan is not a JSON object.") from None


def check_plan(plan: CapacityPlan, limits: Mapping[Lane, LaneLimit]) -> CapacityPlan:
    """Refuse a plan that promises more than a lane has."""
    for lane, limit in limits.items():
        groups = plan.in_lane(lane)
        slots = sum(group.reserved_slots for group in groups.values())
        memory = sum(group.reserved_memory_mib for group in groups.values())
        if slots > limit.slots:
            raise JobError(
                f"The capacity plan reserves {slots} slots in the {lane} lane, which has "
                f"{limit.slots}."
            )
        if memory > limit.memory_mib:
            raise JobError(
                f"The capacity plan reserves {memory:g} MiB in the {lane} lane, which has "
                f"{limit.memory_mib:g} MiB."
            )
        for name, group in groups.items():
            if (group.most_slots or 0) > limit.slots or (
                group.most_memory_mib or 0
            ) > limit.memory_mib:
                raise JobError(f"The most that group {name} may use exceeds the {lane} lane.")
    return plan


def _versions(folder: Path) -> list[Path]:
    return sorted((folder / "capacity").glob("[0-9]*.json"))


def plan_versions(folder: Path) -> Iterator[PlanVersion]:
    """Every recorded decision on the plan, in order."""
    for path in _versions(folder):
        version = read(path, PlanVersion)
        if version is not None:
            yield version


def current_plan(folder: Path) -> CapacityPlan | None:
    # A damaged latest record is an error: an older plan would silently undo a decision.
    paths = _versions(folder)
    version = read(paths[-1], PlanVersion) if paths else None
    return version.plan if version is not None else None


def record_plan(folder: Path, plan: CapacityPlan | None) -> None:
    """Add a decision. The caller holds the queue's lock."""
    paths = _versions(folder)
    number = int(paths[-1].stem) + 1 if paths else 1
    version = PlanVersion(number=number, at=now(), plan=plan)
    if not create_exclusive(folder / "capacity" / f"{number:06d}.json", version):
        raise JobError("Another operator already changed the capacity plan.")


def problem(
    plan: CapacityPlan, group: str | None, lane: Lane, memory_mib: float | None, limit: LaneLimit
) -> str | None:
    """Why the plan can never admit such a job, or None. A job that could only start while
    every reservation is in use counts as never: it would hold up the jobs behind it."""
    own = plan.groups.get(group) if group is not None else None
    if group is not None and own is None:
        return f"The capacity plan has no group {group}."
    if own is not None and own.lane != lane:
        return f"Group {group} runs in the {own.lane} lane."
    others = [g for name, g in plan.in_lane(lane).items() if name != group]
    reserved_slots = sum(other.reserved_slots for other in others)
    if reserved_slots >= limit.slots:
        return "Every slot in this lane is reserved for other groups."
    if memory_mib is None:
        if own is not None and own.most_memory_mib is not None:
            return f"Declare memory: group {group} has a memory limit."
        if reserved_slots:
            return "Declare memory: slots in this lane are reserved for other groups."
        return None
    if own is not None and own.most_memory_mib is not None and memory_mib > own.most_memory_mib:
        return f"The memory need exceeds the limit of group {group}."
    if memory_mib > limit.memory_mib - sum(other.reserved_memory_mib for other in others):
        return "The memory need exceeds what this lane has beside the reservations."
    return None


def order(plan: CapacityPlan, entry: Entry, at: datetime) -> tuple[int, datetime, datetime, str]:
    """Highest priority first, then the earliest start deadline, then the longest wait."""
    waited = max(0.0, (at - entry.queued_at).total_seconds())
    raised = entry.priority + int(waited / (plan.step_hours * 3600))
    return -raised, entry.start_by or _NO_DEADLINE, entry.queued_at, entry.job_id


def _need(entry: Entry, limit: LaneLimit) -> float:
    return entry.memory_mib if entry.memory_mib is not None else limit.memory_mib


@dataclass(frozen=True)
class Share:
    """What the plan leaves one waiting job, given the jobs that hold slots in its lane."""

    group_reason: str | None  # the job's own group is at its limit
    inside: bool  # the job fits in an unused reservation of its own group
    held_slots: int  # kept free for other groups
    held_memory_mib: float


def share(plan: CapacityPlan, entry: Entry, busy: Sequence[Entry], limit: LaneLimit) -> Share:
    held_slots, held_memory = 0, 0.0
    group_reason, inside = None, False
    for name, group in plan.in_lane(entry.lane).items():
        used = [other for other in busy if other.group == name]
        memory = sum(_need(other, limit) for other in used)
        if name != entry.group:
            unused = group.reserved_slots - len(used)
            if unused > 0:
                held_slots += unused
                held_memory += max(0.0, group.reserved_memory_mib - memory)
            continue
        memory += _need(entry, limit)
        inside = len(used) < group.reserved_slots and (
            not group.reserved_memory_mib or memory <= group.reserved_memory_mib
        )
        if group.most_slots is not None and len(used) >= group.most_slots:
            group_reason = "The group has all the slots it may use."
        elif group.most_memory_mib is not None and memory > group.most_memory_mib:
            group_reason = "The group has too little memory left."
    return Share(group_reason, inside, held_slots, held_memory)


def check_waiting(plan: CapacityPlan, waiting: Collection[Entry]) -> None:
    """Refuse to leave jobs behind in a group that the new plan does not have."""
    stranded = sum(
        entry.group is not None
        and (entry.group not in plan.groups or plan.groups[entry.group].lane != entry.lane)
        for entry in waiting
    )
    if stranded:
        raise JobError(
            f"{stranded} unfinished job(s) belong to a group that this plan drops or moves to "
            "the other lane. Finish or cancel them first."
        )
