"""The job store on disk: IDs, atomic records, claims, liveness and derived states.

Layout under the store folder::

    jobs/<job_id>/job.json           submission (private)
    jobs/<job_id>/job.log            job events, without paths or setting values
    jobs/<job_id>/cancel.json        cancellation request (optional)
    jobs/<job_id>/outcome.json       the single terminal outcome (created exclusively)
    jobs/<job_id>/result/            the published inventory of the successful attempt
    jobs/<job_id>/attempts/<a>/      claim.json, heartbeat, abandoned.json, outcome.json,
                                     sources.json, staging/ (the attempt's run output)

Every decision that must happen once is the exclusive creation of a complete file: the
content is written to a private temporary file and hard-linked into place, or renamed under
a lock where the volume has no hard links. A claim, an abandonment mark and both outcomes are
created that way, so of two racing parties exactly one wins and the other reads the winner's
record.
"""

import json
import os
import secrets
import socket
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from avk.runs.jobs.records import (
    Abandonment,
    AttemptOutcome,
    AttemptState,
    CancelRequest,
    Claim,
    JobFile,
    JobState,
    Outcome,
    ShardOutcome,
)
from avk.runtime.errors import AvkError

# A record being linked into place is complete; a missing record is retried for this long
# before it is reported, in case it is being replaced on a slow disk.
_READ_RETRIES = 5
DEFAULT_STALE_AFTER = 300.0
AUDIT_FILES = frozenset({"run_record.json", "run_status.json", "main.log", "error.log"})


class JobError(AvkError):
    """A job could not be submitted, followed or read, or did not succeed."""


def now() -> datetime:
    return datetime.now(UTC)


def new_job_id() -> str:
    return f"j{now():%Y%m%d-%H%M%S}-{secrets.token_hex(3)}"


def _dump(record: BaseModel) -> str:
    return json.dumps(record.model_dump(mode="json", by_alias=True), indent=2, sort_keys=True)


def _temporary(path: Path, text: str) -> Path:
    temporary = path.with_name(f".{path.name}.{secrets.token_hex(6)}.tmp")
    with temporary.open("w", encoding="utf-8") as stream:
        stream.write(text + "\n")
        stream.flush()
        os.fsync(stream.fileno())
    return temporary


def create_exclusive(path: Path, record: BaseModel) -> bool:
    """Create `path` holding `record` unless it exists; True if this call created it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = _temporary(path, _dump(record))
    try:
        try:
            os.link(temporary, path)
        except FileExistsError:
            return False
        except OSError:
            # No hard links on this volume: rename the complete file into place instead. A
            # POSIX rename replaces an existing file, so writers take turns.
            with locked(path.parent / ".create.lock"):
                try:
                    path.lstat()
                except FileNotFoundError:
                    temporary.replace(path)
                else:
                    return False
        return True
    finally:
        temporary.unlink(missing_ok=True)


def write_atomic(path: Path, record: BaseModel | dict[str, Any]) -> None:
    """Replace `path` atomically (readers see the old or the new content)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = (
        _dump(record)
        if isinstance(record, BaseModel)
        else json.dumps(record, indent=2, sort_keys=True)
    )
    temporary = _temporary(path, text)
    for attempt in range(_READ_RETRIES):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            # Windows refuses to replace a file another process is reading.
            if attempt == _READ_RETRIES - 1:
                temporary.unlink(missing_ok=True)
                raise
            time.sleep(0.05 * (attempt + 1))


def read[M: BaseModel](path: Path, model: type[M]) -> M | None:
    """The record at `path`, or None when it does not exist."""
    for attempt in range(_READ_RETRIES):
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
            continue
        try:
            return model.model_validate_json(text)
        except ValidationError as exc:
            if attempt == _READ_RETRIES - 1:
                raise JobError(
                    f"{path.parent.name}/{path.name}: not a valid {model.__name__} record "
                    f"({exc.error_count()} error(s))"
                ) from None
            time.sleep(0.05 * (attempt + 1))
    raise JobError(f"{path.parent.name}/{path.name}: cannot be read")


@contextmanager
def locked(path: Path, *, blocking: bool = True) -> Iterator[None]:
    """Hold an exclusive file lock until the handle closes."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        if sys.platform == "win32":
            import msvcrt

            stream.seek(0)
            while True:
                try:
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except PermissionError as exc:
                    if not blocking:
                        raise BlockingIOError from exc
                    time.sleep(0.05)
        else:
            import fcntl

            mode = fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB
            fcntl.flock(stream, mode)
        yield


def lease_held(path: Path) -> bool:
    if path.is_file():
        try:
            with locked(path, blocking=False):
                pass
        except BlockingIOError:
            return True
    return False


def pid_alive(pid: int) -> bool:
    """Whether a process with this ID exists on this host (without signalling it)."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied: it exists
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def host() -> str:
    return socket.gethostname()


class Heartbeat:
    """Touches the attempt's heartbeat file until stopped."""

    def __init__(self, path: Path, interval: float) -> None:
        self.path = path
        self.interval = interval
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._beat, name="avk-job-heartbeat", daemon=True)

    def __enter__(self) -> "Heartbeat":
        self.path.touch()
        self._thread.start()
        return self

    def _beat(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                os.utime(self.path)
            except OSError:
                pass  # a missed beat only ages the heartbeat

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join()


@dataclass(frozen=True)
class AttemptStatus:
    attempt_id: str
    state: AttemptState
    pid: int | None = None
    claimed_at: datetime | None = None
    finished_at: datetime | None = None
    heartbeat_age: float | None = None
    detail: str | None = None


@dataclass(frozen=True)
class JobStatus:
    job_id: str
    state: JobState
    attempts: tuple[AttemptStatus, ...]
    submitted_at: datetime
    finished_at: datetime | None = None
    cancel_requested: bool = False
    error: str | None = None
    result: Path | None = None  # the published result folder of a succeeded job

    @property
    def terminal(self) -> bool:
        return self.state in ("succeeded", "failed", "cancelled")

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "state": self.state,
            "submitted_at": self.submitted_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "cancel_requested": self.cancel_requested,
            "error": self.error,
            "attempts": [
                {
                    "attempt_id": a.attempt_id,
                    "state": a.state,
                    "pid": a.pid,
                    "heartbeat_age": a.heartbeat_age,
                    "finished_at": a.finished_at.isoformat() if a.finished_at else None,
                    "detail": a.detail,
                }
                for a in self.attempts
            ],
        }


class Attempt:
    def __init__(self, job: "Claimable", attempt_id: str) -> None:
        self.job = job
        self.id = attempt_id
        self.folder = job.folder / "attempts" / attempt_id
        self.claim_path = self.folder / "claim.json"
        self.heartbeat_path = self.folder / "heartbeat"
        self.lease_path = self.folder / ".queue-live"
        self.abandoned_path = self.folder / "abandoned.json"
        self.outcome_path = self.folder / "outcome.json"
        self.sources_path = self.folder / "sources.json"
        self.staging = self.folder / "staging"

    @property
    def number(self) -> int:
        return int(self.id[1:])

    def claim(self) -> Claim | None:
        return read(self.claim_path, Claim)

    def outcome(self) -> AttemptOutcome | None:
        return read(self.outcome_path, AttemptOutcome)

    def heartbeat_age(self) -> float | None:
        try:
            return max(0.0, time.time() - self.heartbeat_path.stat().st_mtime)
        except OSError:
            return None

    def dead_reason(self, claim: Claim, stale_after: float) -> str | None:
        """Why the claim holder is gone, or None while it may be running."""
        if claim.host == host():
            if lease_held(self.lease_path):
                return None
            if not pid_alive(claim.pid):
                return f"process {claim.pid} has ended"
        age = self.heartbeat_age()
        if age is None:
            age = (now() - claim.claimed_at).total_seconds()
        if age > stale_after:
            return f"no heartbeat for {age:.0f} s (limit {stale_after:g} s)"
        return None

    def status(self, outcome: Outcome | ShardOutcome | None, stale_after: float) -> AttemptStatus:
        """The attempt's state: the job (or shard) outcome naming it decides, then its own
        outcome, then an abandonment mark, then the liveness of its process."""
        claim = self.claim()
        pid = claim.pid if claim else None
        claimed = claim.claimed_at if claim else None
        age = self.heartbeat_age()
        if outcome is not None and outcome.attempt_id == self.id:
            return AttemptStatus(self.id, outcome.state, pid, claimed, outcome.finished_at, age)
        own = self.outcome()
        if own is not None:
            return AttemptStatus(self.id, own.state, pid, claimed, own.finished_at, age, own.error)
        mark = read(self.abandoned_path, Abandonment)
        if mark is not None:
            return AttemptStatus(self.id, "abandoned", pid, claimed, None, age, mark.reason)
        if claim is None:
            return AttemptStatus(self.id, "abandoned", None, None, None, age, "never claimed")
        reason = self.dead_reason(claim, stale_after)
        if reason is not None:
            return AttemptStatus(self.id, "abandoned", pid, claimed, None, age, reason)
        return AttemptStatus(self.id, "running", pid, claimed, None, age)


class Claimable:
    """A folder whose work runs in claimed, numbered attempts: a job, or one shard of it."""

    folder: Path
    job_id: str
    shard_id: str | None = None

    def attempts(self) -> list[Attempt]:
        """The claimed attempts, in order.

        A folder becomes an attempt when its claim is written. One still being claimed, or
        left by a worker that stopped before claiming (the next claim reuses its number), is
        not an attempt: listing it would report the job interrupted while it starts."""
        folder = self.folder / "attempts"
        if not folder.is_dir():
            return []
        found = [
            Attempt(self, p.name)
            for p in folder.iterdir()
            if p.is_dir() and p.name.startswith("a") and p.name[1:].isdigit()
        ]
        return sorted((a for a in found if a.claim_path.exists()), key=lambda a: a.number)

    def attempt(self, attempt_id: str) -> Attempt:
        return Attempt(self, attempt_id)

    def claim_next(
        self,
        pid: int,
        *,
        after: int | None = None,
        queue_reservation: int | None = None,
        lease: ExitStack | None = None,
    ) -> Attempt | None:
        """Claim the next attempt number, or None if another worker claimed it first.

        With `after`, claim exactly attempt `after + 1`, so a claim based on a stale view of
        the attempts fails instead of starting a further attempt."""
        attempts = [a for a in self.attempts() if a.claim_path.exists()]
        number = (attempts[-1].number if attempts else 0) + 1 if after is None else after + 1
        attempt = Attempt(self, f"a{number:03d}")
        attempt.folder.mkdir(parents=True, exist_ok=True)
        claim = Claim(
            job_id=self.job_id,
            shard_id=self.shard_id,
            attempt_id=attempt.id,
            pid=pid,
            host=host(),
            claimed_at=now(),
            token=secrets.token_hex(8),
            queue_reservation=queue_reservation,
        )
        with ExitStack() as pending:
            if lease is not None:
                # A visible claim must already be protected if the worker sleeps.
                try:
                    pending.enter_context(locked(attempt.lease_path, blocking=False))
                except BlockingIOError:
                    return None
            if not create_exclusive(attempt.claim_path, claim):
                return None
            if lease is not None:
                lease.enter_context(pending.pop_all())
        attempt.heartbeat_path.touch()
        return attempt

    def mark_abandoned(self, attempt: Attempt, reason: str, pid: int) -> bool:
        return create_exclusive(
            attempt.abandoned_path, Abandonment(detected_at=now(), reason=reason, by_pid=pid)
        )


class Job(Claimable):
    def __init__(self, store: Path, job_id: str) -> None:
        # Windows drops a dot or space at the end of a name, so two IDs would share a folder.
        if (
            not job_id
            or any(c in job_id for c in "/\\:")
            or job_id.startswith(".")
            or job_id.endswith((".", " "))
        ):
            raise JobError(f"Not a job ID: {job_id!r}")
        self.store = store
        self.id = job_id
        self.job_id = job_id
        self.folder = store / "jobs" / job_id
        self.file_path = self.folder / "job.json"
        self.log_path = self.folder / "job.log"
        self.cancel_path = self.folder / "cancel.json"
        self.outcome_path = self.folder / "outcome.json"
        self.result = self.folder / "result"

    def file(self) -> JobFile:
        record = read(self.file_path, JobFile)
        if record is None or record.job_id.casefold() != self.id.casefold():
            raise JobError(f"Job {self.id} does not exist in this store")
        return record

    def outcome(self) -> Outcome | None:
        return read(self.outcome_path, Outcome)

    def log(self, message: str) -> None:
        """Append one event line. Messages never carry paths or setting values."""
        with self.log_path.open("a", encoding="utf-8") as stream:
            stream.write(f"{now().isoformat()} {message}\n")

    def cancel_requested(self) -> bool:
        return self.cancel_path.exists()

    def status(self) -> JobStatus:
        record = self.file()
        outcome = self.outcome()
        attempts = tuple(a.status(outcome, record.stale_after) for a in self.attempts())
        cancel = self.cancel_requested()
        state: JobState
        if outcome is not None:
            state = outcome.state
        elif attempts and attempts[-1].state == "running":
            state = "running"
        elif attempts:
            state = "interrupted"
        else:
            state = "queued"
        return JobStatus(
            self.id,
            state,
            attempts,
            record.submitted_at,
            outcome.finished_at if outcome else None,
            cancel,
            outcome.error if outcome else None,
            self.result if outcome is not None and outcome.state == "succeeded" else None,
        )

    def request_cancel(self, pid: int) -> bool:
        """Record a cancellation request; False if one already exists."""
        return create_exclusive(self.cancel_path, CancelRequest(requested_at=now(), by_pid=pid))


def store_folder(store: str | Path | None) -> Path:
    """The job store: the argument, else `AVK_JOB_STORE`, else `./avk-jobs`."""
    chosen = store if store is not None else os.environ.get("AVK_JOB_STORE") or "avk-jobs"
    return Path(chosen).resolve()


def job_ids(store: Path) -> Iterator[str]:
    folder = store / "jobs"
    if folder.is_dir():
        for path in sorted(folder.iterdir()):
            if path.is_dir() and not path.name.startswith(".") and (path / "job.json").exists():
                yield path.name
