"""Append-only evidence and release records (plan §§5, 8.2 and 8.5)."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from threading import RLock
from typing import Literal, NamedTuple, Protocol

from avk_agents.schemas.docs import Passage
from avk_agents.schemas.online import OnlineScore
from avk_agents.schemas.plan import AnswerRecord
from avk_agents.schemas.provenance import EvidenceItem, Frozen, canonical_json
from avk_agents.schemas.service import ThreadEvent

from .redaction import redact, scrub_text


class EvidenceLedger(Protocol):
    def record(
        self,
        thread_id: str,
        items: Iterable[EvidenceItem],
        *,
        node: str | None = None,
        agent: str | None = None,
    ) -> None: ...
    def get(self, thread_id: str, id: str) -> EvidenceItem | None: ...
    def items(self, thread_id: str) -> dict[str, EvidenceItem]: ...
    def record_passages(self, thread_id: str, passages: Iterable[Passage]) -> None: ...
    def passages(self, thread_id: str) -> dict[str, Passage]: ...
    def record_answer(self, answer: AnswerRecord) -> None: ...
    def answers(self, thread_id: str | None = None) -> tuple[AnswerRecord, ...]: ...
    def record_event(self, thread_id: str, event: ThreadEvent) -> None: ...
    def events(self, thread_id: str, after_seq: int = 0) -> tuple[ThreadEvent, ...]: ...
    def record_online_score(self, thread_id: str, score: OnlineScore) -> None: ...
    def online_scores(self, answer_id: str | None = None) -> tuple[OnlineScore, ...]: ...


_Table = Literal["evidence", "passages", "answers", "events", "online_scores"]
_TABLES: tuple[_Table, ...] = ("evidence", "passages", "answers", "events", "online_scores")


class _Entry(NamedTuple):
    thread_id: str
    key: str
    payload: str
    node: str | None = None
    agent: str | None = None


def _payload(model: Frozen) -> str:
    return canonical_json(model.model_dump(mode="json")).decode("utf-8")


def _content(table: _Table, payload: str) -> str:
    body = json.loads(payload)
    # seal() excludes computation time and a passage's retrieval score is query-specific.
    if table == "evidence":
        body["provenance"].pop("computed_at")
    elif table == "passages":
        body.pop("score")
    return canonical_json(body).decode("utf-8")


def _pending(table: _Table, entries: Sequence[_Entry], existing: Iterable[_Entry]) -> list[_Entry]:
    by_thread = {(entry.thread_id, entry.key): entry for entry in existing}
    by_id = {entry.key: entry for entry in by_thread.values()}
    pending: list[_Entry] = []
    for entry in entries:
        local_key = (entry.thread_id, entry.key)
        previous = by_thread.get(local_key) if table == "events" else by_id.get(entry.key)
        if previous and _content(table, previous.payload) != _content(table, entry.payload):
            raise ValueError(f"Conflicting content for {table} id {entry.key}")
        if local_key in by_thread or (table == "online_scores" and previous is not None):
            continue
        if table == "events" and any(
            thread == entry.thread_id and int(key) >= int(entry.key) for thread, key in by_thread
        ):
            raise ValueError("Event sequence must increase within a thread")
        pending.append(entry)
        by_thread[local_key] = by_id[entry.key] = entry
    return pending


class _Ledger(ABC):
    """Shared ledger semantics for the in-memory and DuckDB storage backends."""

    @abstractmethod
    def _append(self, table: _Table, entries: Sequence[_Entry]) -> None: ...

    @abstractmethod
    def _read(
        self, table: _Table, thread_id: str | None, key: str | None = None
    ) -> list[_Entry]: ...

    def record(
        self,
        thread_id: str,
        items: Iterable[EvidenceItem],
        *,
        node: str | None = None,
        agent: str | None = None,
    ) -> None:
        self._append(
            "evidence",
            [_Entry(thread_id, item.evidence_id, _payload(item), node, agent) for item in items],
        )

    def get(self, thread_id: str, id: str) -> EvidenceItem | None:
        rows = self._read("evidence", thread_id, id)
        return EvidenceItem.model_validate_json(rows[0].payload) if rows else None

    def items(self, thread_id: str) -> dict[str, EvidenceItem]:
        return {
            row.key: EvidenceItem.model_validate_json(row.payload)
            for row in self._read("evidence", thread_id)
        }

    def record_passages(self, thread_id: str, passages: Iterable[Passage]) -> None:
        self._append("passages", [_Entry(thread_id, p.passage_id, _payload(p)) for p in passages])

    def passages(self, thread_id: str) -> dict[str, Passage]:
        return {
            row.key: Passage.model_validate_json(row.payload)
            for row in self._read("passages", thread_id)
        }

    def record_answer(self, answer: AnswerRecord) -> None:
        self._append("answers", [_Entry(answer.thread_id, answer.answer_id, _payload(answer))])

    def answers(self, thread_id: str | None = None) -> tuple[AnswerRecord, ...]:
        return tuple(
            AnswerRecord.model_validate_json(row.payload)
            for row in self._read("answers", thread_id)
        )

    def record_event(self, thread_id: str, event: ThreadEvent) -> None:
        if event.thread_id != thread_id or event.seq <= 0:
            raise ValueError("Event must match the thread and have a positive sequence")
        self._append("events", [_Entry(thread_id, str(event.seq), _payload(event))])

    def events(self, thread_id: str, after_seq: int = 0) -> tuple[ThreadEvent, ...]:
        return tuple(
            ThreadEvent.model_validate_json(row.payload)
            for row in self._read("events", thread_id)
            if int(row.key) > after_seq
        )

    def record_online_score(self, thread_id: str, score: OnlineScore) -> None:
        safe = OnlineScore.model_validate(redact(score.model_dump(mode="json")))
        self._append(
            "online_scores", [_Entry(scrub_text(thread_id), safe.answer_id, _payload(safe))]
        )

    def online_scores(self, answer_id: str | None = None) -> tuple[OnlineScore, ...]:
        return tuple(
            OnlineScore.model_validate_json(row.payload)
            for row in self._read("online_scores", None, answer_id)
        )


class InMemoryLedger(_Ledger):
    """Thread-safe ledger with snapshot reads for offline runs and tests (plan §8.5)."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._rows: dict[_Table, list[_Entry]] = {table: [] for table in _TABLES}

    def _append(self, table: _Table, entries: Sequence[_Entry]) -> None:
        with self._lock:
            rows = self._rows[table]
            rows.extend(_pending(table, entries, rows))

    def _read(self, table: _Table, thread_id: str | None, key: str | None = None) -> list[_Entry]:
        with self._lock:
            return [
                row
                for row in self._rows[table]
                if (thread_id is None or row.thread_id == thread_id)
                and (key is None or row.key == key)
            ]
