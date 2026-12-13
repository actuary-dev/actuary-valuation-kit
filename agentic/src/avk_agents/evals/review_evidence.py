"""Reviewer sign-off and narrative quality for the milestone evidence (plan §§11 M1 and 14).

`export_reviews` turns a workspace's review records into `evals/reports/reviews.json`: the
released answers' digests and pseudonymised requesters, and every review with pseudonymised
reviewer and requester ids, verdict, rubric scores, failure category and answer digest. Comment
text never leaves the workspace. `review_rows` reads that file back for
`scripts/evidence_report.py`:

- "Actuarial reviewer sign-off" passes when at least 30 distinct answers have a current
  `sign_off` or `sign_off_with_comments` from a reviewer who is not the answer's requester;
- "Narrative quality" shows the mean of the reviewers' overall scores over the answers with a
  current four-eyes review, and passes at 4.0 or above once at least 30 answers are scored.

A review is current when it is the latest review of the answer's exported digest (a later
review supersedes an earlier one; a review of a changed answer no longer counts).
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from avk_agents.governance.reviews import answer_sha256
from avk_agents.schemas.plan import AnswerRecord
from avk_agents.schemas.review import SIGN_OFFS, ReviewRecord

from .datasets import EVALS

REVIEWS = EVALS / "reports" / "reviews.json"
FORMAT = 1
MINIMUM_ANSWERS = 30  # plan §11 M1: "an actuarial reviewer signs off 30 answers"
MINIMUM_MEAN = 4.0  # plan §14: narrative quality mean ≥ 4 of 5
PERSON = "Fail (unverified, needs a person)"

type Row = tuple[str, str, str, str]


def export_reviews(
    reviews: Sequence[ReviewRecord],
    answers: Sequence[AnswerRecord],
    pseudonym: Callable[[str], str],
    *,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """The `reviews.json` payload: pseudonymous ids, verdicts, scores and digests only."""
    released = sorted(
        (answer for answer in answers if answer.status == "answered"),
        key=lambda answer: answer.answer_id,
    )
    return {
        "format": FORMAT,
        "generated_at": (generated_at or datetime.now(UTC)).isoformat(timespec="seconds"),
        "answers": [
            {
                "answer_id": answer.answer_id,
                "answer_sha256": answer_sha256(answer),
                "requester": pseudonym(answer.user_id),
            }
            for answer in released
        ],
        "records": [
            {
                "review_id": review.review_id,
                "answer_id": review.answer_id,
                "answer_sha256": review.answer_sha256,
                "reviewer": pseudonym(review.reviewer_id),
                "requester": pseudonym(review.requester_id),
                "role": review.role,
                "created_at": review.created_at.isoformat(),
                "verdict": review.verdict,
                "scores": review.scores.model_dump(mode="json"),
                "failure": review.failure,
                "supersedes": review.supersedes,
            }
            for review in reviews
        ],
    }


@dataclass(frozen=True)
class ReviewSummary:
    records: int
    answers: int  # released answers in the export
    signed_off: int  # distinct answers with a current four-eyes sign-off
    scored: int  # distinct answers with a current four-eyes review (every verdict has scores)
    mean_overall: float | None
    reviewers: int


def summarise(payload: Mapping[str, Any]) -> ReviewSummary:
    """Count current four-eyes reviews in an exported payload (plan §§11 M1 and 14)."""
    if payload.get("format") != FORMAT:
        raise ValueError("Unknown reviews.json format")
    answers = {entry["answer_id"]: entry for entry in payload["answers"]}
    current: dict[str, Mapping[str, Any]] = {}
    for record in payload["records"]:  # append order: the latest review is current
        answer = answers.get(record["answer_id"])
        if answer is not None and answer["answer_sha256"] == record["answer_sha256"]:
            current[record["answer_id"]] = record
    valid = [
        record
        for answer_id, record in current.items()
        if record["role"] == "reviewer"
        and record["reviewer"] != answers[answer_id]["requester"]
        and record["reviewer"] != record["requester"]
    ]
    overall = [int(record["scores"]["overall"]) for record in valid]
    return ReviewSummary(
        records=len(payload["records"]),
        answers=len(answers),
        signed_off=sum(1 for record in valid if record["verdict"] in SIGN_OFFS),
        scored=len(overall),
        mean_overall=statistics.fmean(overall) if overall else None,
        reviewers=len({record["reviewer"] for record in valid}),
    )


def review_rows(text: str | None) -> tuple[Row, Row]:
    """The M1 sign-off row and the §14 narrative quality row from `reviews.json` text."""
    signoff_label, signoff_threshold = "Actuarial reviewer sign-off", f"{MINIMUM_ANSWERS} answers"
    narrative_label, narrative_threshold = "Narrative quality", "Mean ≥ 4 of 5"
    if text is None:
        return (
            (signoff_label, signoff_threshold, "No reviews.json", PERSON),
            (narrative_label, narrative_threshold, "No reviews.json", PERSON),
        )
    try:
        found = summarise(json.loads(text))
    except (KeyError, TypeError, ValueError):
        return (
            (signoff_label, signoff_threshold, "Unreadable reviews.json", "Fail (unverified)"),
            (narrative_label, narrative_threshold, "Unreadable reviews.json", "Fail (unverified)"),
        )
    reviewers = f"{found.reviewers} reviewer" + ("" if found.reviewers == 1 else "s")
    if found.signed_off == 0:
        signoff = f"No sign-offs in reviews.json ({found.records} review records)"
    else:
        signoff = (
            f"{found.signed_off} answers signed off by a reviewer other than the requester "
            f"({reviewers})"
        )
    signed = "Pass" if found.signed_off >= MINIMUM_ANSWERS else PERSON
    if found.mean_overall is None:
        narrative, quality = "No reviewer scores in reviews.json", PERSON
    else:
        answers = "answer" if found.scored == 1 else "answers"
        narrative = (
            f"Reviewer mean {found.mean_overall:.2f} of 5 over {found.scored} {answers} "
            f"({reviewers})"
        )
        if found.scored < MINIMUM_ANSWERS:
            narrative += f"; needs {MINIMUM_ANSWERS} scored answers"
            quality = PERSON
        else:
            quality = "Pass" if found.mean_overall >= MINIMUM_MEAN else "Fail"
    return (
        (signoff_label, signoff_threshold, signoff, signed),
        (narrative_label, narrative_threshold, narrative, quality),
    )
