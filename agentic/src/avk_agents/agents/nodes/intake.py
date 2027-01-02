"""`intake` and the `clarify_scope` interrupt (plan sections 8.3, 8.5 and 9).

Intake classifies the question (rule-based offline, the small tier otherwise) and drafts the
scope with its stated interpretation. When an ambiguity would change the answer it prepares the
clarify card and the thread waits in `clarify`, which raises the interrupt and does nothing
before it. Refusals end the thread at once. At most two clarifications are asked; after that the
default reading is taken and stated.
"""

from __future__ import annotations

import json
import re
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import interrupt

from avk_agents.agents.context import NodeRun, agent_runtime
from avk_agents.agents.interrupts import answer, pending
from avk_agents.agents.models import StructuredOutputError, system_and_user
from avk_agents.agents.offline.intake import apply_choice, classify, default_choice
from avk_agents.agents.prompts import load, load_for
from avk_agents.agents.runtime import AgentRuntime, BudgetExhausted
from avk_agents.agents.state import AnalysisState, IntakeResult, Scope
from avk_agents.schemas.plan import ApprovalRecord

MAX_CLARIFICATIONS = 2

PRODUCT_WORDS = {
    "TERM": "term",
    "ACCIDENTAL_DEATH_RIDER": "accidental death rider",
    "CRITICAL_ILLNESS_RIDER": "critical illness rider",
    "DISABILITY_RIDER": "disability rider",
    "CREDIT_LIFE": "credit life",
    "UNIT_LINKED": "unit-linked",
    "PARTICIPATING": "participating",
    "UNIVERSAL_LIFE": "universal life",
    "NONPAR_SAVINGS": "non-participating savings",
    "DEFERRED_ANNUITY": "deferred annuity",
    "IMMEDIATE_ANNUITY": "immediate annuity",
    "US_TERM": "United States level term",
    "US_UNIVERSAL_LIFE": "United States universal life with a no-lapse guarantee",
    "US_WHOLE_LIFE": "United States whole life",
    "US_FIXED_ANNUITY": "United States fixed annuity",
    "US_INCOME_ANNUITY": "United States income annuity",
}
BASIS_WORDS = {
    "reserving": "statutory total reserve on the reserving basis, at the reported valuation-date "
    "row",
    "be": "best-estimate reserve, at the reported valuation-date row",
    "bel": "best-estimate liability, at the reported valuation-date row",
    "mc": "market-consistent liability, at the reported valuation-date row",
    "ifrs": "IFRS 17 contractual service margin and insurance contract liabilities",
    "capital": "capital requirement",
}
CONTEXT_ONLY = " The best-estimate reserve and the IFRS 17 balances are context only."
OPTION_WORDS = {
    "scr": "the IFRS 17 CSM against the Solvency II capital requirement and the cost-of-capital "
    "risk-margin proxy",
    "own_funds": "the IFRS 17 CSM against an own-funds proxy: market-consistent value in force "
    "less the cost-of-capital proxy",
    "provisions": "IFRS 17 insurance contract liabilities against Solvency II style technical "
    "provisions",
}


def needs_clarification(result: IntakeResult) -> bool:
    if result.family == "refuse":
        return False
    if result.ambiguity is not None or result.family == "unknown":
        return True
    return result.family == "movement_driver" and not result.products


def products_phrase(products: tuple[str, ...]) -> str:
    if not products:
        return "every product with the runs it needs"
    return " and ".join(PRODUCT_WORDS.get(p, p.lower()) for p in products)


def premise(question: str) -> dict[str, str]:
    """Directions the question asserts per basis, e.g. "decreasing under IFRS 17"."""
    found: dict[str, str] = {}
    lowered = question.lower()
    for match in re.finditer(
        r"(increas|decreas|ris|fall|fell|grow|declin|drop)\w*\s+(?:under|in|for)\s+"
        r"(ifrs\s*17|ifrs|solvency\s*(?:ii|2)|sii)",
        lowered,
    ):
        word, basis = match.groups()
        direction = "increase" if word in ("increas", "ris", "grow") else "decrease"
        found["ifrs17" if basis.startswith("ifrs") else "solvency_ii"] = direction
    return found


def interpretation(result: IntakeResult, question: str) -> str:
    """The stated reading of the question (no digits: P1)."""
    products = products_phrase(result.products)
    if result.family == "movement_driver":
        basis = BASIS_WORDS.get(result.measure_family or "reserving", "reserve")
        text = f"Movement in the {products} {basis}."
        if (result.measure_family or "reserving") == "reserving":
            text += CONTEXT_ONLY
        if result.read_only:
            text += " Only existing runs are used."
        return text
    if result.family == "cross_basis":
        option = OPTION_WORDS.get(result.option or "scr", OPTION_WORDS["scr"])
        return (
            f"For {products}: {option}. IFRS 17 has no capital measure, and the Solvency II "
            "side is a liability-side proxy, because assets and own funds are not modelled."
        )
    if result.family == "asymmetry":
        shock = result.shock_family or "interest"
        comparison = (
            f"The comparison uses equal and opposite shocks for {products}."
            if result.chosen_label
            else f"Equal and opposite {shock} shocks for {products}."
        )
        return (
            f"{comparison} The measures are the "
            "market-consistent and best-estimate liabilities and the reserving-basis reserve; "
            "official interest capital keeps only the worse shock by construction and is read "
            "separately."
        )
    return "The question could not be matched to an analysis the agent layer performs."


def scope_from(result: IntakeResult, question: str) -> Scope:
    reading = interpretation(result, question)
    if result.chosen_label:
        reading = f"{result.chosen_label}, as chosen. {reading}"
    scope = Scope(
        family=result.family,
        products=list(result.products),
        interpretation=reading,
        read_only=result.read_only,
        notes=list(result.notes),
    )
    if result.measure_family:
        scope["measure_family"] = result.measure_family
    if result.shock_family:
        scope["shock_family"] = result.shock_family
    if result.option:
        scope["option"] = result.option
    found = premise(question)
    if found:
        scope["premise"] = found
    return scope


async def _llm_intake(run: NodeRun, question: str, user: dict[str, Any]) -> IntakeResult:
    text, _ = load_for("intake", run.runtime.settings.prompt_text)
    common, _ = load("common")
    messages = system_and_user(
        f"{text}\n\n{common}",
        json.dumps({"question": question, "reporting_basis": user.get("reporting_basis")}),
    )
    result, seconds = await run.runtime.models.structured(
        "intake", IntakeResult, messages, budget=run.runtime.budget, thread_id=run.thread_id
    )
    run.add_model_seconds(seconds)
    return result


async def intake(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    run = NodeRun(state, runtime, "intake")
    question = state["question"]
    user = state.get("user", {})
    clarifications = state.get("clarifications", 0)
    previous = state.get("intake")
    if previous is not None and clarifications > 0:
        result = previous
    elif run.runtime.models.uses_llm("intake"):
        try:
            result = await _llm_intake(run, question, user)
        except (StructuredOutputError, BudgetExhausted) as exc:
            run.emit("error", f"intake fell back to the rules: {type(exc).__name__}")
            result = classify(question, user=user)
    else:
        result = classify(question, user=user)
    if result.family == "refuse":
        run.emit("status", "refused", {"reason": result.refusal})
        return run.update(
            intake=result,
            status="refused",
            reason=result.refusal or "outside the agent layer's scope",
            scope=scope_from(result, question),
        )
    bound = state.get("selection")
    if bound and not result.products:
        updates: dict[str, Any] = {"products": (bound.selection.product,)}
        if result.family == "movement_driver" and not result.interpretations:
            updates["ambiguity"] = None
        result = result.model_copy(update=updates)
    if needs_clarification(result):
        if clarifications < run.runtime.settings.graph_int(
            "max_clarifications", MAX_CLARIFICATIONS
        ):
            card = pending(
                "clarify_scope",
                "Which reading of the question?",
                {
                    "question": question,
                    "ambiguity": result.ambiguity or "The question needs more detail.",
                    "interpretations": [
                        i.model_dump(mode="json") for i in result.interpretations[:3]
                    ],
                    "free_text": True,
                },
                ["choice"],
                thread_id=run.thread_id,
                key=f"clarify:{clarifications}",
            )
            run.emit("interrupt", card["title"], card)
            return run.update(intake=result, pending=card, status="awaiting_human")
        chosen = default_choice(result)
        result = apply_choice(result, chosen, None, question, user)
        if needs_clarification(result):
            reason = "The question stayed ambiguous after clarification: " + (
                result.ambiguity or "no product or analysis could be identified"
            )
            return run.update(
                intake=result,
                status="insufficient_evidence",
                reason=reason,
                scope=scope_from(result, question),
            )
    scope = scope_from(result, question)
    run.emit("scope", "interpretation", {"scope": dict(scope)})
    return run.update(intake=result, scope=scope, status="running", pending=None)


def clarify(state: AnalysisState, runtime: Runtime[AgentRuntime]) -> dict[str, Any]:
    reply = answer(interrupt(state["pending"]))
    rt = agent_runtime(runtime)
    previous = state["intake"]
    if previous is None:
        raise RuntimeError("clarify without an intake result")
    value = reply["value"]
    choice = value.get("choice")
    text = value.get("text")
    result = apply_choice(previous, choice, text, state["question"], state.get("user", {}))
    user = reply["user"] or state.get("user", {})
    record = ApprovalRecord(
        interrupt="clarify_scope",
        decision="choice",
        decided_by=str(user.get("user_id") or user.get("id") or "unknown"),
        role=str(user.get("role", "requester")),
        decided_at=rt.clock(),
        note=reply["note"] or (str(choice or text) if (choice or text) else None),
    )
    return {
        "intake": result,
        "pending": None,
        "status": "running",
        "clarifications": state.get("clarifications", 0) + 1,
        "approvals": [record],
    }


def route_intake(state: AnalysisState) -> str:
    status = state.get("status")
    if status in ("refused", "insufficient_evidence"):
        return "finalise"
    if state.get("pending") is not None:
        return "clarify"
    return "scope_resolver"
