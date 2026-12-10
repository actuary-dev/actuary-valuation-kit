"""Synthesiser, audit gate, release interrupt, renderer and the ending without an answer.

Plan sections 8.1, 8.3, 8.5 and 8.6:

- `synthesiser` writes the `Draft`: placeholders and citations only (template offline, the
  strong tier otherwise, falling back to the template when the model's draft does not validate).
- `audit_gate` runs the deterministic checks A1 to A10 (`governance.audit.audit`, or an injected
  auditor), then, with a model, the advisory critic, which can only downgrade a pass to
  `qualified` and add caveats. A failure re-plans with the failed checks as feedback, at most
  twice; after that the answer is `insufficient_evidence`. A qualified verdict, or an answer
  tagged for external use, waits for the reviewer's release.
- `renderer` fills the placeholders (`governance.render.render`) and writes the `AnswerRecord`
  to the ledger. `finalise` ends a refused or insufficient thread with its own record.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict

from avk_agents.agents.context import NodeRun
from avk_agents.agents.interrupts import answer, pending
from avk_agents.agents.models import StructuredOutputError, system_and_user
from avk_agents.agents.nodes.compute import REVIEWER_ROLES
from avk_agents.agents.offline.synthesiser import attach_citations, synthesise
from avk_agents.agents.prompts import PROMPT_NAMES, load, prompt_hashes, system_prompt
from avk_agents.agents.runtime import AgentRuntime, BudgetExhausted
from avk_agents.agents.state import AnalysisState, current_findings, current_results
from avk_agents.agents.text import EVIDENCE, citation_ids, evidence_ids
from avk_agents.schemas.plan import (
    AnswerRecord,
    ApprovalRecord,
    AuditReport,
    Draft,
    EvidenceAppendixRow,
    Finding,
)
from avk_agents.schemas.provenance import EvidenceItem, canonical_json, sha256_hex

AGENT_WORDS = {
    "aoc": "analysis-of-change",
    "cross_basis": "cross-basis",
    "sensitivity": "sensitivity",
    "data_analyst": "data-analysis",
    "methodology": "methodology",
}


class CriticReview(BaseModel):
    """The advisory critic's output (plan 8.6): it cannot add numbers."""

    model_config = ConfigDict(extra="forbid")

    downgrade: bool = False
    caveats: list[str] = []


def failure_caveats(state: AnalysisState) -> list[str]:
    caveats: list[str] = []
    for result in current_results(state).values():
        if result.status == "failed":
            words = AGENT_WORDS.get(result.agent, result.agent)
            caveats.append(f"One {words} task could not complete, so its evidence is missing.")
    return list(dict.fromkeys(caveats))


async def synthesiser(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "synthesiser")
    rt = run.runtime
    findings = attach_citations(current_findings(state))
    scope = state.get("scope", {})
    if not [f for f in findings if f.kind != "caveat"]:
        return run.update(
            status="insufficient_evidence",
            reason="no task produced a finding the evidence supports",
        )
    caveats = [*scope.get("notes", []), *failure_caveats(state)]
    draft = synthesise(
        scope.get("interpretation", ""), findings, caveats=caveats, family=scope.get("family")
    )
    if rt.models.uses_llm("synthesiser"):
        prompt = system_prompt(
            "synthesiser",
            semantic=rt.semantic,
            capabilities=rt.capabilities,
            products=list(scope.get("products", [])),
            response_model=Draft,
        )
        body = {
            "question": state["question"],
            "interpretation": scope.get("interpretation", ""),
            "findings": [f.model_dump(mode="json") for f in findings],
            "caveats": caveats,
        }
        try:
            draft, seconds = await rt.models.structured(
                "synthesiser",
                Draft,
                system_and_user(prompt.text, json.dumps(body)),
                budget=rt.budget,
                thread_id=run.thread_id,
            )
            run.add_model_seconds(seconds)
        except (StructuredOutputError, BudgetExhausted) as exc:
            run.emit("error", f"the synthesiser fell back to its template: {type(exc).__name__}")
    run.emit("draft", "draft written", {"draft": draft.model_dump(mode="json")})
    return run.update(draft=draft)


def route_synthesiser(state: AnalysisState) -> str:
    return "finalise" if state.get("status") == "insufficient_evidence" else "audit_gate"


async def _critic(run: NodeRun, draft: Draft, findings: Sequence[Finding]) -> CriticReview:
    rt = run.runtime
    text, _ = load("critic")
    messages = system_and_user(
        text,
        json.dumps(
            {"draft": draft.markdown, "findings": [f.model_dump(mode="json") for f in findings]}
        ),
    )
    review, seconds = await rt.models.structured(
        "critic", CriticReview, messages, budget=rt.budget, thread_id=run.thread_id
    )
    run.add_model_seconds(seconds)
    return review


async def audit_gate(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "audit_gate")
    rt = run.runtime
    draft = state.get("draft")
    if draft is None:
        return run.update(status="insufficient_evidence", reason="no draft to audit")
    attempt = state.get("attempts", 1)
    findings = attach_citations(current_findings(state))
    evidence = dict(rt.ledger.items(run.thread_id))
    passages = dict(rt.ledger.passages(run.thread_id))
    report = await rt.audit_fn()(
        draft, findings, evidence, passages, rt.verifier, dict(state.get("scope", {})), attempt
    )
    if report.verdict == "pass" and rt.models.uses_llm("critic"):
        try:
            review = await _critic(run, draft, findings)
            if review.downgrade or review.caveats:
                report = report.model_copy(
                    update={
                        "verdict": "qualified" if review.downgrade else report.verdict,
                        "caveats": (*report.caveats, *review.caveats),
                    }
                )
        except (StructuredOutputError, BudgetExhausted) as exc:
            run.emit("error", f"the critic was skipped: {type(exc).__name__}")
    run.emit(
        "audit",
        f"audit verdict: {report.verdict}",
        {"audit": report.model_dump(mode="json"), "attempt": attempt},
    )
    if report.verdict == "fail":
        failed = [f"{c.check}: {c.detail}" for c in report.checks if not c.passed]
        if attempt <= rt.max_audit_replans:
            return run.update(
                audit=report,
                attempts=attempt + 1,
                plan=None,
                draft=None,
                plan_rejections=0,
                plan_feedback=failed,
                status="running",
            )
        return run.update(
            audit=report,
            status="insufficient_evidence",
            reason="the audit gate failed after "
            + ("two re-plans" if rt.max_audit_replans == 2 else "its re-plans")
            + ": "
            + "; ".join(failed),
        )
    external = "external" in state.get("tags", []) or "regulatory" in state.get("tags", [])
    if report.verdict == "qualified" or external:
        value = pending(
            "release_answer",
            "Release this answer?",
            {
                "draft": draft.model_dump(mode="json"),
                "audit": report.model_dump(mode="json"),
                "caveats": [*draft.caveats, *report.caveats],
                "external": external,
            },
            ["release", "return_for_rework"],
            thread_id=run.thread_id,
            key=f"release:{attempt}",
            required_role="reviewer",
        )
        run.emit("interrupt", value["title"], value)
        return run.update(audit=report, pending=value, status="awaiting_human")
    return run.update(audit=report)


def route_audit(state: AnalysisState) -> str:
    if state.get("status") == "insufficient_evidence":
        return "finalise"
    if state.get("pending") is not None:
        return "release"
    if state.get("plan") is None:
        return "planner"
    return "renderer"


def release(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    value = state["pending"]
    reply = answer(interrupt(value))  # nothing happens before the reviewer's answer
    run = NodeRun(state, runtime, "release")
    user = reply["user"] or state.get("user", {})
    role = str(user.get("role", "requester"))
    decision = reply["decision"]
    if decision not in ("release", "return_for_rework") or role not in REVIEWER_ROLES:
        run.emit(
            "error",
            "release needs a reviewer's release or return_for_rework",
            {"role": role, "decision": decision},
        )
        return run.update(pending=value, status="awaiting_human")
    record = ApprovalRecord(
        interrupt="release_answer",
        decision="release" if decision == "release" else "return_for_rework",
        decided_by=str(user.get("user_id") or user.get("id") or "unknown"),
        role=role,
        decided_at=run.runtime.clock(),
        note=reply["note"],
    )
    if decision == "release":
        return run.update(approvals=[record], pending=None, status="running")
    attempt = state.get("attempts", 1)
    note = reply["note"] or "returned for rework by the reviewer"
    if attempt <= run.runtime.max_audit_replans:
        return run.update(
            approvals=[record],
            pending=None,
            status="running",
            plan=None,
            draft=None,
            attempts=attempt + 1,
            plan_rejections=0,
            plan_feedback=[f"reviewer: {note}"],
        )
    return run.update(
        approvals=[record],
        pending=None,
        status="insufficient_evidence",
        reason=f"the reviewer returned the answer for rework: {note}",
    )


def route_release(state: AnalysisState) -> str:
    if state.get("status") == "insufficient_evidence":
        return "finalise"
    if state.get("pending") is not None:
        return "release"
    if state.get("plan") is None:
        return "planner"
    return "renderer"


def rendered(out: Any) -> tuple[str, tuple[str, ...], tuple[EvidenceAppendixRow, ...]]:
    """Normalise the renderer's result: (markdown, rows) or (markdown, citations, rows)."""
    if isinstance(out, tuple):
        if len(out) == 3:
            return str(out[0]), tuple(out[1]), tuple(out[2])
        if len(out) == 2:
            return str(out[0]), (), tuple(out[1])
    markdown = getattr(out, "markdown", None)
    if markdown is not None:
        return (
            str(markdown),
            tuple(getattr(out, "citations", ())),
            tuple(getattr(out, "appendix", ())),
        )
    raise TypeError("the renderer returned an unexpected result")


def tool_versions(items: Mapping[str, EvidenceItem]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for item in items.values():
        name, _, version = item.provenance.tool.partition("@")
        if version:
            versions[name] = version
    return dict(sorted(versions.items()))


def _record(
    state: AnalysisState,
    run: NodeRun,
    *,
    status: str,
    markdown: str,
    draft: Draft,
    appendix: tuple[EvidenceAppendixRow, ...],
) -> AnswerRecord:
    rt = run.runtime
    evidence = dict(rt.ledger.items(run.thread_id))
    used = tuple(dict.fromkeys(evidence_ids(draft.markdown)))
    audit: AuditReport | None = state.get("audit")
    user = state.get("user", {})
    digest = sha256_hex(draft.markdown.encode("utf-8"))
    return AnswerRecord.model_validate(
        {
            "answer_id": "ans_"
            + sha256_hex(canonical_json([run.thread_id, status, digest, state.get("attempts", 1)]))[
                :12
            ],
            "thread_id": run.thread_id,
            "question": state["question"],
            "user_id": str(user.get("user_id") or user.get("id") or "unknown"),
            "status": status,
            "verdict": audit.verdict if audit is not None else None,
            "markdown": markdown,
            "draft_sha256": digest,
            "evidence_ids": used,
            "appendix": appendix,
            "citations": tuple(dict.fromkeys(citation_ids(draft.markdown))),
            "approvals": tuple(state.get("approvals", [])),
            "audit": audit,
            "prompt_hashes": prompt_hashes(PROMPT_NAMES),
            "models": rt.models.model_ids(),
            "tool_versions": tool_versions(
                {k: evidence[k] for k in used if k in evidence} or evidence
            ),
            "created_at": rt.clock(),
            "extra": {
                "attempts": state.get("attempts", 1),
                "interpretation": state.get("scope", {}).get("interpretation", ""),
                "tags": list(state.get("tags", [])),
                "reason": state.get("reason"),
                "tool_calls": state.get("tool_calls", 0),
            },
        }
    )


def _store(run: NodeRun, record: AnswerRecord) -> None:
    ledger = run.runtime.ledger
    if any(a.answer_id == record.answer_id for a in ledger.answers(run.thread_id)):
        return  # a re-executed node never records the same answer twice
    ledger.record_answer(record)
    run.emit(
        "answer",
        f"answer {record.status}",
        {"answer_id": record.answer_id, "status": record.status, "verdict": record.verdict},
    )


def _render(run: NodeRun, draft: Draft) -> tuple[str, tuple[EvidenceAppendixRow, ...]]:
    rt = run.runtime
    out = rt.render_fn()(
        draft,
        dict(rt.ledger.items(run.thread_id)),
        dict(rt.ledger.passages(run.thread_id)),
        precision=rt.render_precision,
    )
    markdown, _citations, appendix = rendered(out)
    return markdown, appendix


async def renderer(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "renderer")
    draft = state.get("draft")
    if draft is None:
        return run.update(status="insufficient_evidence", reason="nothing to render")
    markdown, appendix = _render(run, draft)
    record = _record(
        state, run, status="answered", markdown=markdown, draft=draft, appendix=appendix
    )
    _store(run, record)
    return run.update(markdown=markdown, answer_id=record.answer_id, status="answered")


async def finalise(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    """End without an answer: refused, or insufficient evidence with what is known."""
    run = NodeRun(state, runtime, "finalise")
    status = state.get("status")
    if status not in ("refused", "insufficient_evidence"):
        status = "insufficient_evidence"
    reason = state.get("reason") or "the evidence was not sufficient to answer"
    interpretation = state.get("scope", {}).get("interpretation", "")
    if status == "refused":
        text = (
            f"**Refused.** This request is not answered: {reason}. The agent layer "
            "explains valuation results from aggregate evidence."
        )
        draft = Draft(markdown=text)
        record = _record(state, run, status=status, markdown=text, draft=draft, appendix=())
        _store(run, record)
        return run.update(markdown=text, answer_id=record.answer_id, status=status)
    findings = [f for f in attach_citations(current_findings(state)) if f.kind != "caveat"]
    known = "\n".join(f"- {f.statement}" for f in findings)
    appendix: tuple[EvidenceAppendixRow, ...] = ()
    if known:
        try:
            known, appendix = _render(run, Draft(markdown=known))
        except Exception as exc:  # the known findings are context; never fail the ending
            run.emit("error", f"known findings could not be rendered: {type(exc).__name__}")
            known = EVIDENCE.sub("[figure withheld]", known)
    needed = [
        f"- {c.check}: {c.detail}" for c in (state.get("audit") or _empty()).checks if not c.passed
    ]
    needed += [f"- {c}" for c in failure_caveats(state)]
    lines = [f"**Insufficient evidence.** {reason}."]
    if interpretation:
        lines += ["", f"**Interpretation.** {interpretation}"]
    if known:
        lines += ["", "### What is known", "", known]
    if needed:
        lines += ["", "### What would be needed", "", *needed]
    text = "\n".join(lines) + "\n"
    draft = Draft(markdown="\n".join(f.statement for f in findings))
    record = _record(state, run, status=status, markdown=text, draft=draft, appendix=appendix)
    _store(run, record)
    return run.update(markdown=text, answer_id=record.answer_id, status=status)


def _empty() -> AuditReport:
    return AuditReport(verdict="fail", checks=())
