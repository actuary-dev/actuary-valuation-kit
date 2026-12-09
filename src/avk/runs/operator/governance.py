"""Assumption-set approvals: versioned decisions over immutable digests, and governed runs.

The approval register is a folder of JSON records, each written once and never changed:

    sets/<digest>.json            a registered assumption-set version: name, number, members
    names/<name>/v0001.json       the digest that holds version 1 of a name (allocates numbers)
    decisions/d000001.json        one decision: an approval or a revocation

An approval covers one assumption-set digest for a scope: products, bases and an interval
of valuation dates. A revocation ends one approval from its effective time; an approval that
supersedes another ends it when the new approval is recorded. A byte change in any member
gives a new digest, so a new version that needs its own approval. Every question is answered
"as at" a time from the decisions recorded by then, so the decision in force for a past run
is what it was, and the current status of the same version is shown beside it.

A governed run is refused before it is submitted unless an approval of its assumption set
covers its products, basis and valuation date. A research run is not checked; it is
submitted and labelled `research` in its manifest.
"""

import os
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from avk.products.registry import ProductRegistry
from avk.runs.config import load_run_config
from avk.runs.jobs import service
from avk.runs.jobs.records import Governance
from avk.runs.jobs.snapshot import read_snapshot
from avk.runs.jobs.store import JobStatus, create_exclusive, read, store_folder
from avk.runs.operator.assumptions import AssumptionSet, assumption_set, data_tables
from avk.runtime.errors import AvkError

SET_SCHEMA = "avk.assumption-set/1"
DECISION_SCHEMA = "avk.approval/1"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")

State = Literal["approved", "unapproved", "revoked", "superseded"]


class GovernanceError(AvkError):
    """An approval cannot be recorded, or a governed run is refused."""


class _Record(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", populate_by_name=True, hide_input_in_errors=True
    )


class SetMember(_Record):
    name: str = Field(description="Logical table name.")
    format: str | None = Field(default=None, description="Declared table format, if any.")
    sha256: str


class SetRecord(_Record):
    """`sets/<digest>.json`: one registered assumption-set version. No locations."""

    schema_: Literal["avk.assumption-set/1"] = Field(default="avk.assumption-set/1", alias="schema")
    digest: str
    name: str = Field(description="The set's name; versions of one name are numbered.")
    version: int = Field(ge=1)
    members: list[SetMember]
    excluded: list[str] = Field(
        default_factory=list, description="Declared policy data tables left out of the set."
    )
    registered_at: datetime
    registered_by: str

    @property
    def label(self) -> str:
        return f"{self.name} v{self.version}"


class Scope(_Record):
    products: list[str] = Field(min_length=1)
    bases: list[str] = Field(min_length=1)
    effective_from: date = Field(description="First valuation date covered.")
    effective_to: date | None = Field(default=None, description="Last valuation date covered.")

    def covers(self, products: Iterable[str], basis: str, valuation_date: date) -> bool:
        return (
            set(products) <= set(self.products)
            and basis in self.bases
            and self.effective_from <= valuation_date
            and (self.effective_to is None or valuation_date <= self.effective_to)
        )

    def text(self) -> str:
        until = f" to {self.effective_to}" if self.effective_to else " onwards"
        return (
            f"{'+'.join(self.products)}, basis {'/'.join(self.bases)}, valuation dates "
            f"{self.effective_from}{until}"
        )


class Decision(_Record):
    """`decisions/<decision_id>.json`: one approval or revocation, written once."""

    schema_: Literal["avk.approval/1"] = Field(default="avk.approval/1", alias="schema")
    decision_id: str = Field(description="'d000001', 'd000002', ... in recording order.")
    action: Literal["approve", "revoke"]
    assumption_set: str = Field(description="SHA-256 digest of the assumption set.")
    version: str = Field(description="The set's label when the decision was recorded.")
    scope: Scope | None = Field(default=None, description="What an approval covers.")
    by: str = Field(min_length=1, description="Who decided.")
    decided_at: datetime = Field(description="When the decision was recorded (UTC).")
    effective_at: datetime = Field(
        description="When it takes effect: the recording time for an approval; a revocation "
        "may name a later time."
    )
    revokes: str | None = Field(default=None, description="The approval a revocation ends.")
    supersedes: str | None = Field(
        default=None, description="An earlier approval this approval replaces."
    )
    note: str = ""


@dataclass(frozen=True)
class ApprovalStatus:
    """A set's approval for one scope as at a time."""

    assumption_set: str
    version: str | None
    state: State
    reason: str
    at: datetime
    decision: Decision | None = None  # the approval in force, or the one that ended
    ended_by: Decision | None = None  # the revocation or superseding approval
    history: tuple[Decision, ...] = field(default=())

    def as_dict(self) -> dict[str, Any]:
        return {
            "assumption_set": self.assumption_set,
            "version": self.version,
            "state": self.state,
            "reason": self.reason,
            "at": self.at.isoformat(),
            "decision": _dump(self.decision),
            "ended_by": _dump(self.ended_by),
            "history": [_dump(d) for d in self.history],
        }


def _dump(decision: Decision | None) -> dict[str, Any] | None:
    return None if decision is None else decision.model_dump(mode="json", by_alias=True)


def now() -> datetime:
    return datetime.now(UTC)


def register_folder(register: str | Path | None) -> Path:
    """The approval register: the argument, else `AVK_APPROVALS`, else `./avk-approvals`."""
    chosen = (
        register if register is not None else os.environ.get("AVK_APPROVALS") or "avk-approvals"
    )
    return Path(chosen).resolve()


def _utc(value: datetime | None) -> datetime:
    if value is None:
        return now()
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class Register:
    def __init__(self, register: str | Path | None = None) -> None:
        self.folder = register_folder(register)

    # sets ----------------------------------------------------------------------------------

    def set_path(self, digest: str) -> Path:
        if not _DIGEST.match(digest):
            raise GovernanceError(f"Not an assumption-set digest: {digest[:80]!r}")
        return self.folder / "sets" / f"{digest}.json"

    def set_record(self, digest: str) -> SetRecord | None:
        return read(self.set_path(digest), SetRecord)

    def sets(self) -> list[SetRecord]:
        folder = self.folder / "sets"
        found = []
        if folder.is_dir():
            for path in sorted(folder.glob("*.json")):
                record = read(path, SetRecord)
                if record is not None:
                    found.append(record)
        return sorted(found, key=lambda r: (r.name, r.version))

    def register(self, found: AssumptionSet, name: str, by: str) -> SetRecord:
        """Register a set version under `name` (idempotent for a registered digest)."""
        existing = self.set_record(found.digest)
        if existing is not None:
            if existing.name != name:
                raise GovernanceError(
                    f"This assumption set is already registered as {existing.label}"
                )
            return existing
        if not _NAME.match(name):
            raise GovernanceError(
                "A set name is 1 to 64 letters, digits, '.', '_' or '-', starting with a "
                "letter or digit"
            )
        names = self.folder / "names" / name
        number = 1
        while True:
            slot = names / f"v{number:04d}.json"
            claim = _Slot(digest=found.digest)
            if create_exclusive(slot, claim):
                break
            taken = read(slot, _Slot)
            if taken is not None and taken.digest == found.digest:
                break
            number += 1
        record = SetRecord(
            digest=found.digest,
            name=name,
            version=number,
            members=[
                SetMember(name=m.name, format=m.format, sha256=m.sha256) for m in found.members
            ],
            excluded=list(found.excluded),
            registered_at=now(),
            registered_by=by,
        )
        create_exclusive(self.set_path(found.digest), record)
        stored = self.set_record(found.digest)
        assert stored is not None
        return stored

    # decisions -----------------------------------------------------------------------------

    def decisions(self) -> list[Decision]:
        folder = self.folder / "decisions"
        found = []
        if folder.is_dir():
            for path in sorted(folder.glob("d*.json")):
                record = read(path, Decision)
                if record is not None:
                    found.append(record)
        return sorted(found, key=lambda d: d.decision_id)

    def decision(self, decision_id: str) -> Decision:
        if not re.match(r"^d\d{6}$", decision_id):
            raise GovernanceError(f"Not a decision ID: {decision_id[:40]!r}")
        found = read(self.folder / "decisions" / f"{decision_id}.json", Decision)
        if found is None:
            raise GovernanceError(f"Decision {decision_id} is not in this register")
        return found

    def record(self, make: Callable[[str], Decision]) -> Decision:
        """Record a decision under the next free ID (exclusive creation)."""
        folder = self.folder / "decisions"
        folder.mkdir(parents=True, exist_ok=True)
        while True:
            numbers = [int(p.stem[1:]) for p in folder.glob("d*.json") if p.stem[1:].isdigit()]
            decision = make(f"d{max(numbers, default=0) + 1:06d}")
            if create_exclusive(folder / f"{decision.decision_id}.json", decision):
                return decision


class _Slot(_Record):
    digest: str


def _set_or_digest(
    register: Register, target: str | Path, root: str | Path | None
) -> tuple[str, AssumptionSet | None]:
    text = str(target)
    if _DIGEST.match(text):
        return text, None
    found = assumption_set(Path(target), root=root)
    return found.digest, found


def approve(
    target: str | Path,
    *,
    by: str,
    products: Sequence[str],
    bases: Sequence[str],
    effective_from: date,
    effective_to: date | None = None,
    name: str | None = None,
    supersedes: str | None = None,
    note: str = "",
    register: str | Path | None = None,
    root: str | Path | None = None,
    at: datetime | None = None,
) -> Decision:
    """Approve the assumption set of a run file (registering it as a version of `name`) or
    a registered set given by its digest, for `products`, `bases` and valuation dates."""
    if not by.strip():
        raise GovernanceError("An approval needs the approver's name")
    store = Register(register)
    digest, found = _set_or_digest(store, target, root)
    record = store.set_record(digest)
    if record is None:
        if found is None:
            raise GovernanceError(f"Assumption set {digest[:12]} is not registered")
        if name is None:
            raise GovernanceError("A new assumption set needs a name to be registered")
        record = store.register(found, name, by)
    elif name is not None and name != record.name:
        raise GovernanceError(f"This assumption set is registered as {record.label}")
    _check_products(products, bases)
    scope = Scope(
        products=sorted(set(products)),
        bases=sorted(set(bases)),
        effective_from=effective_from,
        effective_to=effective_to,
    )
    if effective_to is not None and effective_to < effective_from:
        raise GovernanceError("effective_to is before effective_from")
    when = _utc(at)
    if supersedes is not None:
        old = store.decision(supersedes)
        if old.action != "approve":
            raise GovernanceError(f"Decision {supersedes} is not an approval")
        if old.decided_at > when:
            raise GovernanceError(f"Decision {supersedes} was recorded after this one")
    return store.record(
        lambda decision_id: Decision(
            decision_id=decision_id,
            action="approve",
            assumption_set=digest,
            version=record.label,
            scope=scope,
            by=by,
            decided_at=when,
            effective_at=when,
            supersedes=supersedes,
            note=note,
        )
    )


def revoke(
    decision_id: str,
    *,
    by: str,
    reason: str,
    effective: datetime | None = None,
    register: str | Path | None = None,
    at: datetime | None = None,
) -> Decision:
    """Revoke an approval from `effective` (default: now). Earlier runs keep the decision
    that was in force when they ran."""
    if not by.strip() or not reason.strip():
        raise GovernanceError("A revocation needs who revokes and why")
    store = Register(register)
    approval = store.decision(decision_id)
    if approval.action != "approve":
        raise GovernanceError(f"Decision {decision_id} is not an approval")
    for other in store.decisions():
        if other.action == "revoke" and other.revokes == decision_id:
            raise GovernanceError(f"Approval {decision_id} was revoked by {other.decision_id}")
    when = _utc(at)
    effective_at = _utc(effective) if effective is not None else when
    if effective_at < approval.decided_at:
        raise GovernanceError("A revocation cannot take effect before the approval was made")
    return store.record(
        lambda new_id: Decision(
            decision_id=new_id,
            action="revoke",
            assumption_set=approval.assumption_set,
            version=approval.version,
            by=by,
            decided_at=when,
            effective_at=effective_at,
            revokes=decision_id,
            note=reason,
        )
    )


def _check_products(products: Sequence[str], bases: Sequence[str]) -> None:
    if not products or not bases:
        raise GovernanceError("An approval names at least one product and one basis")
    registry = ProductRegistry.default()
    for code in products:
        known = tuple(getattr(registry.for_code(code).definition(), "BASES", ()))
        unknown = sorted(set(bases) - set(known))
        if known and unknown:
            raise GovernanceError(f"{code} has bases {list(known)}; not {unknown}")


def status(
    target: str | Path,
    *,
    products: Sequence[str] | None = None,
    basis: str | None = None,
    valuation_date: date | None = None,
    register: str | Path | None = None,
    root: str | Path | None = None,
    at: datetime | None = None,
) -> ApprovalStatus:
    """The set's approval as at `at` (default now): for a scope when `products`, `basis`
    and `valuation_date` are given, otherwise its latest approval of any scope."""
    store = Register(register)
    digest, _ = _set_or_digest(store, target, root)
    return _status(store, digest, products, basis, valuation_date, _utc(at))


def _status(
    store: Register,
    digest: str,
    products: Sequence[str] | None,
    basis: str | None,
    valuation_date: date | None,
    at: datetime,
) -> ApprovalStatus:
    record = store.set_record(digest)
    label = record.label if record is not None else None
    known = [d for d in store.decisions() if d.decided_at <= at]
    history = tuple(d for d in known if d.assumption_set == digest)
    approvals = [d for d in history if d.action == "approve"]
    scoped = products is not None and basis is not None and valuation_date is not None

    def ended(approval: Decision) -> Decision | None:
        """A revocation in effect, else a superseding approval (a revocation says more)."""
        revoked = [
            d
            for d in known
            if d.action == "revoke" and d.revokes == approval.decision_id and d.effective_at <= at
        ]
        superseded = [
            d for d in known if d.action == "approve" and d.supersedes == approval.decision_id
        ]
        ending = revoked or superseded
        return ending[0] if ending else None

    covering = [
        a
        for a in approvals
        if not scoped
        or (
            a.scope is not None
            and a.scope.covers(products or (), basis or "", valuation_date or date.min)
        )
    ]
    active = [a for a in covering if ended(a) is None]
    if active:
        latest = max(active, key=lambda d: d.decided_at)
        assert latest.scope is not None
        return ApprovalStatus(
            digest,
            label,
            "approved",
            f"approved by {latest.by} on {latest.decided_at:%Y-%m-%d} ({latest.decision_id}) "
            f"for {latest.scope.text()}",
            at,
            latest,
            None,
            history,
        )
    if covering:
        latest = max(covering, key=lambda d: d.decided_at)
        end = ended(latest)
        assert end is not None
        if end.action == "revoke":
            return ApprovalStatus(
                digest,
                label,
                "revoked",
                f"approval {latest.decision_id} was revoked by {end.by} from "
                f"{end.effective_at:%Y-%m-%d %H:%M} UTC ({end.decision_id}): {end.note}",
                at,
                latest,
                end,
                history,
            )
        return ApprovalStatus(
            digest,
            label,
            "superseded",
            f"approval {latest.decision_id} was superseded by {end.decision_id} "
            f"({end.version}) on {end.decided_at:%Y-%m-%d}",
            at,
            latest,
            end,
            history,
        )
    if approvals:
        scopes = "; ".join(a.scope.text() for a in approvals if a.scope is not None)
        wanted = f"{'+'.join(products or ())}, basis {basis}, valuation date {valuation_date}"
        return ApprovalStatus(
            digest,
            label,
            "unapproved",
            f"no approval covers {wanted}; approved scopes: {scopes}",
            at,
            None,
            None,
            history,
        )
    named = f" ({label})" if label else ""
    return ApprovalStatus(
        digest,
        label,
        "unapproved",
        f"assumption set {digest[:12]}{named} has never been approved",
        at,
        None,
        None,
        history,
    )


def history(register: str | Path | None = None) -> list[Decision]:
    return Register(register).decisions()


# Governed and research runs ---------------------------------------------------------------


@dataclass(frozen=True)
class GovernedJob:
    status: JobStatus
    governance: Governance
    problems: tuple[str, ...] = ()  # inputs read that differ from the checked set

    @property
    def verified(self) -> bool:
        return not self.problems


def check_run(
    config: str | Path,
    *,
    basis: str | None,
    mode: Literal["governed", "research"] = "governed",
    register: str | Path | None = None,
    root: str | Path | None = None,
) -> tuple[Governance, AssumptionSet]:
    """The governance label a run would carry, or GovernanceError for a refused governed run."""
    if mode not in ("governed", "research"):
        raise GovernanceError(f"Unknown run mode {mode!r}: governed or research")
    cfg = load_run_config(config)
    if mode == "governed":
        if basis is None:
            raise GovernanceError("A governed run names the basis it is valued for")
        _check_products(cfg.products_to_run, [basis])
    found = assumption_set(config, root=root)
    store = Register(register)
    checked = now()
    if basis is None:
        state = _status(store, found.digest, None, None, None, checked)
    else:
        state = _status(
            store, found.digest, cfg.products_to_run, basis, cfg.valuation_date, checked
        )
    if mode == "governed" and state.state != "approved":
        raise GovernanceError(f"Governed run refused: {state.reason}")
    decision = state.decision if state.state == "approved" else None
    return (
        Governance(
            mode=mode,
            basis=basis,
            assumption_set=found.digest,
            version=state.version,
            status=state.state,
            decision=decision.decision_id if decision else None,
            approver=decision.by if decision else None,
            decided_at=decision.decided_at if decision else None,
            checked_at=checked,
        ),
        found,
    )


def submit(
    config: str | Path,
    *,
    basis: str | None,
    mode: Literal["governed", "research"] = "governed",
    register: str | Path | None = None,
    store: str | Path | None = None,
    root: str | Path | None = None,
    snapshot: str | Path | None = None,
    detach: bool = False,
    progress: Callable[[dict[str, Any]], None] | None = None,
    stale_after: float | None = None,
) -> GovernedJob:
    """Check the run's assumption set, then submit it as a job labelled with the result."""
    label, found = check_run(config, basis=basis, mode=mode, register=register, root=root)
    state = service.submit(
        config,
        store=store,
        root=root,
        snapshot=snapshot,
        detach=detach,
        progress=progress,
        stale_after=stale_after,
        governance=label,
    )
    problems: tuple[str, ...] = ()
    if state.state == "succeeded":
        manifest = service.manifest(state.job_id, store=store)
        problems = verify_read(
            manifest.inputs, found.members, found.excluded, manifest.run.products
        )
    return GovernedJob(state, label, problems)


def verify_read(
    inputs: Any, members: Iterable[Any], excluded: Iterable[str], products: Iterable[str]
) -> tuple[str, ...]:
    """Assumption tables a job read that are not the checked set's members, or differ."""
    expected = {m.name: m.sha256 for m in members}
    skip = set(excluded) | data_tables(products)
    problems = []
    for name, entry in sorted(inputs.items()):
        if entry.role != "table" or name in skip:
            continue
        if name not in expected:
            problems.append(f"input {name} was read but is not in the assumption set")
        elif expected[name] != entry.sha256:
            problems.append(f"input {name} differs from the checked assumption set")
    return tuple(problems)


@dataclass(frozen=True)
class JobGovernance:
    """A job's governance label, its set's status now, and whether it read that set."""

    job_id: str
    label: Governance | None
    current: ApprovalStatus | None
    problems: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "label": None if self.label is None else self.label.model_dump(mode="json"),
            "current": None if self.current is None else self.current.as_dict(),
            "problems": list(self.problems),
        }


def _current(store: Register, label: Governance, manifest: Any) -> ApprovalStatus:
    valuation = manifest.run.valuation_date if manifest is not None else None
    products = manifest.run.products if manifest is not None else None
    if label.basis is not None and valuation is not None and products:
        return _status(
            store, label.assumption_set, products, label.basis, date.fromisoformat(valuation), now()
        )
    return _status(store, label.assumption_set, None, None, None, now())


def job_governance(
    job_id: str, *, store: str | Path | None = None, register: str | Path | None = None
) -> JobGovernance:
    """The label a job was submitted with and its set's approval now."""
    from avk.runs.jobs.store import Job

    job = Job(store_folder(store), job_id)
    record = job.file()
    label = record.governance
    outcome = job.outcome()
    manifest = outcome.manifest if outcome is not None else None
    if label is None:
        return JobGovernance(job_id, None, None, ())
    approvals = Register(register)
    current = _current(approvals, label, manifest)
    problems: tuple[str, ...] = ()
    if manifest is not None and manifest.state == "succeeded":
        stored = approvals.set_record(label.assumption_set)
        if stored is None:
            problems = (f"assumption set {label.assumption_set[:12]} is not in this register",)
        else:
            problems = verify_read(
                manifest.inputs, stored.members, stored.excluded, manifest.run.products
            )
    return JobGovernance(job_id, label, current, problems)


@dataclass(frozen=True)
class GovernedReplay:
    """A replay of a snapshot with its original governance and the set's status now."""

    replay: service.JobReplay
    original: Governance | None
    current: ApprovalStatus | None


def replay(
    snapshot: str | Path,
    *,
    store: str | Path | None = None,
    register: str | Path | None = None,
    progress: Callable[[dict[str, Any]], None] | None = None,
) -> GovernedReplay:
    """Replay a custodian snapshot (never refused: it reproduces history) and report the
    decision in force when the original ran beside the set's approval now."""
    index = read_snapshot(Path(snapshot).resolve())
    original = index.manifest.governance
    replayed = service.replay(snapshot, store=store, progress=progress)
    current = None
    if original is not None:
        current = _current(Register(register), original, index.manifest)
    return GovernedReplay(replayed, original, current)


def describe(label: Governance | None) -> str:
    """One line for a label, for command output and the run record."""
    if label is None:
        return "no assumption-set check (submitted as an ordinary job)"
    version = label.version or f"set {label.assumption_set[:12]}"
    if label.mode == "research":
        return f"RESEARCH run on {version} ({label.status} when submitted): not for reporting"
    return (
        f"governed run on {version} for basis {label.basis}: approval {label.decision} by "
        f"{label.approver} on {label.decided_at:%Y-%m-%d}"
        if label.decided_at
        else f"governed run on {version}"
    )


__all__ = [
    "ApprovalStatus",
    "Decision",
    "GovernanceError",
    "GovernedJob",
    "GovernedReplay",
    "JobGovernance",
    "Register",
    "Scope",
    "SetRecord",
    "approve",
    "check_run",
    "describe",
    "history",
    "job_governance",
    "replay",
    "revoke",
    "status",
    "submit",
]
