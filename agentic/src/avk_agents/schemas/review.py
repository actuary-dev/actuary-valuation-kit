"""Reviewer sign-off and narrative scores of released answers (plan §§8.5, 11 M1, 14 and 15 R12).

An actuarial reviewer reads a released answer and records a verdict with rubric scores. The
record binds the answer's content digest, so a re-run or changed answer needs a new review, and
it is append-only: a later review of the same answer supersedes the earlier one. The same
records are the §14 annotation queue's outcome and the calibration set of a future model judge.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from .plan import Verdict
from .provenance import Frozen, Sha256
from .tools import Role

ReviewVerdict = Literal["sign_off", "sign_off_with_comments", "reject"]
# Why a reviewer rejects an answer; a confirmed failure becomes a new evaluation example (§14).
FailureCategory = Literal[
    "wrong_number", "wrong_driver", "missing_caveat", "over_claim", "misread_question", "other"
]
# Low scores from the deterministic evaluators that send an answer to the annotation queue.
ReviewFlag = Literal["audit_qualified", "critic_downgrade", "privacy_warning", "citation_warning"]
QueueSection = Literal["review", "annotation", "reviewed"]
RubricScore = Annotated[int, Field(ge=1, le=5)]
SIGN_OFFS: frozenset[str] = frozenset({"sign_off", "sign_off_with_comments"})


class RubricScores(Frozen):
    """The §14 narrative rubric, each 1 (poor) to 5 (excellent)."""

    clarity: RubricScore
    caveats: RubricScore
    no_over_claiming: RubricScore
    overall: RubricScore


class _Verdicted(Frozen):
    verdict: ReviewVerdict
    scores: RubricScores
    comment: str = Field(default="", max_length=4000)
    failure: FailureCategory | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.verdict == "reject" and self.failure is None:
            raise ValueError("A rejection names its failure category")
        if self.verdict != "reject" and self.failure is not None:
            raise ValueError("Only a rejection names a failure category")
        if self.verdict == "sign_off_with_comments" and not self.comment.strip():
            raise ValueError("A sign-off with comments needs the comments")
        return self


class ReviewRequest(_Verdicted):
    """`POST /api/reviews`: the digest is the one the reviewer read (`ReviewQueueItem`)."""

    answer_id: str = Field(min_length=1, max_length=64)
    answer_sha256: Sha256


class ReviewRecord(_Verdicted):
    """One immutable review; `review_id` is `rev_` and 24 hex of its content digest."""

    review_id: str
    answer_id: str
    answer_sha256: Sha256  # `governance.reviews.answer_sha256` of the reviewed answer
    thread_id: str
    requester_id: str  # the answer's requester, who may not review it (four-eyes rule)
    reviewer_id: str
    role: Role
    created_at: datetime
    supersedes: str | None = None  # the answer's current review when this one was recorded


class ReviewQueueItem(Frozen):
    """A released answer and its review state, with the evaluator flags that queue it."""

    answer_id: str
    answer_sha256: Sha256
    thread_id: str
    question: str
    requester_id: str
    status: str
    verdict: Verdict | None
    created_at: datetime
    section: QueueSection
    flags: tuple[ReviewFlag, ...] = ()
    current: ReviewRecord | None = None
    reviews: int = 0  # every review of this answer id, superseded or stale ones included


class ReviewQueue(Frozen):
    """`GET /api/reviews/queue`: unreviewed answers, then the annotation queue, then the rest."""

    items: tuple[ReviewQueueItem, ...]
    released: int
    reviewed: int
    signed_off: int
