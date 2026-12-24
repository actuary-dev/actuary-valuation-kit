"""Reviewer sign-off and narrative quality rows, the exports and the review sample (WP14).

Plan §11 M1 asks for 30 answers signed off by an actuarial reviewer, and plan §14 for a mean
narrative score of at least 4 of 5. Every review here is invented inside the test or written to
a temporary workspace; the committed `evals/reports/reviews.json` holds none.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
import yaml

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.config import Settings
from avk_agents.evals.datasets import Example
from avk_agents.evals.driver import world_settings
from avk_agents.evals.review_evidence import (
    PERSON,
    REVIEWS,
    export_reviews,
    review_rows,
    summarise,
)
from avk_agents.evals.review_examples import failure_examples
from avk_agents.evals.review_sample import SampleError, build_sample, sample_examples
from avk_agents.governance.reviews import (
    DuckDBReviewStore,
    answer_sha256,
    build_review,
    reviews_path,
)
from avk_agents.schemas.plan import AnswerRecord
from avk_agents.schemas.review import ReviewRequest, RubricScores
from avk_agents.schemas.tools import Principal
from avk_agents.service.wiring import StaticGateway

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def payload(
    signed: int, overall: Callable[[int], int], extra: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """`signed` answers, each with one current four-eyes sign-off scored `overall(i)`."""
    answers = [
        {"answer_id": f"ans_{i:024x}", "answer_sha256": f"{i:064x}", "requester": "person_a"}
        for i in range(signed)
    ]
    records = [
        {
            "review_id": f"rev_{i:024x}",
            "answer_id": f"ans_{i:024x}",
            "answer_sha256": f"{i:064x}",
            "reviewer": "person_b",
            "requester": "person_a",
            "role": "reviewer",
            "created_at": T0.isoformat(),
            "verdict": "sign_off",
            "scores": {"clarity": 4, "caveats": 4, "no_over_claiming": 4, "overall": overall(i)},
            "failure": None,
            "supersedes": None,
        }
        for i in range(signed)
    ]
    return {
        "format": 1,
        "generated_at": T0.isoformat(),
        "answers": answers,
        "records": records + (extra or []),
    }


def test_without_reviews_both_rows_stay_unverified() -> None:
    assert review_rows(None)[0] == (
        "Actuarial reviewer sign-off",
        "30 answers",
        "No reviews.json",
        PERSON,
    )
    signoff, narrative = review_rows(json.dumps(payload(0, lambda i: 5)))
    assert signoff == (
        "Actuarial reviewer sign-off",
        "30 answers",
        "No sign-offs in reviews.json (0 review records)",
        PERSON,
    )
    assert narrative == (
        "Narrative quality",
        "Mean ≥ 4 of 5",
        "No reviewer scores in reviews.json",
        PERSON,
    )
    assert review_rows("{not json")[0][3] == "Fail (unverified)"


def test_the_committed_export_holds_no_review() -> None:
    """The repository's reviews.json was exported from an empty workspace: zero records."""
    committed = json.loads(REVIEWS.read_text(encoding="utf-8"))
    assert committed["format"] == 1 and committed["answers"] == [] and committed["records"] == []
    assert all(row[3] == PERSON for row in review_rows(REVIEWS.read_text(encoding="utf-8")))


def test_thirty_signed_off_answers_pass_with_their_mean() -> None:
    """20 answers score 4 and 10 score 5: mean (20 x 4 + 10 x 5) / 30 = 130 / 30 = 4.33."""
    signoff, narrative = review_rows(json.dumps(payload(30, lambda i: 4 if i < 20 else 5)))
    assert signoff == (
        "Actuarial reviewer sign-off",
        "30 answers",
        "30 answers signed off by a reviewer other than the requester (1 reviewer)",
        "Pass",
    )
    assert narrative[2:] == ("Reviewer mean 4.33 of 5 over 30 answers (1 reviewer)", "Pass")


def test_a_low_mean_fails_and_a_short_sample_stays_unverified() -> None:
    """27 x 4 + 3 x 3 = 117, and 117 / 30 = 3.90 < 4; 29 answers are one short of 30."""
    low = review_rows(json.dumps(payload(30, lambda i: 4 if i < 27 else 3)))[1]
    assert low[2:] == ("Reviewer mean 3.90 of 5 over 30 answers (1 reviewer)", "Fail")
    signoff, narrative = review_rows(json.dumps(payload(29, lambda i: 5)))
    assert signoff[3] == PERSON and signoff[2].startswith("29 answers signed off")
    assert narrative[2:] == (
        "Reviewer mean 5.00 of 5 over 29 answers (1 reviewer); needs 30 scored answers",
        PERSON,
    )


def test_only_current_four_eyes_reviews_count() -> None:
    """Of 30 sign-offs, answer 0's is superseded by a rejection, answer 1's latest review is
    by its requester, and answer 2's latest review is of a stale digest (the earlier sign-off
    stays current). That leaves 30 - 2 = 28 sign-offs, and 29 scored answers."""
    base = payload(30, lambda i: 4)
    first, second = base["records"][0], base["records"][1]
    later = [
        {**first, "review_id": "rev_" + "f" * 24, "verdict": "reject", "failure": "over_claim"},
        {**second, "review_id": "rev_" + "e" * 24, "reviewer": "person_a"},
        {**base["records"][2], "review_id": "rev_" + "d" * 24, "answer_sha256": "9" * 64},
    ]
    found = summarise({**base, "records": base["records"] + later})
    assert (found.records, found.signed_off, found.scored) == (33, 28, 29)
    assert found.mean_overall == 4.0 and found.reviewers == 1


def answer(index: int, user: str = "analyst-a") -> AnswerRecord:
    return AnswerRecord(
        answer_id=f"ans_{index:024x}",
        thread_id=f"thread-{index}",
        question="Why did the unit-linked reserves increase?",
        user_id=user,
        status="answered",
        verdict="pass",
        markdown="The primary driver is the **Economic** step.",
        draft_sha256="0" * 64,
        evidence_ids=(),
        appendix=(),
        citations=(),
        approvals=(),
        audit=None,
        created_at=T0,
    )


def review(record: AnswerRecord, who: str, **changes: Any) -> Any:
    request = ReviewRequest.model_validate(
        {
            "answer_id": record.answer_id,
            "answer_sha256": answer_sha256(record),
            "verdict": "sign_off",
            "scores": RubricScores(clarity=3, caveats=4, no_over_claiming=5, overall=4),
            **changes,
        }
    )
    return build_review(request, record, Principal(user_id=who, role="reviewer"), created_at=T0)


def test_the_export_carries_pseudonyms_digests_and_scores_but_no_text() -> None:
    first, second = answer(1), answer(2)
    secret = "Comment that must stay in the workspace"
    records = [review(first, "actuary-b", verdict="sign_off_with_comments", comment=secret)]
    exported = export_reviews(records, [first, second], lambda user: f"person_{user[::-1]}")
    text = json.dumps(exported)
    assert secret not in text and first.question not in text and "actuary-b" not in text
    assert exported["records"][0]["reviewer"] == "person_b-yrautca"
    assert exported["records"][0]["scores"] == {
        "clarity": 3,
        "caveats": 4,
        "no_over_claiming": 5,
        "overall": 4,
    }
    assert [a["answer_sha256"] for a in exported["answers"]] == [
        answer_sha256(first),
        answer_sha256(second),
    ]
    assert summarise(exported).signed_off == 1


def test_export_scripts_read_a_workspace(tmp_path: Path) -> None:
    """Two answers in a workspace ledger: one signed off, one rejected (a confirmed failure).
    The export counts one sign-off and two scored answers by two reviewers; the failure becomes
    one draft example that loads with the datasets' Example model."""
    from avk_agents.governance.ledger_store import DuckDBLedger

    home = tmp_path / "home"
    settings = Settings.from_env(home=home)
    first, second = answer(1), answer(2)
    with DuckDBLedger(settings.ledger_db) as ledger:
        ledger.record_answer(first)
        ledger.record_answer(second)
    note = "Not the economic step"
    with DuckDBReviewStore(reviews_path(settings)) as store:
        store.record(review(first, "actuary-b"))
        store.record(
            review(second, "actuary-c", verdict="reject", failure="wrong_driver", comment=note)
        )

    out = tmp_path / "reviews.json"
    assert script("export_reviews").main(["--home", str(home), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert note not in text and "actuary-" not in text
    found = summarise(json.loads(text))
    assert (found.records, found.signed_off, found.scored, found.reviewers) == (2, 1, 2, 2)

    drafts = tmp_path / "drafts.yaml"
    examples = script("export_review_examples")
    assert examples.main(["--home", str(home), "--out", str(drafts)]) == 0
    loaded = yaml.safe_load(drafts.read_text(encoding="utf-8"))["examples"]
    assert [Example.model_validate(e).question for e in loaded] == [second.question]
    inside = SCRIPTS.parent / "evals" / "datasets" / "drafts.yaml"
    assert examples.main(["--home", str(home), "--out", str(inside)]) == 1
    assert not inside.exists()


def test_a_confirmed_failure_becomes_a_draft_example() -> None:
    first, second, third = answer(1), answer(2), answer(3)
    reviews = [
        review(
            first,
            "actuary-b",
            verdict="reject",
            failure="misread_question",
            comment="Read 'capital' as reserves",
        ),
        review(
            second, "actuary-b", verdict="reject", failure="wrong_driver", comment="Driver is lapse"
        ),
        review(third, "actuary-b"),
    ]
    text, count = failure_examples(reviews, [first, second, third], target="world", generated_at=T0)
    assert count == 2 and "2026-12-01T09:00:00+00:00" in text
    loaded = [Example.model_validate(e) for e in yaml.safe_load(text)["examples"]]
    assert [e.kind for e in loaded] == ["ambiguous", "golden"]
    assert loaded[0].expect["world"].interrupts == ("clarify_scope",)
    assert loaded[1].expect["world"].driver is None  # left for the person completing it
    assert "# the answer named the primary driver: Economic" in text
    assert "# reviewer note: Driver is lapse" in text
    assert all(e.id.startswith("review-") for e in loaded)


def test_the_sample_has_thirty_unique_unit_linked_questions() -> None:
    chosen = sample_examples()
    assert len(chosen) == 30 and len({e.id for e in chosen}) == 30
    assert len({e.question for e in chosen}) == 30


@pytest.mark.integration
def test_the_sample_releases_answers_into_one_workspace(tmp_path: Path) -> None:
    """Three questions released in the demo world; a second build into the home is refused."""
    home = tmp_path / "review-home"

    def build(limit: int) -> Any:
        settings = world_settings(home)
        tools = StaticGateway(WorldGateway(DemoWorld()))
        chosen = sample_examples()[:limit]
        return asyncio.run(
            build_sample(settings, chosen, target="world", tools=tools, worker=False)
        )

    answers = build(3)
    assert [a.status for a in answers] == ["answered"] * 3 and all(a.answer_id for a in answers)
    with pytest.raises(SampleError, match="already holds 3 answers"):
        build(1)
    assert not reviews_path(world_settings(home)).exists()  # building records no review
