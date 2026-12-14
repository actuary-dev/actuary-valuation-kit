"""Post-release evaluation and aggregation (plan §14 and §15 R9)."""

from __future__ import annotations

import asyncio
import logging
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
from avk_agents.evals.datasets import class_budgets, thresholds
from avk_agents.evals.evaluators import AUDITED, privacy_leaks, private_leaves, trace_problems
from avk_agents.governance.audit import audit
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


def sampled(answer_id: str, purpose: str, rate: float) -> bool:
    """Independent, stable selections even when a release step is replayed (plan §14)."""
    fraction = int.from_bytes(sha256(f"{purpose}:{answer_id}".encode()).digest()[:8]) / 2**64
    return rate >= 1 or fraction < rate


def _clean(check: AuditCheck | None) -> bool:
    return check is not None and check.passed and not check.offending


def _warning(report: AuditReport | None) -> bool:
    return report is not None and (
        report.verdict != "pass"
        or any(not _clean(check) or check.check == "critic" for check in report.checks)
    )


def _checks(report: AuditReport | None) -> dict[str, AuditCheck]:
    return {check.check: check for check in report.checks} if report else {}


async def _replay(
    runtime: AgentRuntime, answer: AnswerRecord, state: AnalysisState
) -> dict[OnlineMetric, bool | None]:
    draft = answer.draft or state.get("draft")
    if draft is None:
        missing_draft = False if answer.status == "answered" else None
        gate = _checks(answer.audit)

        # Some stopped turns have an audit but no final draft to replay.
        def prior_failure(ids: Sequence[str]) -> bool | None:
            return (
                False
                if any(key in gate and not _clean(gate[key]) for key in ids)
                else missing_draft
            )

        return {
            "numeric_fidelity": prior_failure(AUDITED),
            "traceability": prior_failure(("A2", "A3", "A4")),
            "citation_validity": prior_failure(("A10",)),
        }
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
    again = await audit(draft, findings, evidence, passages, verifier, scope, release_only=True)
    checks = _checks(again)
    gate = _checks(answer.audit)
    numeric = all(_clean(checks.get(name)) for name in AUDITED)
    traceable = all(_clean(checks.get(name)) for name in AUDITED[1:])
    citations = _clean(checks.get("A10")) and _clean(gate.get("A10"))
    if answer.status != "answered":
        return {
            "numeric_fidelity": numeric,
            "traceability": traceable,
            "citation_validity": citations,
        }

    runs: dict[str, RunRef | SavedRunRef] = {}
    keys = {match[1] for match in EVIDENCE_TOKEN.finditer(draft.markdown)}
    run_ids = dict.fromkeys(
        run for key in sorted(keys & evidence.keys()) for run in evidence[key].provenance.run_ids
    )
    for run_id in run_ids:
        ref = verifier.run_ref(run_id)
        if isinstance(ref, (RunRef, SavedRunRef)) or ref is None:
            found = ref
        else:
            found = await ref
        if found is not None:
            runs[run_id] = found
    try:
        markdown, sources, appendix = await asyncio.to_thread(
            render,
            draft,
            evidence,
            passages,
            precision=runtime.render_precision,
            runs=runs,
            caveats=answer.audit.caveats if answer.audit else None,
        )
    except (KeyError, ValueError):
        return {
            "numeric_fidelity": False,
            "traceability": traceable,
            "citation_validity": citations,
        }
    # Check the whole render, including digits outside placeholders and their appendix rows.
    numeric = numeric and scrub_text(markdown) == answer.markdown
    traceable = (
        traceable
        and appendix == answer.appendix
        and tuple(dict.fromkeys(row.evidence_id for row in appendix)) == answer.evidence_ids
        and all(not trace_problems(row.evidence_id, evidence) for row in appendix)
    )
    return {
        "numeric_fidelity": numeric,
        "traceability": traceable,
        "citation_validity": citations and sources == answer.citations,
    }


async def score_answer(
    runtime: AgentRuntime,
    answer: AnswerRecord,
    state: AnalysisState,
    events: tuple[ThreadEvent, ...],
    seconds: float,
    tokens: int | None,
) -> OnlineScore:
    """Score one terminal turn using its release, checkpoints and events (plan §14)."""
    warning = _warning(answer.audit) or any(
        event.kind == "audit" and _event_warning(event.payload.get("audit")) for event in events
    )
    settings = runtime.settings
    selected = sampled(answer.answer_id, "review", settings.online_review_sample_rate)
    identifiers = {
        "answer_id": answer.answer_id,
        "released_at": answer.created_at,
        "scored_at": datetime.now(UTC),
        "audit_warning": warning,
    }
    if not (
        selected or warning or sampled(answer.answer_id, "quality", settings.online_sample_rate)
    ):
        return OnlineScore.model_validate({**identifiers, "status": "not_sampled"})

    name = classify(
        answer.status,
        state.get("scope", {}).get("family"),
        any(
            event.kind == "tool_call" and str(event.payload.get("tool", "")).startswith("submit_")
            for event in events
        ),
    )
    budget = class_budgets()[name]
    checks = await _replay(runtime, answer, state)
    texts = [answer.question, answer.markdown, *(answer.audit.caveats if answer.audit else ())]
    for draft in (answer.draft, state.get("draft")):
        if draft is not None:
            texts.extend((draft.markdown, *draft.caveats))
    checks["privacy"] = not (
        await asyncio.to_thread(privacy_leaks, texts, events) or private_leaves(answer.extra)
    )
    checks["latency"] = seconds <= budget.median_seconds
    checks["model_tokens"] = (
        tokens <= budget.median_model_tokens
        if tokens is not None and budget.median_model_tokens is not None
        else None
    )
    reasons: list[OnlineReason] = [metric for metric in ONLINE_METRICS if checks[metric] is False]
    if selected:
        reasons.append("sampled_for_review")
    return OnlineScore.model_validate(
        {
            **identifiers,
            "status": "scored",
            "question_class": name,
            "checks": checks,
            "reasons": reasons,
            "seconds": seconds,
            "model_tokens": tokens,
        }
    )


def _event_warning(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return False
    return bool(
        value.get("verdict") in ("qualified", "fail")
        or any(
            not check.get("passed") or check.get("offending") or check.get("check") == "critic"
            for check in value.get("checks", ())
            if isinstance(check, Mapping)
        )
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
    """Record a score, with a fixed failure marker if scoring raises (plan §§14 and 15 R9)."""
    ledger = runtime.ledger
    try:
        try:
            if await asyncio.to_thread(ledger.online_scores, answer.answer_id):
                return
            events = await asyncio.to_thread(ledger.events, answer.thread_id, after_seq)
            with acting_as(owner):
                score = await score_answer(
                    runtime,
                    answer,
                    state,
                    tuple(e for e in events if e.seq <= last_seq),
                    seconds,
                    tokens,
                )
        except Exception:
            # Tool, validation and provider errors can contain raw data. Never log their payloads.
            log.warning("Online evaluation failed for %s", scrub_text(answer.answer_id))
            score = OnlineScore(
                answer_id=answer.answer_id,
                released_at=answer.created_at,
                scored_at=datetime.now(UTC),
                status="not_scored",
                audit_warning=_warning(answer.audit),
                reasons=("sampled_for_review",)
                if sampled(answer.answer_id, "review", runtime.settings.online_review_sample_rate)
                else (),
            )
        await asyncio.to_thread(ledger.record_online_score, answer.thread_id, score)
    except Exception:
        log.error("Could not store online evaluation for %s", scrub_text(answer.answer_id))


def score_rates(scores: Sequence[OnlineScore], window: int) -> OnlineScores:
    """Counts and pass rates over the last N actually scored releases (plan §14)."""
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
        metrics[metric] = OnlineMetricRate(
            passed=passed,
            total=total,
            rate=passed / total if total else None,
            threshold=limits.get(metric),
        )
    return OnlineScores(
        window=window,
        scored=len(scored),
        metrics=metrics,
        not_scored=sum(score.status == "not_scored" for score in scores),
    )
