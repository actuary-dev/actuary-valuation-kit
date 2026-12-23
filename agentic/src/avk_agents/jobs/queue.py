"""The job queue: one SQLite file at `Settings.jobs_db` (plan sections 6.1 and 12).

A job is one request (a run, a cohort rerun, a shock ladder or an analysis of change) and holds
one or more runs, each identified by its content-addressed run id (P6). The job id is derived
from the job's spec hash and attempt number, so submitting the same spec again returns the
same job while it is waiting, running or completed (idempotent); only after a job failed, was
cancelled or timed out does the same spec start a new attempt. A run that is already in the run
store is never executed again, whichever job asks for it.

The worker and its child processes write to the same file; WAL mode and a busy timeout let
them interleave. Every state change is one statement.

With `AVK_AGENTS_DATABASE_URL` set, `open_queue` returns `jobs.queue_postgres.PostgresJobQueue`
instead: the same class with a Postgres connection, so job ids, idempotency and the state
machine are this code. It overrides only how a connection opens, how a write transaction
begins (`_BEGIN`), how a spec is serialised while its job is created (`_lock_spec`) and how the
next job is claimed (`_CLAIM_LOCK`: `FOR UPDATE SKIP LOCKED`). Plan section 12.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from avk_agents.jobs.decisions import SCHEMA as DECISION_SCHEMA
from avk_agents.jobs.decisions import DecisionUse, record_uses
from avk_agents.schemas.engine import CostEstimate
from avk_agents.schemas.plan import ApprovalRecord
from avk_agents.schemas.provenance import sha256_hex

if TYPE_CHECKING:
    from avk_agents.config import Settings

ACTIVE = ("queued", "awaiting_approval", "validating", "compiling", "projecting", "ingesting")
RUNNING = ("validating", "compiling", "projecting", "ingesting")
TERMINAL = ("completed", "failed", "cancelled", "timed_out")

SCHEMA = (
    """
CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    spec_sha256 TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    state TEXT NOT NULL,
    stage TEXT,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    purpose TEXT NOT NULL,
    request_json TEXT NOT NULL,
    estimate_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    error TEXT,
    notes TEXT NOT NULL DEFAULT '[]',
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    UNIQUE (spec_sha256, attempt)
);
CREATE TABLE IF NOT EXISTS job_runs (
    job_id TEXT NOT NULL,
    position INTEGER NOT NULL,
    run_id TEXT NOT NULL,
    role TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    state TEXT NOT NULL,
    engine_job_id TEXT,
    stage TEXT,
    lock_acquired_at REAL,
    started_at REAL,
    finished_at REAL,
    seconds REAL,
    error TEXT,
    quarantine TEXT,
    PRIMARY KEY (job_id, position)
);
CREATE INDEX IF NOT EXISTS job_runs_run ON job_runs (run_id);
CREATE TABLE IF NOT EXISTS requests (
    request_sha256 TEXT NOT NULL,
    tool TEXT NOT NULL,
    spec_sha256 TEXT NOT NULL,
    user_id TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (request_sha256, spec_sha256, user_id)
);
CREATE TABLE IF NOT EXISTS approval_records (
    approval_id TEXT PRIMARY KEY,
    spec_sha256 TEXT NOT NULL,
    request_sha256 TEXT,
    requester TEXT NOT NULL,
    expires_at REAL,
    record_json TEXT NOT NULL
);
"""
    + DECISION_SCHEMA
)


@dataclass(frozen=True)
class RunRow:
    job_id: str
    position: int
    run_id: str
    role: str  # e.g. "run", "official_opening", "chain", "ladder_base"
    spec: dict[str, Any]
    state: str
    engine_job_id: str | None
    stage: str | None
    lock_acquired_at: float | None
    started_at: float | None
    finished_at: float | None
    seconds: float | None
    error: str | None
    quarantine: str | None


@dataclass(frozen=True)
class JobRow:
    job_id: str
    kind: str
    spec_sha256: str
    attempt: int
    state: str
    stage: str | None
    user_id: str
    role: str
    purpose: str
    request: dict[str, Any]
    estimate: CostEstimate
    created_at: float
    started_at: float | None
    finished_at: float | None
    error: str | None
    notes: tuple[str, ...]
    cancel_requested: bool

    def elapsed(self, now: float | None = None) -> float:
        if self.started_at is None:
            return 0.0
        end = self.finished_at if self.finished_at is not None else (now or time.time())
        return max(end - self.started_at, 0.0)


@dataclass(frozen=True)
class NewRun:
    run_id: str
    role: str
    spec: dict[str, Any]


@dataclass(frozen=True)
class StoredApproval:
    """An approval decision as logged: the record (never its token) and what it bound."""

    approval_id: str
    spec_sha256: str  # the job spec hash the token binds
    request_sha256: str | None  # the request digest the approver named (interfaces.md 5.2)
    requester: str
    expires_at: float | None
    record: ApprovalRecord


def job_id_for(spec_sha256: str, attempt: int) -> str:
    return "job_" + sha256_hex(f"{spec_sha256}#{attempt}".encode())[:16]


class _Row(Protocol):
    def __getitem__(self, key: str, /) -> Any: ...


class _Cursor(Protocol):
    @property
    def rowcount(self) -> int: ...
    def fetchone(self) -> Any: ...
    def fetchall(self) -> list[Any]: ...


class Connection(Protocol):
    """What the queue needs of a connection: `sqlite3.Connection` or the Postgres adapter."""

    def execute(self, sql: str, parameters: Sequence[Any] = ..., /) -> _Cursor: ...
    def executemany(self, sql: str, parameters: Sequence[Sequence[Any]], /) -> Any: ...


class JobQueue:
    """The SQLite queue; `PostgresJobQueue` subclasses it with a Postgres connection."""

    _BEGIN = "BEGIN IMMEDIATE"  # SQLite: take the write lock at once (one writer at a time)
    _CLAIM_LOCK = ""  # Postgres: " FOR UPDATE SKIP LOCKED"

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._sqlite() as connection:
            connection.executescript(SCHEMA)

    def _lock_spec(self, connection: Connection, spec_sha256: str) -> None:
        """Serialise creations of one spec; `BEGIN IMMEDIATE` already does it on SQLite."""
        del connection, spec_sha256

    @contextmanager
    def _connect(self) -> Iterator[Connection]:
        with self._sqlite() as connection:
            yield connection

    @contextmanager
    def _sqlite(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=60.0, isolation_level=None)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA busy_timeout=60000")
            connection.row_factory = sqlite3.Row
            yield connection
        finally:
            connection.close()

    # Jobs ----------------------------------------------------------------------------------

    def _job(self, row: _Row) -> JobRow:
        return JobRow(
            job_id=row["job_id"],
            kind=row["kind"],
            spec_sha256=row["spec_sha256"],
            attempt=row["attempt"],
            state=row["state"],
            stage=row["stage"],
            user_id=row["user_id"],
            role=row["role"],
            purpose=row["purpose"],
            request=json.loads(row["request_json"]),
            estimate=CostEstimate.model_validate_json(row["estimate_json"]),
            created_at=row["created_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            error=row["error"],
            notes=tuple(json.loads(row["notes"])),
            cancel_requested=bool(row["cancel_requested"]),
        )

    def get(self, job_id: str) -> JobRow | None:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM jobs WHERE job_id = ?", [job_id]).fetchone()
        return self._job(row) if row is not None else None

    def latest_for_spec(self, spec_sha256: str) -> JobRow | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM jobs WHERE spec_sha256 = ? ORDER BY attempt DESC LIMIT 1",
                [spec_sha256],
            ).fetchone()
        return self._job(row) if row is not None else None

    def list_jobs(self, *, limit: int = 50, user_id: str | None = None) -> list[JobRow]:
        """Newest first; for a user, the jobs they own and the jobs their submissions joined."""
        sql = "SELECT * FROM jobs"
        params: list[Any] = []
        if user_id is not None:
            sql += (
                " WHERE user_id = ?"
                " OR spec_sha256 IN (SELECT spec_sha256 FROM requests WHERE user_id = ?)"
            )
            params += [user_id, user_id]
        sql += " ORDER BY created_at DESC, job_id LIMIT ?"
        params.append(limit)
        with self._connect() as connection:
            return [self._job(r) for r in connection.execute(sql, params).fetchall()]

    def active_count(self, user_id: str) -> int:
        marks = ",".join("?" for _ in ACTIVE)
        with self._connect() as connection:
            row = connection.execute(
                f"SELECT COUNT(*) AS active FROM jobs WHERE user_id = ? AND state IN ({marks}) "
                "AND state != 'awaiting_approval'",
                [user_id, *ACTIVE],
            ).fetchone()
        return int(row["active"])

    def create(
        self,
        *,
        kind: str,
        spec_sha256: str,
        state: str,
        user_id: str,
        role: str,
        purpose: str,
        request: dict[str, Any],
        estimate: CostEstimate,
        runs: Sequence[NewRun],
        notes: Sequence[str] = (),
    ) -> tuple[JobRow, bool]:
        """Create the job for a spec, or return the live one: (job, created)."""
        with self._connect() as connection:
            connection.execute(self._BEGIN)
            try:
                self._lock_spec(connection, spec_sha256)
                row = connection.execute(
                    "SELECT * FROM jobs WHERE spec_sha256 = ? ORDER BY attempt DESC LIMIT 1",
                    [spec_sha256],
                ).fetchone()
                if row is not None and row["state"] not in ("failed", "cancelled", "timed_out"):
                    connection.execute("COMMIT")
                    return self._job(row), False
                attempt = 1 if row is None else row["attempt"] + 1
                job_id = job_id_for(spec_sha256, attempt)
                connection.execute(
                    "INSERT INTO jobs (job_id, kind, spec_sha256, attempt, state, user_id, role,"
                    " purpose, request_json, estimate_json, created_at, notes)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        job_id,
                        kind,
                        spec_sha256,
                        attempt,
                        state,
                        user_id,
                        role,
                        purpose,
                        json.dumps(request, sort_keys=True),
                        estimate.model_dump_json(),
                        time.time(),
                        json.dumps(list(notes)),
                    ],
                )
                connection.executemany(
                    "INSERT INTO job_runs (job_id, position, run_id, role, spec_json, state)"
                    " VALUES (?, ?, ?, ?, ?, 'pending')",
                    [
                        [job_id, i, run.run_id, run.role, json.dumps(run.spec, sort_keys=True)]
                        for i, run in enumerate(runs)
                    ],
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        job = self.get(job_id)
        assert job is not None
        return job, True

    def release(self, job_id: str, *, uses: Sequence[DecisionUse] = ()) -> bool:
        """awaiting_approval -> queued (a valid approval arrived); True if it moved."""
        with self._connect() as connection:
            connection.execute(self._BEGIN)
            try:
                cursor = connection.execute(
                    "UPDATE jobs SET state = 'queued'"
                    " WHERE job_id = ? AND state = 'awaiting_approval'",
                    [job_id],
                )
                moved = cursor.rowcount == 1
                if moved and uses:
                    record_uses(connection, job_id, uses)
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        return moved

    def reject(self, job_id: str, error: str) -> None:
        """Reject a job only while it still awaits a decision."""
        with self._connect() as connection:
            connection.execute(
                "UPDATE jobs SET state = 'cancelled', stage = 'rejected', error = ?,"
                " finished_at = ? WHERE job_id = ? AND state = 'awaiting_approval'",
                [error, time.time(), job_id],
            )

    def claim_next(self) -> JobRow | None:
        """The oldest queued job, moved to `validating`; None when nothing is queued."""
        with self._connect() as connection:
            connection.execute(self._BEGIN)
            try:
                row = connection.execute(
                    "SELECT job_id FROM jobs WHERE state = 'queued' AND cancel_requested = 0"
                    " ORDER BY created_at, job_id LIMIT 1" + self._CLAIM_LOCK
                ).fetchone()
                if row is None:
                    connection.execute("COMMIT")
                    return None
                connection.execute(
                    "UPDATE jobs SET state = 'validating', started_at = ? WHERE job_id = ?",
                    [time.time(), row["job_id"]],
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
        return self.get(row["job_id"])

    def set_state(
        self,
        job_id: str,
        state: str,
        *,
        stage: str | None = None,
        error: str | None = None,
    ) -> None:
        finished = time.time() if state in TERMINAL else None
        with self._connect() as connection:
            connection.execute(
                "UPDATE jobs SET state = ?, stage = COALESCE(?, stage), error = COALESCE(?, error),"
                " finished_at = COALESCE(?, finished_at) WHERE job_id = ?",
                [state, stage, error, finished, job_id],
            )

    def add_note(self, job_id: str, note: str) -> None:
        job = self.get(job_id)
        if job is None or note in job.notes:
            return
        with self._connect() as connection:
            connection.execute(
                "UPDATE jobs SET notes = ? WHERE job_id = ?",
                [json.dumps([*job.notes, note]), job_id],
            )

    def request_cancel(self, job_id: str) -> JobRow | None:
        """Flag a job for cancellation; a job no worker has claimed is cancelled at once."""
        with self._connect() as connection:
            connection.execute("UPDATE jobs SET cancel_requested = 1 WHERE job_id = ?", [job_id])
            connection.execute(
                "UPDATE jobs SET state = 'cancelled', finished_at = ?, stage = 'cancelled'"
                " WHERE job_id = ? AND state IN ('queued', 'awaiting_approval')",
                [time.time(), job_id],
            )
            connection.execute(
                "UPDATE job_runs SET state = 'cancelled' WHERE job_id = ? AND state = 'pending'"
                " AND (SELECT state FROM jobs WHERE job_id = ?) = 'cancelled'",
                [job_id, job_id],
            )
        return self.get(job_id)

    def cancel_requested(self, job_id: str) -> bool:
        job = self.get(job_id)
        return job is not None and job.cancel_requested

    # Runs ----------------------------------------------------------------------------------

    def _run(self, row: _Row) -> RunRow:
        return RunRow(
            job_id=row["job_id"],
            position=row["position"],
            run_id=row["run_id"],
            role=row["role"],
            spec=json.loads(row["spec_json"]),
            state=row["state"],
            engine_job_id=row["engine_job_id"],
            stage=row["stage"],
            lock_acquired_at=row["lock_acquired_at"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            seconds=row["seconds"],
            error=row["error"],
            quarantine=row["quarantine"],
        )

    def runs(self, job_id: str) -> list[RunRow]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM job_runs WHERE job_id = ? ORDER BY position", [job_id]
            ).fetchall()
        return [self._run(r) for r in rows]

    def run(self, job_id: str, position: int) -> RunRow:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT * FROM job_runs WHERE job_id = ? AND position = ?", [job_id, position]
            ).fetchone()
        if row is None:
            raise KeyError(f"{job_id} has no run {position}")
        return self._run(row)

    def update_run(self, job_id: str, position: int, **fields: Any) -> None:
        allowed = {
            "state",
            "engine_job_id",
            "stage",
            "lock_acquired_at",
            "started_at",
            "finished_at",
            "seconds",
            "error",
            "quarantine",
        }
        if not fields or set(fields) - allowed:
            raise ValueError(f"cannot update {sorted(set(fields) - allowed)}")
        assignments = ", ".join(f"{name} = ?" for name in fields)
        with self._connect() as connection:
            connection.execute(
                f"UPDATE job_runs SET {assignments} WHERE job_id = ? AND position = ?",
                [*fields.values(), job_id, position],
            )

    def completed_observations(self) -> list[tuple[str, dict[str, Any], float]]:
        """(run_id, spec, seconds) of every executed, completed run: estimator refits."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT run_id, spec_json, seconds FROM job_runs"
                " WHERE state = 'completed' AND seconds IS NOT NULL ORDER BY run_id"
            ).fetchall()
        return [(r["run_id"], json.loads(r["spec_json"]), float(r["seconds"])) for r in rows]

    # Requests and approvals ----------------------------------------------------------------

    def record_request(
        self, request_sha256: str, tool: str, spec_sha256: str, user_id: str
    ) -> None:
        """Remember that `user_id` submitted this request and that it resolved to this job spec."""
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO requests VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT (request_sha256, spec_sha256, user_id)"
                " DO UPDATE SET created_at = excluded.created_at",
                [request_sha256, tool, spec_sha256, user_id, time.time()],
            )

    def submitted(self, spec_sha256: str, user_id: str) -> bool:
        """Whether `user_id` submitted a request that resolved to this job spec."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM requests WHERE spec_sha256 = ? AND user_id = ? LIMIT 1",
                [spec_sha256, user_id],
            ).fetchone()
        return row is not None

    def resolve_request(self, request_sha256: str) -> tuple[str, tuple[str, ...]] | None:
        """(job spec hash, submitters) of the request's latest resolution; None if unknown."""
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT spec_sha256, user_id FROM requests WHERE request_sha256 = ?"
                " ORDER BY created_at DESC, user_id",
                [request_sha256],
            ).fetchall()
        if not rows:
            return None
        spec = rows[0]["spec_sha256"]
        return spec, tuple(dict.fromkeys(r["user_id"] for r in rows if r["spec_sha256"] == spec))

    def request_for_spec(
        self, spec_sha256: str, user_id: str, request_sha256: str | None = None
    ) -> tuple[str, str] | None:
        """The submit tool and digest of a request made by this requester for this job."""
        sql = "SELECT tool, request_sha256 FROM requests WHERE spec_sha256 = ? AND user_id = ?"
        params = [spec_sha256, user_id]
        if request_sha256 is not None:
            sql += " AND request_sha256 = ?"
            params.append(request_sha256)
        with self._connect() as connection:
            row = connection.execute(
                sql + " ORDER BY created_at DESC, request_sha256 LIMIT 1", params
            ).fetchone()
        return (row["tool"], row["request_sha256"]) if row is not None else None

    def record_approval(self, approval: StoredApproval) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO approval_records VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                [
                    approval.approval_id,
                    approval.spec_sha256,
                    approval.request_sha256,
                    approval.requester,
                    approval.expires_at,
                    approval.record.model_copy(update={"approval_token": None}).model_dump_json(),
                ],
            )

    def approvals(self, spec_sha256: str) -> list[StoredApproval]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT * FROM approval_records WHERE spec_sha256 = ? ORDER BY approval_id",
                [spec_sha256],
            ).fetchall()
        return [
            StoredApproval(
                approval_id=r["approval_id"],
                spec_sha256=r["spec_sha256"],
                request_sha256=r["request_sha256"],
                requester=r["requester"],
                expires_at=r["expires_at"],
                record=ApprovalRecord.model_validate_json(r["record_json"]),
            )
            for r in rows
        ]


def open_queue(settings: Settings) -> JobQueue:
    """The workspace's queue: Postgres when `Settings.database_url` is set, else `jobs_db`."""
    if settings.database_url:
        from avk_agents.jobs.queue_postgres import PostgresJobQueue

        return PostgresJobQueue(settings.database_url)
    return JobQueue(settings.jobs_db)
