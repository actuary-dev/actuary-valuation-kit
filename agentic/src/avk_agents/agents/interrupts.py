"""Interrupt payloads and resume values (plan section 8.5; interfaces.md section 5).

The graph raises interrupts whose value is a dict shaped like `schemas.service.PendingInterrupt`
(without `created_at`), and resumes from `Command(resume={"decision", "value", "note", "user"})`.
A language-model specialist's `HumanInTheLoopMiddleware` raises its own request shape
(`action_requests`, `review_configs`) and expects `{"decisions": [...]}`; `pending_from` and
`resume_for` translate both ways, so the service and the approvals inbox see one contract.

Interrupt kinds: `clarify_scope`, `approve_compute`, `approve_override`, `release_answer`, and
`job_running`: the notice that a long job (estimated above five minutes) moved the thread to
`awaiting_human`; any resume polls the job again.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from avk_agents.schemas.provenance import canonical_json, sha256_hex

KINDS = ("clarify_scope", "approve_compute", "approve_override", "release_answer", "job_running")
HITL_KIND = "approve_compute"


def pending(
    kind: str,
    title: str,
    payload: Mapping[str, Any],
    allowed: Sequence[str],
    *,
    thread_id: str,
    key: str,
    required_role: str = "requester",
) -> dict[str, Any]:
    """An interrupt value; its id is stable for the same thread, kind and key."""
    if kind not in KINDS:
        raise ValueError(f"unknown interrupt kind {kind!r}")
    interrupt_id = "int_" + sha256_hex(canonical_json([thread_id, kind, key]))[:12]
    return {
        "interrupt_id": interrupt_id,
        "thread_id": thread_id,
        "kind": kind,
        "title": title,
        "payload": dict(payload),
        "allowed_decisions": list(allowed),
        "required_role": required_role,
    }


def answer(resume: Any) -> dict[str, Any]:
    """Normalise a resume value to `{"decision", "value", "note", "user", "decision_id"}`."""
    if isinstance(resume, Mapping):
        value = resume.get("value", {})
        if not isinstance(value, Mapping):
            value = {"choice": value} if isinstance(value, str) else {"value": value}
        user = resume.get("user")
        return {
            "decision": str(resume.get("decision", "")),
            "value": dict(value),
            "note": resume.get("note"),
            "user": dict(user) if isinstance(user, Mapping) else None,
            "decision_id": resume.get("decision_id"),
        }
    if isinstance(resume, str):
        return {"decision": resume, "value": {}, "note": None, "user": None, "decision_id": None}
    return {"decision": "", "value": {}, "note": None, "user": None, "decision_id": None}


def is_hitl(value: Any) -> bool:
    return isinstance(value, Mapping) and "action_requests" in value


def pending_from(value: Any, *, thread_id: str, interrupt_id: str) -> dict[str, Any]:
    """A `PendingInterrupt`-shaped dict for any interrupt value the graph raises."""
    if isinstance(value, Mapping) and value.get("kind") in KINDS:
        return dict(value)
    if is_hitl(value):
        actions = [dict(action) for action in value.get("action_requests", [])]
        reviews = [dict(review) for review in value.get("review_configs", [])]
        allowed = sorted({d for review in reviews for d in review.get("allowed_decisions", [])})
        return {
            "interrupt_id": interrupt_id,
            "thread_id": thread_id,
            "kind": HITL_KIND,
            "title": "A specialist asks to run "
            + ", ".join(str(action.get("name")) for action in actions),
            "payload": {"source": "specialist", "action_requests": actions},
            "allowed_decisions": allowed or ["approve", "edit", "reject"],
            "required_role": "requester",
        }
    return {
        "interrupt_id": interrupt_id,
        "thread_id": thread_id,
        "kind": "clarify_scope",
        "title": "Input needed",
        "payload": {"value": value},
        "allowed_decisions": ["choice"],
        "required_role": "requester",
    }


def resume_for(
    value: Any,
    decision: str,
    *,
    choice: Mapping[str, Any] | None = None,
    note: str | None = None,
    user: Mapping[str, Any] | None = None,
) -> Any:
    """The `Command(resume=...)` value for a pending interrupt and a decision."""
    if is_hitl(value):
        actions = value.get("action_requests", [])
        decisions: list[dict[str, Any]] = []
        for action in actions:
            if decision == "approve":
                decisions.append({"type": "approve"})
            elif decision == "edit":
                edited = dict((choice or {}).get("args", action.get("args", {})))
                decisions.append(
                    {"type": "edit", "edited_action": {"name": action.get("name"), "args": edited}}
                )
            else:
                decisions.append({"type": "reject", "message": note or "rejected by reviewer"})
        return {"decisions": decisions}
    return {
        "decision": decision,
        "value": dict(choice or {}),
        "note": note,
        "user": dict(user) if user is not None else None,
    }
