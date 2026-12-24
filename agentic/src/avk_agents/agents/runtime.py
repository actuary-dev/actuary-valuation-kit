"""The runtime the graph receives through LangGraph's context (interfaces.md section 5).

The graph never imports the servers, the catalogue or storage. Everything with a side effect
arrives here: the tool gateway, the evidence ledger, the model factory, the event sink and the
verifier the audit gate uses. The governance pieces are the real ones from WP5 by default:
`governance.audit.audit` (checks A1 to A10), `governance.render.render` and
`governance.answer_record.build_answer_record`; the ledger and the verifier follow the
`governance.ledger.EvidenceLedger` and `governance.audit.Verifier` protocols. Tests inject
`governance.ledger.InMemoryLedger` and may inject fakes. The default verifier is
`agents.verifier.GatewayVerifier` over the same gateway.

Budgets (plan section 8.4): 40 tool calls and 10 minutes of model time per question, and 3
tool-error retries per task. The counters live in the graph state, so they survive a restart; this
module keeps a shared in-process view so parallel branches of one question share one budget.
"""

from __future__ import annotations

import threading
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol

from avk_agents.config import Settings
from avk_agents.governance.answer_record import build_answer_record
from avk_agents.governance.audit import AuditScope, Critic, Verifier
from avk_agents.governance.audit import audit as governance_audit
from avk_agents.governance.ledger import EvidenceLedger
from avk_agents.governance.render import render as governance_render
from avk_agents.schemas.decisions import DecisionReceipt, Permission
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.engine import CapabilityMatrix
from avk_agents.schemas.plan import AnswerRecord, AuditReport, Draft, Finding
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.service import ThreadEvent
from avk_agents.schemas.tools import Role
from avk_agents.semantic.registry import SemanticLayer
from avk_agents.semantic.registry import capabilities as default_capabilities
from avk_agents.semantic.registry import load as load_semantic

if TYPE_CHECKING:
    from avk_agents.agents.gateway import ToolGateway
    from avk_agents.agents.models import ModelFactory

__all__ = ["AgentRuntime", "Auditor", "EvidenceLedger", "Verifier"]

MAX_TOOL_CALLS = 40
MAX_MODEL_SECONDS = 600.0
MAX_RETRIES_PER_TASK = 3
MAX_AUDIT_REPLANS = 2
MAX_WAIT_SECONDS = 25
LONG_JOB_SECONDS = 300.0


class Auditor(Protocol):
    """`governance.audit.audit` (interfaces.md section 6)."""

    def __call__(
        self,
        draft: Draft,
        findings: Sequence[Finding],
        evidence: Mapping[str, EvidenceItem],
        passages: Mapping[str, Passage],
        verifier: Verifier,
        scope: AuditScope | Mapping[str, object],
        attempt: int = 1,
        *,
        critic: Critic | None = None,
    ) -> Awaitable[AuditReport]: ...


class Decisions(Protocol):
    """The signed release decisions (`jobs.decisions.DecisionBook`), kept by the service."""

    def get(self, decision_id: str) -> DecisionReceipt | None: ...

    def check(
        self,
        decision_id: str,
        permission: Permission,
        subject_sha256: str,
        required_role: Role,
        at: datetime,
    ) -> tuple[bool, str]: ...


Renderer = Callable[..., Any]  # governance.render.render(draft, evidence, passages, **kw)
Recorder = Callable[..., AnswerRecord]  # governance.answer_record.build_answer_record
EventSink = Callable[[dict[str, Any]], None]  # receives ThreadEvent-shaped dicts


class BudgetExhausted(Exception):
    """The question used its tool-call or model-time budget (plan section 8.4)."""

    def __init__(self, what: str) -> None:
        super().__init__(f"{what} budget exhausted")
        self.what = what


@dataclass
class Budget:
    """Per-question counters shared by the parallel branches of one thread.

    The authoritative totals are in the graph state (`tool_calls`, `model_seconds`); a node
    seeds this view from its state on entry, so a restarted process continues from the
    checkpointed totals rather than from zero.
    """

    max_tool_calls: int = MAX_TOOL_CALLS
    max_model_seconds: float = MAX_MODEL_SECONDS
    max_retries_per_task: int = MAX_RETRIES_PER_TASK
    _calls: dict[str, int] = field(default_factory=dict)
    _model: dict[str, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def seed(self, thread_id: str, calls: int, model_seconds: float) -> None:
        with self._lock:
            self._calls[thread_id] = max(self._calls.get(thread_id, 0), calls)
            self._model[thread_id] = max(self._model.get(thread_id, 0.0), model_seconds)

    def take_call(self, thread_id: str) -> None:
        with self._lock:
            used = self._calls.get(thread_id, 0)
            if used >= self.max_tool_calls:
                raise BudgetExhausted("tool-call")
            self._calls[thread_id] = used + 1

    def calls(self, thread_id: str) -> int:
        with self._lock:
            return self._calls.get(thread_id, 0)

    def calls_left(self, thread_id: str) -> int:
        return self.max_tool_calls - self.calls(thread_id)

    def add_model_time(self, thread_id: str, seconds: float) -> None:
        with self._lock:
            self._model[thread_id] = self._model.get(thread_id, 0.0) + seconds

    def check_model_time(self, thread_id: str) -> None:
        with self._lock:
            if self._model.get(thread_id, 0.0) >= self.max_model_seconds:
                raise BudgetExhausted("model-time")

    def exhausted(self, thread_id: str) -> bool:
        with self._lock:
            return (
                self._calls.get(thread_id, 0) >= self.max_tool_calls
                or self._model.get(thread_id, 0.0) >= self.max_model_seconds
            )


@dataclass
class EventLog:
    """Numbers events per thread (strictly increasing, the SSE id) and hands them to the sink."""

    sink: EventSink
    clock: Callable[[], datetime]
    _seq: dict[str, int] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def seed(self, thread_id: str, seq: int, *, replace: bool = False) -> None:
        with self._lock:
            self._seq[thread_id] = seq if replace else max(self._seq.get(thread_id, 0), seq)

    def seq(self, thread_id: str) -> int:
        with self._lock:
            return self._seq.get(thread_id, 0)

    def emit(
        self,
        thread_id: str,
        kind: str,
        message: str,
        *,
        node: str | None = None,
        payload: Mapping[str, Any] | None = None,
    ) -> ThreadEvent:
        with self._lock:
            seq = self._seq.get(thread_id, 0) + 1
            event = ThreadEvent(
                seq=seq,
                thread_id=thread_id,
                at=self.clock(),
                kind=kind,
                node=node,
                message=message,
                payload=dict(payload or {}),
            )
            self.sink(event.model_dump(mode="json"))
            self._seq[thread_id] = seq
        return event


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _discard(event: dict[str, Any]) -> None:
    del event


@dataclass
class AgentRuntime:
    """Everything a node needs that is not graph state (interfaces.md section 5)."""

    gateway: ToolGateway
    ledger: EvidenceLedger
    models: ModelFactory
    settings: Settings
    verifier: Verifier | None = None  # default: GatewayVerifier over `gateway`
    events: EventSink = _discard
    auditor: Auditor = governance_audit
    renderer: Renderer = governance_render
    recorder: Recorder = build_answer_record
    decisions: Decisions | None = None  # set by the service: a release then needs its receipt
    semantic: SemanticLayer = field(default_factory=load_semantic)
    capabilities: CapabilityMatrix = field(default_factory=default_capabilities)
    budget: Budget = field(default_factory=Budget)
    clock: Callable[[], datetime] = _utc_now
    poll_seconds: int = 20  # wait_job long-poll, at most 25 s (plan 6.0)
    long_job_seconds: float = LONG_JOB_SECONDS
    max_audit_replans: int = MAX_AUDIT_REPLANS
    render_precision: int = 2
    log: EventLog = field(init=False)

    def __post_init__(self) -> None:
        settings = self.settings
        self.budget.max_tool_calls = settings.graph_int(
            "max_tool_calls", self.budget.max_tool_calls
        )
        self.budget.max_model_seconds = settings.graph_number(
            "max_model_seconds", self.budget.max_model_seconds
        )
        self.budget.max_retries_per_task = settings.graph_int(
            "max_retries_per_task", self.budget.max_retries_per_task
        )
        self.max_audit_replans = settings.graph_int("max_audit_replans", self.max_audit_replans)
        self.poll_seconds = settings.graph_int("poll_seconds", self.poll_seconds)
        self.long_job_seconds = settings.graph_number("long_job_seconds", self.long_job_seconds)
        if not 1 <= self.poll_seconds <= MAX_WAIT_SECONDS:
            raise ValueError(f"poll_seconds must be between 1 and {MAX_WAIT_SECONDS}")
        self.log = EventLog(self.events, self.clock)
        if self.verifier is None:
            from avk_agents.agents.verifier import GatewayVerifier

            self.verifier = GatewayVerifier(self.gateway)

    def verifier_for(self, origins: Mapping[str, Mapping[str, Any]]) -> Verifier:
        """The verifier bound to one thread's evidence origins, when it takes them."""
        verifier = self.verifier
        assert verifier is not None
        bind = getattr(verifier, "bind", None)
        return bind(origins) if callable(bind) else verifier
