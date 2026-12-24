"""Run-scoped audit state and atomic progress files, without global logging changes."""

import hashlib
import json
import logging
import time
from collections.abc import Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from pydantic import ValidationError


class InputCollector:
    """Collect fingerprints during a check without creating an output directory."""

    def __init__(self) -> None:
        self.record: dict[str, Any] = {"inputs": {}}


ACTIVE: ContextVar["Audit | InputCollector | None"] = ContextVar("avk_audit", default=None)


# The run whose observer is being called. Its messages belong to that run's log, although
# the inputs an observer reads do not belong to its record.
OBSERVED: ContextVar["Audit | None"] = ContextVar("avk_observed_audit", default=None)


def replace_file(temporary: Path, path: Path, attempts: int = 100) -> None:
    """Move a finished file into place. Windows refuses to replace a file while another
    process has it open, as a monitor reading the run status briefly does: retry for about
    a second before giving up."""
    for attempt in range(attempts):
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            time.sleep(0.01)


def fingerprint(path: Path, digest: str | None = None) -> None:
    audit = ACTIVE.get()
    if audit is None:
        return
    path = path.resolve()
    if digest is None:
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    audit.record["inputs"][str(path)] = {"path": str(path), "sha256": digest}


def generated_file(role: str, path: Path) -> None:
    """Generated artifacts are provenance, separate from supplied input identities."""
    audit = ACTIVE.get()
    if audit is not None:
        path = path.resolve()
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        audit.record.setdefault("generated_files", {})[role] = {
            "name": str(path),
            "sha256": digest,
        }


def kernel_built(code: str, identity: str) -> None:
    audit = ACTIVE.get()
    if isinstance(audit, Audit):
        audit.record["kernel_identities"][code] = identity
        audit.status("projecting")


def checked(report: Any) -> None:
    audit = ACTIVE.get()
    # Further checks within a run must leave the configured run's evidence intact.
    if isinstance(audit, Audit) and "scope" not in audit.record:
        audit.record["cases"] = ["Base", *[c.name for c in report.cases]]
        audit.record["product_summaries"] = list(report.product_summaries)
        audit.record["stresses"] = [s.risk for s in report.stresses]
        # Warnings and notes of the check, without policy numbers or observed values. They
        # are kept here so that a run that fails later still says what it was warned of.
        audit.record["findings"] = [finding.to_dict() for finding in report.all_findings]
        # Economic paths are distinct from named cases. Keep the full set's probabilities
        # without materialising deferred paths or using a tile's local weights.
        products = report.products or {report.config.products_to_run[0]: report}
        sets = {
            code: {
                "ids": list(paths.ids),
                "weights": paths.weights.tolist(),
                "measure": paths.measure,
            }
            for code, child in products.items()
            if (paths := child.scenarios) is not None
            and (
                len(paths.ids) > 1
                or (
                    report.config.run_type == "Valuation"
                    and (
                        paths.measure != "deterministic"
                        or paths.provenance.get("source") == "parquet"
                    )
                )
            )
        }
        if sets:
            audit.record["scenario_sets"] = sets
        if audit.on_checked is not None:
            audit.on_checked(report, audit.record)
        audit.status("projecting")


def error_text(error: BaseException) -> str:
    """The recorded error. A validation error names fields and reasons, never the input.

    Built-in settings models already hide their input; a plug-in's own model may not.
    """
    if isinstance(error, ValidationError):
        reasons = "; ".join(
            f"{'.'.join(map(str, item['loc']))}: {item['msg']} [type={item['type']}]"
            for item in error.errors(include_url=False, include_context=False, include_input=False)
        )
        count = error.error_count()
        return f"ValidationError: {count} validation error(s) for {error.title}: {reasons}"
    return f"{type(error).__name__}: {error}"


class Audit(logging.Handler):
    """One handler per run, selected by context (including nested/concurrent runs)."""

    def __init__(
        self,
        output: Path,
        settings: dict[str, Any],
        progress: Any,
        *,
        on_checked: Callable[[Any, dict[str, Any]], None] | None = None,
    ) -> None:
        super().__init__(logging.NOTSET)
        self.on_checked = on_checked
        output.mkdir(parents=True, exist_ok=True)
        self.output = output
        self.progress = progress
        self.begun = time.perf_counter()
        self.record: dict[str, Any] = {
            "status": "running",
            "settings": settings,
            "inputs": {},
            "engine_version": version("actuary-valuation-kit"),
            "kernel_identities": {},
            "cases": [],
            "timings": {},
            "started_at": datetime.now(UTC).isoformat(),
        }
        (output / "main.log").write_text("Run started\n", encoding="utf-8")
        (output / "error.log").write_text("", encoding="utf-8")
        self.status("validating", notify=False)

    def write(self, name: str, data: dict[str, Any]) -> None:
        path = self.output / name
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        replace_file(temporary, path)

    def status(self, stage: str, *, notify: bool = True) -> None:
        state = {"status": self.record["status"], "stage": stage}
        self.write("run_status.json", state)
        self.write("run_record.json", self.record)
        if notify and callable(self.progress):
            # A check started by an observer must not contribute inputs or claim this run.
            token, observed = ACTIVE.set(None), OBSERVED.set(self)
            try:
                self.progress(dict(state))
            finally:
                OBSERVED.reset(observed)
                ACTIVE.reset(token)

    def emit(self, record: logging.LogRecord) -> None:
        if (ACTIVE.get() or OBSERVED.get()) is self:
            with (self.output / "main.log").open("a", encoding="utf-8") as stream:
                stream.write(self.format(record) + "\n")

    def finish(self, result: Any = None, error: BaseException | None = None) -> None:
        self.record["status"] = "failed" if error is not None else "completed"
        if result is not None:
            self.record.update(result.manifest)
            self.record["timings"] = dict(result.timings)
            self.record["notes"] = list(result.notes)
        if error is not None:
            message = error_text(error)
            self.record["error"] = message
            found = [finding.to_dict() for finding in getattr(error, "findings", ())]
            kept = self.record.setdefault("findings", [])
            kept.extend(item for item in found if item not in kept)
            (self.output / "error.log").write_text(message + "\n", encoding="utf-8")
        self.record["timings"]["wall"] = time.perf_counter() - self.begun
        self.record["finished_at"] = datetime.now(UTC).isoformat()
        with (self.output / "main.log").open("a", encoding="utf-8") as stream:
            stream.write(f"Run {self.record['status']}\n")
        self.status(self.record["status"], notify=error is None)
