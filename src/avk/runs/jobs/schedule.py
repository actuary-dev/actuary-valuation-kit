"""Advance calendar closes using immutable inputs and ordinary local jobs."""

import hashlib
import os
import re
import shutil
from collections.abc import Iterator
from contextlib import suppress
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pydantic import ValidationError

from avk.inputs.registry import Location
from avk.inputs.sources import Sources
from avk.runs.check import check, complete_runoff
from avk.runs.config import RunConfig, load_run_config
from avk.runs.jobs import service
from avk.runs.jobs.feeds import (
    Facts,
    FeedStatus,
    History,
    Schedule,
    assess,
    can_write,
    local_time,
    month_end,
    observe,
)
from avk.runs.jobs.manifest import check_results, digest, input_names, logical_inputs
from avk.runs.jobs.records import Governance, Manifest, Record, SnapshotInput, Source
from avk.runs.jobs.snapshot import RUN_FILE, _raw, copy_inputs
from avk.runs.jobs.store import (
    Job,
    JobError,
    create_exclusive,
    locked,
    new_job_id,
    now,
    read,
    store_folder,
    write_atomic,
)
from avk.runtime.progress import ACTIVE, Audit, fingerprint


class Arrival(Record):
    at: datetime
    arrived_late: bool


class Index(Record):
    inputs: dict[str, SnapshotInput]
    run_sha256: str
    feeds: dict[str, str]
    account_can_write: dict[str, bool | None]
    governance: Governance | None


class Refusal(Record):
    feeds: dict[str, str]
    message: str


class Change(Record):
    reason: str
    old: dict[str, str]
    new: dict[str, str]


class Binding(Record):
    job_id: str
    snapshot_sha256: str


class Publication(Binding):
    version: str
    manifest_sha256: str
    results: dict[str, str]
    supersedes: str | None
    reason: str | None


@dataclass(frozen=True)
class PeriodStatus:
    period: str
    state: str
    feeds: tuple[FeedStatus, ...] = ()
    version: str | None = None
    job_id: str | None = None
    published_version: str | None = None
    message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {**asdict(self), "feeds": [f.as_dict() for f in self.feeds]}


@dataclass(frozen=True)
class ScheduleStatus:
    name: str
    periods: tuple[PeriodStatus, ...]

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "periods": [p.as_dict() for p in self.periods]}


@dataclass(frozen=True)
class Close:
    spec: Schedule
    template: Path
    store: Path
    period: str
    at: datetime
    paths: dict[str, tuple[Path, Path | None]]

    @property
    def folder(self) -> Path:
        return self.store / "schedules" / self.spec.name / self.period


@dataclass(frozen=True)
class Work:
    """A bound job to run once the schedule's decisions are recorded and its lock released."""

    status: PeriodStatus
    job: Job
    records: Path
    binding: Binding


def read_schedule(path: Path) -> Schedule:
    try:
        return Schedule.model_validate(_raw(path))
    except ValidationError as exc:
        err = exc.errors()[0]
        fields = ".".join(str(k) for k in err["loc"] if re.fullmatch(r"[\w-]+", str(k)))
        raise JobError(f"Invalid schedule field {fields}. {err['msg']}") from None
    except Exception:
        raise JobError("Cannot read the schedule file.") from None


def _load(path: Path) -> Schedule:
    spec = read_schedule(path)
    if Path(spec.run_file).is_absolute():
        raise JobError("Run_File must be relative to the schedule.")
    tables = [feed.table for feed in spec.feeds.values()]
    if len(set(tables)) != len(tables):
        raise JobError("Feeds.Table must be unique.")
    try:
        template = path.parent / spec.run_file
        inputs = load_run_config(template).inputs
        locations = Sources.resolve(inputs, base=template.parent).locations if inputs else {}
    except Exception:
        raise JobError("Cannot resolve Run_File or its Inputs.") from None
    for name, feed in spec.feeds.items():
        if feed.table not in locations:
            raise JobError(f"Feeds.{name}.Table is unknown in Run_File Inputs.")
    return spec


def _months(spec: Schedule, at: datetime, period: str | None) -> Iterator[str]:
    first, last = spec.periods.first, spec.periods.last
    if period is not None:
        if (
            not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[012])", period)
            or period < first
            or (last and period > last)
        ):
            raise JobError("Period must be a YYYY-MM within Periods.")
        yield period
        return
    current = first
    while current <= at.strftime("%Y-%m") and (not last or current <= last):
        yield current
        current = (month_end(current) + timedelta(days=1)).strftime("%Y-%m")


def _paths(
    base: Path, spec: Schedule, month: str, store: Path
) -> dict[str, tuple[Path, Path | None]]:
    def resolve(pattern: str) -> Path:
        path = (base / pattern.replace("{period}", month)).resolve()
        if path.parent.is_relative_to(store) or store.is_relative_to(path.parent):
            raise JobError("Store and feed folders must be separate.")
        return path

    return {
        k: (resolve(v.file), resolve(v.control) if v.control else None)
        for k, v in spec.feeds.items()
    }


class Deliveries(Record):
    feeds: dict[str, str]


def _delivery_record(version: Path) -> Path:
    return version.parent / "records" / version.name / "deliveries.json"


def _history(folder: Path) -> Iterator[dict[str, str]]:
    for version in folder.parent.glob("????-??/v*"):
        if version.parent == folder or not version.name[1:].isdigit():
            continue
        path = _delivery_record(version)
        with suppress(JobError, OSError, UnicodeError):
            record = read(path, Deliveries)
            if record:
                yield record.feeds
                continue
        # Older versions and interrupted freezes may only have an index.
        with suppress(JobError, OSError, UnicodeError):
            index = read(version / "index.json", Index)
            if index:
                yield index.feeds
                write_atomic(path, Deliveries(feeds=index.feeds))


def _inspect(close: Close, version: Index | None) -> tuple[FeedStatus, ...]:
    folder = close.folder
    others = list(_history(folder))
    statuses = []
    for name, feed in close.spec.feeds.items():
        facts = observe(name, close.period, *close.paths[name])
        path = folder / "arrivals" / f"{name}.json"
        first = read(path, Arrival)
        history = History(
            version.feeds.get(name) if version else None,
            tuple(v[name] for v in others if name in v),
            first.arrived_late if first else None,
        )
        status = assess(feed, facts, history, close.at)
        if first is None and status.arrived_late is not None:
            create_exclusive(path, Arrival(at=close.at, arrived_late=status.arrived_late))
            first = read(path, Arrival)
            assert first
            status = replace(status, arrived_late=first.arrived_late)
        statuses.append(status)
    return tuple(statuses)


def _state(feeds: tuple[FeedStatus, ...]) -> str:
    states = {f.state for f in feeds}
    if states & {"missing", "duplicate", "partial"}:
        return "blocked"
    return next((s for s in ("late", "waiting", "restated") if s in states), "ready")


def _audit(
    cfg: RunConfig, path: Path, folder: Path, governance: Governance | None
) -> dict[str, Source]:
    with TemporaryDirectory(dir=folder) as temp:
        audit = Audit(Path(temp), {}, None)
        token = ACTIVE.set(audit)
        try:
            fingerprint(path)
            with complete_runoff(governance is not None and governance.mode == "governed"):
                check(cfg)
        finally:
            ACTIVE.reset(token)
            audit.close()
        names = input_names(cfg, path, path.parent)
        return logical_inputs(audit.record["inputs"], names, path.parent)


def _discard_abandoned(folder: Path) -> None:
    """Remove copies a stopped process left; the caller holds the lock, so none is in use."""

    def unlock(function: Any, path: str, _: BaseException) -> None:
        os.chmod(path, 0o600)
        function(path)

    for path in folder.glob("tmp*"):
        with suppress(OSError):
            shutil.rmtree(path, onexc=unlock)


class Changed(Exception):
    """An assessed input no longer matches the proposed copy."""


def _freeze(
    close: Close, target: Path, hashes: dict[str, str], governance: Governance | None
) -> Index:
    _discard_abandoned(close.folder)
    original = digest(close.template)
    cfg = load_run_config(close.template)
    assert cfg.inputs
    locations = Sources.resolve(cfg.inputs, base=close.template.parent).locations
    replacements = cfg.inputs.replace.copy()
    for name, (path, _) in close.paths.items():
        table = close.spec.feeds[name].table
        replacements[table] = Location.model_validate(
            {
                "Path": str(path),
                "Source": "parquet" if path.suffix.lower() == ".parquet" else "csv",
                "Format": locations[table].format,
            }
        )
    cfg = cfg.model_copy(
        update={
            "valuation_date": month_end(close.period).date(),
            "inputs": cfg.inputs.model_copy(update={"replace": replacements}),
        }
    )
    settings = cfg.model_dump(mode="json", by_alias=True, exclude_unset=True)
    access = {name: can_write(path) for name, (path, _) in close.paths.items()}
    if close.spec.read_only and any(access.values()):
        raise JobError("Require_Read_Only refused a writable delivery.")
    sources = _audit(cfg, close.template, close.folder, governance)
    if sources["run_file"].sha256 != original:
        raise Changed
    for name, (path, _) in close.paths.items():
        table = close.spec.feeds[name].table
        if table in sources and sources[table].sha256 != hashes[name]:
            raise Changed
        sources[table] = Source(path=str(path), sha256=hashes[name], role="table")
    with TemporaryDirectory(dir=close.folder, suffix=".partial") as temp:
        partial = Path(temp)
        try:
            entries = copy_inputs(
                partial,
                target.name,
                close.template,
                cfg,
                sources,
                (Path(cfg.root_folder or Path.cwd()).resolve(),),
                settings=settings,
            )
        except JobError:
            raise Changed from None
        run = partial / RUN_FILE
        copied = _audit(load_run_config(run), run, close.folder, governance)
        if any(not Path(src.path).resolve().is_relative_to(partial) for src in copied.values()):
            raise JobError("The frozen run still refers to an external input.")
        if any(
            observe(name, close.period, path, control) != Facts(name, close.period, hashes[name])
            for name, (path, control) in close.paths.items()
        ):
            raise Changed
        deliveries = {pair[0] for pair in close.paths.values()}
        if any(
            digest(Path(src.path)) != src.sha256
            for src in sources.values()
            if Path(src.path) not in deliveries
        ):
            raise Changed
        index = Index(
            inputs=entries,
            run_sha256=digest(run),
            feeds=hashes,
            account_can_write=access,
            governance=governance,
        )
        write_atomic(partial / "index.json", index)
        for file in partial.rglob("*"):
            if file.is_file():
                file.chmod(0o444)
        write_atomic(_delivery_record(target), Deliveries(feeds=hashes))
        partial.rename(target)
        return index


def _bind(records: Path, number: int, version: Path) -> Binding:
    path = records / f"binding-{number:03d}.json"
    create_exclusive(
        path, Binding(job_id=new_job_id(), snapshot_sha256=digest(version / "index.json"))
    )
    record = read(path, Binding)
    assert record
    return record


def _changes(records: Path) -> list[Path]:
    return sorted(records.glob("change-*.json"), key=lambda p: int(p.stem.split("-")[1]))


def _change(records: Path) -> Change | None:
    """The restatement in force: the last one accepted before the version was frozen."""
    paths = _changes(records)
    if not paths or (records / f"withdrawn-{len(paths):03d}.json").exists():
        return None
    return read(paths[-1], Change)


def _pending(
    records: Path, index: Index | None, hashes: dict[str, str], state: str
) -> Change | None:
    change = _change(records)
    if not change or not index:
        return change
    if hashes == index.feeds or (state == "restated" and hashes != change.new):
        create_exclusive(records / f"withdrawn-{len(_changes(records)):03d}.json", change)
        if hashes == index.feeds:
            return None
    return change


def _publish(job: Job, records: Path, binding: Binding, status: PeriodStatus) -> None:
    change = _change(records)
    result = service.result(job.id, store=job.store)
    assert status.version
    version = records.parent.parent / status.version
    index = _pinned(version, binding.snapshot_sha256)
    # File keys in the manifest are relative to the frozen run, not the template.
    expected = {
        (f"file:{item.file}" if item.role == "file" else name): (item.role, item.sha256)
        for name, item in index.inputs.items()
    }
    expected["run_file"] = ("run_file", index.run_sha256)
    payload = (result.folder / "manifest.json").read_bytes()
    manifest = result.manifest
    if (
        Manifest.model_validate_json(payload) != manifest
        or manifest.job_id != binding.job_id
        or manifest.state != "succeeded"
        or len(expected) != len(index.inputs) + 1
        or {name: (item.role, item.sha256) for name, item in manifest.inputs.items()} != expected
        or check_results(result.folder, manifest)
    ):
        raise JobError("Cannot verify the job inputs or results.")
    publication = Publication(
        **binding.model_dump(),
        version=status.version,
        manifest_sha256=hashlib.sha256(payload).hexdigest(),
        results={
            file.file: file.sha256
            for entry in result.manifest.results
            for file in (entry.csv, entry.parquet)
        },
        supersedes=status.published_version,
        reason=change.reason if change else None,
    )
    create_exclusive(records / "publication.json", publication)


_FAILED = "Review the job before requesting a retry."


def _execute(close: Close, status: PeriodStatus, index: Index, action: str) -> PeriodStatus | Work:
    assert status.version
    version = close.folder / status.version
    records = close.folder / "records" / status.version
    number = len(list(records.glob("binding-*.json")))
    binding = read(records / f"binding-{number:03d}.json", Binding)
    job = Job(close.store, binding.job_id) if binding else None
    if job:
        status = replace(status, job_id=job.id)
    if (binding and digest(version / "index.json") != binding.snapshot_sha256) or not intact(
        version, index
    ):
        return replace(
            status, state="invalid", message="The frozen inputs have changed or are missing."
        )
    if status.version == status.published_version:
        return replace(status, state="published")
    if job and job.file_path.exists():
        state = job.status().state
        if state == "running":
            return replace(status, state="running")
        if state in ("failed", "cancelled"):
            if action != "retry":
                return replace(status, state="failed", message=_FAILED)
            binding = None
        elif state == "interrupted":
            status = replace(status, state="interrupted")
    if action == "status":
        return status
    if not binding:
        binding = _bind(records, number + 1, version)
        job = Job(close.store, binding.job_id)
        status = replace(status, job_id=job.id)
    assert job
    if not job.file_path.exists():
        job = service.create_job(
            version / RUN_FILE,
            store=close.store,
            job_id=job.id,
            governance=index.governance,
            frozen_sha256=binding.snapshot_sha256,
        )
    if Path(job.file().run_file) != version / RUN_FILE:
        raise JobError("The bound job belongs to another run.")
    return Work(status, job, records, binding)


def _work(close: Close, item: Work, progress: service.Progress) -> PeriodStatus:
    status = item.status
    try:
        outcome = service.work(item.job, progress)
    except JobError:
        if item.job.status().state != "running":
            raise
        return replace(status, state="running")  # another process claimed the attempt
    if outcome.state != "succeeded":
        return replace(status, state="failed", message=_FAILED)
    with locked(close.folder.parent / ".lock"):
        assert status.version
        current = _published(close.folder)
        if current and int(current[1:]) >= int(status.version[1:]):
            current = None
        _publish(item.job, item.records, item.binding, replace(status, published_version=current))
        latest = _versions(close.folder)[-1]
        index = read(latest / "index.json", Index)
        feeds = _inspect(close, index)
        pending = close.folder / "records" / f"v{int(latest.name[1:]) + 1:03d}"
        _pending(pending, index, {f.name: f.sha256 for f in feeds if f.sha256}, _state(feeds))
        return replace(
            status, state="published", feeds=feeds, published_version=_published(close.folder)
        )


def _with_changed_file(status: PeriodStatus) -> PeriodStatus:
    """Report a changed delivery once the frozen version it does not affect has settled."""
    if status.state not in ("frozen", "published", "failed") or not any(
        feed.state == "restated" for feed in status.feeds
    ):
        return status
    message = "The job on the earlier file failed." if status.state == "failed" else ""
    return replace(status, state="restated", message=message)


def verify_frozen(version: Path, sha256: str) -> None:
    """Check the pinned index and every copy even on a manual job resume."""
    _pinned(version, sha256)


def _pinned(version: Path, sha256: str) -> Index:
    path = version / "index.json"
    if path.is_file():
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() == sha256:
            index = Index.model_validate_json(payload)
            if intact(version, index):
                return index
    raise JobError("The frozen inputs have changed or are missing.")


def intact(version: Path, index: Index) -> bool:
    try:
        return digest(version / RUN_FILE) == index.run_sha256 and all(
            digest(version / item.file) == item.sha256 for item in index.inputs.values()
        )
    except OSError:
        return False


def _refusal(close: Close, error: Exception) -> str:
    """Report recognized validation reasons without echoing paths or row values."""
    text = str(error)
    if isinstance(error, JobError) and text in {
        "Require_Read_Only refused a writable delivery.",
        "The frozen run still refers to an external input.",
    }:
        return text
    subject = next(
        (
            feed.table
            for feed in close.spec.feeds.values()
            if re.fullmatch(r"[A-Za-z0-9_-]+", feed.table) and text.startswith(feed.table + ":")
        ),
        "the input set",
    )
    reasons = (
        "missing required columns",
        "missing columns",
        "duplicate keys",
        "probability must be between 0 and 1",
        "numbers must be finite",
        "cannot read",
        "must be nonnegative",
        "requires the full runoff",
    )
    for reason in reasons:
        if reason in text.lower():
            return f"The input check refused {subject} ({reason})."
    return f"The input check refused {subject}. Check the template and deliveries."


def _versions(folder: Path) -> list[Path]:
    return sorted(
        (p for p in folder.glob("v*") if p.is_dir() and p.name[1:].isdigit()),
        key=lambda p: int(p.name[1:]),
    )


class InvalidPublication(JobError):
    pass


def _published(folder: Path) -> str | None:
    for version in reversed(_versions(folder)):
        records = folder / "records" / version.name
        try:
            publication = read(records / "publication.json", Publication)
            if publication is None:
                continue
            number = len(list(records.glob("binding-*.json")))
            binding = read(records / f"binding-{number:03d}.json", Binding)
            if (
                binding is None
                or publication.version != version.name
                or publication.job_id != binding.job_id
                or publication.snapshot_sha256 != binding.snapshot_sha256
            ):
                raise JobError("Publication does not match the frozen job.")
        except (JobError, OSError, UnicodeError):
            raise InvalidPublication(
                f"Cannot verify records/{version.name}/publication.json. "
                "Restore the publication record from a verified backup before advancing."
            ) from None
        return version.name
    return None


def current_publication(folder: Path) -> Publication | None:
    """The publication in force for a month's folder; InvalidPublication when it cannot be
    tied to the job it names."""
    version = _published(folder)
    return read(folder / "records" / version / "publication.json", Publication) if version else None


def _period(
    close: Close,
    action: str,
    reason: str | None,
    governance: Governance | None,
) -> PeriodStatus | Work:
    folder = close.folder
    versions = _versions(folder)
    for archived in versions[:-1]:
        if not read(archived / "index.json", Index):
            raise JobError("The archived index is missing.")
    current = versions[-1] if versions else None
    index = read(current / "index.json", Index) if current else None
    if current and not index:
        raise JobError("The frozen index is missing.")
    published = _published(folder)
    feeds = _inspect(close, index)
    state = _state(feeds)
    status = PeriodStatus(
        close.period, state, feeds, current.name if current else None, published_version=published
    )
    number = int(current.name[1:]) + 1 if current else 1
    target = folder / f"v{number:03d}"
    pending = folder / "records" / target.name
    hashes = {f.name: f.sha256 for f in feeds if f.sha256}
    change = _pending(pending, index, hashes, state)
    if action == "restate":
        if not index or state != "restated" or not reason:
            raise JobError("Restatement requires a complete changed delivery and a reason.")
        decision = Change(old=index.feeds, new=hashes, reason=reason)
        if change != decision:
            path = pending / f"change-{len(_changes(pending)) + 1:03d}.json"
            if not create_exclusive(path, decision):
                raise JobError("Another restatement was recorded at the same time.")
        change = decision
    if index and not change:
        return _execute(close, replace(status, state="frozen"), index, action)
    if action == "retry":
        raise JobError(
            "A restatement is pending. Advance the period instead."
            if change
            else "There is no frozen job to retry."
        )
    if state not in ("ready", "restated"):
        return status
    if change and (not index or index.feeds != change.old or hashes != change.new):
        return replace(
            status,
            state="restated",
            message="The delivery differs from the accepted restatement. Restate it again.",
        )
    status = replace(status, state="ready")
    refusal_path = pending / "refusal.json"
    if action != "advance":
        refusal = read(refusal_path, Refusal)
        if refusal and refusal.feeds == hashes:
            return replace(status, state="invalid", message=refusal.message)
        return status
    try:
        index = _freeze(close, target, hashes, governance)
    except Exception as exc:
        changed = {
            name
            for name, (path, control) in close.paths.items()
            if observe(name, close.period, path, control) != Facts(name, close.period, hashes[name])
        }
        if not changed and not isinstance(exc, Changed):
            message = _refusal(close, exc)
            write_atomic(refusal_path, Refusal(feeds=hashes, message=message))
            return replace(status, state="invalid", message=message)
        partial = tuple(
            assess(
                close.spec.feeds[f.name],
                Facts(f.name, f.period, f.sha256, True),
                History(arrived_late=f.arrived_late),
                close.at,
            )
            if not changed or f.name in changed
            else f
            for f in feeds
        )
        return replace(status, state="blocked", feeds=partial)
    return _execute(close, replace(status, state="frozen", version=target.name), index, action)


def _report(
    schedule: str | Path,
    store: str | Path,
    at: datetime | None,
    period: str | None,
    action: str,
    reason: str | None = None,
    governance: Governance | None = None,
    progress: service.Progress = None,
) -> ScheduleStatus:
    path = Path(schedule).resolve()
    spec = _load(path)
    wall = local_time(at or now(), spec.zone)
    root = store_folder(store)
    closes = [
        Close(
            spec,
            (path.parent / spec.run_file).resolve(),
            root,
            m,
            wall,
            _paths(path.parent, spec, m, root),
        )
        for m in _months(spec, wall, period)
    ]
    results = []
    for close in closes:
        try:
            # Take the schedule lock before any job lock. Project outside both.
            with locked(close.folder.parent / ".lock"):
                item = _period(close, action, reason, governance)
            status = _work(close, item, progress) if isinstance(item, Work) else item
            results.append(status if action == "retry" else _with_changed_file(status))
        except InvalidPublication as exc:
            results.append(PeriodStatus(close.period, "invalid", message=str(exc)))
        except Exception as exc:
            if action in ("retry", "restate") and isinstance(exc, JobError):
                raise
            results.append(
                PeriodStatus(
                    close.period, "invalid", message="Cannot verify the period records or inputs."
                )
            )
    return ScheduleStatus(spec.name, tuple(results))


def schedule_status(
    schedule: str | Path,
    *,
    store: str | Path,
    at: datetime | None = None,
    period: str | None = None,
) -> ScheduleStatus:
    return _report(schedule, store, at, period, "status")


def period_status(
    schedule: str | Path, period: str, *, store: str | Path, at: datetime | None = None
) -> PeriodStatus:
    return schedule_status(schedule, store=store, at=at, period=period).periods[0]


def advance(
    schedule: str | Path,
    *,
    store: str | Path,
    at: datetime | None = None,
    period: str | None = None,
    governance: Governance | None = None,
    progress: service.Progress = None,
) -> ScheduleStatus:
    return _report(schedule, store, at, period, "advance", governance=governance, progress=progress)


def restate(
    schedule: str | Path, period: str, *, store: str | Path, reason: str, at: datetime | None = None
) -> PeriodStatus:
    if not re.fullmatch(r"[\w ,.'()-]+", reason.strip()) or ".." in reason or "@" in reason:
        raise JobError("Use a short plain reason without paths or personal details.")
    return _report(schedule, store, at, period, "restate", reason.strip()).periods[0]


def retry(
    schedule: str | Path,
    period: str,
    *,
    store: str | Path,
    at: datetime | None = None,
    progress: service.Progress = None,
) -> PeriodStatus:
    return _report(schedule, store, at, period, "retry", progress=progress).periods[0]
