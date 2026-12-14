"""Online scores of released answers and their read models (plan §14 and §15 R9)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from .provenance import Frozen
from .review import ReviewQueueItem

OnlineMetric = Literal[
    "numeric_fidelity", "traceability", "privacy", "citation_validity", "latency", "model_tokens"
]
QuestionClass = Literal["read_only", "on_demand_compute", "cross_basis", "clarification_or_refusal"]
OnlineReason = Literal[
    "numeric_fidelity",
    "traceability",
    "privacy",
    "citation_validity",
    "latency",
    "model_tokens",
    "sampled_for_review",
]
ONLINE_METRICS: tuple[OnlineMetric, ...] = (
    "numeric_fidelity",
    "traceability",
    "privacy",
    "citation_validity",
    "latency",
    "model_tokens",
)
DEFAULT_ONLINE_WINDOW = 100


class OnlineScore(Frozen):
    """The online evaluation of one answer, keyed by its AnswerRecord id (plan §14).

    Every released or refused answer gets one: `scored`, `not_sampled` when the sample left
    it out, or `not_scored` when the scorer failed. A check is true (passed), false (failed)
    or null (not applicable, as the figure checks are to a refusal).
    """

    answer_id: str = Field(pattern=r"^ans_[0-9a-f]{24}$")
    released_at: datetime
    scored_at: datetime
    status: Literal["scored", "not_sampled", "not_scored"]
    question_class: QuestionClass | None = None
    audit_warning: bool = False
    checks: dict[OnlineMetric, bool | None] = Field(default_factory=dict)
    reasons: tuple[OnlineReason, ...] = ()
    seconds: float | None = Field(default=None, ge=0)
    model_tokens: int | None = Field(default=None, ge=0)


class OnlineMetricRate(Frozen):
    """One metric over the window: answers checked, passes and the §14 target."""

    passed: int = Field(ge=0)
    total: int = Field(ge=0)
    rate: float | None  # null when no answer in the window was checked
    threshold: float | None  # the release threshold; null for the class-budget metrics
    # Latency and model tokens: whether each class's median meets its budget (null: unjudged).
    within_budget: bool | None = None


class OnlineScores(Frozen):
    """Pass rates over the last `window` scored answers (`GET /api/online/scores`)."""

    window: int
    scored: int  # scored answers in the window
    not_scored: int  # scorer failures in the whole ledger
    metrics: dict[OnlineMetric, OnlineMetricRate]


class OnlineQueueItem(ReviewQueueItem):
    """A review queue item flagged by online evaluation, with its reasons (plan §14)."""

    reasons: tuple[OnlineReason, ...]


class OnlineQueue(Frozen):
    """Flagged answers without a current review, oldest first (`GET /api/online/queue`)."""

    waiting: int
    items: tuple[OnlineQueueItem, ...]
