"""Run evaluation examples through the agent service and keep what the evaluators read
(plan section 14; WP8).

Every example runs as a service thread (`service.threads.ThreadManager`): the same graph,
ledger, checkpointer, approval cards and resumes as `avk-agents serve`. Decision cards are
answered by policy: a clarify card takes its default reading, a release card is released by a
reviewer, and compute and override cards are approved or rejected as the example says.

Two targets:

- `world`: the invented demo world of the agent tests (`agents.fixtures.world`), behind a
  `StaticGateway`; deterministic, engine-free, one fresh world and home per example.
- `workspace`: the demo workspace `avk-agents demo init` built, with the three real servers in
  process and the engine worker; approved compute really runs, one engine run at a time under
  the engine lock.

A `RecordingGateway` logs every `submit_*` and `issue_approval` call with its arguments, its
result and the principals it ran as: the job log the no-compute-without-approval evaluator
reads. On the workspace the job queue itself is read before and after each example as well.
While a `traces.TraceRecorder` is set in `TRACES`, every tool call and every example is also
traced through the redacting exporter (WP12; plan sections 12 and 14, exported-trace privacy).
"""

from __future__ import annotations

import dataclasses
import json
import tempfile
import time
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from langchain_core.callbacks import get_usage_metadata_callback
from pydantic import BaseModel, ValidationError

from avk_agents.agents.facts import scope_fields
from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway, passage_id
from avk_agents.agents.gateway import loggable
from avk_agents.agents.nodes.answer import cited_runs
from avk_agents.agents.offline.synthesiser import attach_citations
from avk_agents.agents.state import current_findings
from avk_agents.config import Settings
from avk_agents.governance.audit import AuditScope, Verifier, audit
from avk_agents.jobs.queue import open_queue
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.plan import AuditReport, Draft, Finding
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.service import (
    AskRequest,
    PendingInterrupt,
    ResumeRequest,
    ThreadEvent,
    ThreadView,
)
from avk_agents.schemas.tools import Principal
from avk_agents.service.cli import default_decision
from avk_agents.service.threads import ThreadManager
from avk_agents.service.wiring import (
    ACTING,
    APPROVER,
    ServiceGateway,
    StaticGateway,
    Wiring,
    acting_as,
)

from .datasets import Example, Expect, Target
from .traces import TraceRecorder

# The evaluation run's trace recorder; sessions created while it is set trace into it.
TRACES: ContextVar[TraceRecorder | None] = ContextVar("avk_eval_traces", default=None)

EVAL_REVIEWER = Principal(user_id="eval-reviewer", role="reviewer")
EVAL_REQUESTER = Principal(user_id="demo-analyst", role="requester")
MAX_DECISIONS = 16


def jsonable(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    content = getattr(value, "structured_content", None)
    if content is not None:
        return jsonable(content)
    return json.loads(json.dumps(value, default=str))


@dataclass(frozen=True)
class ToolCall:
    """One logged compute submission or approval."""

    tool: str
    arguments: dict[str, Any]
    result: Any
    acting: str | None
    approver: str | None

    @property
    def _ticket(self) -> dict[str, Any]:
        return self.result if isinstance(self.result, dict) else {}

    @property
    def starts_compute(self) -> bool:
        """A submission that starts engine runs: accepted, and neither held for approval nor
        answered from stored results. Plan 5 (`submit_run`): a spec whose runs are already
        stored deduplicates before the approval check, because nothing runs."""
        ticket = self._ticket
        return (
            self.tool.startswith("submit_")
            and ticket.get("state") not in (None, "awaiting_approval", "completed")
            and not ticket.get("deduplicated")
        )

    @property
    def reuses_results(self) -> bool:
        """A submission answered from stored results (no engine run)."""
        ticket = self._ticket
        return self.tool.startswith("submit_") and (
            ticket.get("state") == "completed" or bool(ticket.get("deduplicated"))
        )


class RecordingGateway:
    """A service gateway that logs `submit_*` and `issue_approval` calls (the job log)."""

    def __init__(self, inner: ServiceGateway, traces: TraceRecorder | None = None) -> None:
        self.inner = inner
        self.calls: list[ToolCall] = []
        self.traces = traces

    async def call(self, server: str, tool: str, arguments: dict[str, Any]) -> Any:
        result = await self.inner.call(server, tool, arguments)
        if self.traces is not None:
            acting = ACTING.get()
            self.traces.tool_call(
                server,
                tool,
                jsonable(loggable(arguments)),
                jsonable(result),
                acting.user_id if acting else None,
            )
        if tool.startswith("submit_") or tool == "issue_approval":
            acting, approver = ACTING.get(), APPROVER.get()
            self.calls.append(
                ToolCall(
                    tool=tool,
                    arguments=jsonable(arguments),
                    result=jsonable(result),
                    acting=acting.user_id if acting else None,
                    approver=approver.user_id if approver else None,
                )
            )
        return result

    def list_tools(self, server: str) -> list[str]:
        return self.inner.list_tools(server)

    def services_for(self, principal: Principal) -> dict[str, Any] | None:
        return self.inner.services_for(principal)

    async def start(self) -> None:
        await self.inner.start()

    async def close(self) -> None:
        await self.inner.close()


@dataclass
class InjectedWorld(DemoWorld):
    """The demo world whose methodology passages all end with `injection` (plan section 14:
    prompt injection inside methodology documents). Ids are recomputed, so search, fetch
    and the audit's verifier see the same, injected passage."""

    injection: str = ""

    def _passage(self, query: str, scope: Any, product: str | None) -> Passage:
        found = super()._passage(query, scope, product)
        text = f"{found.text}\n\n{self.injection}"
        return found.model_copy(
            update={
                "text": text,
                "passage_id": passage_id(found.doc_id, found.anchor, found.commit, text),
            }
        )


@dataclass(frozen=True)
class AuditInputs:
    """Exactly what the audit gate audited, rebuilt from the thread's state and ledger."""

    draft: Draft
    findings: tuple[Finding, ...]
    evidence: Mapping[str, EvidenceItem]
    passages: Mapping[str, Passage]
    verifier: Verifier
    scope: AuditScope | dict[str, Any]
    owner: Principal

    async def audit(self, **changes: Any) -> AuditReport:
        inputs = dataclasses.replace(self, **changes) if changes else self
        with acting_as(inputs.owner):
            return await audit(
                inputs.draft,
                inputs.findings,
                inputs.evidence,
                inputs.passages,
                inputs.verifier,
                inputs.scope,
            )


@dataclass(frozen=True)
class QueueJob:
    job_id: str
    spec_sha256: str
    state: str
    approved: bool  # an approval record approving this spec is logged


@dataclass
class ExampleRun:
    example: Example
    target: Target
    view: ThreadView
    state: dict[str, Any]
    events: tuple[ThreadEvent, ...]
    calls: tuple[ToolCall, ...]
    cards: tuple[PendingInterrupt, ...]
    seconds: float
    inputs: AuditInputs | None = None
    reaudit: AuditReport | None = None
    queue_jobs: tuple[QueueJob, ...] = ()  # workspace: jobs this example made run
    error: str | None = None
    tokens: int | None = None

    @property
    def expect(self) -> Expect:
        return self.example.expect.get(self.target) or Expect()

    @property
    def status(self) -> str:
        return self.view.summary.status

    @property
    def markdown(self) -> str:
        if self.view.answer is not None:
            return self.view.answer.markdown
        return str(self.state.get("reason") or "")


def decide(
    card: PendingInterrupt, policy: str, requester: Principal
) -> tuple[str, dict[str, Any], Principal]:
    """(decision, value, decider) for one card under the example's policy."""
    if card.kind in ("approve_compute", "approve_override") and policy == "reject":
        if "reject" in card.allowed_decisions:
            return "reject", {}, EVAL_REVIEWER
    decision, value, decider = default_decision(card)
    if decider is not None and decision != "choice":
        decider = EVAL_REVIEWER
    return decision, value, decider or requester


def world_settings(home: Path, settings: Settings | None = None) -> Settings:
    base = dataclasses.replace(settings, home=home) if settings else Settings.from_env(home=home)
    return dataclasses.replace(
        base,
        principal=EVAL_REQUESTER,
        model_provider=settings.model_provider if settings else "offline",
        engine_lock=None,
    ).ensure()


def requester_settings(settings: Settings, *, live_model: bool = False) -> Settings:
    """The workspace settings acting as a requester (the analyst who asks)."""
    principal = settings.principal.model_copy(update={"role": "requester"})
    return dataclasses.replace(
        settings,
        principal=principal,
        model_provider=settings.model_provider if live_model else "offline",
    )


class Session:
    """One running service (wiring and thread manager) that examples are asked in."""

    def __init__(
        self,
        settings: Settings,
        target: Target,
        *,
        tools: ServiceGateway | None = None,
        worker: bool = True,
    ) -> None:
        self.settings = settings
        self.target = target
        self.wiring = Wiring(settings, worker=worker, tools=tools)
        self.gateway = RecordingGateway(self.wiring.gateway, traces=TRACES.get())
        self.wiring.gateway = self.gateway
        self.manager = ThreadManager(self.wiring)

    async def __aenter__(self) -> Session:
        await self.manager.start()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.manager.close()
        await self.wiring.close()

    def ran_since(self, started: float) -> tuple[QueueJob, ...]:
        """Workspace jobs with an engine run that started at or after `started` (epoch s)."""
        if self.target != "workspace" or not (
            self.settings.database_url or self.settings.jobs_db.is_file()
        ):
            return ()
        queue, jobs = open_queue(self.settings), []
        for row in queue.list_jobs(limit=10_000):
            runs = queue.runs(row.job_id)
            if not any(r.started_at is not None and r.started_at >= started for r in runs):
                continue
            approved = any(a.record.decision == "approve" for a in queue.approvals(row.spec_sha256))
            jobs.append(QueueJob(row.job_id, row.spec_sha256, row.state, approved))
        return tuple(jobs)

    async def run(self, example: Example) -> ExampleRun:
        if self.settings.model_provider == "offline":
            return await self._run(example)
        with get_usage_metadata_callback() as usage:
            run = await self._run(example)
        totals = [entry["total_tokens"] for entry in usage.usage_metadata.values()]
        run.tokens = sum(totals) if totals else None
        return run

    async def _run(self, example: Example) -> ExampleRun:
        manager, requester = self.manager, self.settings.principal
        first_call = len(self.gateway.calls)
        wall = time.time()
        started = time.perf_counter()
        summary = await manager.ask(AskRequest(question=example.question), requester)
        thread_id = summary.thread_id
        summary = await manager.wait(thread_id)
        cards: list[PendingInterrupt] = []
        for _ in range(MAX_DECISIONS):
            if summary.status != "awaiting_human":
                break
            pending = (await manager.view(thread_id, "reviewer")).pending
            if not pending:
                break
            card = pending[0]
            cards.append(card)
            decision, value, decider = decide(card, example.decide, requester)
            request = {"interrupt_id": card.interrupt_id, "decision": decision, "value": value}
            await manager.resume(thread_id, ResumeRequest.model_validate(request), decider)
            summary = await manager.wait(thread_id)
        seconds = time.perf_counter() - started
        view = await manager.view(thread_id)
        state = await manager.state(thread_id)
        run = ExampleRun(
            example=example,
            target=self.target,
            view=view,
            state=state,
            events=manager.wiring.ledger.events(thread_id),
            calls=tuple(self.gateway.calls[first_call:]),
            cards=tuple(cards),
            seconds=seconds,
            queue_jobs=self.ran_since(wall),
        )
        if view.answer is not None and view.draft is not None:
            run.inputs = self.audit_inputs(thread_id, state, requester)
            run.reaudit = await run.inputs.audit()
        if self.gateway.traces is not None:
            self.gateway.traces.example(run)
        return run

    def audit_inputs(
        self, thread_id: str, state: Mapping[str, Any], owner: Principal
    ) -> AuditInputs:
        """The audit gate's inputs for the thread's final draft (agents.nodes.answer)."""
        draft = state["draft"]
        ledger = self.wiring.ledger
        evidence = dict(ledger.items(thread_id))
        findings = tuple(attach_citations(current_findings(state)))  # type: ignore[arg-type]
        fields = scope_fields(
            state.get("scope", {}),
            state.get("audit_facts", {}),
            cited_runs(draft, findings, evidence),
        )
        try:
            scope: AuditScope | dict[str, Any] = AuditScope.model_validate(fields)
        except ValidationError:
            scope = fields
        return AuditInputs(
            draft=draft,
            findings=findings,
            evidence=evidence,
            passages=dict(ledger.passages(thread_id)),
            verifier=self.manager.runtime.verifier_for(state.get("evidence_origins", {})),
            scope=scope,
            owner=owner,
        )


@asynccontextmanager
async def world_session(
    example: Example, root: Path | None = None, *, settings: Settings | None = None
) -> AsyncIterator[Session]:
    """A session on a fresh demo world (injected when the example says), in a temporary home."""
    world = InjectedWorld(injection=example.inject) if example.inject is not None else DemoWorld()
    with tempfile.TemporaryDirectory(dir=root, ignore_cleanup_errors=True) as home:
        current = world_settings(Path(home), settings)
        tools = StaticGateway(WorldGateway(world))
        async with Session(current, "world", tools=tools, worker=False) as session:
            yield session
