"""Threads: the analysis graph in background tasks, its events persisted and streamed (WP8).

Plan sections 8.1, 8.5 and 12; interfaces.md section 7. `ThreadManager` runs each question's
graph in an asyncio task on the service's event loop:

- every event the graph emits is appended to the ledger (`DuckDBLedger.record_event`) and
  handed to the thread's live subscribers (the SSE stream), so a reconnecting client replays
  from its cursor and nothing is lost between the two;
- an interrupt leaves the thread `awaiting_human` with its checkpoint; `resume` answers it
  with `Command(resume=...)` after checking the decision and the decider's role, and signs a
  receipt for a decision about a release, which the graph checks again before it records the
  answer;
- the checkpointer (`AsyncSqliteSaver`) and a small SQLite table of thread summaries survive a
  restart: `start` resumes every thread that was `running` from its last checkpoint and seeds
  the event sequence from the ledger, so sequence numbers stay strictly increasing.

A follow-up question on a finished thread starts a new turn: the same public thread id and
event sequence, a fresh graph state under the checkpoint key `<thread>:<turn>`.

**Several replicas (WP21; plan sections 8.5 and 12).** With `AVK_AGENTS_DATABASE_URL` set the
thread store is shared (`service.storage.open_thread_store`) and one replica at a time runs a
thread's graph, under a lease (`storage.threads`):

- `ask`, `resume` and the restart path take the thread's lease before they write or run; the
  replica that takes it runs the graph from the shared checkpoint, so a card raised on one
  replica can be decided on any other, and a follow-up question too;
- a lease keeper renews the leases of the local tasks every third of `thread_lease_seconds`
  and claims `running` threads whose lease expired (a
  replica that crashed), resuming them from their checkpoints; `start` resumes only those;
- a replica that loses a lease (it expired, or another replica took it) cancels the task and
  writes nothing more for it: `_sink` drops the thread's events once the lease's safe window
  (renewal time plus five sixths of the lease) has passed, and the final record write is fenced
  by the lease in the store;
- a stream served by a replica that does not run the thread tails the ledger from its cursor,
  woken by `LISTEN/NOTIFY` (`storage.events`) and re-reading at least every
  `STREAM_POLL_SECONDS`, so it sees every event once and in order; the local queue stays the
  fast path for streams on the running replica. A stream ends once the thread is no longer
  `running` and no replica holds its lease: the runner releases the lease only after its last
  event, so the final read misses nothing.

With the URL unset nothing of this runs: one process serves the workspace's files, and `start`
resumes every `running` thread, as before.

Tool calls run as the thread's owner (entitlements and G-9 bind to them); an approval card's
`issue_approval` runs as the person who decided it (`wiring.acting_as`).
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator, Iterable, Mapping
from contextlib import AbstractContextManager, nullcontext, suppress
from datetime import UTC, datetime
from typing import Any

from langchain_core.callbacks import get_usage_metadata_callback
from langgraph.types import Command

from avk_agents.agents.graph import build_graph
from avk_agents.agents.interrupts import is_hitl, pending_from, resume_for
from avk_agents.agents.nodes.compute import REVIEWER_ROLES
from avk_agents.agents.nodes.scope import read_runs, selection_holds, state_runs
from avk_agents.agents.state import AnalysisState, ComputeRequest, initial_state
from avk_agents.agents.text import free_digits
from avk_agents.governance.answer_record import figure_runs
from avk_agents.governance.entitlement import reading_as
from avk_agents.governance.ledger_postgres import PostgresLedger
from avk_agents.schemas.decisions import DecisionScope, DecisionView
from avk_agents.schemas.plan import AnswerRecord, ThreadStatus, Verdict
from avk_agents.schemas.provenance import EvidenceItem
from avk_agents.schemas.service import (
    AskRequest,
    JobView,
    PendingInterrupt,
    ResumeRequest,
    ThreadEvent,
    ThreadSummary,
    ThreadView,
)
from avk_agents.schemas.threads import PendingDecision, ThreadRecord
from avk_agents.schemas.tools import Principal
from avk_agents.storage.events import EventNotices
from avk_agents.storage.threads import PostgresThreadStore, SQLiteThreadStore, ThreadStorage

from .online import record_score
from .selection import SelectionError, resolve_selection, workspace_id
from .storage import open_thread_store, replica_id
from .wiring import Wiring, acting_as

log = logging.getLogger(__name__)

RECURSION_LIMIT = 300
SCORE_DRAIN_SECONDS = 30.0  # online scores still pending at shutdown (plan §14)
FINISHED: frozenset[str] = frozenset({"answered", "insufficient_evidence", "refused", "failed"})
DECIDERS = {"requester": {"requester", "reviewer", "admin"}, "reviewer": {"reviewer", "admin"}}
STREAM_POLL_SECONDS = 2.0  # a stream of another replica's thread re-reads at least this often
SAFE_SHARE = 5 / 6  # of a lease, from the renewal's start: the window in which a replica writes
PROGRESS_FIELDS = (  # what an event may say about its step before the figures are released
    "agent",
    "answer_id",
    "attempt",
    "budget",
    "decision",
    "elapsed_seconds",
    "job_id",
    "ok",
    "parallel",
    "phase",
    "rejections",
    "request_id",
    "requires_approval_by",
    "role",
    "server",
    "stage",
    "state",
    "status",
    "task_id",
    "tasks",
    "tool",
    "turn",
    "verdict",
)
HANDOVER_SECONDS = 2.0  # how long ask or resume waits for a finishing runner's lease

__all__ = ["ThreadError", "ThreadManager", "ThreadRecord", "ThreadStore", "job_views"]

# The WP8 name of the file store (`<home>/threads.sqlite`).
ThreadStore = SQLiteThreadStore


class ThreadError(Exception):
    """A request the thread cannot take: HTTP status and a message for the client."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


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
    """Start, resume, recover and observe analysis threads (interfaces.md section 7).

    `leases` turns the replica rules on (module docstring); None follows the store, which is
    shared on Postgres. `lease_seconds` overrides `Settings.thread_lease_seconds`.
    """

    def __init__(
        self,
        wiring: Wiring,
        *,
        online_evaluation: bool = False,
        leases: bool | None = None,
        lease_seconds: float | None = None,
    ) -> None:
        self.wiring = wiring
        self._store: ThreadStorage | None = None
        self.runtime = wiring.runtime(self._sink)
        self.recursion_limit = wiring.settings.graph_int("step_limit", RECURSION_LIMIT)
        self.graph: Any = None
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._resuming: set[str] = set()
        self._online_evaluation = online_evaluation
        self._scores: dict[str, asyncio.Task[None]] = {}
        self._waiters: dict[str, set[asyncio.Queue[ThreadEvent]]] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self.replica = replica_id(wiring.settings)
        self.lease_seconds = lease_seconds or wiring.settings.thread_lease_seconds
        self._leases = leases
        self._deadlines: dict[str, float] = {}  # monotonic end of each held lease's safe window
        self._fenced: set[str] = set()  # threads whose lease this replica lost
        self._keeper: asyncio.Task[None] | None = None
        self._notices: EventNotices | None = None

    @property
    def store(self) -> ThreadStorage:
        """The thread table, opened on first use (building the app touches no file)."""
        if self._store is None:
            self._store = open_thread_store(self.wiring.settings)
        return self._store

    @property
    def leases(self) -> bool:
        """Whether this manager takes thread leases (several replicas may share the store)."""
        return self.store.shared if self._leases is None else self._leases

    # Lifecycle ----------------------------------------------------------------------------

    async def start(self) -> None:
        """Build the graph on the wiring's checkpointer and resume interrupted runs."""
        self._loop = asyncio.get_running_loop()
        await self.wiring.start()
        self.runtime.decisions = self.wiring.decisions
        self.graph = build_graph(self.wiring.checkpointer)
        if not self.leases:
            for record in self.store.all():
                self._seed(record.thread_id)
                if record.status == "running":
                    log.info("resuming thread %s from its checkpoint", record.thread_id)
                    self._launch(record, None)
            return
        log.info(
            "replica %s runs threads under %.0f-second leases", self.replica, self.lease_seconds
        )
        store = self.store
        if isinstance(store, PostgresThreadStore):
            self._notices = EventNotices(store.url, schema=store.schema)
            await self._notices.start()
        self._claim()
        self._keeper = asyncio.create_task(self._keep_leases(), name=f"leases-{self.replica}")

    async def close(self) -> None:
        if self._keeper is not None:
            self._keeper.cancel()
            await asyncio.gather(self._keeper, return_exceptions=True)
            self._keeper = None
        stopped = list(self._tasks)
        for task in list(self._tasks.values()):
            task.cancel()
        for task in list(self._tasks.values()):
            try:
                await task
            except BaseException:  # cancelled; the checkpoint keeps its progress
                pass
        self._tasks.clear()
        if stopped and self.leases:
            # The tasks have stopped: hand their threads over now rather than at expiry.
            for thread_id in stopped:
                if thread_id not in self._fenced:
                    self._release(thread_id)
        if self._notices is not None:
            await self._notices.close()
            self._notices = None
        if self._scores:
            # Drain pending online scores, bounded: a stuck scorer must not hold the shutdown.
            _, stuck = await asyncio.wait(self._scores.values(), timeout=SCORE_DRAIN_SECONDS)
            for task in stuck:
                task.cancel()
        if self._store is not None:
            self._store.close()
            self._store = None

    def _seed(self, thread_id: str) -> None:
        with reading_as(None):
            events = self.wiring.ledger.events(thread_id)
        self.runtime.log.seed(thread_id, events[-1].seq if events else 0, replace=self.leases)

    # Leases (WP21) ------------------------------------------------------------------------

    def _take(self, thread_id: str) -> bool:
        """Take the thread's lease for this replica; False while another replica holds it."""
        sent = time.monotonic()
        if not self.store.acquire(thread_id, self.replica, self.lease_seconds):
            return False
        self._hold(thread_id, sent)
        return True

    async def _take_soon(self, thread_id: str) -> bool:
        """`_take`, waiting briefly for a runner that has finished its step to release it."""
        deadline = time.monotonic() + HANDOVER_SECONDS
        while True:
            if self._take(thread_id):
                return True
            with reading_as(None):
                current = self.store.get(thread_id)
            if (current is not None and current.status == "running") or (
                time.monotonic() >= deadline
            ):
                return False
            await asyncio.sleep(0.05)

    def _hold(self, thread_id: str, sent: float) -> None:
        self._deadlines[thread_id] = sent + self.lease_seconds * SAFE_SHARE
        self._fenced.discard(thread_id)

    def _release(self, thread_id: str) -> None:
        self._deadlines.pop(thread_id, None)
        if self.leases:
            self.store.release(thread_id, self.replica)

    def _put(self, record: ThreadRecord) -> bool:
        """Write the record; with leases only while this replica still holds the thread's."""
        if not self.leases:
            self.store.put(record)
            return True
        return self.store.put(record, owner=self.replica)

    def _may_write(self, thread_id: str) -> bool:
        """Whether this replica may still write for the thread (no lease rules: always)."""
        if thread_id in self._fenced:
            return False
        deadline = self._deadlines.get(thread_id)
        return not self.leases or (deadline is not None and time.monotonic() < deadline)

    def _lose(self, thread_id: str, why: str) -> None:
        """Stop a thread whose lease this replica lost; nothing more is written for it."""
        self._fenced.add(thread_id)
        self._deadlines.pop(thread_id, None)
        task = self._tasks.get(thread_id)
        log.warning("replica %s lost the lease of thread %s (%s)", self.replica, thread_id, why)
        if task is not None and not task.done():
            task.cancel()

    def _claim(self) -> None:
        """Claim the running threads whose lease expired and resume them here."""
        sent = time.monotonic()
        claimed = self.store.claim(
            self.replica, self.lease_seconds, exclude=tuple(self._tasks.keys() | self._resuming)
        )
        for record in claimed:
            self._hold(record.thread_id, sent)
            self._seed(record.thread_id)
            log.info(
                "replica %s resumes thread %s from its checkpoint", self.replica, record.thread_id
            )
            self._launch(record, None)

    async def _keep_leases(self) -> None:
        """Renew the local leases and claim expired threads."""
        while True:
            await asyncio.sleep(self.lease_seconds / 3)
            try:
                with reading_as(None):
                    self._upkeep()
            except Exception:  # the store is unreachable: the safe windows run out on their own
                log.exception("replica %s could not renew its thread leases", self.replica)
            now = time.monotonic()
            for thread_id, deadline in list(self._deadlines.items()):
                if now >= deadline:
                    self._lose(thread_id, "its lease could not be renewed in time")

    def _upkeep(self) -> None:
        for thread_id in list(self._deadlines):
            if thread_id not in self._tasks and thread_id not in self._resuming:
                continue  # a request or task died before releasing its lease
            sent = time.monotonic()
            if self.store.renew(thread_id, self.replica, self.lease_seconds):
                self._hold(thread_id, sent)
            else:
                self._lose(thread_id, "it expired or another replica took it")
        self._claim()

    def _active_elsewhere(self, thread_id: str) -> bool:
        """Whether another replica runs, or is about to resume, the thread."""
        record = self.store.get(thread_id)
        if record is not None and record.status == "running":
            return True
        lease = self.store.lease(thread_id)
        return lease is not None and lease.live

    # Events -------------------------------------------------------------------------------

    def _sink(self, payload: dict[str, Any]) -> None:
        event = ThreadEvent.model_validate(payload)
        ledger = self.wiring.ledger
        allowed = self._may_write(event.thread_id)
        if allowed:
            if self.leases and isinstance(ledger, PostgresLedger):
                allowed = ledger.record_leased_event(event, self.replica)
            else:
                ledger.record_event(event.thread_id, event)
        if not allowed:
            if event.thread_id not in self._fenced and self._loop is not None:
                self._loop.call_soon_threadsafe(
                    self._lose, event.thread_id, "its lease no longer allows writes"
                )
            return  # a replica without the lease writes nothing more for the thread
        loop = self._loop
        for queue in tuple(self._waiters.get(event.thread_id, ())):
            if loop is not None and loop.is_running():
                loop.call_soon_threadsafe(queue.put_nowait, event)
            else:  # pragma: no cover - only without a running loop
                queue.put_nowait(event)

    def _emit(self, thread_id: str, kind: str, message: str, **payload: Any) -> None:
        self.runtime.log.emit(thread_id, kind, message, node="service", payload=payload)

    async def _readable(self, record: ThreadRecord, run_ids: Iterable[str]) -> bool:
        """Whether the reader and the thread's owner may both still read every run."""
        reader, owner = self.wiring.settings.principal, record.owner
        if reader.legal_entities is not None and (
            owner.legal_entities is None
            or not set(owner.legal_entities) <= set(reader.legal_entities)
        ):
            return False
        with acting_as(owner):
            runs = await read_runs(self.wiring.gateway, run_ids)
        self._record(record.thread_id)  # entitlement may have narrowed while reading
        return runs is not None and all(
            reader.may_see(product) for ref in runs.values() for product in ref.products
        )

    async def answer_readable(self, answer: AnswerRecord) -> bool:
        """Whether a stored answer may be shown: it is final, so only access is checked."""
        try:
            record = self._record(answer.thread_id)
            runs = answer_runs(answer)
            return runs is not None and await self._readable(record, runs)
        except ThreadError:
            return False

    async def figures_allowed(
        self, record: ThreadRecord, state: AnalysisState, role: str | None = None
    ) -> bool:
        """Whether this turn's figures may be shown to a reader with this role."""
        if record.status == "awaiting_human":
            # The reviewer needs the draft and its evidence in order to release them.
            if (state.get("pending") or {}).get("kind") != "release_answer":
                return False
            if role not in REVIEWER_ROLES or not await self._readable(record, state_runs(state)):
                return False
            with acting_as(record.owner):
                holds = await selection_holds(self.wiring.gateway, state)
            return holds and self._record(record.thread_id) == record
        if record.status not in ("answered", "insufficient_evidence") or state.get("withhold"):
            return False
        answer = self._answer(record.thread_id, state.get("answer_id"))
        runs = answer_runs(answer) if answer is not None else None
        return (
            runs is not None
            and await self._readable(record, runs | state_runs(state))
            and self._record(record.thread_id) == record
        )

    async def visible_state(self, thread_id: str, role: str | None = None) -> AnalysisState | None:
        """The thread's state when its figures may be shown, else None."""
        record = self._record(thread_id)
        snapshot = await self._snapshot(record)
        state: AnalysisState = snapshot.values if snapshot is not None else {}
        return state if await self.figures_allowed(record, state, role) else None

    async def evidence(
        self, thread_id: str, evidence_id: str, role: str | None = None
    ) -> EvidenceItem | None:
        """Evidence of the current turn, or behind an earlier answer, that may be shown."""
        self._record(thread_id)
        ledger = self.wiring.ledger
        item = ledger.get(thread_id, evidence_id)
        if item is None:
            return None
        state = await self.visible_state(thread_id, role)
        if state is not None and evidence_id in (state.get("evidence") or {}):
            return item
        for answer in ledger.answers(thread_id):
            behind, queue = set(), list(answer.evidence_ids)
            while queue:
                key = queue.pop()
                if key not in behind and (source := ledger.get(thread_id, key)) is not None:
                    behind.add(key)
                    queue.extend(source.provenance.parents)
            if evidence_id in behind and await self.answer_readable(answer):
                return item
        return None

    @staticmethod
    def _progress(event: ThreadEvent) -> ThreadEvent:
        """The step an event reports, without its figures, arguments or evidence."""
        kept = {key: event.payload[key] for key in PROGRESS_FIELDS if key in event.payload}
        return event.model_copy(update={"payload": kept})

    async def events(
        self, thread_id: str, after: int = 0, role: str | None = None
    ) -> tuple[ThreadEvent, ...]:
        record = self._record(thread_id)
        events = self.wiring.ledger.events(thread_id, after)
        allowed = await self.visible_state(thread_id, role) is not None
        allowed = allowed and record == self._record(thread_id)
        return tuple(
            e if allowed and e.seq > record.turn_after_seq else self._progress(e) for e in events
        )

    async def stream(
        self, thread_id: str, after: int = 0, role: str | None = None
    ) -> AsyncIterator[ThreadEvent]:
        if self._record(thread_id).status not in ("running", "awaiting_human"):
            for item in await self.events(thread_id, after, role):
                yield item
            return
        async for item in self._live(thread_id, after):
            yield self._progress(item)

    async def _live(self, thread_id: str, after: int) -> AsyncIterator[ThreadEvent]:
        """Every event after `after`, then live ones; ends when the thread stops running."""
        self._record(thread_id)
        queue: asyncio.Queue[ThreadEvent] = asyncio.Queue()
        self._waiters.setdefault(thread_id, set()).add(queue)
        watching: AbstractContextManager[asyncio.Event | None] = (
            self._notices.watch(thread_id) if self._notices is not None else nullcontext(None)
        )
        try:
            with watching as signal:
                cursor = after
                for event in self.wiring.ledger.events(thread_id, cursor):
                    cursor = event.seq
                    yield event
                while True:
                    if self.leases and self.store.get(thread_id) is None:
                        return  # evidence can narrow eligibility during a live stream
                    if thread_id in self._tasks or not queue.empty():
                        try:
                            timeout = STREAM_POLL_SECONDS if self.leases else 15.0
                            event = await asyncio.wait_for(queue.get(), timeout=timeout)
                        except TimeoutError:
                            continue
                        if event.seq > cursor + 1:  # appended meanwhile by another replica
                            for missed in self.wiring.ledger.events(thread_id, cursor):
                                if missed.seq >= event.seq:
                                    break
                                cursor = missed.seq
                                yield missed
                        if self.leases and self.store.get(thread_id) is None:
                            return
                        if event.seq > cursor:
                            cursor = event.seq
                            yield event
                        continue
                    if not self.leases:
                        return
                    # Another replica runs the thread, or none does: tail the ledger.
                    if signal is not None:
                        signal.clear()
                    with reading_as(None):
                        active = self._active_elsewhere(thread_id)
                    for event in self.wiring.ledger.events(thread_id, cursor):
                        cursor = event.seq
                        yield event
                    if not active and thread_id not in self._tasks and queue.empty():
                        return
                    if signal is not None:
                        with suppress(TimeoutError):
                            await asyncio.wait_for(signal.wait(), STREAM_POLL_SECONDS)
                    else:
                        await asyncio.sleep(STREAM_POLL_SECONDS / 4)
        finally:
            waiters = self._waiters[thread_id]
            waiters.discard(queue)
            if not waiters:
                del self._waiters[thread_id]

    # Questions and decisions ----------------------------------------------------------------

    def _record(self, thread_id: str) -> ThreadRecord:
        record = self.store.get(thread_id)
        if record is None:
            raise ThreadError(404, "No thread has this id.")
        return record

    @property
    def workspace_id(self) -> str:
        return workspace_id(self.wiring.settings)

    async def ask(
        self, request: AskRequest, principal: Principal, *, new_thread_id: str | None = None
    ) -> ThreadSummary:
        """Only internal callers may allocate their own new thread id."""
        if principal.role not in ("requester", "reviewer", "admin"):
            raise ThreadError(403, "A requester or reviewer can submit a question.")
        now = _now()
        previous = self._record(request.thread_id) if request.thread_id is not None else None
        if new_thread_id is not None:
            with reading_as(None):
                if previous is not None or self.store.get(new_thread_id) is not None:
                    raise ThreadError(409, "This thread id is in use.")
        if previous is not None:
            if previous.status == "running" or previous.thread_id in self._tasks:
                raise ThreadError(409, "The thread is already running.")
            if previous.status == "awaiting_human":
                raise ThreadError(409, "Resolve the pending decision before continuing.")
        workspace = self.workspace_id
        try:
            selection = await resolve_selection(
                request,
                previous.selection if previous else None,
                principal,
                self.wiring.gateway,
                workspace,
            )
        except SelectionError as error:
            raise ThreadError(error.status, str(error)) from None
        thread_id = request.thread_id or new_thread_id or f"thr_{uuid.uuid4().hex[:16]}"
        if not self.leases and self.store.get(thread_id) != previous:
            raise ThreadError(409, "The thread changed. Reload it and ask again.")
        if self.leases:
            with reading_as(None):
                if previous is None and self.store.get(thread_id) is not None:
                    raise ThreadError(409, "This thread id is in use.")  # outside your scope
            if not await self._take_soon(thread_id):
                raise ThreadError(409, "The thread is already running.")
            with reading_as(None):
                current = self.store.get(thread_id)  # under the lease: nobody changes it now
            if current != previous:
                self._release(thread_id)
                raise ThreadError(409, "The thread changed; reload it and ask again.")
            self._seed(thread_id)
        if previous is not None:
            record = previous.model_copy(
                update={
                    "question": request.question,
                    "selection": selection,
                    "status": "running",
                    "verdict": None,
                    "updated_at": now,
                    "owner": principal,
                    "tags": request.tags,
                    "turn": previous.turn + 1,
                    "turn_after_seq": self.runtime.log.seq(previous.thread_id),
                    "active_seconds": 0.0,
                    "model_tokens": None,
                    "start_pending": True,
                }
            )
        else:
            record = ThreadRecord(
                thread_id=thread_id,
                question=request.question,
                status="running",
                created_at=now,
                updated_at=now,
                owner=principal,
                tags=request.tags,
                start_pending=True,
                selection=selection,
            )
        if not self._put(record):
            self._release(thread_id)
            raise ThreadError(409, "The thread is already running.")
        if not self.leases:
            self._seed(record.thread_id)
        self._emit(record.thread_id, "status", "Question received", turn=record.turn)
        state = initial_state(
            request.question,
            thread_id=record.thread_id,
            user=principal.model_dump(mode="json"),
            tags=request.tags,
            selection=selection,
            workspace_id=workspace,
        )
        self._launch(record, state)
        return record.summary()

    async def resume(
        self, thread_id: str, request: ResumeRequest, principal: Principal
    ) -> ThreadSummary:
        record = self._record(thread_id)
        if thread_id in self._tasks or thread_id in self._resuming:
            raise ThreadError(409, "The thread is running; wait for its decision card.")
        if self.leases:
            if not await self._take_soon(thread_id):
                raise ThreadError(409, "The thread is running; wait for its decision card.")
            self._resuming.add(thread_id)
        try:
            if self.leases:
                record = self._record(thread_id)  # still entitled to this revision under the lease
            if self.leases and record.status == "running":
                raise ThreadError(409, "The thread is running; wait for its decision card.")
            value = await self._decision(record, request, principal)
        except BaseException:
            if self.leases:
                self._release(thread_id)
            raise
        finally:
            self._resuming.discard(thread_id)
        decision = PendingDecision(
            interrupt_id=request.interrupt_id, value=value, approver=principal
        )
        updated = record.model_copy(
            update={
                "status": "running",
                "updated_at": _now(),
                "decision": decision if self.leases else None,
            }
        )
        if not self._may_write(thread_id) or not self._put(updated):
            self._release(thread_id)
            raise ThreadError(409, "The thread is running; wait for its decision card.")
        if self.leases:
            self._seed(thread_id)
        self._emit(thread_id, "status", f"Decision received: {request.decision}")
        self._launch(updated, Command(resume=value), approver=principal)
        return updated.summary()

    async def _decision(
        self, record: ThreadRecord, request: ResumeRequest, principal: Principal
    ) -> Any:
        """The resume value for a pending card, after checking the decision and the decider."""
        thread_id = record.thread_id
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
        if is_hitl(found):
            return resume_for(found, request.decision, choice=request.value, note=request.note)
        value = {
            "decision": request.decision,
            "value": dict(request.value),
            "note": request.note,
            "user": user,
        }
        if card["kind"] == "release_answer":
            value["decision_id"] = self._sign_release(record, card, request, principal)
        return value

    def _sign_release(
        self,
        record: ThreadRecord,
        card: Mapping[str, Any],
        request: ResumeRequest,
        principal: Principal,
    ) -> str:
        """Record who decided about exactly this audited draft; returns the receipt's id."""
        payload = card["payload"]
        digest = (payload.get("audit") or {}).get("render_sha256")
        if digest is None:
            raise ThreadError(409, "This card names no audited draft. Ask the question again.")
        receipt = self.wiring.decisions.issue(
            permission="release",
            decision="release" if request.decision == "release" else "return_for_rework",
            decided_by=principal.user_id,
            role=principal.role,
            requester=record.owner.user_id,
            decided_at=_now(),
            scope=DecisionScope(
                thread_id=record.thread_id,
                render_sha256=digest,
                run_ids=tuple(payload.get("run_ids", ())),
            ),
            note=request.note,
        )
        self.wiring.decisions.record(receipt)
        return receipt.decision_id

    def release_decision(self, decision_id: str, principal: Principal) -> DecisionView | None:
        """A release decision this person may read: a reviewer's, or one about their question."""
        view = self.wiring.decisions.view(decision_id)
        if view is None or view.receipt.permission != "release":
            return None
        if principal.role not in REVIEWER_ROLES and principal.user_id != view.receipt.requester:
            return None
        try:
            self._record(view.receipt.scope.thread_id or "")
        except ThreadError:
            return None
        return view

    def _launch(
        self, record: ThreadRecord, payload: Any, *, approver: Principal | None = None
    ) -> None:
        task = asyncio.create_task(
            self._drive(record, payload, approver), name=f"thread-{record.thread_id}"
        )
        self._tasks[record.thread_id] = task
        task.add_done_callback(lambda done: self._task_done(record.thread_id, done))

    def _task_done(self, thread_id: str, task: asyncio.Task[None]) -> None:
        if self._tasks.get(thread_id) is task:
            del self._tasks[thread_id]
        if not task.cancelled() and (error := task.exception()) is not None:
            log.error(
                "replica %s thread %s stopped (%s)", self.replica, thread_id, type(error).__name__
            )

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
                "selection": state.get("selection", record.selection),
                "verdict": verdict,
                "updated_at": _now(),
                "active_seconds": record.active_seconds + time.perf_counter() - started,
                "model_tokens": (record.model_tokens or 0) + sum(totals)
                if totals
                else record.model_tokens,
                "start_pending": False,
                "decision": None,
            }
        )
        if not self._may_write(record.thread_id) or not self._put(finished):
            if record.thread_id not in self._fenced:
                self._lose(record.thread_id, "it ended before the step could be recorded")
            return  # another replica owns the thread now
        # Removed before the last event, so a stream that sees it knows the step is over.
        if self._tasks.get(record.thread_id) is asyncio.current_task():
            del self._tasks[record.thread_id]
        self._emit(record.thread_id, "status", f"Thread {status.replace('_', ' ')}", status=status)
        if self.leases:
            self._release(record.thread_id)  # after the last event: remote streams end here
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
            if payload is None:
                payload, approver = await self._recovery_input(record)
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
            return "awaiting_human", None, None, result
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

    async def _recovery_input(self, record: ThreadRecord) -> tuple[Any, Principal | None]:
        snapshot = await self._snapshot(record)
        if record.start_pending and not snapshot.values:
            return initial_state(
                record.question,
                thread_id=record.thread_id,
                user=record.owner.model_dump(mode="json"),
                tags=record.tags,
                selection=record.selection,
                workspace_id=self.workspace_id,
            ), None
        decision = record.decision
        if decision is None:
            return None, None
        if any(found.id == decision.interrupt_id for found in snapshot.interrupts):
            return Command(resume=decision.value), decision.approver
        return None, decision.approver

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

    async def pending(
        self, record: ThreadRecord, role: str | None = None
    ) -> tuple[PendingInterrupt, ...]:
        if record.thread_id in self._tasks or (self.leases and record.status == "running"):
            return ()  # running here, or on another replica (its checkpoint is in flux)
        cards = []
        for key, value in await self._raw_interrupts(record):
            card = pending_from(value, thread_id=record.thread_id, interrupt_id=key)
            card = {**card, "interrupt_id": key, "created_at": record.updated_at}
            if card["kind"] == "release_answer":
                snapshot = await self._snapshot(record)
                if not await self.figures_allowed(record, snapshot.values, role):
                    card["payload"] = {
                        "reason": "A reviewer sees the draft here while its runs can be verified."
                    }
            cards.append(PendingInterrupt.model_validate(_jsonable(card)))
        return tuple(cards)

    async def inbox(self, role: str | None = None) -> list[PendingInterrupt]:
        cards: list[PendingInterrupt] = []
        for record in self.store.all():
            if record.status == "awaiting_human":
                cards.extend(await self.pending(record, role))
        return cards

    async def view(self, thread_id: str, role: str | None = None) -> ThreadView:
        record = self._record(thread_id)
        snapshot = await self._snapshot(record)
        if self.leases:
            self._record(thread_id)  # entitlement may have narrowed while loading the checkpoint
        state: AnalysisState = snapshot.values if snapshot is not None else {}
        answer_id = state.get("answer_id")
        answer = self._answer(thread_id, answer_id) if answer_id else None
        if (
            self.leases
            and not state
            and record.status in ("answered", "refused", "insufficient_evidence")
        ):
            # db copy brings over the released answer but does not copy its graph state.
            answer = self._answer(thread_id, None)
        if not await self.figures_allowed(record, state, role):
            ended = record.status in ("answered", "insufficient_evidence")
            reason = (
                state.get("release_refused")
                or "Figures could not be verified. Select the runs again."
                if ended
                else "Figures have not been released."
            )
            if answer is not None and record.status == "insufficient_evidence":
                answer = answer.model_copy(
                    update={
                        "markdown": reason,
                        "draft": None,
                        "audit": None,
                        "extra": {"reason": reason},
                        "appendix": (),
                        "evidence_ids": (),
                        "citations": (),
                        "approvals": (),
                    }
                )
            elif record.status != "refused":  # a refusal states its reason and no figure
                answer = None
            view = ThreadView(
                summary=record.summary(),
                reason=None if record.status == "refused" else reason,
                answer=answer,
                pending=await self.pending(record, role),
            )
            if ended:
                return view
            return view.model_copy(  # the work so far, which holds no figure
                update={
                    "selection": state.get("selection", record.selection),
                    "scope": dict(state.get("scope") or {}),
                    "plan": state.get("plan"),
                    "jobs": job_views(state.get("compute") or {}),
                }
            )
        return ThreadView(
            summary=record.summary(),
            selection=state.get("selection", record.selection),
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
            answer=answer,
            pending=await self.pending(record, role),
        )


def _may_print_figures(markdown: str) -> bool:
    if "### Evidence appendix" in markdown:
        return True
    # Dates, audit checks, run ids and citations can appear without figures.
    text = re.sub(r"\b(?:A(?:10|[1-9])(?=:)|\d{4}-\d{2}-\d{2}|run_[0-9a-f]{16})\b", "", markdown)
    if "\n### Citations\n" in text:
        text = re.sub(r"(?m)^\d+\. `[^\n]+`$|\[\d+\]", "", text)
    return bool(free_digits(text))


def answer_runs(answer: AnswerRecord) -> set[str] | None:
    """The runs behind a stored answer, or None when its figures cannot be traced."""
    try:
        runs = figure_runs(answer.appendix, answer.extra)
    except ValueError:
        return None
    if "figure_run_ids" in answer.extra:
        stored = answer.extra["figure_run_ids"]
        if not isinstance(stored, list) or not all(isinstance(key, str) for key in stored):
            return None
        runs.update(stored)
    elif (answer.status != "answered" or (answer.draft is None and not answer.appendix)) and (
        _may_print_figures(answer.markdown)
    ):
        return None
    selected = (answer.extra.get("selection") or {}).get("run_ids") or {}
    return runs | set(selected.values() if isinstance(selected, dict) else selected)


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
