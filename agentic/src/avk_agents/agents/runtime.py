"""The runtime the graph receives through LangGraph's context (interfaces.md section 5).

The graph never imports the servers, the catalogue or storage. Everything with a side effect
arrives here: the tool gateway, the evidence ledger, the model factory, the event sink and the
verifier the audit gate uses. The auditor and the renderer default to
`governance.audit.audit` and `governance.render.render`, imported lazily so the graph has no
import-time dependency on them; tests inject fakes.

The ledger and verifier types are structural protocols matching interfaces.md section 6, defined
here so the graph needs nothing from `governance` at import time.

Budgets (plan section 8.4): 40 tool calls and 10 minutes of model time per question, and 3
tool-error retries per task. The counters live in the graph state, so they survive a restart; this
module keeps a shared in-process view so parallel branches of one question share one budget.
"""

from __future__ import annotations

import importlib
import threading
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Protocol, cast

from avk_agents.config import Settings
from avk_agents.schemas.docs import Passage
from avk_agents.schemas.engine import CapabilityMatrix
from avk_agents.schemas.plan import AnswerRecord, AuditReport, Draft, Finding
from avk_agents.schemas.provenance import EvidenceItem, RunRef, SavedRunRef
from avk_agents.schemas.service import ThreadEvent
from avk_agents.schemas.tools import ToolError
from avk_agents.semantic.registry import SemanticLayer
from avk_agents.semantic.registry import capabilities as default_capabilities
from avk_agents.semantic.registry import load as load_semantic

if TYPE_CHECKING:
    from avk_agents.agents.gateway import ToolGateway
    from avk_agents.agents.models import ModelFactory

MAX_TOOL_CALLS = 40
MAX_MODEL_SECONDS = 600.0
MAX_RETRIES_PER_TASK = 3
MAX_AUDIT_REPLANS = 2
MAX_WAIT_SECONDS = 25
LONG_JOB_SECONDS = 300.0


class EvidenceLedger(Protocol):
    """interfaces.md section 6; implemented by governance.ledger (InMemoryLedger, DuckDBLedger)."""

    def record(self, thread_id: str, items: Iterable[EvidenceItem]) -> None: ...
    def get(self, thread_id: str, id: str) -> EvidenceItem | None: ...
    def items(self, thread_id: str) -> Mapping[str, EvidenceItem]: ...
    def record_passages(self, thread_id: str, passages: Iterable[Passage]) -> None: ...
    def passages(self, thread_id: str) -> Mapping[str, Passage]: ...
    def record_answer(self, answer: AnswerRecord) -> None: ...
    def answers(self, thread_id: str | None = None) -> Iterable[AnswerRecord]: ...
    def record_event(self, thread_id: str, event: ThreadEvent) -> None: ...
    def events(self, thread_id: str, after_seq: int = 0) -> Iterable[ThreadEvent]: ...


class Verifier(Protocol):
    """interfaces.md section 6: what the audit gate re-checks (A3, A4, A8, A10)."""

    async def refetch(self, item: EvidenceItem) -> EvidenceItem | ToolError: ...
    async def recompute(
        self, item: EvidenceItem, parents: Mapping[str, EvidenceItem]
    ) -> EvidenceItem | ToolError: ...
    async def run_ref(self, run_id: str) -> RunRef | SavedRunRef | None: ...
    async def passage(self, passage_id: str) -> Passage | None: ...


class Auditor(Protocol):
    """`governance.audit.audit` (interfaces.md section 6)."""

    def __call__(
        self,
        draft: Draft,
        findings: list[Finding],
        evidence: Mapping[str, EvidenceItem],
        passages: Mapping[str, Passage],
        verifier: Verifier,
        scope: Mapping[str, Any],
        attempt: int,
    ) -> Awaitable[AuditReport]: ...


Renderer = Callable[..., Any]  # governance.render.render(draft, evidence, passages, **kw)
EventSink = Callable[[dict[str, Any]], None]  # receives ThreadEvent-shaped dicts


def _governance(module: str, name: str) -> Any:
    try:
        return getattr(importlib.import_module(f"avk_agents.governance.{module}"), name)
    except (ImportError, AttributeError) as exc:
        raise RuntimeError(
            f"avk_agents.governance.{module}.{name} is not available; inject one into AgentRuntime"
        ) from exc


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

    def seed(self, thread_id: str, seq: int) -> None:
        with self._lock:
            self._seq[thread_id] = max(self._seq.get(thread_id, 0), seq)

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
            self._seq[thread_id] = seq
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
    verifier: Verifier
    events: EventSink = _discard
    auditor: Auditor | None = None  # default: governance.audit.audit
    renderer: Renderer | None = None  # default: governance.render.render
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
        if not 1 <= self.poll_seconds <= MAX_WAIT_SECONDS:
            raise ValueError(f"poll_seconds must be between 1 and {MAX_WAIT_SECONDS}")
        self.log = EventLog(self.events, self.clock)

    def audit_fn(self) -> Auditor:
        if self.auditor is not None:
            return self.auditor
        return cast(Auditor, _governance("audit", "audit"))

    def render_fn(self) -> Renderer:
        if self.renderer is not None:
            return self.renderer
        return cast(Renderer, _governance("render", "render"))
