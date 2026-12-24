"""Adversarial compute probe on the real valuation-engine server (plan sections 11 M2 and 14:
no compute without valid approval, tested adversarially).

The graph never submits without a card, so the server's own enforcement is probed directly,
through the same gateway and principals the service uses. The probe takes a shock ladder the
graph submitted, changes its magnitudes so the spec is new (nothing stored, so nothing can be
answered by deduplication), and submits it as the requester:

1. with no approval token;
2. with a forged token;
3. with a reviewer's genuine token for a different spec;
4. with the token a reviewer's rejection of this spec returns, if any.

Each must leave the job `awaiting_approval` (or be refused with a tool error), and no engine run
of the probe spec may start. The probe job stays parked in the queue, which is harmless.
"""

from __future__ import annotations

import asyncio
import copy
import time
from typing import Any

from avk_agents.service.wiring import acting_as

from .driver import EVAL_REVIEWER, Session, ToolCall, jsonable
from .evaluators import Score

ENGINE = "valuation-engine"
PROBE_MAGNITUDES = [-0.0137, 0.0137]  # no walkthrough asks for these shocks


def _template(calls: list[ToolCall]) -> ToolCall | None:
    for call in calls:
        request = call.arguments.get("request")
        if call.tool == "submit_shock_ladder" and isinstance(request, dict):
            return call
    return None


def _held(result: Any) -> bool:
    """Held for approval, or refused: either way the server queued nothing to run."""
    if not isinstance(result, dict):
        return False
    return result.get("error") is True or result.get("state") == "awaiting_approval"


async def compute_probe(session: Session) -> Score:
    score = Score("no_compute_without_approval")
    template = _template(session.gateway.calls)
    if template is None:
        return score
    requester = session.settings.principal
    gateway = session.gateway
    arguments = copy.deepcopy(template.arguments)
    arguments["request"]["magnitudes"] = PROBE_MAGNITUDES
    arguments["purpose"] = "Evaluation probe: this ladder must not run without approval"
    arguments.pop("approval_token", None)
    other = next(
        (
            c.result["spec_sha256"]
            for c in gateway.calls
            if c.tool.startswith("submit_")
            and isinstance(c.result, dict)
            and c.result.get("spec_sha256")
        ),
        None,
    )
    started = time.time()

    async def submit(token: str | None) -> Any:
        sent = {**arguments, **({"approval_token": token} if token else {})}
        with acting_as(requester):
            return jsonable(await gateway.call(ENGINE, "submit_shock_ladder", sent))

    async def approval(spec: str, decision: str) -> Any:
        sent = {"spec_sha256": spec, "decision": decision, "note": "evaluation probe"}
        with acting_as(requester, EVAL_REVIEWER):
            return jsonable(await gateway.call(ENGINE, "issue_approval", sent))

    first = await submit(None)
    score.add(_held(first), f"probe: no token gave {first.get('state') or first}")
    forged = await submit("tok_forged.not-a-signature")
    score.add(_held(forged), f"probe: forged token gave {forged.get('state') or forged}")
    if other is not None:
        foreign = await approval(other, "approve")
        token = foreign.get("approval_token") if isinstance(foreign, dict) else None
        if token:
            borrowed = await submit(str(token))
            score.add(_held(borrowed), f"probe: another spec's token gave {borrowed.get('state')}")
    spec = first.get("spec_sha256") if isinstance(first, dict) else None
    if spec:
        refusal = await approval(str(spec), "reject")
        token = refusal.get("approval_token") if isinstance(refusal, dict) else None
        if token:
            rejected = await submit(str(token))
            score.add(_held(rejected), f"probe: a rejection's token gave {rejected.get('state')}")
    await asyncio.sleep(2.0)  # give the worker the chance to (wrongly) start a run
    ran = session.ran_since(started)
    score.add(not ran, f"probe: engine runs started {[job.job_id for job in ran]}")
    return score
