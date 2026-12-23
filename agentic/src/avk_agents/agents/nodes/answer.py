"""Synthesiser, audit gate, release interrupt, renderer and the ending without an answer.

Plan sections 8.1, 8.3, 8.5 and 8.6:

- `synthesiser` writes the `Draft`: placeholders and citations only (template offline, the
  strong tier otherwise, falling back to the template when the model's draft does not validate).
- `audit_gate` runs the deterministic checks A1 to A10 (`governance.audit.audit`) on an
  `AuditScope` built from the facts trusted tool results established (`agents/facts.py`), with
  the gateway verifier bound to the thread's evidence origins. With a model, the advisory critic
  runs inside the audit, which reviews its caveats and can only turn a pass into `qualified`. A
  failure re-plans with the failed checks as feedback, at most twice; after that the answer is
  `insufficient_evidence`. A qualified verdict, or an answer tagged for external use, waits for
  the reviewer's release.
- `renderer` releases the audited snapshot through `governance.answer_record`, which verifies
  the render fingerprint, fills the placeholders (`governance.render.render`) and builds the
  `AnswerRecord` written to the ledger. `finalise` ends a refused or insufficient thread with
  its own record.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Mapping, Sequence
from typing import Any

from langgraph.graph import END
from langgraph.runtime import Runtime
from langgraph.types import interrupt
from pydantic import BaseModel, ConfigDict, ValidationError

from avk_agents.agents.context import NodeRun
from avk_agents.agents.facts import scope_fields
from avk_agents.agents.interrupts import answer, pending
from avk_agents.agents.models import StructuredOutputError, system_and_user
from avk_agents.agents.nodes.compute import REVIEWER_ROLES
from avk_agents.agents.nodes.scope import selection_holds
from avk_agents.agents.offline.synthesiser import attach_citations, synthesise
from avk_agents.agents.prompts import PROMPT_NAMES, load_for, prompt_hashes, system_prompt
from avk_agents.agents.runtime import AgentRuntime, BudgetExhausted
from avk_agents.agents.state import AnalysisState, current_findings, current_results
from avk_agents.agents.text import CITATION, EVIDENCE, evidence_ids
from avk_agents.governance.audit import AuditScope, Critique
from avk_agents.schemas.data import Waterfall
from avk_agents.schemas.plan import (
    AnswerRecord,
    ApprovalRecord,
    Draft,
    Finding,
)
from avk_agents.schemas.provenance import EvidenceItem, RunRef, SavedRunRef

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
            caveats.append(f"A {words} task could not complete, so its evidence is missing.")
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
            overrides=rt.settings.prompt_text,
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
    text, _ = load_for("critic", rt.settings.prompt_text)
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


def _critic_fn(run: NodeRun, findings: Sequence[Finding]) -> Any:
    """The advisory critic as `governance.audit.Critic`: a model review returning caveats."""

    async def critic(draft: Draft) -> Critique:
        try:
            review = await _critic(run, draft, findings)
        except (StructuredOutputError, BudgetExhausted) as exc:
            run.emit("error", f"the critic was skipped: {type(exc).__name__}")
            return Critique()
        caveats = list(review.caveats)
        if review.downgrade and not caveats:
            caveats.append("The advisory review asks for caution in using this answer.")
        return Critique(caveats=tuple(caveats))

    return critic


def cited_runs(
    draft: Draft, findings: Sequence[Finding], evidence: Mapping[str, EvidenceItem]
) -> set[str]:
    """The runs behind every item the draft uses, parents included (as the audit reads it)."""
    used = set(draft.finding_ids)
    queue = [
        m.group(1) for text in (draft.markdown, *draft.caveats) for m in EVIDENCE.finditer(text)
    ]
    for finding in findings:
        if finding.finding_id in used:
            queue.extend(finding.evidence_ids)
            queue.extend(m.group(1) for m in EVIDENCE.finditer(finding.statement))
    seen: set[str] = set()
    runs: set[str] = set()
    while queue:
        key = queue.pop()
        item = evidence.get(key)
        if key in seen or item is None:
            continue
        seen.add(key)
        runs.update(item.provenance.run_ids)
        queue.extend(item.provenance.parents)
    return runs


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
    fields = scope_fields(
        state.get("scope", {}), state.get("audit_facts", {}), cited_runs(draft, findings, evidence)
    )
    if state.get("selection"):
        # A completed job alone does not make its runs part of the selected comparison.
        roles = state.get("scope", {}).get("run_ids", {})
        allowed = set(roles.values())
        for chain in fields["chains"]:
            officials = chain["officials"]
            if officials and set(officials.values()) <= set(roles.values()):
                allowed.update(chain["run_ids"])
        fields["allowed_run_ids"] = frozenset(allowed)
    try:
        scope: AuditScope | dict[str, Any] = AuditScope.model_validate(fields)
    except ValidationError:
        scope = fields  # the audit itself reports the invalid scope (A9)
    verifier = rt.verifier_for(state.get("evidence_origins", {}))
    critic = _critic_fn(run, findings) if rt.models.uses_llm("critic") else None
    report = await rt.auditor(
        draft, findings, evidence, passages, verifier, scope, attempt, critic=critic
    )
    run.emit(
        "audit",
        f"audit verdict: {report.verdict}",
        {"audit": report.model_dump(mode="json"), "attempt": attempt},
    )
    if report.verdict == "fail":
        failed = [
            f"{c.check}: {c.detail}" + (f" ({', '.join(c.offending)})" if c.offending else "")
            for c in report.checks
            if not c.passed
        ]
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
            + "; ".join(f"{c.check}: {c.detail}" for c in report.checks if not c.passed),
        )
    external = "external" in state.get("tags", []) or "regulatory" in state.get("tags", [])
    if report.verdict == "qualified" or external:
        value = pending(
            "release_answer",
            "Release this answer?",
            {
                "draft": draft.model_dump(mode="json"),
                "audit": report.model_dump(mode="json"),
                "caveats": list(report.caveats),
                "external": external,
            },
            ["release", "return_for_rework"],
            thread_id=run.thread_id,
            key=f"release:{attempt}",
            required_role="reviewer",
        )
        run.emit("interrupt", value["title"], value)
        return run.update(audit=report, pending=value, status="awaiting_human")
    return run.update(audit=report, released_at=rt.clock())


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
        return run.update(
            approvals=[record], pending=None, status="running", released_at=record.decided_at
        )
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


def tool_versions(items: Mapping[str, EvidenceItem]) -> dict[str, str]:
    versions: dict[str, str] = {}
    for item in items.values():
        name, _, version = item.provenance.tool.partition("@")
        if version:
            versions[name] = version
    return dict(sorted(versions.items()))


def aoc_waterfall(
    facts: Mapping[str, Any], evidence: Mapping[str, EvidenceItem], used: Mapping[str, Any]
) -> tuple[Waterfall, tuple[str, ...]] | None:
    """The chained AoC bridge the answer cites, as a `Waterfall` of stored ledger items: the
    opening run's value, each step's movement and the closing run's value (`extra`, which the
    frontend draws; interfaces.md 7). Nothing is computed here but the residual's magnitude."""
    for _product, bridge in sorted(facts.get("aoc_bridges", {}).items()):
        ids = [bridge["opening"], *(key for _, key in bridge["steps"]), bridge["closing"]]
        if not set(ids) & set(used) or any(key not in evidence for key in ids):
            continue
        residual = evidence.get(bridge.get("residual") or "")
        gap = abs(residual.value) if residual is not None and residual.value is not None else 0.0
        closes = residual is None or residual.filters.get("telescopes") == "true"
        waterfall = Waterfall(
            run_id=bridge["run_id"],
            measure=bridge["measure"],
            balance="aoc",
            group_by=(),
            steps=tuple(evidence[key] for key in ids),
            groups=(),
            closes=closes,
            max_residual=gap,
            rows=int(bridge.get("runs") or len(ids)),
            max_row_residual=gap,
            release_sign="none",
            release_sign_holds=True,
            release_sign_violations=0,
        )
        return waterfall, residual.provenance.run_ids if residual is not None else ()
    return None


def _common(state: AnalysisState, run: NodeRun) -> dict[str, Any]:
    """The answer-record fields every ending shares (plan 8.5)."""
    rt = run.runtime
    user = state.get("user", {})
    scope = state.get("scope", {})
    bound = state.get("selection")
    products = scope.get("products", [])
    digests = scope.get("selection_digests", {})
    selection = {
        "product": bound.selection.product
        if bound
        else products[0]
        if len(products) == 1
        else None,
        "run_ids": scope.get("run_ids", {}),
        "digest": bound.digest
        if bound
        else digests.get(products[0])
        if len(products) == 1
        else None,
        "source": bound.source if bound else "latest",
        "dates": scope.get("dates", {}),
    }
    return {
        "thread_id": run.thread_id,
        "question": state["question"],
        "user_id": str(user.get("user_id") or user.get("id") or "unknown"),
        "approvals": tuple(state.get("approvals", [])),
        "prompt_hashes": prompt_hashes(PROMPT_NAMES, rt.settings.prompt_text),
        "models": rt.models.model_ids(),
        "extra": {
            **({"selection": selection} if bound or selection["run_ids"] else {}),
            "attempts": state.get("attempts", 1),
            "interpretation": state.get("scope", {}).get("interpretation", ""),
            "tags": list(state.get("tags", [])),
            "reason": state.get("reason"),
            "tool_calls": state.get("tool_calls", 0),
        },
    }


def _store(run: NodeRun, record: AnswerRecord) -> AnswerRecord:
    """Record an answer once: a re-executed node finds the record it already wrote."""
    ledger = run.runtime.ledger
    for earlier in ledger.answers(run.thread_id):
        if (
            earlier.status,
            earlier.draft_sha256,
            earlier.markdown,
            earlier.extra.get("selection"),
            earlier.extra.get("figure_run_ids"),
        ) == (
            record.status,
            record.draft_sha256,
            record.markdown,
            record.extra.get("selection"),
            record.extra.get("figure_run_ids"),
        ):
            return earlier
    ledger.record_answer(record)
    run.emit(
        "answer",
        f"answer {record.status}",
        {"answer_id": record.answer_id, "status": record.status, "verdict": record.verdict},
    )
    return record


async def _runs(
    run: NodeRun, state: AnalysisState, items: Mapping[str, EvidenceItem]
) -> dict[str, RunRef | SavedRunRef]:
    """Run metadata for the evidence appendix, through the verifier (no question budget)."""
    verifier = run.runtime.verifier_for(state.get("evidence_origins", {}))
    out: dict[str, RunRef | SavedRunRef] = {}
    for item in items.values():
        for run_id in item.provenance.run_ids:
            if run_id in out:
                continue
            found = verifier.run_ref(run_id)
            ref = await found if inspect.isawaitable(found) else found
            if isinstance(ref, (RunRef, SavedRunRef)):
                out[run_id] = ref
    return out


async def renderer(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "renderer")
    rt = run.runtime
    draft, report = state.get("draft"), state.get("audit")
    if draft is None or report is None:
        return run.update(status="insufficient_evidence", reason="nothing audited to render")
    evidence = dict(rt.ledger.items(run.thread_id))
    passages = dict(rt.ledger.passages(run.thread_id))
    used = {key: evidence[key] for key in evidence_ids(draft.markdown) if key in evidence}
    common = _common(state, run)
    if bridge := aoc_waterfall(state.get("audit_facts", {}), evidence, used):
        waterfall, residual_runs = bridge
        common["extra"] = {**common["extra"], "aoc_waterfall": waterfall.model_dump(mode="json")}
        common["figure_run_ids"] = residual_runs
    runs = await _runs(run, state, used)
    if not await selection_holds(rt.gateway, state):
        return run.update(
            status="insufficient_evidence",
            withhold=True,
            reason="a compared run changed or is unavailable, so select the runs again",
        )
    try:
        record = rt.recorder(
            **common,
            draft=draft,
            evidence=evidence,
            passages=passages,
            runs=runs,
            precision=rt.render_precision,
            audit=report,
            status="answered",
            tool_versions=tool_versions(used or evidence),
            created_at=state.get("released_at") or rt.clock(),
        )
    except ValueError as exc:
        run.emit("error", f"the audited answer could not be released: {type(exc).__name__}")
        return run.update(
            status="insufficient_evidence",
            withhold=True,
            reason="the ledger no longer matches the audited answer",
        )
    record = _store(run, record)
    return run.update(markdown=record.markdown, answer_id=record.answer_id, status="answered")


def route_renderer(state: AnalysisState) -> str:
    return "finalise" if state.get("status") == "insufficient_evidence" else END


# Checks whose failure means the figures themselves are unverified or must not be shown.
WITHHOLD = {"A2", "A3", "A4", "A9"}


async def finalise(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    """End without an answer: refused, or insufficient evidence with what is known."""
    run = NodeRun(state, runtime, "finalise")
    rt = run.runtime
    status = state.get("status")
    if status not in ("refused", "insufficient_evidence"):
        status = "insufficient_evidence"
    reason = state.get("reason") or "the evidence was not sufficient to answer"
    interpretation = state.get("scope", {}).get("interpretation", "")
    kept = current_findings(state)
    figure_run_ids: set[str] = set()
    if status == "refused":
        text = (
            f"**Refused.** This request is not answered: {reason}. The agent layer "
            "explains valuation results from aggregate evidence."
        )
    elif state.get("withhold") or (
        (kept or state.get("evidence")) and not await selection_holds(rt.gateway, state)
    ):
        reason = "A compared run changed or is unavailable. Select the runs again."
        text = f"**Insufficient evidence.** {reason}"
        state = {**state, "reason": reason}
    else:
        findings = [f for f in attach_citations(kept) if f.kind != "caveat"]
        known = "\n".join(f"- {f.statement}" for f in findings)
        report = state.get("audit")
        failed = [c for c in (report.checks if report else ()) if not c.passed]
        if known and not any(c.check in WITHHOLD for c in failed):
            try:
                known, _, rows = rt.renderer(
                    Draft(markdown=known),
                    dict(rt.ledger.items(run.thread_id)),
                    dict(rt.ledger.passages(run.thread_id)),
                    precision=rt.render_precision,
                )
                figure_run_ids = {run_id for row in rows for run_id in row.run_ids}
            except Exception as exc:  # the known findings are context; never fail the ending
                run.emit("error", f"known findings could not be rendered: {type(exc).__name__}")
                known = CITATION.sub("", EVIDENCE.sub("[figure withheld]", known))
        elif known:
            known = CITATION.sub("", EVIDENCE.sub("[figure withheld]", known))
        needed = [f"- {c.check}: {c.detail}" for c in failed]
        needed += [f"- {c}" for c in failure_caveats(state)]
        lines = [f"**Insufficient evidence.** {reason}."]
        if interpretation:
            lines += ["", f"**Interpretation.** {interpretation}"]
        if known:
            lines += ["", "### What is known", "", known]
        if needed:
            lines += ["", "### What would be needed", "", *needed]
        text = "\n".join(lines) + "\n"
    record = rt.recorder(
        **_common(state, run),
        markdown=text,
        figure_run_ids=figure_run_ids,
        audit=state.get("audit"),
        status=status,
        created_at=rt.clock(),
    )
    record = _store(run, record)
    return run.update(markdown=text, answer_id=record.answer_id, status=status, reason=reason)
