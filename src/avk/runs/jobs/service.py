"""Submit, run, follow, cancel, read, verify and replay jobs.

An attempt runs the ordinary `run` with its output folder replaced by the attempt's staging
folder, while a typed Parquet copy is made of every table. Cancellation is cooperative: the
worker checks for a request before every table, after every batch and at every run stage.
A successful attempt verifies its inventory and builds its manifest, checks once more for a
request, and then races any canceller to create the job's single outcome; only the winner's
results are published, by renaming its staging folder to the job's `result` folder.
"""

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import polars as pl

from avk.outputs.names import with_column_names
from avk.outputs.typed import TypedResults, typed_results
from avk.runs.config import load_run_config
from avk.runs.jobs import manifest as manifests
from avk.runs.jobs.records import (
    AttemptOutcome,
    Governance,
    JobFile,
    Manifest,
    Outcome,
    ResultEntry,
    Source,
    Sources,
    TerminalState,
)
from avk.runs.jobs.snapshot import check_snapshot, read_snapshot, write_snapshot
from avk.runs.jobs.store import (
    DEFAULT_STALE_AFTER,
    Attempt,
    Heartbeat,
    Job,
    JobError,
    JobStatus,
    create_exclusive,
    job_ids,
    locked,
    new_job_id,
    now,
    read,
    store_folder,
    write_atomic,
)
from avk.runs.jobs.tables import JobTable, _batches, _job_table
from avk.runtime.progress import ACTIVE, error_text

Progress = Callable[[dict[str, Any]], None] | None


class JobCancelled(BaseException):
    """Raised inside a run at a checkpoint. A BaseException, like KeyboardInterrupt, so no
    run code can mistake it for a failure it should handle."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason  # "cancelled" or "superseded"


@dataclass(frozen=True)
class JobResult:
    """The published, typed results of a succeeded job."""

    job_id: str
    folder: Path
    manifest: Manifest

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(entry.name for entry in self.manifest.results)

    def entry(self, name: str) -> ResultEntry:
        for entry in self.manifest.results:
            if entry.name == name:
                return entry
        raise JobError(f"Job {self.job_id} has no result named {name!r}")

    def table(self, name: str) -> pl.DataFrame:
        """One result table as typed by the run, under the current column names."""
        return with_column_names(pl.read_parquet(self.folder / self.entry(name).parquet.file))

    def csv(self, name: str) -> Path:
        return self.folder / self.entry(name).csv.file

    def tables(self) -> tuple[JobTable, ...]:
        """Describe each published table using its manifest entry."""
        return tuple(
            _job_table(self.folder, entry, self.manifest.run.run_type)
            for entry in self.manifest.results
        )

    def open_table(
        self, name: str, *, columns: Sequence[str] | None = None, batch_rows: int = 65536
    ) -> Iterator[pl.DataFrame]:
        """Stream bounded batches of the requested Parquet columns."""
        table = _job_table(self.folder, self.entry(name), self.manifest.run.run_type)
        return _batches(table, columns, batch_rows)


@dataclass(frozen=True)
class JobVerification:
    job_id: str
    problems: tuple[str, ...]

    @property
    def ok(self) -> bool:
        return not self.problems


@dataclass(frozen=True)
class JobReplay:
    original_job_id: str
    status: JobStatus
    differences: tuple[str, ...] = field(default=())

    @property
    def identical(self) -> bool:
        return self.status.state == "succeeded" and not self.differences


def _job(job_id: str, store: str | Path | None) -> Job:
    job = Job(store_folder(store), job_id)
    job.file()
    return job


def publish(job: Job) -> Path | None:
    """Complete the publication of a succeeded job (idempotent; any reader may finish it)."""
    outcome = job.outcome()
    if outcome is None or outcome.state != "succeeded" or outcome.attempt_id is None:
        return None
    if job.result.is_dir():
        return job.result
    staging = job.attempt(outcome.attempt_id).staging
    for attempt in range(40):
        try:
            os.rename(staging, job.result)
            job.log(f"attempt {outcome.attempt_id} result published")
            return job.result
        except OSError:
            if job.result.is_dir():
                return job.result
            if not staging.exists():
                if job.result.is_dir():  # another reader moved it between the two checks
                    return job.result
                raise JobError(
                    f"Job {job.id}: the results of attempt {outcome.attempt_id} are missing"
                ) from None
            time.sleep(0.05 * min(attempt + 1, 10))  # a scanner may hold a new file briefly
    raise JobError(f"Job {job.id}: the results of attempt {outcome.attempt_id} cannot be moved")


def status(job_id: str, *, store: str | Path | None = None) -> JobStatus:
    job = _job(job_id, store)
    publish(job)
    return job.status()


def list_jobs(*, store: str | Path | None = None) -> list[JobStatus]:
    folder = store_folder(store)
    return [Job(folder, job_id).status() for job_id in job_ids(folder)]


def _scrubber(job: Job, record: JobFile, attempt: Attempt | None) -> manifests.Scrubber:
    scrub = manifests.Scrubber()
    if attempt is not None:
        scrub.add(attempt.staging, "<attempt>")
        scrub.add(attempt.folder, "<attempt>")
    scrub.add(job.folder, "<job>")
    scrub.add(job.store, "<store>")
    scrub.add(record.run_file, "<run file>")
    scrub.add(Path(record.run_file).parent, "<run folder>")
    if record.root:
        scrub.add(record.root, "<root>")
    if record.snapshot:
        scrub.add(record.snapshot, "<snapshot>")
    for path, name in record.input_names.items():
        scrub.add(path, f"<input:{name}>")
    return scrub


def _config(run_file: Path) -> Any:
    try:
        return load_run_config(run_file)
    except Exception:  # the attempt reports the original failure
        return None


def _manifest(
    job: Job,
    record: JobFile,
    attempt: Attempt | None,
    state: TerminalState,
    *,
    started: Any = None,
    sources: Mapping[str, Source] | None = None,
    results: list[ResultEntry] | None = None,
    error: str | None = None,
    config: Any = None,
) -> Manifest:
    run_record = manifests.read_record(attempt.staging) if attempt is not None else {}
    run_file = Path(record.run_file)
    if config is None:
        config = _config(run_file)
    if sources is None:
        names = manifests.input_names(config, run_file, run_file.parent, record.input_names)
        sources = manifests.logical_inputs(run_record.get("inputs", {}), names, run_file.parent)
    return manifests.build(
        job_id=job.id,
        attempt_id=attempt.id if attempt is not None else None,
        state=state,
        replay_of=record.replay_of,
        config=config,
        record=run_record,
        sources=sources,
        results=results or [],
        submitted_at=record.submitted_at,
        started_at=started,
        finished_at=now(),
        error=error,
        governance=record.governance,
    )


def _end(
    job: Job, attempt: Attempt, state: TerminalState, manifest: Manifest, error: str | None
) -> JobStatus:
    """Race for the job's single outcome; record this attempt's own end either way."""
    outcome = Outcome(
        state=state,
        attempt_id=attempt.id,
        finished_at=manifest.finished_at,
        error=error,
        manifest=manifest,
    )
    won = create_exclusive(job.outcome_path, outcome)
    create_exclusive(
        attempt.outcome_path,
        AttemptOutcome(
            state=state if won else "superseded",
            finished_at=now(),
            error=error if won else None,
        ),
    )
    if won:
        job.log(f"attempt {attempt.id} {state}" + (f": {error}" if error else ""))
        if state == "succeeded":
            publish(job)
    else:
        final = job.outcome()
        ended = final.state if final else "ended"
        job.log(f"attempt {attempt.id} superseded: the job had already {ended}")
    return job.status()


def _run_attempt(
    job: Job,
    record: JobFile,
    attempt: Attempt,
    progress: Progress,
    verified: dict[Path, tuple[str, int, int]] | None = None,
) -> JobStatus:
    from avk.runs.check import complete_runoff
    from avk.runs.jobs.shards import combining
    from avk.runs.registry import run

    started = now()
    run_file = Path(record.run_file)
    scrub = _scrubber(job, record, attempt)

    def emit(event: dict[str, Any]) -> None:
        if callable(progress):
            progress({"job_id": job.id, "attempt_id": attempt.id, **event})

    def checkpoint() -> None:
        if job.outcome_path.exists() or attempt.abandoned_path.exists():
            raise JobCancelled("superseded")
        if job.cancel_path.exists():
            raise JobCancelled("cancelled")

    def observer(state: dict[str, Any]) -> None:
        emit({"event": "stage", **state})
        if state.get("stage") not in ("completed", "failed"):
            checkpoint()

    def labels(name: str) -> dict[str, Any]:
        audit = ACTIVE.get()
        settings = audit.record.get("settings", {}) if audit is not None else {}
        scenarios = audit.record.get("cases", []) if audit is not None else []
        products = list(settings.get("Products_to_run") or ())
        product, scenario = manifests.scenario_of(name, products, scenarios)
        # No job or attempt ID: equal results stay byte-equal across jobs and replays.
        return {
            "run_type": settings.get("Run_Type"),
            "product": product,
            "scenario": scenario,
        }

    typed = TypedResults(
        attempt.staging,
        labels=labels,
        checkpoint=checkpoint,
        written=lambda table: emit({"event": "table", "table": table.name}),
    )
    emit({"event": "claimed"})
    try:
        with Heartbeat(attempt.heartbeat_path, min(5.0, record.stale_after / 4)):
            checkpoint()
            if not run_file.is_file():
                raise JobError("input run_file is missing")
            if manifests.digest(run_file) != record.run_file_sha256:
                raise JobError("input run_file has changed since the job was submitted")
            # A split job's attempt combines its shards instead of projecting. A governed
            # job refuses a projection that stops before a policy's runoff ends.
            governed = record.governance is not None and record.governance.mode == "governed"
            with (
                typed_results(typed),
                combining(job, verified, checkpoint=checkpoint) as shards,
                complete_runoff(governed),
            ):
                result = run(run_file, root=record.root, output=attempt.staging, progress=observer)
                combined = shards.summary() if shards is not None else None
            checkpoint()
            config = load_run_config(run_file)
            run_record = manifests.read_record(attempt.staging)
            names = manifests.input_names(config, run_file, run_file.parent, record.input_names)
            sources = manifests.logical_inputs(run_record.get("inputs", {}), names, run_file.parent)
            for name, source in sources.items():
                scrub.add(source.path, f"<input:{name}>")
            results = manifests.inventory(
                attempt.staging,
                result.files,
                typed,
                config.products_to_run,
                run_record.get("cases", []),
            )
            write_atomic(attempt.sources_path, Sources(inputs=dict(sources)))
            manifest = _manifest(
                job,
                record,
                attempt,
                "succeeded",
                started=started,
                sources=sources,
                results=results,
                config=config,
            )
            if combined is not None:
                manifest = manifest.model_copy(update={"shards": combined})
            write_atomic(attempt.staging / "manifest.json", manifest)
            if record.snapshot:
                roots = (Path(record.root),) if record.root else ()
                write_snapshot(
                    Path(record.snapshot), job.id, run_file, config, sources, manifest, roots
                )
                job.log(f"attempt {attempt.id} input snapshot ready")
            checkpoint()
            return _end(job, attempt, "succeeded", manifest, None)
    except JobCancelled as stop:
        if stop.reason == "superseded":
            create_exclusive(
                attempt.outcome_path, AttemptOutcome(state="superseded", finished_at=now())
            )
            job.log(f"attempt {attempt.id} superseded")
            return job.status()
        manifest = _manifest(job, record, attempt, "cancelled", started=started)
        return _end(job, attempt, "cancelled", manifest, None)
    except KeyboardInterrupt:
        error = "interrupted"
        _end(job, attempt, "cancelled", _manifest(job, record, attempt, "cancelled"), error)
        raise
    except Exception as exc:
        config = _config(run_file)
        for key, (name, _role) in manifests.input_names(
            config, run_file, run_file.parent, record.input_names
        ).items():
            scrub.add(key, f"<input:{name}>" if name != "run_file" else "<run file>")
        error = scrub(error_text(exc))
        manifest = _manifest(
            job, record, attempt, "failed", started=started, error=error, config=config
        )
        return _end(job, attempt, "failed", manifest, error)


def _commit_cancel(job: Job, record: JobFile) -> None:
    manifest = _manifest(job, record, None, "cancelled")
    outcome = Outcome(state="cancelled", finished_at=manifest.finished_at, manifest=manifest)
    if create_exclusive(job.outcome_path, outcome):
        job.log("job cancelled before an attempt ran")


def work(job: Job, progress: Progress = None) -> JobStatus:
    """Run the job's next attempt, after marking a dead attempt abandoned."""
    from avk.runs.jobs.queue import _entry_path, _folder

    record = job.file()
    with ExitStack() as lease:
        with locked(_folder(job.store) / ".lock"):
            if _entry_path(job).exists():
                return _queued_resume_status(job)
            claimed = _claim(job, record, lease)
        if isinstance(claimed, JobStatus):
            return claimed
        attempt, verified = claimed
        return _run_attempt(job, record, attempt, progress, verified)


def _claim(
    job: Job, record: JobFile, lease: ExitStack, *, reservation: int | None = None
) -> JobStatus | tuple[Attempt, dict[Path, tuple[str, int, int]] | None]:
    while True:
        publish(job)
        current = job.status()
        if current.terminal:
            return current
        latest = current.attempts[-1] if current.attempts else None
        if latest is not None and latest.state == "running":
            raise JobError(
                f"Job {job.id} is already running in attempt {latest.attempt_id} "
                f"(process {latest.pid})"
            )
        if latest is not None and latest.state == "abandoned":
            dead = job.attempt(latest.attempt_id)
            if dead.claim_path.exists() and job.mark_abandoned(
                dead, latest.detail or "abandoned", os.getpid()
            ):
                job.log(f"attempt {dead.id} abandoned: {latest.detail}")
        if job.cancel_requested():
            _commit_cancel(job, record)
            continue
        from avk.runs.jobs.shards import ready

        verified = ready(job)  # a split job waits, queued, until its shards can be combined
        if record.frozen_sha256:
            from avk.runs.jobs.schedule import verify_frozen

            verify_frozen(Path(record.run_file).parent, record.frozen_sha256)
        attempt = job.claim_next(
            os.getpid(), after=len(current.attempts), queue_reservation=reservation, lease=lease
        )
        if attempt is None:
            continue  # another worker claimed it; the next pass reports that
        job.log(f"attempt {attempt.id} claimed by process {os.getpid()}")
        return attempt, verified


def _command(job: Job) -> list[str]:
    return [
        sys.executable,
        "-c",
        "from avk.cli import main; raise SystemExit(main())",
        "job",
        "resume",
        job.id,
        "--store",
        str(job.store),
    ]


def _spawn_options() -> dict[str, Any]:
    options: dict[str, Any] = {}
    if sys.platform == "win32":
        # A hidden console of its own, which every program the job starts then shares. Without any
        # console, Windows would open a terminal window for each of them.
        options["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    return options


def _spawn(job: Job) -> None:
    with (job.folder / "worker.log").open("ab") as log:
        subprocess.Popen(
            _command(job),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            close_fds=True,
            **_spawn_options(),
        )


def create_job(
    config: str | Path,
    *,
    store: str | Path | None = None,
    root: str | Path | None = None,
    snapshot: str | Path | None = None,
    job_id: str | None = None,
    frozen_sha256: str | None = None,
    stale_after: float | None = None,
    replay_of: str | None = None,
    input_names: Mapping[str, str] | None = None,
    governance: Governance | None = None,
) -> Job:
    run_file = Path(config).resolve()
    if not run_file.is_file():
        raise JobError(f"Run file {run_file.name} does not exist")
    folder = store_folder(store)
    (folder / "jobs").mkdir(parents=True, exist_ok=True)
    sha256 = manifests.digest(run_file)
    while True:
        job = Job(folder, job_id or new_job_id())
        suffix = f".{new_job_id()}" if job_id else ""
        partial = folder / "jobs" / f".{job.id}{suffix}.partial"
        partial.mkdir(parents=True, exist_ok=False)
        record = JobFile(
            job_id=job.id,
            submitted_at=now(),
            engine_version=manifests.engine().version,
            run_file=str(run_file),
            run_file_sha256=sha256,
            frozen_sha256=frozen_sha256,
            root=str(Path(root).resolve()) if root is not None else None,
            snapshot=str(Path(snapshot).resolve()) if snapshot is not None else None,
            replay_of=replay_of,
            input_names=dict(input_names or {}),
            stale_after=stale_after if stale_after is not None else DEFAULT_STALE_AFTER,
            governance=governance,
        )
        write_atomic(partial / "job.json", record)
        try:
            os.rename(partial, job.folder)
            break
        except OSError:
            if job_id is not None or not job.folder.exists():
                raise
            # An ID collision: try another.
    job.log("job submitted")
    return job


def submit(
    config: str | Path,
    *,
    store: str | Path | None = None,
    root: str | Path | None = None,
    snapshot: str | Path | None = None,
    detach: bool = False,
    progress: Progress = None,
    stale_after: float | None = None,
    replay_of: str | None = None,
    input_names: Mapping[str, str] | None = None,
    governance: Governance | None = None,
) -> JobStatus:
    job = create_job(
        config,
        store=store,
        root=root,
        snapshot=snapshot,
        stale_after=stale_after,
        replay_of=replay_of,
        input_names=input_names,
        governance=governance,
    )
    if detach:
        _spawn(job)
        return job.status()
    return work(job, progress)


def _queued_resume_status(job: Job) -> JobStatus:
    current = job.status()
    if current.terminal:
        publish(job)
        return current
    raise JobError("Use a queue worker to start this job.")


def resume(
    job_id: str,
    *,
    store: str | Path | None = None,
    progress: Progress = None,
    detach: bool = False,
) -> JobStatus:
    """Run the next attempt here, or in a background process with `detach`."""
    job = _job(job_id, store)
    reservation = os.environ.get("AVK_QUEUE_RESERVATION")
    if reservation:
        from avk.runs.jobs.queue import _resume_reserved

        return _resume_reserved(job, reservation, progress)
    if detach:
        from avk.runs.jobs.queue import _entry_path, _folder

        with locked(_folder(job.store) / ".lock"):
            if _entry_path(job).exists():
                return _queued_resume_status(job)
            publish(job)
            current = job.status()
            if not current.terminal and current.state != "running":
                _spawn(job)
            return job.status()
    return work(job, progress)


def cancel(job_id: str, *, store: str | Path | None = None, wait: float = 0.0) -> JobStatus:
    """Request cancellation; a job with no running attempt is cancelled at once."""
    job = _job(job_id, store)
    current = status(job_id, store=store)
    if current.terminal:
        return current
    if job.request_cancel(os.getpid()):
        job.log("cancel requested")
    if job.status().state != "running":
        _commit_cancel(job, job.file())
    deadline = time.monotonic() + max(wait, 0.0)
    while True:
        current = status(job_id, store=store)
        if current.terminal or time.monotonic() >= deadline:
            return current
        time.sleep(0.1)


def wait(
    job_id: str, *, store: str | Path | None = None, timeout: float | None = None
) -> JobStatus:
    """Follow a job until it reaches a terminal state (or the timeout passes)."""
    deadline = None if timeout is None else time.monotonic() + timeout
    while True:
        current = status(job_id, store=store)
        if current.terminal or current.state == "interrupted":
            return current
        if deadline is not None and time.monotonic() >= deadline:
            return current
        time.sleep(0.2)


def manifest(job_id: str, *, store: str | Path | None = None) -> Manifest:
    job = _job(job_id, store)
    outcome = job.outcome()
    if outcome is None:
        raise JobError(f"Job {job_id} has not finished ({job.status().state})")
    return outcome.manifest


def result(job_id: str, *, store: str | Path | None = None) -> JobResult:
    job = _job(job_id, store)
    outcome = job.outcome()
    if outcome is None:
        raise JobError(f"Job {job_id} has no result yet ({job.status().state})")
    if outcome.state != "succeeded":
        detail = f": {outcome.error}" if outcome.error else ""
        raise JobError(f"Job {job_id} {outcome.state}{detail}")
    folder = publish(job)
    assert folder is not None
    return JobResult(job_id, folder, outcome.manifest)


def verify(job_id: str, *, store: str | Path | None = None) -> JobVerification:
    """Check the published results and the inputs the job read."""
    job = _job(job_id, store)
    published = result(job_id, store=store)
    problems = manifests.check_results(published.folder, published.manifest)
    attempt = job.attempt(published.manifest.attempt_id or "")
    sources = read(attempt.sources_path, Sources)
    if sources is None:
        problems.append(f"the input record of attempt {attempt.id} is missing")
    else:
        problems += manifests.check_inputs(sources.inputs, job_id)
    return JobVerification(job_id, tuple(problems))


def replay(
    snapshot: str | Path,
    *,
    store: str | Path | None = None,
    progress: Progress = None,
) -> JobReplay:
    """Run a snapshot again as a new job and compare it with the original manifest."""
    folder = Path(snapshot).resolve()
    index = read_snapshot(folder)
    problems = check_snapshot(folder, index)
    if problems:
        raise JobError(f"Cannot replay job {index.job_id}: " + "; ".join(problems))
    aliases = {str(folder / entry.file): name for name, entry in index.inputs.items()}
    replayed = submit(
        folder / index.run_file,
        store=store,
        root=folder,
        progress=progress,
        replay_of=index.job_id,
        input_names=aliases,
    )
    if replayed.state != "succeeded":
        return JobReplay(index.job_id, replayed, (f"the replay {replayed.state}",))
    new = manifest(replayed.job_id, store=store)
    return JobReplay(index.job_id, replayed, tuple(differences(index.manifest, new)))


def differences(original: Manifest, other: Manifest) -> list[str]:
    """What differs between two manifests' inputs and results (by digest)."""
    found = []
    for name in sorted(set(original.inputs) | set(other.inputs)):
        left, right = original.inputs.get(name), other.inputs.get(name)
        if (left and left.role == "run_file") or (right and right.role == "run_file"):
            continue
        if left is None or right is None:
            found.append(f"input {name} is only in the {'replay' if left is None else 'original'}")
        elif left.sha256 != right.sha256:
            found.append(f"input {name} differs")
    if original.products != other.products:
        found.append("product kernel identities differ")
    before = {entry.name: entry for entry in original.results}
    after = {entry.name: entry for entry in other.results}
    for name in sorted(set(before) | set(after)):
        if name not in before or name not in after:
            side = "replay" if name not in before else "original"
            found.append(f"result {name} is only in the {side}")
        elif before[name].csv.sha256 != after[name].csv.sha256:
            found.append(f"result {name} differs")
    return found
