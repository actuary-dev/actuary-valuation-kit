"""The reviewer workbench behind `/api/reviews` (plan §§8.5, 11 M1, 14 and 15 R12).

`ReviewDesk` reads the released answers from the ledger and the review records from the
workspace's review store (`governance.reviews`). Its queue lists, in order:

1. `review`: released answers without a current review that no evaluator flags, oldest first;
2. `annotation`: released answers without a current review that the deterministic evaluators
   score low (`review_flags`), oldest first; this is the §14 annotation queue;
3. `reviewed`: answers with a current review, most recently reviewed first, so a reviewer can
   look again and supersede a review.

Recording goes through `governance.reviews.build_review`, which enforces the four-eyes rule
and the digest check server-side.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path
from threading import RLock

from avk_agents.evals.evaluators import private_leaves
from avk_agents.governance.redaction import contains_private_text
from avk_agents.governance.reviews import (
    DuckDBReviewStore,
    ReviewRefused,
    answer_sha256,
    build_review,
    current_reviews,
)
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
    """Queue, history and recording of reviews over one workspace (plan 8.5)."""

    def __init__(self, path: Path, answers: Callable[[], Sequence[AnswerRecord]]) -> None:
        self._path = path
        self._answers = answers
        self._store: DuckDBReviewStore | None = None
        self._lock = RLock()

    @property
    def store(self) -> DuckDBReviewStore:
        with self._lock:
            if self._store is None:
                self._store = DuckDBReviewStore(self._path)
            return self._store

    def close(self) -> None:
        with self._lock:
            if self._store is not None:
                self._store.close()
                self._store = None

    def _released(self) -> list[AnswerRecord]:
        return [answer for answer in self._answers() if answer.status == "answered"]

    def queue(self) -> ReviewQueue:
        released = self._released()
        digests = {answer.answer_id: answer_sha256(answer) for answer in released}
        records = self.store.reviews()
        current = current_reviews(records, digests)
        counts = Counter(record.answer_id for record in records)
        items = []
        for answer in released:
            review = current.get(answer.answer_id)
            flags = review_flags(answer)
            section = "reviewed" if review else "annotation" if flags else "review"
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
        return ReviewQueue(
            items=(*waiting, *reviewed),
            released=len(released),
            reviewed=len(current),
            signed_off=sum(1 for review in current.values() if review.verdict in SIGN_OFFS),
        )

    def history(self, answer_id: str | None = None) -> list[ReviewRecord]:
        """Every review in append order, optionally of one answer, superseded ones included."""
        return list(self.store.reviews(answer_id))

    def submit(self, request: ReviewRequest, reviewer: Principal) -> ReviewRecord:
        """Record a review; raises `ReviewRefused` for the four-eyes rule or a stale digest."""
        with self._lock:
            answer = next((a for a in self._answers() if a.answer_id == request.answer_id), None)
            digests = {answer.answer_id: answer_sha256(answer)} if answer else {}
            current = current_reviews(self.store.reviews(request.answer_id), digests)
            record = build_review(request, answer, reviewer, current=current.get(request.answer_id))
            self.store.record(record)
            return record
