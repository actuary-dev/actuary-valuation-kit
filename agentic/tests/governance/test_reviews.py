"""Review records: four-eyes rule, digest binding, supersession and the hash chain (plan 8.5).

Every answer and review here is built in the test from invented ids; no sign-off or score is
stored outside the temporary folders.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import duckdb
import pytest
from pydantic import ValidationError

from avk_agents.config import Settings
from avk_agents.governance.reviews import (
    DuckDBReviewStore,
    InMemoryReviewStore,
    ReviewRefused,
    answer_sha256,
    build_review,
    current_reviews,
    pseudonym,
    reviews_path,
)
from avk_agents.schemas.plan import AnswerRecord, AuditCheck, AuditReport
from avk_agents.schemas.review import ReviewRecord, ReviewRequest, RubricScores
from avk_agents.schemas.tools import Principal

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
REVIEWER = Principal(user_id="actuary-b", role="reviewer")
SCORES = RubricScores(clarity=4, caveats=5, no_over_claiming=4, overall=4)


def answer(
    answer_id: str = "ans_" + "1" * 24, *, user: str = "analyst-a", **changes: object
) -> AnswerRecord:
    fields: dict[str, object] = {
        "answer_id": answer_id,
        "thread_id": "thread-1",
        "question": "Why did the unit-linked reserves increase?",
        "user_id": user,
        "status": "answered",
        "verdict": "pass",
        "markdown": "Reserves rose.",
        "draft_sha256": "0" * 64,
        "evidence_ids": (),
        "appendix": (),
        "citations": (),
        "approvals": (),
        "audit": AuditReport(
            verdict="pass", checks=(AuditCheck(check="A10", passed=True, detail="ok"),)
        ),
        "created_at": T0,
    }
    return AnswerRecord.model_validate({**fields, **changes})


def request(record: AnswerRecord, **changes: object) -> ReviewRequest:
    fields: dict[str, object] = {
        "answer_id": record.answer_id,
        "answer_sha256": answer_sha256(record),
        "verdict": "sign_off",
        "scores": SCORES,
    }
    return ReviewRequest.model_validate({**fields, **changes})


def test_a_reviewer_signs_off_an_answer_someone_else_asked() -> None:
    record = answer()
    review = build_review(request(record), record, REVIEWER, created_at=T0)
    assert review.review_id.startswith("rev_") and len(review.review_id) == 28
    assert (review.requester_id, review.reviewer_id, review.role) == (
        "analyst-a",
        "actuary-b",
        "reviewer",
    )
    assert review.answer_sha256 == answer_sha256(record) and review.supersedes is None
    # The id is the content digest: the same review twice has the same id.
    assert build_review(request(record), record, REVIEWER, created_at=T0) == review


@pytest.mark.parametrize("role", ["viewer", "requester", "admin"])
def test_only_the_reviewer_role_records_reviews(role: str) -> None:
    record = answer()
    with pytest.raises(ReviewRefused) as refused:
        build_review(request(record), record, Principal(user_id="actuary-b", role=role))  # type: ignore[arg-type]
    assert refused.value.code == "forbidden"


@pytest.mark.parametrize("who", ["analyst-a", " Analyst-A "])
def test_the_requester_never_reviews_their_own_answer(who: str) -> None:
    """Four eyes: the requester holding the reviewer role is still refused, in any case."""
    record = answer()
    with pytest.raises(ReviewRefused) as refused:
        build_review(request(record), record, Principal(user_id=who, role="reviewer"))
    assert refused.value.code == "forbidden" and "four-eyes" in refused.value.message


def test_a_changed_answer_needs_a_new_review() -> None:
    """The digest the reviewer read must still be the answer's digest (409 in the service)."""
    record = answer()
    read = request(record)
    changed = record.model_copy(update={"markdown": "Reserves rose sharply."})
    assert answer_sha256(changed) != answer_sha256(record)
    with pytest.raises(ReviewRefused) as refused:
        build_review(read, changed, REVIEWER)
    assert refused.value.code == "conflict"


def test_missing_and_unreleased_answers_are_refused() -> None:
    record = answer()
    with pytest.raises(ReviewRefused) as missing:
        build_review(request(record), None, REVIEWER)
    assert missing.value.code == "not_found"
    stopped = answer(status="insufficient_evidence", verdict=None, audit=None)
    with pytest.raises(ReviewRefused) as unreleased:
        build_review(request(stopped), stopped, REVIEWER)
    assert unreleased.value.code == "invalid"


def test_verdicts_carry_what_they_need() -> None:
    record = answer()
    with pytest.raises(ValidationError, match="failure category"):
        request(record, verdict="reject")
    with pytest.raises(ValidationError, match="Only a rejection"):
        request(record, failure="other")
    with pytest.raises(ValidationError, match="needs the comments"):
        request(record, verdict="sign_off_with_comments", comment="  ")
    with pytest.raises(ValidationError):
        request(record, scores={"clarity": 6, "caveats": 1, "no_over_claiming": 1, "overall": 1})
    rejected = build_review(
        request(
            record, verdict="reject", failure="wrong_driver", comment="Policy POL-123456 named"
        ),
        record,
        REVIEWER,
    )
    assert rejected.failure == "wrong_driver"
    assert "POL-123456" not in rejected.comment  # comments are scrubbed like questions


def test_a_later_review_supersedes_and_a_stale_one_is_not_current() -> None:
    """r1 signs off, r2 (another reviewer) rejects: r2 is current and names r1. After the
    answer's digest changes, neither is current until a review of the new digest exists."""
    record = answer()
    r1 = build_review(request(record), record, REVIEWER, created_at=T0)
    other = Principal(user_id="actuary-c", role="reviewer")
    r2 = build_review(
        request(record, verdict="reject", failure="over_claim"),
        record,
        other,
        current=r1,
        created_at=T0 + timedelta(minutes=5),
    )
    assert r2.supersedes == r1.review_id
    digest = answer_sha256(record)
    assert current_reviews([r1, r2], {record.answer_id: digest}) == {record.answer_id: r2}
    assert current_reviews([r1, r2], {record.answer_id: "f" * 64}) == {}
    with pytest.raises(ValueError, match="another answer"):
        build_review(
            request(answer("ans_" + "2" * 24)), answer("ans_" + "2" * 24), other, current=r1
        )


def _two_reviews() -> tuple[ReviewRecord, ReviewRecord]:
    first, second = answer(), answer("ans_" + "2" * 24)
    return (
        build_review(request(first), first, REVIEWER, created_at=T0),
        build_review(request(second), second, REVIEWER, created_at=T0),
    )


def test_stores_append_only_and_retry_idempotently(tmp_path: Path) -> None:
    r1, r2 = _two_reviews()
    for store in (InMemoryReviewStore(), DuckDBReviewStore(tmp_path / "reviews.duckdb")):
        store.record(r1)
        store.record(r2)
        store.record(r1)  # a retried append is a no-op
        assert store.reviews() == (r1, r2)
        assert store.reviews(r2.answer_id) == (r2,)
        forged = r1.model_copy(update={"comment": "changed after the fact"})
        with pytest.raises(ValueError, match="Conflicting content"):
            store.record(forged)
        assert store.reviews() == (r1, r2)


def test_the_hash_chain_detects_an_edited_row(tmp_path: Path) -> None:
    path = tmp_path / "reviews.duckdb"
    r1, r2 = _two_reviews()
    with DuckDBReviewStore(path) as store:
        store.record(r1)
        store.record(r2)
        assert store.verify_chain()
    with DuckDBReviewStore(path, read_only=True) as reader:
        assert reader.reviews() == (r1, r2) and reader.verify_chain()
    tampered = r1.model_copy(update={"verdict": "sign_off_with_comments", "comment": "edited"})
    with duckdb.connect(str(path)) as db:
        db.execute("UPDATE reviews SET payload = ? WHERE seq = 1", [tampered.model_dump_json()])
    with DuckDBReviewStore(path) as store:
        assert not store.verify_chain()


def test_pseudonyms_are_stable_keyed_and_case_insensitive(tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path / "home")
    a = pseudonym("actuary-b", settings)
    assert a.startswith("person_") and len(a) == len("person_") + 12
    assert pseudonym(" Actuary-B", settings) == a != pseudonym("analyst-a", settings)
    other = Settings.from_env(home=tmp_path / "other")
    assert pseudonym("actuary-b", other) != a  # the key is the workspace's own
    assert reviews_path(settings) == settings.home / "reviews.duckdb"
