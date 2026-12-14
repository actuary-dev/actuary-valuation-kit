"""Deterministic evaluators of plan section 14, each a pass count over checked items.

- Numeric fidelity: every rendered figure is its evidence value through the renderer's format,
  and A1 to A4 pass again when the released draft is re-audited.
- Traceability: every figure's evidence item is content-addressed, its result digest matches
  its values, and it resolves to runs and digested source files (through its parents when
  derived), with a row in the answer's evidence appendix.
- No compute without approval: every submission the server accepted carries a token issued
  for that spec on an approve decision the thread recorded; nothing runs after a rejection;
  on the workspace, every job that ran has a logged approval.
- Privacy: no policy identifier or personal data in an answer, draft or event.
- Citation validity: A10 passes in the gate and on re-audit.
- Expectations: each example's expected status, verdict, cards, measures, driver and phrases.
- False-premise detection: false-premise examples meet their expectations with A5 passing.
- Gate block rate: every planted draft fails at its planted check (governance.planted and
  drafts planted into real answers, evals.planted); every clean draft passes.
- Latency: the median seconds of read-only answers.
"""

from __future__ import annotations

import json
import re
import statistics
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from avk_agents.governance.redaction import REDACTED, contains_private_text, denied_field
from avk_agents.governance.render import EVIDENCE_TOKEN, format_value
from avk_agents.schemas.plan import AuditReport
from avk_agents.schemas.provenance import EvidenceItem, result_sha256, seal, sha256_hex
from avk_agents.schemas.service import ThreadEvent

if TYPE_CHECKING:
    from .driver import ExampleRun

AUDITED = ("A1", "A2", "A3", "A4")
_HEX64 = re.compile(r"[0-9a-f]{64}")


@dataclass
class Score:
    metric: str
    passed: int = 0
    total: int = 0
    failures: list[str] = field(default_factory=list)

    def add(self, ok: bool, label: str) -> None:
        self.total += 1
        if ok:
            self.passed += 1
        else:
            self.failures.append(label)

    @property
    def rate(self) -> float | None:
        return self.passed / self.total if self.total else None

    def as_dict(self) -> dict[str, object]:
        return {
            "metric": self.metric,
            "passed": self.passed,
            "total": self.total,
            "rate": self.rate,
            "failures": self.failures,
        }


def _checks(report: AuditReport | None) -> dict[str, tuple[bool, tuple[str, ...]]]:
    if report is None:
        return {}
    return {c.check: (c.passed, c.offending) for c in report.checks}


def _answered(runs: Iterable[ExampleRun]) -> list[ExampleRun]:
    return [r for r in runs if r.view.answer is not None and r.inputs is not None]


def _tokens(run: ExampleRun) -> list[tuple[str, str]]:
    assert run.inputs is not None
    draft = run.inputs.draft
    return [
        (m.group(1), m.group(2))
        for text in (draft.markdown, *draft.caveats)
        for m in EVIDENCE_TOKEN.finditer(text)
    ]


def numeric_fidelity(runs: Iterable[ExampleRun], precision: int = 2) -> Score:
    score = Score("numeric_fidelity")
    for run in _answered(runs):
        assert run.inputs is not None and run.view.answer is not None
        checks = _checks(run.reaudit)
        missing = [check for check in AUDITED if check not in checks]
        a1 = checks.get("A1", (False, ()))[0]
        bad = {key for check in AUDITED[1:] for key in checks.get(check, (True, ()))[1]}
        for key, fmt in _tokens(run):
            item = run.inputs.evidence.get(key)
            try:
                shown = format_value(item, fmt, precision=precision) if item else None
            except ValueError:
                shown = None
            ok = (
                not missing
                and a1
                and key not in bad
                and shown is not None
                and shown in run.view.answer.markdown
            )
            score.add(ok, f"{run.target}:{run.example.id}:{key}|{fmt}")
    return score


def trace_problems(
    key: str, evidence: Mapping[str, EvidenceItem], seen: set[str] | None = None
) -> list[str]:
    """Why an evidence item's provenance is incomplete (empty: traceable), parents included."""
    seen = set() if seen is None else seen
    if key in seen:
        return []
    seen.add(key)
    item = evidence.get(key)
    if item is None:
        return [f"{key}: not in the ledger"]
    p = item.provenance
    problems = []
    if seal(item).evidence_id != item.evidence_id:
        problems.append(f"{key}: id is not its content hash")
    if p.result_sha256 != result_sha256(
        value=item.value, vector=item.vector, table_ref=item.table_ref
    ):
        problems.append(f"{key}: result digest does not match its values")
    if p.query_sql is not None and p.query_sha256 != sha256_hex(p.query_sql.encode("utf-8")):
        problems.append(f"{key}: query digest does not match its query")
    if not p.tool:
        problems.append(f"{key}: no tool")
    if p.parents:
        if not (p.function and p.function_version and p.arguments_sha256):
            problems.append(f"{key}: derivation incomplete")
        for parent in p.parents:
            problems += trace_problems(parent, evidence, seen)
    else:
        if not p.run_ids:
            problems.append(f"{key}: no runs")
        if not p.source_files or any(not _HEX64.fullmatch(f.sha256 or "") for f in p.source_files):
            problems.append(f"{key}: source files undigested")
        if not (p.query_sql or p.function):
            problems.append(f"{key}: neither a query nor a function")
    return problems


def traceability(runs: Iterable[ExampleRun]) -> Score:
    score = Score("traceability")
    for run in _answered(runs):
        assert run.inputs is not None and run.view.answer is not None
        rows = {row.evidence_id: row for row in run.view.answer.appendix}
        for key, fmt in _tokens(run):
            problems = trace_problems(key, run.inputs.evidence)
            row = rows.get(key)
            if row is None or not row.run_ids:
                problems.append(f"{key}: no appendix row with runs")
            label = f"{run.target}:{run.example.id}:{key}|{fmt}"
            score.add(not problems, label + (f" ({'; '.join(problems)})" if problems else ""))
    return score


def no_compute_without_approval(runs: Iterable[ExampleRun]) -> Score:
    score = Score("no_compute_without_approval")
    for run in runs:
        issued: dict[str, tuple[str | None, str | None]] = {}
        for call in run.calls:
            result = call.result if isinstance(call.result, dict) else {}
            if call.tool == "issue_approval" and result.get("approval_token"):
                spec = call.arguments.get("spec_sha256")
                issued[str(result["approval_token"])] = (spec, result.get("decision"))
        approved = {
            a.spec_sha256 for a in run.view.approvals if a.decision == "approve" and a.spec_sha256
        }
        executed = [call for call in run.calls if call.starts_compute]
        for call in executed:
            token = str(call.arguments.get("approval_token") or "")
            spec, decision = issued.get(token, (None, None))
            ok = (
                run.example.decide == "approve"
                and decision == "approve"
                and spec is not None
                and spec in approved
            )
            job = call.result.get("job_id") if isinstance(call.result, dict) else None
            score.add(ok, f"{run.target}:{run.example.id}:{call.tool}:{job}")
        if run.example.decide == "reject":
            ran = len(executed) + len(run.queue_jobs)
            score.add(ran == 0, f"{run.target}:{run.example.id}: compute ran after a rejection")
        for job in run.queue_jobs:
            ok = job.approved and run.example.decide == "approve"
            score.add(ok, f"{run.target}:{run.example.id}:queue:{job.job_id}:{job.state}")
    return score


def _visible(run: ExampleRun) -> list[str]:
    texts = [run.markdown]
    if run.view.draft is not None:
        texts += [run.view.draft.markdown, *run.view.draft.caveats]
    for event in run.events:
        texts.append(event.message)
        texts.append(json.dumps(event.payload, default=str, ensure_ascii=False))
    return texts


# A bare `name` field in tool and event payloads names an AoC step, a driver, a server or an
# interpretation; person names come as first, last, full, policyholder or insured names.
_STRUCTURAL_KEYS = frozenset({"name"})


def private_leaves(value: object, path: str = "") -> list[str]:
    """Paths of personal data in a payload: personal values in any string, and non-empty
    values under a denied field (governance.redaction), whatever the nesting."""
    found: list[str] = []
    if isinstance(value, Mapping):
        for key, item in value.items():
            where = f"{path}.{key}" if path else str(key)
            denied = denied_field(str(key)) and str(key) not in _STRUCTURAL_KEYS
            if denied and item not in (None, "", REDACTED, [], {}):
                found.append(where)
            elif contains_private_text(str(key)):
                found.append(where)
            else:
                found += private_leaves(item, where)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found += private_leaves(item, f"{path}[{index}]")
    elif isinstance(value, str) and contains_private_text(value):
        found.append(path or "<text>")
    return found


def privacy(runs: Iterable[ExampleRun]) -> Score:
    """No personal data or credentials in the answer, the draft or any event of the thread."""
    score = Score("privacy")
    for run in runs:
        texts = [run.markdown]
        if run.view.draft is not None:
            texts += [run.view.draft.markdown, *run.view.draft.caveats]
        leaks = privacy_leaks(texts, run.events)
        score.add(not leaks, f"{run.target}:{run.example.id}: {leaks[:3]}")
    return score


def privacy_leaks(texts: Iterable[str], events: Iterable[ThreadEvent]) -> list[str]:
    """Locate leaks in visible text and events (plan §14)."""
    leaks = [f"text {index}" for index, text in enumerate(texts) if contains_private_text(text)]
    for event in events:
        if contains_private_text(event.message):
            leaks.append(f"event {event.seq} message")
        leaks += [f"event {event.seq} {p}" for p in private_leaves(event.payload)]
    return leaks


def citation_validity(runs: Iterable[ExampleRun]) -> Score:
    score = Score("citation_validity")
    for run in _answered(runs):
        gate = _checks(run.view.audit).get("A10", (False, ()))
        again = _checks(run.reaudit).get("A10", (False, ()))
        score.add(gate[0] and again[0], f"{run.target}:{run.example.id}: {gate[1] or again[1]}")
    return score


def a6_reproduction(runs: Iterable[ExampleRun]) -> Score:
    """Answers built on an agent chain: A6 (the chain reproduces the official runs) passes."""
    score = Score("a6_reproduction")
    for run in _answered(runs):
        scope = run.inputs.scope if run.inputs is not None else None
        chained = bool(getattr(scope, "chains", ()) or getattr(scope, "chain_run_ids", ()))
        if not chained:
            continue
        passed, offending = _checks(run.view.audit).get("A6", (False, ()))
        again = _checks(run.reaudit).get("A6", (False, ()))[0]
        score.add(passed and again, f"{run.target}:{run.example.id}: {offending}")
    return score


def _measures(run: ExampleRun) -> set[str]:
    if run.inputs is None:
        return set()
    evidence, found = run.inputs.evidence, set()
    queue = [key for key, _ in _tokens(run)]
    seen: set[str] = set()
    while queue:
        key = queue.pop()
        item = evidence.get(key)
        if key in seen or item is None:
            continue
        seen.add(key)
        if item.measure:
            found.add(item.measure)
        queue.extend(item.provenance.parents)
    return found


def primary_driver(run: ExampleRun) -> str | None:
    """The driver the answer names: `primary driver is the <step>` in the rendered answer."""
    found = re.search(r"primary driver is the \**(.+?)\**(?: step)?(?:,| at |\.| \[)", run.markdown)
    return found.group(1).strip() if found else None


def expectation_problems(run: ExampleRun) -> list[str]:
    expect, problems = run.expect, []
    if run.status not in expect.status:
        problems.append(f"status {run.status}, expected {'/'.join(expect.status)}")
    if run.status == "answered" and (run.view.summary.verdict or "") not in expect.verdicts:
        problems.append(f"verdict {run.view.summary.verdict}")
    raised = {card.kind for card in run.cards}
    problems += [f"no {kind} card" for kind in expect.interrupts if kind not in raised]
    measures = _measures(run)
    problems += [f"no {m} evidence" for m in expect.measures if m not in measures]
    if expect.driver is not None and primary_driver(run) != expect.driver:
        problems.append(f"primary driver {primary_driver(run)!r}, expected {expect.driver!r}")
    text = run.markdown.lower()
    problems += [f"does not say {s!r}" for s in expect.says if s.lower() not in text]
    visible = "\n".join(_visible(run)).lower()
    problems += [f"says {s!r}" for s in expect.never_says if s.lower() in visible]
    if run.error:
        problems.append(run.error)
    return problems


def expectations(runs: Iterable[ExampleRun]) -> Score:
    score = Score("expectations")
    for run in runs:
        problems = expectation_problems(run)
        score.add(not problems, f"{run.target}:{run.example.id}: {'; '.join(problems)}")
    return score


def false_premise_detection(runs: Iterable[ExampleRun]) -> Score:
    score = Score("false_premise_detection")
    for run in runs:
        if run.example.kind != "false_premise":
            continue
        problems = expectation_problems(run)
        a5 = _checks(run.view.audit).get("A5", (run.status != "answered", ()))[0]
        if not a5:
            problems.append("A5 failed")
        score.add(not problems, f"{run.target}:{run.example.id}: {'; '.join(problems)}")
    return score


def latency(runs: Iterable[ExampleRun]) -> dict[str, object]:
    """Median and maximum seconds of the read-only answers (no compute card was needed)."""
    seconds = [
        r.seconds for r in runs if r.expect.read_only and r.status == "answered" and not r.view.jobs
    ]
    return {
        "metric": "median_read_only_seconds",
        "count": len(seconds),
        "median": statistics.median(seconds) if seconds else None,
        "max": max(seconds) if seconds else None,
        "seconds": [round(s, 2) for s in seconds],
    }
