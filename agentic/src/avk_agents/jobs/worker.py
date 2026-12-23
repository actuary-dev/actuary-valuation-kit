"""Engine workers: execute queued jobs one run at a time (plan sections 6.1 and 12, G-8 to G-10).

**Why the engine's job API, in a child process.** `avk.api.submit_job` runs a run file as a job
in a job store (`Settings.engine_jobs`) and supports per-job cancellation: `cancel_job` records
a request that the running attempt checks before every table, after every batch and at every
run stage, and only a succeeded attempt is published (renamed to the job's `result` folder), so
partial output never appears as a result. The worker uses that API rather than wrapping
`avk.api.run` itself. Cancellation is cooperative, though: it cannot interrupt a kernel
compile or one long batch, and G-8 needs a hard bound. Each run therefore executes in its own
child process (`python -m avk_agents.jobs.worker run-one`), which holds the machine-wide engine
lock (`jobs.lock`) around `submit_job`. Cancel and timeout first request the engine's
cooperative cancel and wait `cancel_grace_seconds`; a child still alive is then terminated,
and the engine job (whose attempt is now dead) is cancelled so it reaches a terminal state.

**Quarantine.** A cancelled or timed-out run's attempt folders (the engine store's documented
`jobs/<engine job>/attempts/<attempt>/staging`, its partial output) are moved to
`<home>/quarantine/<job>/<run>/`. They are never ingested: ingestion reads only the published
result of a succeeded engine job (`avk.api.job_result`).

**Timeouts (G-8).** The clock for a run starts when its child holds the engine lock, so waiting
for another session's run does not count. A job's soft budget is its estimate x 2 (a note is
recorded); its hard timeout is estimate x 3 + 600 s, summed over its runs.

**Run files on other replicas (WP22).** With object storage the run file a job was validated
with is also in the bucket (`catalog.run_specs`). A worker that does not hold it fetches it
there by run id, checked against the digest the job was queued with, and fetches the derived
artefacts it reads, before the run starts.

**Warm kernels (G-10).** Before each run the worker re-checks `warmup.refusal`, because a job
validated in the evening may start in business hours, and logs the kernel cache state the run
starts on (`warmup.log_kernel_cache`): a miss is a cold compile (plan section 11, M2).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from avk.api import cancel_job as engine_cancel
from avk.api import job_result as engine_result
from avk.api import job_status as engine_status
from avk.api import submit_job as engine_submit

from avk_agents.catalog.artefacts import ArtefactStore
from avk_agents.catalog.duckdb_catalog import Catalog
from avk_agents.catalog.engine_build import EngineBuild
from avk_agents.catalog.run_specs import RunSpecError, RunSpecStore, ensure_inputs
from avk_agents.catalog.run_store import RunStore, file_sha256
from avk_agents.config import Settings
from avk_agents.governance.pseudonymise import pseudonymise
from avk_agents.jobs import warmup
from avk_agents.jobs.decisions import DecisionBook
from avk_agents.jobs.ingest import ingest_engine_result
from avk_agents.jobs.limits import Limits, timeouts
from avk_agents.jobs.lock import engine_lock
from avk_agents.jobs.queue import JobQueue, JobRow, RunRow, open_queue

STAGE_STATES = (
    ("compil", "compiling"),
    ("project", "projecting"),
    ("writ", "projecting"),
    ("valid", "validating"),
    ("prepar", "validating"),
    ("check", "validating"),
)


def state_for_stage(stage: str | None) -> str | None:
    if not stage:
        return None
    lowered = stage.lower()
    for marker, state in STAGE_STATES:
        if marker in lowered:
            return state
    return None


def quarantine(
    settings: Settings, engine_job_id: str | None, job_id: str, run_id: str
) -> str | None:
    """Move a stopped run's partial output out of the engine store; return where it went."""
    if engine_job_id is None:
        return None
    attempts = settings.engine_jobs / "jobs" / engine_job_id / "attempts"
    if not attempts.is_dir():
        return None
    target_root = settings.home / "quarantine" / job_id / run_id
    moved = False
    for attempt in sorted(p for p in attempts.iterdir() if p.is_dir()):
        staging = attempt / "staging"
        if not staging.exists():
            continue
        target = target_root / attempt.name
        target.parent.mkdir(parents=True, exist_ok=True)
        for tries in range(20):
            try:
                os.replace(staging, target)
                moved = True
                break
            except OSError:
                # A file the killed process held may take a moment to be released (Windows).
                if tries == 19:
                    shutil.copytree(staging, target, dirs_exist_ok=True)
                    shutil.rmtree(staging, ignore_errors=True)
                    moved = True
                time.sleep(0.25)
    (target_root).mkdir(parents=True, exist_ok=True)
    (target_root / "QUARANTINED.txt").write_text(
        f"Partial output of run {run_id} (engine job {engine_job_id}), stopped before it "
        "completed. Never ingested.\n",
        encoding="utf-8",
    )
    return str(target_root) if moved or target_root.exists() else None


class EngineWorker:
    """Executes queued jobs from one queue, one run at a time."""

    def __init__(
        self,
        settings: Settings,
        *,
        queue: JobQueue,
        store: RunStore,
        catalog: Catalog,
        engine: EngineBuild,
        limits: Limits | None = None,
        poll_seconds: float = 0.25,
        cancel_grace_seconds: float = 10.0,
        child_command: Callable[[str, int], list[str]] | None = None,
        specs: RunSpecStore | None = None,
        artefacts: ArtefactStore | None = None,
    ) -> None:
        self.settings = settings
        self.specs = specs  # WP22: run files stored in the bucket, fetched when not held here
        self.artefacts = artefacts
        self.queue = queue
        self.decisions = DecisionBook(queue, settings)
        self.store = store
        self.catalog = catalog
        self.engine = engine
        self.limits = limits or Limits.from_settings(settings)
        self.poll_seconds = poll_seconds
        self.cancel_grace_seconds = cancel_grace_seconds
        self.child_command = child_command or self._default_command
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # Driving ---------------------------------------------------------------------------------

    def run_pending(self, max_jobs: int | None = None) -> int:
        """Execute queued jobs until none is left (or `max_jobs`); return how many ran."""
        done = 0
        while max_jobs is None or done < max_jobs:
            job = self.queue.claim_next()
            if job is None:
                break
            self.run_job(job)
            done += 1
        return done

    def start(self, interval: float = 1.0) -> None:
        """Run in a daemon thread until `stop` (the stdio server's default worker)."""
        if self._thread is not None:
            return

        def loop() -> None:
            while not self._stop.is_set():
                try:
                    if self.run_pending(max_jobs=1) == 0:
                        self._stop.wait(interval)
                except Exception:  # keep serving; the job row records its own failure
                    self._stop.wait(interval)

        self._thread = threading.Thread(target=loop, name="avk-engine-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    # One job ---------------------------------------------------------------------------------

    def run_job(self, job: JobRow) -> str:
        limits = self.limits.for_role(job.role)
        soft, hard = timeouts(job.estimate, limits)
        used = 0.0
        for row in self.queue.runs(job.job_id):
            if row.state == "completed":
                continue
            if self.queue.cancel_requested(job.job_id):
                return self._finish(job, "cancelled", "cancelled before the run started")
            if (refusal := self.decisions.dispatch_refusal(job, row.run_id)) is not None:
                self.queue.update_run(job.job_id, row.position, state="cancelled", error=refusal)
                return self._finish(job, "cancelled", refusal)
            if self.store.exists(row.run_id):
                self.queue.update_run(
                    job.job_id, row.position, state="completed", stage="deduplicated"
                )
                continue
            refusal = warmup.refusal(
                self.settings,
                [row.spec["product"]],
                allow_cold_compile=limits.allow_cold_compile,
            )
            if refusal is not None:
                self.queue.update_run(job.job_id, row.position, state="failed", error=refusal)
                return self._finish(job, "failed", refusal)
            warmup.log_kernel_cache(
                self.settings,
                job_id=job.job_id,
                position=row.position,
                run_id=row.run_id,
                product=str(row.spec["product"]),
            )
            outcome, seconds = self._run_one(job, row, used, soft, hard)
            used += seconds
            if outcome != "completed":
                current = self.queue.run(job.job_id, row.position)
                return self._finish(job, outcome, current.error)
        return self._finish(job, "completed", None)

    def _finish(self, job: JobRow, state: str, error: str | None) -> str:
        self.queue.set_state(job.job_id, state, stage=state, error=error)
        return state

    def _default_command(self, job_id: str, position: int) -> list[str]:
        command = [
            sys.executable,
            "-m",
            "avk_agents.jobs.worker",
            "run-one",
            "--home",
            str(self.settings.home),
            "--job",
            job_id,
            "--position",
            str(position),
        ]
        # The child takes its lock from the parent's settings, never from its own environment, so
        # a worker started without a lock (inside an outer lock) cannot wait on that lock.
        if self.settings.engine_lock is not None:
            command += ["--lock", str(self.settings.engine_lock)]
        else:
            command.append("--no-lock")
        return command

    def _run_one(
        self, job: JobRow, row: RunRow, used: float, soft: float, hard: float
    ) -> tuple[str, float]:
        """Execute one run in a child; return (outcome, seconds charged to the job)."""
        position = row.position
        config = Path(row.spec["config_path"])
        try:
            self._fetch_run_file(row)
        except (RunSpecError, OSError) as error:
            self.queue.update_run(
                job.job_id, position, state="failed", error=f"the run file is unavailable: {error}"
            )
            return "failed", 0.0
        if not config.is_file() or file_sha256(config) != row.spec["config_sha256"]:
            self.queue.update_run(
                job.job_id, position, state="failed", error="the run file changed since validation"
            )
            return "failed", 0.0
        logs = self.settings.home / "job-logs"
        logs.mkdir(parents=True, exist_ok=True)
        self.queue.update_run(job.job_id, position, state="starting", started_at=time.time())
        self.queue.set_state(job.job_id, "validating", stage=f"run {position + 1}: starting")
        stopped: str | None = None
        with (logs / f"{job.job_id}-{position}.log").open("ab") as log:
            child = subprocess.Popen(
                self.child_command(job.job_id, position),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                env=child_environment(self.settings),
            )
            noted = False
            while child.poll() is None:
                time.sleep(self.poll_seconds)
                current = self.queue.run(job.job_id, position)
                state = state_for_stage(current.stage)
                if state is not None:
                    self.queue.set_state(
                        job.job_id, state, stage=f"run {position + 1}: {current.stage}"
                    )
                if self.queue.cancel_requested(job.job_id):
                    stopped = "cancelled"
                    break
                if current.lock_acquired_at is not None:
                    spent = used + time.time() - current.lock_acquired_at
                    if spent > hard:
                        stopped = "timed_out"
                        break
                    if spent > soft and not noted:
                        self.queue.add_note(
                            job.job_id, f"G-8: the soft budget of {soft:.0f} s was exceeded"
                        )
                        noted = True
            if stopped is not None:
                self._stop_child(child, job.job_id, position)
        current = self.queue.run(job.job_id, position)
        started = current.lock_acquired_at or current.started_at or time.time()
        seconds = max(time.time() - started, 0.0)
        if stopped is not None:
            moved = quarantine(self.settings, current.engine_job_id, job.job_id, row.run_id)
            message = (
                "cancelled by request"
                if stopped == "cancelled"
                else f"G-8: hard timeout of {hard:.0f} s reached; the run was cancelled"
            )
            self.queue.update_run(
                job.job_id,
                position,
                state=stopped,
                finished_at=time.time(),
                seconds=seconds,
                error=message,
                quarantine=moved,
            )
            return stopped, seconds
        return self._complete(job, row, current, seconds, child.returncode), seconds

    def _fetch_run_file(self, row: RunRow) -> None:
        """Fetch a run file validated on another replica, and the artefacts it reads (WP22)."""
        if self.specs is None or self.specs.bucket is None:
            return
        config = Path(row.spec["config_path"])
        if config.is_file() or config.resolve() != self.specs.path(row.run_id):
            return  # held here, or outside this workspace's run-specs folder
        fetched = self.specs.fetch(row.run_id, row.spec["config_sha256"])
        if fetched is not None and self.artefacts is not None:
            ensure_inputs(fetched, self.artefacts)

    def _stop_child(self, child: subprocess.Popen[bytes], job_id: str, position: int) -> None:
        current = self.queue.run(job_id, position)
        if current.engine_job_id is not None:
            try:
                engine_cancel(
                    current.engine_job_id,
                    store=self.settings.engine_jobs,
                    wait=self.cancel_grace_seconds,
                )
            except Exception:  # the job may not be readable yet; termination follows
                pass
        try:
            child.wait(timeout=self.cancel_grace_seconds if current.engine_job_id else 0.1)
        except subprocess.TimeoutExpired:
            pass
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=10)
        engine_job = self.queue.run(job_id, position).engine_job_id
        if engine_job is not None:
            for _ in range(20):
                try:
                    status = engine_cancel(engine_job, store=self.settings.engine_jobs, wait=1.0)
                except Exception:
                    break
                if status.terminal:
                    break
                time.sleep(0.5)

    def _complete(
        self, job: JobRow, row: RunRow, current: RunRow, seconds: float, returncode: int | None
    ) -> str:
        position = row.position
        engine_job = current.engine_job_id
        if engine_job is None:
            if current.state == "cancelled":
                return "cancelled"
            error = current.error or f"the worker process ended ({returncode}) before the run"
            self.queue.update_run(job.job_id, position, state="failed", error=error)
            return "failed"
        status = engine_status(engine_job, store=self.settings.engine_jobs)
        if status.state != "succeeded":
            error = pseudonymise(status.error or f"engine job {status.state}", self.settings)
            self.queue.update_run(
                job.job_id,
                position,
                state="failed",
                finished_at=time.time(),
                seconds=seconds,
                error=error,
            )
            return "failed"
        self.queue.set_state(job.job_id, "ingesting", stage=f"run {position + 1}: ingesting")
        result = engine_result(engine_job, store=self.settings.engine_jobs)
        spec: dict[str, Any] = row.spec
        ref = ingest_engine_result(
            self.store,
            self.catalog,
            result=result.folder,
            run_id=row.run_id,
            spec_sha256=spec["spec_sha256"],
            config=Path(spec["config_path"]),
            engine=self.engine,
            run_type=spec["run_type"],
            product=spec["product"],
            valuation_date=spec["valuation_date"],
            purpose=f"{job.purpose} [{job.kind} {job.job_id}: {spec.get('label', row.role)}]",
            parent_run_ids=tuple(spec.get("parent_run_ids", ())),
            template_id=spec.get("template_id"),
            template_lineage=spec.get("template_lineage"),
            lineage={
                "standing": "research",
                "decision_ids": [decision_id for decision_id, _ in self.decisions.used(job.job_id)],
                "template_id": spec.get("template_id"),
                "job_id": job.job_id,
                "job_kind": job.kind,
                "role": row.role,
                "label": spec.get("label"),
                "engine_job_id": engine_job,
            },
        )
        warmup.record_warm(self.settings, ref.kernel_identities)
        self.queue.update_run(
            job.job_id,
            position,
            state="completed",
            stage="completed",
            finished_at=time.time(),
            seconds=seconds,
        )
        return "completed"


# Child process -------------------------------------------------------------------------------


def child_environment(settings: Settings) -> dict[str, str]:
    """The child's environment: this workspace, and this worker's queue (file or Postgres)."""
    env = {**os.environ, "AVK_AGENTS_HOME": str(settings.home)}
    if settings.database_url:
        env["AVK_AGENTS_DATABASE_URL"] = settings.database_url
    else:
        env.pop("AVK_AGENTS_DATABASE_URL", None)
    return env


def run_one(settings: Settings, job_id: str, position: int) -> int:
    """Run one queued run through the engine's job API under the engine lock."""
    queue = open_queue(settings)
    row = queue.run(job_id, position)
    config = Path(row.spec["config_path"])
    if file_sha256(config) != row.spec["config_sha256"]:
        queue.update_run(job_id, position, error="the run file changed since validation")
        return 3

    def progress(event: dict[str, Any]) -> None:
        kind = event.get("event")
        if kind == "claimed" and event.get("job_id"):
            queue.update_run(job_id, position, engine_job_id=str(event["job_id"]))
        elif kind == "stage" and event.get("stage"):
            queue.update_run(job_id, position, stage=str(event["stage"]))

    def acquired(waited: float) -> None:
        queue.update_run(
            job_id, position, state="running", stage="lock acquired", lock_acquired_at=time.time()
        )

    with engine_lock(settings.engine_lock, acquired=acquired):
        job = queue.get(job_id)
        if job is None:
            return 3
        if (refusal := DecisionBook(queue, settings).dispatch_refusal(job, row.run_id)) is not None:
            queue.update_run(job_id, position, state="cancelled", error=refusal)
            return 3
        status = engine_submit(config, store=settings.engine_jobs, progress=progress)
    queue.update_run(job_id, position, engine_job_id=status.job_id)
    return 0 if status.state == "succeeded" else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m avk_agents.jobs.worker")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("run-one", help="run one queued run (the worker's child process)")
    one.add_argument("--home", type=Path, required=True)
    one.add_argument("--job", required=True)
    one.add_argument("--position", type=int, required=True)
    warm = commands.add_parser("warm", help="compile the valuation kernels of products")
    warm.add_argument("--home", type=Path, required=True)
    warm.add_argument("products", nargs="+")
    for command in (one, warm):
        locking = command.add_mutually_exclusive_group()
        locking.add_argument("--lock", type=Path, help="the engine lock file to hold")
        locking.add_argument("--no-lock", action="store_true", help="hold no engine lock")
    args = parser.parse_args(argv)
    settings = Settings.from_env(home=args.home)
    if args.lock is not None:
        settings = replace(settings, engine_lock=args.lock)
    elif args.no_lock:
        settings = replace(settings, engine_lock=None)
    if args.command == "run-one":
        return run_one(settings, args.job, args.position)
    identities = warmup.warm_products(settings, args.products)
    for product, identity in sorted(identities.items()):
        print(f"{product} {identity}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
