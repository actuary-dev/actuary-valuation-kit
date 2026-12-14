"""The reviewer workbench behind `/api/reviews` (plan §§8.5, 11 M1, 14 and 15 R12).

`ReviewDesk` reads the released answers from the ledger and the review records from the
workspace's review store (`governance.reviews`). Its queue lists, in order:

1. `review`: released answers without a current review that no evaluator flags, oldest first;
2. `annotation`: released answers without a current review that the deterministic evaluators
   score low (`review_flags`), oldest first; this is the §14 annotation queue;
3. `reviewed`: answers with a current review, most recently reviewed first, so a reviewer can
   look again and supersede a review.

Recording goes through `governance.reviews.build_review`, which enforces the four-eyes rule
and the digest check server-side. The records live in the workspace's DuckDB file, or in
Postgres for every replica when `AVK_AGENTS_DATABASE_URL` is set (`open_review_store`, WP21).

`online_queue` lists the answers online evaluation flagged (`service.online`, plan §14) that
have no current review, oldest first; it includes flagged refusals and insufficient-evidence
endings, which only appear in `queue` once reviewed.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from threading import RLock
from typing import TYPE_CHECKING

from avk_agents.evals.evaluators import private_leaves
from avk_agents.governance.redaction import contains_private_text
from avk_agents.governance.reviews import (
    DuckDBReviewStore,
    ReviewRefused,
    answer_sha256,
    build_review,
    current_reviews,
)
from avk_agents.schemas.online import OnlineQueue, OnlineQueueItem, OnlineScore
from avk_agents.schemas.plan import AnswerRecord
from avk_agents.schemas.review import (
    SIGN_OFFS,
    ReviewFlag,
    ReviewQueue,
    ReviewQueueItem,
    ReviewRecord,
    ReviewRequest,
)
from avk_agents.schemas.tools import Principal

if TYPE_CHECKING:
    from avk_agents.governance.reviews_postgres import PostgresReviewStore

    ReviewBackend = DuckDBReviewStore | PostgresReviewStore

STATUS_OF_REFUSAL = {"forbidden": 403, "not_found": 404, "invalid": 422, "conflict": 409}

__all__ = ["STATUS_OF_REFUSAL", "ReviewDesk", "ReviewRefused", "review_flags"]


def review_flags(answer: AnswerRecord) -> tuple[ReviewFlag, ...]:
    """The deterministic evaluators' low scores for one released answer (plan §14).

    - `audit_qualified`: the audit verdict is `qualified`;
    - `critic_downgrade`: the advisory critic added caveats (its `critic` check, plan 8.6);
    - `privacy_warning`: the privacy scanner of `evals.evaluators` finds personal data in the
      question, answer, draft, caveats or extra payload;
    - `citation_warning`: A10 did not pass cleanly, or no audit was recorded.
    """
    flags: list[ReviewFlag] = []
    checks = {check.check: check for check in answer.audit.checks} if answer.audit else {}
    if answer.verdict == "qualified":
        flags.append("audit_qualified")
    if "critic" in checks:
        flags.append("critic_downgrade")
    texts = [answer.question, answer.markdown]
    if answer.draft is not None:
        texts += [answer.draft.markdown, *answer.draft.caveats]
    if answer.audit is not None:
        texts += list(answer.audit.caveats)
    if any(contains_private_text(text) for text in texts) or private_leaves(answer.extra):
        flags.append("privacy_warning")
    a10 = checks.get("A10")
    if a10 is None or not a10.passed or a10.offending:
        flags.append("citation_warning")
    return tuple(flags)


class ReviewDesk:
    """Queue, history and recording of reviews over one workspace (plan 8.5).

    `path` is the workspace's DuckDB review file, or a function opening the review store
    (`governance.reviews.open_review_store`, which picks Postgres when the URL is set).
    """

    def __init__(
        self,
        path: Path | Callable[[], ReviewBackend],
        answers: Callable[[], Sequence[AnswerRecord]],
        online_scores: Callable[[str | None], Sequence[OnlineScore]] | None = None,
    ) -> None:
        self._open: Callable[[], ReviewBackend] = (
            (lambda: DuckDBReviewStore(path)) if isinstance(path, Path) else path
        )
        self._answers = answers
        self._online_scores = online_scores
        self._store: ReviewBackend | None = None
        self._lock = RLock()

    @property
    def store(self) -> ReviewBackend:
        with self._lock:
            if self._store is None:
                self._store = self._open()
            return self._store

    def close(self) -> None:
        with self._lock:
            if self._store is not None:
                self._store.close()
                self._store = None

    def _flagged(self, answer_id: str | None = None) -> dict[str, OnlineScore]:
        return {
            score.answer_id: score
            for score in (self._online_scores(answer_id) if self._online_scores else ())
            if score.reasons
        }

    def queue(self) -> ReviewQueue:
        return self._queue({})

    def _queue(self, flagged: dict[str, OnlineScore]) -> ReviewQueue:
        answers = [
            a
            for a in self._answers()
            if a.status in ("answered", "refused", "insufficient_evidence")
        ]
        digests = {answer.answer_id: answer_sha256(answer) for answer in answers}
        records = self.store.reviews()
        current = current_reviews(records, digests)
        counts = Counter(record.answer_id for record in records)
        items = []
        for answer in answers:
            review = current.get(answer.answer_id)
            if answer.status != "answered" and review is None and answer.answer_id not in flagged:
                continue
            flags = review_flags(answer) if answer.status == "answered" else ()
            section = (
                "reviewed"
                if review
                else "annotation"
                if flags or answer.answer_id in flagged
                else "review"
            )
            items.append(
                ReviewQueueItem(
                    answer_id=answer.answer_id,
                    answer_sha256=digests[answer.answer_id],
                    thread_id=answer.thread_id,
                    question=answer.question,
                    requester_id=answer.user_id,
                    status=answer.status,
                    verdict=answer.verdict,
                    created_at=answer.created_at,
                    section=section,
                    flags=flags,
                    current=review,
                    reviews=counts[answer.answer_id],
                )
            )
        order = {"review": 0, "annotation": 1, "reviewed": 2}
        items.sort(key=lambda item: (order[item.section], item.created_at.timestamp()))
        waiting = [item for item in items if item.current is None]
        reviewed = sorted(
            (item for item in items if item.current is not None),
            key=lambda item: item.current.created_at if item.current else item.created_at,
            reverse=True,
        )
        released = [item for item in items if item.status == "answered"]
        reviewed_releases = [item.current for item in released if item.current is not None]
        return ReviewQueue(
            items=(*waiting, *reviewed),
            released=len(released),
            reviewed=len(reviewed_releases),
            signed_off=sum(review.verdict in SIGN_OFFS for review in reviewed_releases),
        )

    def online_queue(self) -> OnlineQueue:
        flagged = self._flagged()
        if not flagged:
            return OnlineQueue(waiting=0, items=())
        items = tuple(
            OnlineQueueItem(reasons=flagged[item.answer_id].reasons, **item.model_dump())
            for item in sorted(
                self._queue(flagged).items, key=lambda row: (row.created_at, row.answer_id)
            )
            if item.answer_id in flagged and item.current is None
        )
        return OnlineQueue(waiting=len(items), items=items)

    def history(self, answer_id: str | None = None) -> list[ReviewRecord]:
        """Every review in append order, optionally of one answer, superseded ones included."""
        return list(self.store.reviews(answer_id))

    def submit(self, request: ReviewRequest, reviewer: Principal) -> ReviewRecord:
        """Record a review; raises `ReviewRefused` for the four-eyes rule or a stale digest."""
        with self._lock:
            answer = next((a for a in self._answers() if a.answer_id == request.answer_id), None)
            digests = {answer.answer_id: answer_sha256(answer)} if answer else {}
            current = current_reviews(self.store.reviews(request.answer_id), digests)
            record = build_review(
                request,
                answer,
                reviewer,
                current=current.get(request.answer_id),
                online_annotation=answer is not None
                and answer.status != "answered"
                and bool(self._flagged(request.answer_id)),
            )
            self.store.record(record)
            return record
