"""What the operator screens show, as plain functions over `avk.api` (tested without a
browser). The studio's Operations screen (`avk.ui.studio.operations`) serves these. Nothing
here reads the job store or the approval register directly; everything goes through the
public API.
"""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

from avk import api

VISIBILITIES = ("aggregate", "policy")
# The comparison shown first: the held reserve at the valuation-date row
# (docs/output-conventions.md), else the first additive measure.
FIRST_MEASURE = "CASHFLOWS_BE_RESERVES_BE"
PREFERRED_KINDS = ("closing stock", "present value", "flow")


@dataclass(frozen=True)
class Settings:
    store: str
    register: str
    visibility: str  # what the operator may see below an aggregate amount


def settings(environ: Mapping[str, str] | None = None) -> Settings:
    """The app's settings from the environment: `AVK_JOB_STORE`, `AVK_APPROVALS` and
    `AVK_OPERATOR_VISIBILITY` (`aggregate` hides policy rows; default `policy`)."""
    environ = os.environ if environ is None else environ
    visibility = environ.get("AVK_OPERATOR_VISIBILITY", "policy")
    if visibility not in VISIBILITIES:
        visibility = "aggregate"  # an unknown setting shows the least
    return Settings(
        store=environ.get("AVK_JOB_STORE") or "avk-jobs",
        register=environ.get("AVK_APPROVALS") or "avk-approvals",
        visibility=visibility,
    )


@dataclass(frozen=True)
class Check:
    ok: bool
    lines: tuple[str, ...]


def validate(run_file: str, root: str | None = None) -> Check:
    """Validate a book: settings, inputs and tables, as `avk check` does."""
    if not run_file or not Path(run_file).is_file():
        return Check(False, ("Choose an existing run file.",))
    try:
        report = api.check(run_file, root=root or None)
    except api.AvkError as error:
        return Check(False, (f"{type(error).__name__}: {error}",))
    return Check(True, ("Input check passed", *report.product_summaries))


def assumption_lines(run_file: str, register: str) -> tuple[str, ...]:
    """The run file's assumption set, its version and its approval now."""
    try:
        found = api.assumption_set(run_file)
        status = api.approval_status(found.digest, register=register)
    except api.AvkError as error:
        return (f"{type(error).__name__}: {error}",)
    version = status.version or "not registered"
    return (
        f"Assumption set {found.digest[:12]} ({version}), {len(found.members)} tables",
        f"Approval now: {status.state}: {status.reason}",
    )


def launch(
    run_file: str,
    *,
    mode: str,
    basis: str | None,
    store: str,
    register: str,
    root: str | None = None,
) -> tuple[str | None, str]:
    """Submit a job in the background. `mode` is `governed`, `research` or `plain`.
    Returns (job ID or None, message); a refused governed run has no job."""
    try:
        if mode == "plain":
            status = api.submit_job(run_file, store=store, root=root or None, detach=True)
            return status.job_id, f"Job {status.job_id} submitted"
        governed = api.submit_governed_job(
            run_file,
            basis=basis or None,
            mode=mode,
            store=store,
            register=register,
            root=root or None,
            detach=True,
        )
    except api.AvkError as error:
        return None, f"{type(error).__name__}: {error}"
    job_id = governed.status.job_id
    label = "RESEARCH (not for reporting)" if mode == "research" else "governed"
    return job_id, f"Job {job_id} submitted as a {label} run"


def jobs(store: str) -> pl.DataFrame:
    """Every job in the store, newest first, with its state."""
    found = api.list_jobs(store=store)
    rows = [
        {
            "Job": status.job_id,
            "State": status.state,
            "Submitted": status.submitted_at.isoformat(timespec="seconds"),
        }
        for status in reversed(found)
    ]
    return pl.DataFrame(rows, schema={"Job": pl.String, "State": pl.String, "Submitted": pl.String})


@dataclass(frozen=True)
class Progress:
    state: str
    stage: str | None
    tables: int
    done: bool
    text: str
    fraction: float  # for a progress bar: stages, not a time estimate


_STAGES = {"queued": 0.05, "validating": 0.2, "projecting": 0.5, "completed": 1.0}


def progress(job_id: str, store: str) -> Progress:
    found = api.job_progress(job_id, store=store)
    done = found.state not in ("queued", "running")
    stage = found.stage or found.state
    fraction = 1.0 if done else _STAGES.get(stage, 0.5)
    if found.state == "running" and found.tables_written:
        fraction = min(0.95, 0.5 + 0.05 * found.tables_written)
    elapsed = f", {found.elapsed:.0f} s" if found.elapsed is not None else ""
    text = f"{found.state}: {stage}, {found.tables_written} tables written{elapsed}"
    if found.state == "interrupted":
        text += "; the worker stopped: resume the job"
    if found.error:
        text += f"; {found.error}"
    return Progress(found.state, found.stage, found.tables_written, done, text, fraction)


def scenarios(job_id: str, store: str) -> list[str]:
    manifest = api.job_manifest(job_id, store=store)
    return list(manifest["run"]["scenarios"]) or ["Base"]


def first_measure(rows: pl.DataFrame) -> str | None:
    """The measure shown first: the held reserve, else a stock, value or flow that moved."""
    measures = rows["Measure"].to_list()
    if FIRST_MEASURE in measures:
        return FIRST_MEASURE
    for kind in PREFERRED_KINDS:
        moved = rows.filter((pl.col("Kind") == kind) & (pl.col("Change").fill_null(0.0) != 0.0))
        if moved.height:
            return str(moved["Measure"][0])
    return measures[0] if measures else None


def comparison_table(
    comparison: api.Comparison, *, changed_only: bool = False, kinds: list[str] | None = None
) -> pl.DataFrame:
    """The rows an operator reads: measure, kind, base, shock, change, relative change (%)
    and the status that explains a missing or undefined relative change."""
    rows = comparison.rows
    if changed_only:
        rows = rows.filter(pl.col("Status") != "both zero")
    if kinds:
        rows = rows.filter(pl.col("Kind").is_in(kinds))
    return rows.select(
        "Product",
        "Measure",
        "Kind",
        pl.Series(
            "Units",
            [
                units and api.in_currency(units, comparison.currencies.get(product))
                for product, units in rows.select("Product", "Units").iter_rows()
            ],
            pl.String,
        ),
        "Base",
        "Shock",
        "Change",
        (pl.col("Relative_Change") * 100).alias("Change_%"),
        "Status",
        "Owner",
    )


def side_lines(comparison: api.Comparison) -> tuple[str, ...]:
    lines = []
    for title, side in (("Base", comparison.base), ("Shock", comparison.shock)):
        governed = side.governance or "ungoverned"
        digest = (side.assumption_set or side.inputs_digest)[:12]
        lines.append(
            f"{title}: job {side.job_id}, scenario {side.scenario}, {governed}, "
            f"assumptions {digest}, valuation date {side.valuation_date}"
        )
    if comparison.stale:
        lines.append("STALE: inputs changed after a job read them; rerun to compare current inputs")
    lines += [f"Warning: {warning}" for warning in comparison.warnings]
    return tuple(lines)


def trace_lines(trace: api.Trace) -> tuple[str, ...]:
    info = trace.dictionary
    units = api.in_currency(str(info.get("Units")), trace.currency)
    lines = [
        f"{trace.product} {info.get('Name') or trace.measure} at step {trace.step} "
        f"({trace.side.scenario}): {trace.value}",
        f"Kind {info.get('Kind')}, units {units}, sign {info.get('Sign')}",
        f"How to combine: {info.get('Aggregation')}",
        f"Formula {info.get('Owner')}: {trace.expression}",
    ]
    if trace.description:
        lines.append(trace.description)
    if trace.dependencies:
        lines.append("Uses " + ", ".join(trace.dependencies))
    lines += [
        f"Looks up table {name} (sha256 {sha[:16]})" for name, sha in sorted(trace.tables.items())
    ]
    if trace.reproduced is not None:
        lines.append(f"Sum of {trace.policy_count} policy values: {trace.reproduced}")
    lines += list(trace.notes)
    return tuple(lines)


def record_bytes(
    job_id: str,
    *,
    store: str,
    register: str,
    comparison: api.Comparison | None = None,
    trace: api.Trace | None = None,
) -> bytes:
    """The redacted run record to download (JSON)."""
    record: dict[str, Any] = api.run_record(
        job_id, store=store, register=register, comparison=comparison, trace=trace
    )
    return (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")


def governance_lines(job_id: str, store: str, register: str) -> tuple[str, ...]:
    found = api.job_governance(job_id, store=store, register=register)
    label = found.label
    if label is None:
        return ("Submitted without an assumption-set check",)
    lines = [
        f"{label.mode.upper()} run on {label.version or label.assumption_set[:12]}, "
        f"basis {label.basis}; when submitted: {label.status}"
        + (f" ({label.decision} by {label.approver})" if label.decision else "")
    ]
    if found.current is not None:
        lines.append(f"Now: {found.current.state}: {found.current.reason}")
    lines += [f"Problem: {problem}" for problem in found.problems]
    return tuple(lines)


def history_table(register: str) -> pl.DataFrame:
    rows = [
        {
            "Decision": d.decision_id,
            "Action": d.action,
            "Version": d.version,
            "By": d.by,
            "Recorded": d.decided_at.isoformat(timespec="seconds"),
            "Effective": d.effective_at.isoformat(timespec="seconds"),
            "Scope": d.scope.text() if d.scope is not None else f"revokes {d.revokes}",
            "Note": d.note,
        }
        for d in api.approval_history(register=register)
    ]
    columns = ("Decision", "Action", "Version", "By", "Recorded", "Effective", "Scope", "Note")
    return pl.DataFrame(rows, schema=dict.fromkeys(columns, pl.String))
