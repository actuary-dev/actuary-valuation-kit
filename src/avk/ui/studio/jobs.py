"""Background jobs: each runs `avk.ui.studio.worker` in its own process, one heavy job at a time.

Two lanes keep a quick input check or demo book from waiting behind a long run: `heavy`
(runs and audit workbooks) and `light` (checks and demo books). A job can be stopped while
queued or running; its folder keeps `job.json`, `log.txt`, `stage.json` and `result.json`.
"""

import os
import queue
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from avk.ui.studio.store import new_id, now, read_json, write_json

Finish = Callable[["Job", dict[str, Any]], None]
HEAVY = frozenset({"run", "replicate"})


@dataclass
class Job:
    id: str
    kind: str
    folder: str
    label: str
    status: str = "queued"  # queued, running, completed, failed, stopped
    stage: str = ""
    created: str = field(default_factory=now)
    started: str = ""
    finished: str = ""
    seconds: float = 0.0
    run_id: str = ""
    error: str = ""
    message: str = ""

    def public(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("folder")
        return data


class JobManager:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.jobs: dict[str, Job] = {}
        self.processes: dict[str, subprocess.Popen[bytes]] = {}
        self.callbacks: dict[str, Finish] = {}
        self.lock = threading.RLock()
        self.queues = {"heavy": queue.Queue[str](), "light": queue.Queue[str]()}
        for lane in self.queues:
            threading.Thread(target=self._loop, args=(lane,), daemon=True).start()

    def submit(
        self,
        kind: str,
        args: dict[str, Any],
        *,
        label: str,
        folder: Path | None = None,
        run_id: str = "",
        on_finish: Finish | None = None,
    ) -> Job:
        job_id = new_id()
        folder = folder or self.root / job_id
        folder.mkdir(parents=True, exist_ok=True)
        for stale in ("result.json", "stage.json", "log.txt"):
            (folder / stale).unlink(missing_ok=True)
        write_json(folder / "job.json", {"kind": kind, "args": args})
        job = Job(
            job_id,
            kind,
            str(folder),
            label,
            run_id=run_id,
        )
        with self.lock:
            self.jobs[job_id] = job
            if on_finish is not None:
                self.callbacks[job_id] = on_finish
        self.queues["heavy" if kind in HEAVY else "light"].put(job_id)
        return job

    def get(self, job_id: str) -> Job:
        with self.lock:
            job = self.jobs[job_id]
            if job.status == "running":
                job.seconds = round(time.time() - _epoch(job.started), 1)
                job.stage = self._stage(job) or job.stage
            return job

    def all(self) -> list[Job]:
        with self.lock:
            return [self.get(job_id) for job_id in list(self.jobs)]

    def log(self, job_id: str, lines: int = 200) -> str:
        path = Path(self.get(job_id).folder) / "log.txt"
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
        return "\n".join(text.splitlines()[-lines:])

    def stop(self, job_id: str) -> Job:
        with self.lock:
            job, process = self.jobs[job_id], self.processes.get(job_id)
            if job.status == "queued":
                job.status, job.finished = "stopped", now()
                job.message = "Stopped before it started"
                self._finish(job, {"ok": False, "error": "Stopped", "message": job.message})
            elif job.status == "running" and (process is None or process.poll() is None):
                # Said before the process ends, so that its lane does not report a failure. A
                # worker that is only starting has no process yet: the lane ends it.
                job.status, job.message = "stopped", "Stopped by the user"
        if process is not None:
            _end(process)
        return job

    def _finish(self, job: Job, result: dict[str, Any]) -> None:
        """Bookkeeping, under the lock, so no reader sees a finished job whose run or audit
        record is not yet updated."""
        callback = self.callbacks.pop(job.id, None)
        if callback is not None:
            try:
                callback(job, result)
            except Exception as exc:  # a callback failure must not stop the lane
                job.message = f"{job.message} (bookkeeping failed: {exc})".strip()

    def _stage(self, job: Job) -> str:
        """The stage the worker last reported. The server never opens a run's own output
        files while it runs: on Windows a reader can block AVK from replacing them."""
        state = read_json(Path(job.folder) / "stage.json", {}) or {}
        return str(state.get("stage") or "")

    def _loop(self, lane: str) -> None:
        while True:
            job_id = self.queues[lane].get()
            with self.lock:
                job = self.jobs[job_id]
                if job.status != "queued":
                    continue
                job.status, job.started, job.stage = "running", now(), "starting"
            folder = Path(job.folder)
            try:
                code = self._work(job, folder)
                result = read_json(folder / "result.json", None)
            except (OSError, ValueError) as error:  # its folder is gone, or the disk is full
                code = None
                result = {"ok": False, "error": type(error).__name__, "message": str(error)}
            with self.lock:
                self.processes.pop(job_id, None)
                job.finished = now()
                job.seconds = round(time.time() - _epoch(job.started), 1)
                if job.status == "stopped":
                    result = {"ok": False, "error": "Stopped", "message": job.message}
                elif result is None:
                    job.status = "failed"
                    job.error = "WorkerExit"
                    job.message = f"The worker ended with code {code} and no result"
                    result = {"ok": False, "error": job.error, "message": job.message}
                elif result.get("ok"):
                    job.status, job.stage = "completed", "completed"
                else:
                    job.status = "failed"
                    job.error = str(result.get("error", ""))
                    job.message = str(result.get("message", ""))
                self._finish(job, result)

    def _work(self, job: Job, folder: Path) -> int:
        """Run the worker process to its end; returns its exit code."""
        env = dict(os.environ)
        env.setdefault("PYTHONIOENCODING", "utf-8")
        with (folder / "log.txt").open("wb") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "avk.ui.studio.worker", str(folder)],
                stdout=log,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            with self.lock:
                self.processes[job.id] = process
                stopped = job.status == "stopped"
            if stopped:
                _end(process)
            return process.wait()


def _end(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()


def _epoch(stamp: str) -> float:
    from datetime import datetime

    try:
        return datetime.fromisoformat(stamp).timestamp()
    except ValueError:
        return time.time()
