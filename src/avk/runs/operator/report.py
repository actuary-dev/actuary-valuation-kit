"""The redacted run record an operator downloads, and the progress of a running job.

The run record is built only from a job's shareable manifest, its verification, its
governance label and (optionally) a comparison and a trace without policy rows: no local
path, credential, setting value outside the run summary or policy row can enter it. Every
string is passed through the job scrubber once more and the result is checked for
absolute paths before it is returned.
"""

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avk.runs.jobs import service
from avk.runs.jobs.manifest import Scrubber
from avk.runs.jobs.store import Job, JobError, store_folder
from avk.runs.operator.changes import CHANGE_METRICS
from avk.runs.operator.compare import Comparison, Trace
from avk.runs.operator.governance import describe, job_governance

RECORD_SCHEMA = "avk.run-record/1"
_PATHS = (
    re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[\\/]"),  # a drive path
    re.compile(r"\\\\[^\s\\]+\\"),  # a UNC path
    re.compile(r"(?<![\w.~:<>/])/(?:home|Users|tmp|var|mnt|private|opt|srv|root)/"),
)


def _scrub(value: Any, scrub: Scrubber) -> Any:
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return {str(k): _scrub(v, scrub) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_scrub(v, scrub) for v in value]
    return value


def private_text(text: str) -> list[str]:
    """Absolute local paths left in `text` (empty when it is shareable)."""
    return [m.group(0) for pattern in _PATHS for m in pattern.finditer(text)]


def _numbers(rows: Any) -> list[dict[str, Any]]:
    return [
        {k: (None if isinstance(v, float) and v != v else v) for k, v in row.items()}
        for row in rows.iter_rows(named=True)
    ]


def run_record(
    job_id: str,
    *,
    store: str | Path | None = None,
    register: str | Path | None = None,
    comparison: Comparison | None = None,
    trace: Trace | None = None,
) -> dict[str, Any]:
    """The redacted, shareable record of a finished job (JSON-ready)."""
    status = service.status(job_id, store=store)
    if not status.terminal:
        raise JobError(f"Job {job_id} has not finished ({status.state})")
    manifest = service.manifest(job_id, store=store)
    governance = job_governance(job_id, store=store, register=register)
    verification: dict[str, Any]
    if manifest.state == "succeeded":
        checked = service.verify(job_id, store=store)
        verification = {"ok": checked.ok, "problems": list(checked.problems)}
    else:
        verification = {"ok": False, "problems": [f"the job {manifest.state}"]}
    current = governance.current
    record: dict[str, Any] = {
        "schema": RECORD_SCHEMA,
        "generated_at": datetime.now(UTC).isoformat(),
        "job": {
            "job_id": manifest.job_id,
            "attempt_id": manifest.attempt_id,
            "state": manifest.state,
            "replay_of": manifest.replay_of,
            "submitted_at": manifest.submitted_at.isoformat(),
            "finished_at": manifest.finished_at.isoformat(),
            "error": manifest.error,
            "attempts": [{"attempt_id": a.attempt_id, "state": a.state} for a in status.attempts],
        },
        "engine": manifest.engine.model_dump(mode="json"),
        "run": manifest.run.model_dump(mode="json"),
        "products": {
            code: product.model_dump(mode="json") for code, product in manifest.products.items()
        },
        "inputs": {name: entry.model_dump(mode="json") for name, entry in manifest.inputs.items()},
        "governance": {
            "summary": describe(governance.label),
            "at_submission": None
            if governance.label is None
            else governance.label.model_dump(mode="json"),
            "now": None
            if current is None
            else {"state": current.state, "reason": current.reason, "at": current.at.isoformat()},
            "inputs_match_set": None if governance.label is None else not governance.problems,
            "problems": list(governance.problems),
        },
        "verification": verification,
        "results": [
            {
                "name": entry.name,
                "scenario": entry.scenario,
                "product": entry.product,
                "rows": entry.rows,
                "csv_sha256": entry.csv.sha256,
                "parquet_sha256": entry.parquet.sha256,
            }
            for entry in manifest.results
        ],
        "timings": dict(manifest.timings),
    }
    if comparison is not None:
        record["comparison"] = {
            "base": comparison.base.as_dict(),
            "shock": comparison.shock.as_dict(),
            "step": comparison.step,
            "stale": comparison.stale,
            "warnings": list(comparison.warnings),
            "change_metric": comparison.change_metric,
            "change_definition": CHANGE_METRICS[comparison.change_metric].formula,
            "rows": _numbers(comparison.rows),
        }
    if trace is not None:
        record["trace"] = trace.as_dict()  # aggregate fields only: never policy rows
    scrub = Scrubber({str(store_folder(store)): "<store>"})
    cleaned: dict[str, Any] = _scrub(record, scrub)
    leaks = private_text(json.dumps(cleaned))
    if leaks:
        raise JobError(f"The run record would hold {len(leaks)} local path(s); not written")
    return cleaned


@dataclass(frozen=True)
class JobProgress:
    """Where a job is, for an operator watching it (from the store, without the worker)."""

    job_id: str
    state: str
    attempt_id: str | None
    stage: str | None  # validating, projecting, completed, failed ...
    tables_written: int
    heartbeat_age: float | None
    elapsed: float | None
    cancel_requested: bool
    error: str | None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def job_progress(job_id: str, *, store: str | Path | None = None) -> JobProgress:
    """The job's state, its latest attempt's run stage and the tables it has written."""
    status = service.status(job_id, store=store)
    job = Job(store_folder(store), job_id)
    latest = status.attempts[-1] if status.attempts else None
    stage = None
    tables = 0
    if latest is not None:
        attempt = job.attempt(latest.attempt_id)
        folder = attempt.staging if attempt.staging.is_dir() else job.result
        try:
            stage = json.loads((folder / "run_status.json").read_text(encoding="utf-8"))["stage"]
        except (OSError, ValueError, KeyError, TypeError):
            stage = None
        if folder.is_dir():
            tables = sum(1 for _ in folder.rglob("*.parquet"))
    elapsed = None
    if latest is not None and latest.claimed_at is not None:
        end = latest.finished_at or datetime.now(UTC)
        elapsed = max(0.0, (end - latest.claimed_at).total_seconds())
    return JobProgress(
        job_id=job_id,
        state=status.state,
        attempt_id=latest.attempt_id if latest else None,
        stage=stage,
        tables_written=tables,
        heartbeat_age=latest.heartbeat_age if latest else None,
        elapsed=elapsed,
        cancel_requested=status.cancel_requested,
        error=status.error,
    )
