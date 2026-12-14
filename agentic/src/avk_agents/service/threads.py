"""Threads: the analysis graph in background tasks, its events persisted and streamed (WP8).

Plan sections 8.1, 8.5 and 12; interfaces.md section 7. `ThreadManager` runs each question's
graph in an asyncio task on the service's event loop:

- every event the graph emits is appended to the ledger (`DuckDBLedger.record_event`) and
  handed to the thread's live subscribers (the SSE stream), so a reconnecting client replays
  from its cursor and nothing is lost between the two;
- an interrupt leaves the thread `awaiting_human` with its checkpoint; `resume` answers it
  with `Command(resume=...)` after checking the decision and the decider's role;
- the checkpointer (`AsyncSqliteSaver`) and a small SQLite table of thread summaries survive a
  restart: `start` resumes every thread that was `running` from its last checkpoint and seeds
  the event sequence from the ledger, so sequence numbers stay strictly increasing.

A follow-up question on a finished thread starts a new turn: the same public thread id and
event sequence, a fresh graph state under the checkpoint key `<thread>:<turn>`.

Tool calls run as the thread's owner (entitlements and G-9 bind to them); an approval card's
`issue_approval` runs as the person who decided it (`wiring.acting_as`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import threading
import time
import uuid
from collections.abc import AsyncIterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langchain_core.callbacks import get_usage_metadata_callback
from langgraph.types import Command

from avk_agents.agents.graph import build_graph
from avk_agents.agents.interrupts import is_hitl, pending_from, resume_for
from avk_agents.agents.state import AnalysisState, ComputeRequest, initial_state
from avk_agents.schemas.plan import AnswerRecord, ThreadStatus, Verdict
from avk_agents.schemas.provenance import Frozen
from avk_agents.schemas.service import (
    AskRequest,
    JobView,
    PendingInterrupt,
    ResumeRequest,
    ThreadEvent,
    ThreadSummary,
    ThreadView,
)
from avk_agents.schemas.tools import Principal

from .online import record_score
from .wiring import Wiring, acting_as

log = logging.getLogger(__name__)

RECURSION_LIMIT = 300
SCORE_DRAIN_SECONDS = 30.0  # online scores still pending at shutdown (plan §14)
FINISHED: frozenset[str] = frozenset({"answered", "insufficient_evidence", "refused", "failed"})
DECIDERS = {"requester": {"requester", "reviewer", "admin"}, "reviewer": {"reviewer", "admin"}}


class ThreadError(Exception):
    """A request the thread cannot take: HTTP status and a message for the client."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


class ThreadRecord(Frozen):
    """One row of the thread table: the summary plus what a restart needs."""

    thread_id: str
    question: str
    status: ThreadStatus
    verdict: Verdict | None = None
    created_at: datetime
    updated_at: datetime
    owner: Principal
    tags: tuple[str, ...] = ()
    turn: int = 1
    turn_after_seq: int = 0
    active_seconds: float = 0.0
    model_tokens: int | None = None

    def summary(self) -> ThreadSummary:
        return ThreadSummary(
            thread_id=self.thread_id,
            question=self.question,
            status=self.status,
            verdict=self.verdict,
            created_at=self.created_at,
            updated_at=self.updated_at,
            user_id=self.owner.user_id,
        )


class ThreadStore:
    """Thread summaries in SQLite (`<home>/threads.sqlite`), one JSON record per thread."""

    def __init__(self, path: Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        with self._lock, self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS threads ("
                "thread_id TEXT PRIMARY KEY, updated_at TEXT NOT NULL, record TEXT NOT NULL)"
            )

    def put(self, record: ThreadRecord) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO threads VALUES (?, ?, ?) ON CONFLICT(thread_id) DO UPDATE SET "
                "updated_at = excluded.updated_at, record = excluded.record",
                [record.thread_id, record.updated_at.isoformat(), record.model_dump_json()],
            )

    def get(self, thread_id: str) -> ThreadRecord | None:
        with self._lock:
            row = self._db.execute(
                "SELECT record FROM threads WHERE thread_id = ?", [thread_id]
            ).fetchone()
        return ThreadRecord.model_validate_json(row[0]) if row else None

    def all(self) -> list[ThreadRecord]:
        with self._lock:
            rows = self._db.execute(
                "SELECT record FROM threads ORDER BY updated_at DESC"
            ).fetchall()
        return [ThreadRecord.model_validate_json(row[0]) for row in rows]

    def close(self) -> None:
        with self._lock:
            self._db.close()


def _now() -> datetime:
    return datetime.now(UTC)


def _config(record: ThreadRecord, recursion_limit: int = RECURSION_LIMIT) -> dict[str, Any]:
    key = record.thread_id if record.turn == 1 else f"{record.thread_id}:{record.turn}"
    return {"configurable": {"thread_id": key}, "recursion_limit": recursion_limit}


def job_views(compute: Mapping[str, ComputeRequest]) -> tuple[JobView, ...]:
    """The jobs a thread requested, as the frontend shows them (interfaces.md section 7)."""
    return tuple(
        JobView(
            job_id=request.job_id,
            task_id=request.task_id,
            state=request.job_state or request.status,
            stage=None,
            run_ids=request.run_ids,
            elapsed_seconds=0.0,
            estimate_seconds=request.estimate.estimated_seconds if request.estimate else None,
            error=request.error,
        )
        for request in compute.values()
        if request.job_id is not None
    )


class ThreadManager:
    """Start, resume, recover and observe analysis threads (interfaces.md section 7)."""

    def __init__(self, wiring: Wiring, *, online_evaluation: bool = False) -> None:
        self.wiring = wiring
        self._store: ThreadStore | None = None
        self.runtime = wiring.runtime(self._sink)
        self.recursion_limit = wiring.settings.graph_int("step_limit", RECURSION_LIMIT)
        self.graph: Any = None
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._online_evaluation = online_evaluation
        self._scores: dict[str, asyncio.Task[None]] = {}
        self._waiters: dict[str, set[asyncio.Queue[ThreadEvent]]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None

    @property
    def store(self) -> ThreadStore:
        """The thread table, opened on first use (building the app touches no file)."""
        if self._store is None:
            self._store = ThreadStore(self.wiring.settings.home / "threads.sqlite")
        return self._store

    # Lifecycle ----------------------------------------------------------------------------

    async def start(self) -> None:
        """Build the graph on the wiring's checkpointer and resume interrupted runs."""
        self._loop = asyncio.get_running_loop()
        await self.wiring.start()
        self.graph = build_graph(self.wiring.checkpointer)
        for record in self.store.all():
            self._seed(record.thread_id)
            if record.status == "running":
                log.info("resuming thread %s from its checkpoint", record.thread_id)
                self._launch(record, None)

    async def close(self) -> None:
        for task in list(self._tasks.values()):
            task.cancel()
        for task in list(self._tasks.values()):
            try:
                await task
            except BaseException:  # cancelled; the checkpoint keeps its progress
                pass
        self._tasks.clear()
        if self._scores:
            # Drain pending online scores, bounded: a stuck scorer must not hold the shutdown.
            _, stuck = await asyncio.wait(self._scores.values(), timeout=SCORE_DRAIN_SECONDS)
            for task in stuck:
                task.cancel()
        if self._store is not None:
            self._store.close()
            self._store = None

    def _seed(self, thread_id: str) -> None:
        events = self.wiring.ledger.events(thread_id)
        if events:
            self.runtime.log.seed(thread_id, events[-1].seq)

    # Events -------------------------------------------------------------------------------

    def _sink(self, payload: dict[str, Any]) -> None:
        event = ThreadEvent.model_validate(payload)
        self.wiring.ledger.record_event(event.thread_id, event)
        loop = self._loop
        for queue in tuple(self._waiters.get(event.thread_id, ())):
            if loop is not None and loop.is_running():
                loop.call_soon_threadsafe(queue.put_nowait, event)
            else:  # pragma: no cover - only without a running loop
                queue.put_nowait(event)

    def _emit(self, thread_id: str, kind: str, message: str, **payload: Any) -> None:
        self.runtime.log.emit(thread_id, kind, message, node="service", payload=payload)

    def events(self, thread_id: str, after: int = 0) -> tuple[ThreadEvent, ...]:
        self._record(thread_id)
        return self.wiring.ledger.events(thread_id, after)

    async def stream(self, thread_id: str, after: int = 0) -> AsyncIterator[ThreadEvent]:
        """Every event after `after`, then live ones; ends when the thread stops running."""
        self._record(thread_id)
        queue: asyncio.Queue[ThreadEvent] = asyncio.Queue()
        self._waiters.setdefault(thread_id, set()).add(queue)
        try:
            cursor = after
            for event in self.wiring.ledger.events(thread_id, cursor):
                cursor = event.seq
                yield event
            while True:
                if thread_id not in self._tasks and queue.empty():
                    return
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15.0)
                except TimeoutError:
                    continue
                if event.seq > cursor:
                    cursor = event.seq
                    yield event
        finally:
            self._waiters.get(thread_id, set()).discard(queue)

    # Questions and decisions ----------------------------------------------------------------

    def _record(self, thread_id: str) -> ThreadRecord:
        record = self.store.get(thread_id)
        if record is None:
            raise ThreadError(404, "No thread has this id.")
        return record

    async def ask(self, request: AskRequest, principal: Principal) -> ThreadSummary:
        if principal.role not in ("requester", "reviewer", "admin"):
            raise ThreadError(403, "A requester or reviewer can submit a question.")
        now = _now()
        previous = self.store.get(request.thread_id) if request.thread_id else None
        if previous is not None:
            if previous.status == "running" or previous.thread_id in self._tasks:
                raise ThreadError(409, "The thread is already running.")
            if previous.status == "awaiting_human":
                raise ThreadError(409, "Resolve the pending decision before continuing.")
            record = previous.model_copy(
                update={
                    "question": request.question,
                    "status": "running",
                    "verdict": None,
                    "updated_at": now,
                    "owner": principal,
                    "tags": request.tags,
                    "turn": previous.turn + 1,
                    "turn_after_seq": self.runtime.log.seq(previous.thread_id),
                    "active_seconds": 0.0,
                    "model_tokens": None,
                }
            )
        else:
            record = ThreadRecord(
                thread_id=request.thread_id or f"thr_{uuid.uuid4().hex[:16]}",
                question=request.question,
                status="running",
                created_at=now,
                updated_at=now,
                owner=principal,
                tags=request.tags,
            )
        self.store.put(record)
        self._seed(record.thread_id)
        self._emit(record.thread_id, "status", "Question received", turn=record.turn)
        state = initial_state(
            request.question,
            thread_id=record.thread_id,
            user=principal.model_dump(mode="json"),
            tags=request.tags,
        )
        self._launch(record, state)
        return record.summary()

    async def resume(
        self, thread_id: str, request: ResumeRequest, principal: Principal
    ) -> ThreadSummary:
        record = self._record(thread_id)
        if thread_id in self._tasks:
            raise ThreadError(409, "The thread is running; wait for its decision card.")
        raw = await self._raw_interrupts(record)
        found = next((value for key, value in raw if key == request.interrupt_id), None)
        if found is None:
            raise ThreadError(409, "This decision is no longer pending.")
        card = pending_from(found, thread_id=thread_id, interrupt_id=request.interrupt_id)
        if request.decision not in card["allowed_decisions"]:
            raise ThreadError(422, f"Decide one of: {', '.join(card['allowed_decisions'])}.")
        required = card.get("required_role", "requester")
        if principal.role not in DECIDERS.get(required, set()):
            raise ThreadError(403, f"Only a {required} can decide this card.")
        if (
            required == "requester"
            and principal.role == "requester"
            and principal.user_id != record.owner.user_id
        ):
            raise ThreadError(403, "Only the person who asked, or a reviewer, can decide this.")
        user = principal.model_dump(mode="json")
        value: Any
        if is_hitl(found):
            value = resume_for(found, request.decision, choice=request.value, note=request.note)
        else:
            value = {
                "decision": request.decision,
                "value": dict(request.value),
                "note": request.note,
                "user": user,
            }
        updated = record.model_copy(update={"status": "running", "updated_at": _now()})
        self.store.put(updated)
        self._emit(thread_id, "status", f"Decision received: {request.decision}")
        self._launch(updated, Command(resume=value), approver=principal)
        return updated.summary()

    def _launch(
        self, record: ThreadRecord, payload: Any, *, approver: Principal | None = None
    ) -> None:
        task = asyncio.create_task(
            self._drive(record, payload, approver), name=f"thread-{record.thread_id}"
        )
        self._tasks[record.thread_id] = task

    async def _drive(self, record: ThreadRecord, payload: Any, approver: Principal | None) -> None:
        started = time.perf_counter()
        try:
            if self._online_evaluation and not self.runtime.models.offline:
                with get_usage_metadata_callback() as usage:
                    status, verdict, answer, state = await self._step(record, payload, approver)
                totals = [entry["total_tokens"] for entry in usage.usage_metadata.values()]
            else:
                status, verdict, answer, state = await self._step(record, payload, approver)
                totals = []
        except asyncio.CancelledError:
            raise  # shutdown: the record stays `running` and `start` resumes it
        finished = record.model_copy(
            update={
                "status": status,
                "verdict": verdict,
                "updated_at": _now(),
                "active_seconds": record.active_seconds + time.perf_counter() - started,
                "model_tokens": (record.model_tokens or 0) + sum(totals)
                if totals
                else record.model_tokens,
            }
        )
        self.store.put(finished)
        # Removed before the last event, so a stream that sees it knows the step is over.
        if self._tasks.get(record.thread_id) is asyncio.current_task():
            del self._tasks[record.thread_id]
        self._emit(record.thread_id, "status", f"Thread {status.replace('_', ' ')}", status=status)
        if (
            self._online_evaluation
            and answer is not None
            and status in ("answered", "refused", "insufficient_evidence")
            and answer.answer_id not in self._scores
        ):
            # The answer and terminal event are already published. Scoring owns a separate
            # task, outside the thread's stream, wait(), and any subsequent turn.
            key = answer.answer_id
            task = asyncio.create_task(
                record_score(
                    self.runtime,
                    answer,
                    state,
                    record.owner,
                    record.turn_after_seq,
                    self.runtime.log.seq(record.thread_id),
                    finished.active_seconds,
                    finished.model_tokens,
                ),
                name=f"online-{key}",
            )
            self._scores[key] = task
            task.add_done_callback(lambda _: self._scores.pop(key, None))

    async def _step(
        self, record: ThreadRecord, payload: Any, approver: Principal | None
    ) -> tuple[ThreadStatus, Verdict | None, AnswerRecord | None, AnalysisState]:
        """Run the graph to its next interrupt or end and retain the final scoring inputs."""
        try:
            with acting_as(record.owner, approver):
                result: AnalysisState = await self.graph.ainvoke(
                    payload, _config(record, self.recursion_limit), context=self.runtime
                )
        except asyncio.CancelledError:
            raise
        except Exception as error:  # the thread ends; the service keeps serving others
            log.exception("thread %s failed", record.thread_id)
            self._emit(record.thread_id, "error", f"The analysis stopped: {type(error).__name__}")
            return "failed", None, None, {}
        if result.get("__interrupt__"):
            return "awaiting_human", None, None, {}
        status: ThreadStatus = result.get("status") or "failed"
        if status in ("running", "awaiting_human"):
            status = "failed"
        answer = self._answer(record.thread_id, result.get("answer_id"))
        audit = result.get("audit")
        verdict = answer.verdict if answer is not None else audit.verdict if audit else None
        # Only the answer this step recorded is scored, never an earlier turn's.
        if answer is not None and answer.answer_id != result.get("answer_id"):
            answer = None
        return status, verdict, answer, result

    async def wait(self, thread_id: str) -> ThreadSummary:
        """The thread's summary once its current step stops (for the CLI and tests)."""
        task = self._tasks.get(thread_id)
        if task is not None:
            await asyncio.shield(task)
        return self._record(thread_id).summary()

    # Views --------------------------------------------------------------------------------

    def summaries(self) -> list[ThreadSummary]:
        return [record.summary() for record in self.store.all()]

    def _answer(self, thread_id: str, answer_id: str | None) -> AnswerRecord | None:
        answers = self.wiring.ledger.answers(thread_id)
        if answer_id is not None:
            return next((a for a in answers if a.answer_id == answer_id), None)
        return answers[-1] if answers else None

    async def _snapshot(self, record: ThreadRecord) -> Any:
        return await self.graph.aget_state(_config(record, self.recursion_limit))

    async def state(self, thread_id: str) -> dict[str, Any]:
        """The thread's latest graph state (the evaluation suite re-audits from it)."""
        snapshot = await self._snapshot(self._record(thread_id))
        return dict(snapshot.values) if snapshot is not None else {}

    async def _raw_interrupts(self, record: ThreadRecord) -> list[tuple[str, Any]]:
        snapshot = await self._snapshot(record)
        return [(found.id, found.value) for found in getattr(snapshot, "interrupts", ())]

    async def pending(self, record: ThreadRecord) -> tuple[PendingInterrupt, ...]:
        if record.thread_id in self._tasks:
            return ()
        cards = []
        for key, value in await self._raw_interrupts(record):
            card = pending_from(value, thread_id=record.thread_id, interrupt_id=key)
            card = {**card, "interrupt_id": key, "created_at": record.updated_at}
            cards.append(PendingInterrupt.model_validate(_jsonable(card)))
        return tuple(cards)

    async def inbox(self) -> list[PendingInterrupt]:
        cards: list[PendingInterrupt] = []
        for record in self.store.all():
            if record.status == "awaiting_human":
                cards.extend(await self.pending(record))
        return cards

    async def view(self, thread_id: str) -> ThreadView:
        record = self._record(thread_id)
        snapshot = await self._snapshot(record)
        state: AnalysisState = snapshot.values if snapshot is not None else {}
        return ThreadView(
            summary=record.summary(),
            scope=dict(state.get("scope") or {}),
            plan=state.get("plan"),
            task_results=tuple(state.get("task_results", ())),
            findings=tuple(state.get("findings", ())),
            evidence=tuple((state.get("evidence") or {}).values()),
            # The token is a bearer credential for compute: never served (plan 15 R9).
            approvals=tuple(
                a.model_copy(update={"approval_token": None}) for a in state.get("approvals", ())
            ),
            jobs=job_views(state.get("compute") or {}),
            draft=state.get("draft"),
            audit=state.get("audit"),
            answer=self._answer(thread_id, state.get("answer_id"))
            if state.get("answer_id")
            else None,
            pending=await self.pending(record),
        )


def _jsonable(value: Any) -> Any:
    """Plain JSON for an interrupt payload (it may hold models or dates)."""
    return json.loads(json.dumps(value, default=_default))


def _default(value: Any) -> Any:
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(mode="json")
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (set, frozenset, tuple)):
        return list(value)
    return str(value)
