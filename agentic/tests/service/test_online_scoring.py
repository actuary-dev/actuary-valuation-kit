"""Online score sampling, storage and pass rates without the service (plan §14)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from avk_agents.governance.ledger import InMemoryLedger
from avk_agents.schemas.online import OnlineScore
from avk_agents.service.online import sampled, score_rates

DAY = datetime(2026, 12, 1, tzinfo=UTC)


def score(n: int, status: str = "scored", **fields: Any) -> OnlineScore:
    return OnlineScore.model_validate(
        {
            "answer_id": f"ans_{n:024x}",
            "released_at": DAY + timedelta(days=n),
            "scored_at": DAY + timedelta(days=n, minutes=1),
            "status": status,
            **fields,
        }
    )


def test_sampling_is_stable_and_independent_per_purpose() -> None:
    ids = [f"ans_{n:024x}" for n in range(2000)]
    assert not any(sampled(answer, "score", 0.0) for answer in ids)
    assert all(sampled(answer, "score", 1.0) for answer in ids)
    tenth = [answer for answer in ids if sampled(answer, "score", 0.1)]
    # A hash-uniform 10% sample of 2,000 ids: about 200 (three standard deviations: ±40).
    assert 160 <= len(tenth) <= 240
    assert tenth == [answer for answer in ids if sampled(answer, "score", 0.1)]  # replayable
    review = {answer for answer in ids if sampled(answer, "review", 0.1)}
    assert review != set(tenth)  # the review sample is drawn independently


def test_pass_rates_judge_budgets_by_class_median() -> None:
    # Budgets (evals/thresholds.yaml): read_only 60 s, on_demand_compute 600 s.
    scores = [
        score(
            1,
            question_class="read_only",
            seconds=30,
            checks={
                "numeric_fidelity": True,
                "latency": True,
                "model_tokens": None,
            },
        ),
        score(
            2,
            question_class="read_only",
            seconds=90,
            checks={
                "numeric_fidelity": True,
                "latency": False,
                "model_tokens": None,
            },
        ),
        score(
            3,
            question_class="read_only",
            seconds=50,
            checks={
                "numeric_fidelity": False,
                "latency": True,
                "model_tokens": None,
            },
        ),
        score(
            4,
            question_class="on_demand_compute",
            seconds=500,
            checks={
                "numeric_fidelity": None,
                "latency": True,
                "model_tokens": None,
            },
        ),
        score(5, status="not_scored"),
        score(6, status="not_sampled"),
    ]
    rates = score_rates(scores, window=100)
    assert (rates.scored, rates.not_scored) == (4, 1)
    # Numeric fidelity: 2 passes of the 3 answers it applies to; answer 4 has no figures.
    numeric = rates.metrics["numeric_fidelity"]
    assert (numeric.passed, numeric.total, numeric.rate, numeric.threshold) == (2, 3, 2 / 3, 1.0)
    # Latency: 3 of 4 answers within their own budget, and both class medians within budget:
    # read_only median(30, 90, 50) = 50 <= 60 and on_demand_compute median(500) = 500 <= 600.
    latency = rates.metrics["latency"]
    assert (latency.passed, latency.total, latency.threshold) == (3, 4, None)
    assert latency.within_budget is True
    # No live model recorded tokens: nothing to judge.
    tokens = rates.metrics["model_tokens"]
    assert (tokens.total, tokens.rate, tokens.within_budget) == (0, None, None)

    # The last 3 releases (answers 2 to 4): read_only median(90, 50) = 70 > 60 fails the budget.
    recent = score_rates(scores, window=3)
    assert recent.scored == 3
    assert (recent.metrics["latency"].passed, recent.metrics["latency"].total) == (2, 3)
    assert recent.metrics["latency"].within_budget is False
    assert recent.not_scored == 1  # scorer failures are counted over the whole ledger


def test_the_ledger_keeps_one_score_per_answer() -> None:
    ledger = InMemoryLedger()
    first = score(1, question_class="read_only", seconds=1.5, checks={"privacy": True})
    ledger.record_online_score("thread-1", first)
    ledger.record_online_score("thread-1", first)  # a replayed write of the same score
    assert ledger.online_scores() == (first,)
    assert ledger.online_scores(first.answer_id) == (first,)
    assert ledger.online_scores(score(2).answer_id) == ()
    with pytest.raises(ValueError, match="Conflicting content"):
        ledger.record_online_score("thread-1", first.model_copy(update={"seconds": 2.0}))
