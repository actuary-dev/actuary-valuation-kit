"""Redacted online scores and reviewer read models (plan §§14 and 15 R9)."""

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
    """One observation keyed by answer id, including unselected or unavailable observations."""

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
    passed: int
    total: int
    rate: float | None
    threshold: float | None  # cost and latency use per-class limits


class OnlineScores(Frozen):
    window: int
    scored: int
    not_scored: int
    metrics: dict[OnlineMetric, OnlineMetricRate]


class OnlineQueueItem(ReviewQueueItem):
    reasons: tuple[OnlineReason, ...]


class OnlineQueue(Frozen):
    waiting: int
    items: tuple[OnlineQueueItem, ...]
