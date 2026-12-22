"""Stored thread records and thread leases (plan sections 8.1, 8.5 and 12; WP8 and WP21).

`ThreadRecord` is one row of the thread store: the summary the API serves plus what a restart
needs (the owner, the turn and its first event, the step's accounting). `Lease` says which
service replica runs a thread's graph and until when; the stores in `storage.threads` grant at
most one live lease per thread.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from .plan import ThreadStatus, Verdict
from .provenance import Frozen
from .selection import BoundSelection
from .service import ThreadSummary
from .tools import Principal


class PendingDecision(Frozen):
    """A decision accepted by the service that may still need to reach the checkpoint."""

    interrupt_id: str
    value: Any
    approver: Principal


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
    start_pending: bool = False
    decision: PendingDecision | None = None
    selection: BoundSelection | None = None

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


class Lease(Frozen):
    """Who runs a thread's graph: the replica id and the lease's expiry (store clock)."""

    thread_id: str
    owner: str
    expires_at: datetime
    live: bool  # the expiry was still ahead when the store was read
