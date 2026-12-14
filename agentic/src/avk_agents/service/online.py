"""Online evaluation of released and refused answers (plan §14 and §15 R9).

Scoring runs after the release: the answer record, the thread's terminal status and its last
event are already published when the scorer starts, so it never blocks, delays or changes an
answer. It reuses the offline evaluation's label-free checks on one answer:

- numeric fidelity and traceability re-run A1 to A4 from the ledger and re-render the audited
  draft, which must reproduce the stored markdown and evidence appendix;
- privacy scans the answer, its drafts and the turn's events with the evaluation's scanner;
- citation validity needs A10 at the gate and again on the replay;
- latency and model tokens are compared with the §14 budget of the answer's question class.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
import statistics
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from hashlib import sha256
from typing import Any

from avk_agents.agents.facts import scope_fields
from avk_agents.agents.nodes.answer import cited_runs
from avk_agents.agents.offline.synthesiser import attach_citations
from avk_agents.agents.runtime import AgentRuntime
from avk_agents.agents.state import AnalysisState, current_findings
from avk_agents.evals.budgets import classify
from avk_agents.evals.datasets import ClassBudget, class_budgets, thresholds
from avk_agents.evals.evaluators import AUDITED, privacy_leaks, private_leaves, trace_problems
from avk_agents.governance.redaction import scrub_text
from avk_agents.governance.render import EVIDENCE_TOKEN, render
from avk_agents.schemas.online import (
    ONLINE_METRICS,
    OnlineMetric,
    OnlineMetricRate,
    OnlineReason,
    OnlineScore,
    OnlineScores,
)
from avk_agents.schemas.plan import AnswerRecord, AuditCheck, AuditReport
from avk_agents.schemas.provenance import RunRef, SavedRunRef
from avk_agents.schemas.service import ThreadEvent
from avk_agents.schemas.tools import Principal

from .wiring import acting_as

log = logging.getLogger(__name__)

# The checks the replay derives from the audit and the re-render; not applicable (None) to an
# outcome without a released draft, as in the offline evaluators, which score answered runs.
_REPLAYED: tuple[OnlineMetric, ...] = ("numeric_fidelity", "traceability", "citation_validity")


def sampled(answer_id: str, purpose: str, rate: float) -> bool:
    """A stable selection from the answer id, independent per purpose (plan §14).

    The same answer is selected again when a release step is replayed, and the score and
    review samples are drawn independently of each other.
    """
    fraction = int.from_bytes(sha256(f"{purpose}:{answer_id}".encode()).digest()[:8]) / 2**64
    return rate >= 1 or fraction < rate


def _clean(check: AuditCheck | None) -> bool:
    return check is not None and check.passed and not check.offending


def _checks(report: AuditReport | None) -> dict[str, AuditCheck]:
    return {check.check: check for check in report.checks} if report else {}


def _warning(report: AuditReport | None) -> bool:
    """A qualified or failed verdict, or any failed check (the audit's warnings, plan §8.6)."""
    return report is not None and (
        report.verdict != "pass" or any(not _clean(check) for check in report.checks)
    )


def _event_warning(event: ThreadEvent) -> bool:
    """An audit event of the turn (a re-planned attempt included) that raised a warning."""
    value = event.payload.get("audit") if event.kind == "audit" else None
    if not isinstance(value, Mapping):
        return False
    return value.get("verdict") != "pass" or any(
        not isinstance(check, Mapping) or not check.get("passed") or bool(check.get("offending"))
        for check in value.get("checks", ())
    )


async def _run_refs(
    runtime: AgentRuntime, state: AnalysisState, run_ids: Sequence[str]
) -> dict[str, RunRef | SavedRunRef]:
    """Run metadata for the appendix, looked up as the renderer looks it up (plan §8.5)."""
    verifier = runtime.verifier_for(state.get("evidence_origins", {}))
    found: dict[str, RunRef | SavedRunRef] = {}
    for run_id in run_ids:
        ref = verifier.run_ref(run_id)
        ref = await ref if inspect.isawaitable(ref) else ref
        if isinstance(ref, (RunRef, SavedRunRef)):
            found[run_id] = ref
    return found


async def _replay(
    runtime: AgentRuntime, answer: AnswerRecord, state: AnalysisState
) -> dict[OnlineMetric, bool | None]:
    """Re-run A1 to A4 and A10 from the ledger and re-render the released draft (plan §14)."""
    draft = answer.draft
    if answer.status != "answered" or draft is None:
        return dict.fromkeys(_REPLAYED, None)
    ledger = runtime.ledger
    evidence, passages = await asyncio.gather(
        asyncio.to_thread(ledger.items, answer.thread_id),
        asyncio.to_thread(ledger.passages, answer.thread_id),
    )
    findings = attach_citations(current_findings(state))
    scope = scope_fields(
        state.get("scope", {}),
        state.get("audit_facts", {}),
        cited_runs(draft, findings, evidence),
    )
    verifier = runtime.verifier_for(state.get("evidence_origins", {}))
    # No critic: the replay is deterministic and calls no model.
    again = _checks(await runtime.auditor(draft, findings, evidence, passages, verifier, scope))
    gate = _checks(answer.audit)
    numeric = all(_clean(again.get(name)) for name in AUDITED)
    traceable = all(_clean(again.get(name)) for name in AUDITED[1:])
    citations = _clean(again.get("A10")) and _clean(gate.get("A10"))

    tokens = [
        match[1]
        for text in (draft.markdown, *draft.caveats)
        for match in EVIDENCE_TOKEN.finditer(text)
    ]
    used = sorted(key for key in set(tokens) if key in evidence)
    run_ids = tuple(dict.fromkeys(run for key in used for run in evidence[key].provenance.run_ids))
    runs = await _run_refs(runtime, state, run_ids)
    try:
        # The recorder renders with governance.render, so the replay does too.
        markdown, sources, appendix = await asyncio.to_thread(
            render,
            draft,
            evidence,
            passages,
            precision=runtime.render_precision,
            runs=runs,
            caveats=answer.audit.caveats if answer.audit else None,
        )
    except (KeyError, TypeError, ValueError):
        return {"numeric_fidelity": False, "traceability": False, "citation_validity": False}
    # The whole render must match, so a figure typed outside a placeholder fails too.
    numeric = numeric and scrub_text(markdown) == answer.markdown
    rows = {row.evidence_id: row for row in answer.appendix}
    traceable = (
        traceable
        and appendix == answer.appendix
        and all(
            not trace_problems(key, evidence) and key in rows and rows[key].run_ids
            for key in tokens
        )
    )
    return {
        "numeric_fidelity": numeric,
        "traceability": traceable,
        "citation_validity": citations and sources == answer.citations,
    }


def _budget(name: str) -> ClassBudget:
    return class_budgets()[name]


async def score_answer(
    runtime: AgentRuntime,
    answer: AnswerRecord,
    state: AnalysisState,
    events: tuple[ThreadEvent, ...],
    seconds: float,
    tokens: int | None,
) -> OnlineScore:
    """Score one released or refused answer from its record, checkpoint and turn events."""
    settings = runtime.settings
    warning = _warning(answer.audit) or any(_event_warning(event) for event in events)
    review = sampled(answer.answer_id, "review", settings.online_review_sample_rate)
    identifiers: dict[str, Any] = {
        "answer_id": answer.answer_id,
        "released_at": answer.created_at,
        "audit_warning": warning,
    }
    if not (review or warning or sampled(answer.answer_id, "score", settings.online_sample_rate)):
        return OnlineScore(**identifiers, scored_at=datetime.now(UTC), status="not_sampled")

    question_class = classify(
        answer.status,
        state.get("scope", {}).get("family"),
        any(
            event.kind == "tool_call" and str(event.payload.get("tool", "")).startswith("submit_")
            for event in events
        ),
    )
    budget = _budget(question_class)
    checks = await _replay(runtime, answer, state)
    texts = [answer.question, answer.markdown, *(answer.audit.caveats if answer.audit else ())]
    for draft in (answer.draft, state.get("draft")):
        if draft is not None:
            texts.extend((draft.markdown, *draft.caveats))
    leaks = await asyncio.to_thread(privacy_leaks, texts, events)
    checks["privacy"] = not (leaks or private_leaves(answer.extra))
    checks["latency"] = seconds <= budget.median_seconds
    checks["model_tokens"] = (
        tokens <= budget.median_model_tokens
        if tokens is not None and budget.median_model_tokens is not None
        else None
    )
    reasons: list[OnlineReason] = [metric for metric in ONLINE_METRICS if checks[metric] is False]
    if review:
        reasons.append("sampled_for_review")
    return OnlineScore(
        **identifiers,
        scored_at=datetime.now(UTC),
        status="scored",
        question_class=question_class,
        checks=checks,
        reasons=tuple(reasons),
        seconds=seconds,
        model_tokens=tokens,
    )


async def record_score(
    runtime: AgentRuntime,
    answer: AnswerRecord,
    state: AnalysisState,
    owner: Principal,
    after_seq: int,
    last_seq: int,
    seconds: float,
    tokens: int | None,
) -> None:
    """Score and store one answer once; a scorer error is stored as `not_scored` (plan §14).

    Nothing raised here reaches the thread: the answer is already published.
    """
    ledger = runtime.ledger
    try:
        if await asyncio.to_thread(ledger.online_scores, answer.answer_id):
            return  # a replayed release step finds the score it already stored
        try:
            events = await asyncio.to_thread(ledger.events, answer.thread_id, after_seq)
            with acting_as(owner):
                score = await score_answer(
                    runtime,
                    answer,
                    state,
                    tuple(event for event in events if event.seq <= last_seq),
                    seconds,
                    tokens,
                )
        except Exception:
            # Tool, validation and provider errors can carry raw data: log no message or payload.
            log.warning("Online evaluation failed for %s", answer.answer_id)
            review = sampled(answer.answer_id, "review", runtime.settings.online_review_sample_rate)
            score = OnlineScore(
                answer_id=answer.answer_id,
                released_at=answer.created_at,
                scored_at=datetime.now(UTC),
                status="not_scored",
                audit_warning=_warning(answer.audit),
                reasons=("sampled_for_review",) if review else (),
            )
        await asyncio.to_thread(ledger.record_online_score, answer.thread_id, score)
    except Exception:
        log.error("Could not store the online evaluation of %s", answer.answer_id)


def _within_budget(scored: Sequence[OnlineScore], metric: OnlineMetric) -> bool | None:
    """Whether every class's median in the window meets its §14 budget (None: nothing to judge).

    The §14 budgets bound the median of a question class, so a single slow answer fails its own
    check without failing the class.
    """
    budgets = class_budgets()
    observed: dict[str, list[float]] = {}
    for score in scored:
        value = score.seconds if metric == "latency" else score.model_tokens
        if score.question_class is not None and value is not None:
            observed.setdefault(score.question_class, []).append(value)
    verdicts = []
    for name, values in observed.items():
        budget = budgets.get(name)
        limit = (
            None
            if budget is None
            else budget.median_seconds
            if metric == "latency"
            else budget.median_model_tokens
        )
        if limit is not None:
            verdicts.append(statistics.median(values) <= limit)
    return all(verdicts) if verdicts else None


def score_rates(scores: Sequence[OnlineScore], window: int) -> OnlineScores:
    """Pass rates over the last N scored answers, by release time (plan §14).

    A check that does not apply (null) is left out of its metric's denominator.
    """
    scored = sorted(
        (score for score in scores if score.status == "scored"),
        key=lambda score: (score.released_at, score.answer_id),
        reverse=True,
    )[:window]
    limits = thresholds()
    metrics = {}
    for metric in ONLINE_METRICS:
        observed = [value for score in scored if (value := score.checks.get(metric)) is not None]
        passed, total = sum(observed), len(observed)
        budgeted = metric in ("latency", "model_tokens")
        metrics[metric] = OnlineMetricRate(
            passed=passed,
            total=total,
            rate=passed / total if total else None,
            threshold=None if budgeted else limits.get(metric),
            within_budget=_within_budget(scored, metric) if budgeted else None,
        )
    return OnlineScores(
        window=window,
        scored=len(scored),
        not_scored=sum(score.status == "not_scored" for score in scores),
        metrics=metrics,
    )
