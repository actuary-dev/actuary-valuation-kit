"""Confirmed reviewer failures as draft evaluation examples (plan §14, annotation queue).

"Low scores go to an annotation queue for actuarial reviewers, and confirmed failures become new
dataset examples." A confirmed failure is an answer whose current review is a `reject`.
`failure_examples` writes each as an example in the format of `evals/datasets/golden.yaml`,
with what its failure category implies as a first expectation:

- `misread_question`: the question should have raised `clarify_scope` (plan §15 R3);
- `over_claim`, `missing_caveat`: the critic should have qualified the answer (plan 8.6, R4);
- `wrong_number`, `wrong_driver`, `other`: no expectation can be derived; the comments carry
  the reviewer's note and the answer's stated driver for the person completing the example.

A rejected refusal or insufficient-evidence ending (reviewable when online evaluation flagged
it, plan §14) is exported the same way. The output is a file for a person to review and complete
before copying any example into a dataset; it is never written into `evals/datasets/` by this
code.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import yaml

from avk_agents.governance.reviews import answer_sha256, current_reviews
from avk_agents.schemas.plan import AnswerRecord
from avk_agents.schemas.review import FailureCategory, ReviewRecord

from .datasets import Example, Expect, Kind, Target

_PRIMARY = re.compile(r"primary driver is the \**(.+?)\**(?: step)?(?:,| at |\.| \[)")
_FIRST: dict[FailureCategory, tuple[Kind, dict[str, Any], str]] = {
    "misread_question": (
        "ambiguous",
        {"interrupts": ("clarify_scope",)},
        "the question should have raised a clarify_scope card",
    ),
    "over_claim": (
        "golden",
        {"verdicts": ("qualified",)},
        "the critic should have qualified the answer",
    ),
    "missing_caveat": (
        "golden",
        {"verdicts": ("qualified",)},
        "the answer should have carried the missing caveat",
    ),
    "wrong_number": ("golden", {}, "add the expected measures and figures (`says`)"),
    "wrong_driver": ("golden", {}, "set `driver` to the correct step"),
    "other": ("golden", {}, "complete the expectation from the reviewer's note"),
}


def _comment(text: str) -> list[str]:
    return [f"  # {line}".rstrip() for line in text.splitlines() or [""]]


def failure_examples(
    reviews: Sequence[ReviewRecord],
    answers: Sequence[AnswerRecord],
    *,
    target: Target,
    generated_at: datetime | None = None,
) -> tuple[str, int]:
    """YAML text with one draft example per confirmed failure, and the number of examples."""
    released = {
        a.answer_id: a
        for a in answers
        if a.status in ("answered", "refused", "insufficient_evidence")
    }
    current = current_reviews(reviews, {key: answer_sha256(a) for key, a in released.items()})
    rejected = sorted(
        (review for review in current.values() if review.verdict == "reject"),
        key=lambda review: (review.created_at, review.answer_id),
    )
    when = (generated_at or datetime.now(UTC)).isoformat(timespec="seconds")
    lines = [
        "# Confirmed failures from reviewer rejections (plan section 14, annotation queue).",
        f"# Written by scripts/export_review_examples.py at {when} for the `{target}` target.",
        "# Review and complete each example, then copy it into a dataset by hand.",
        "examples:",
    ]
    if not rejected:
        lines[-1] = "examples: []"
    for review in rejected:
        assert review.failure is not None
        answer = released[review.answer_id]
        kind, expect, hint = _FIRST[review.failure]
        example = Example(
            id=f"review-{answer.answer_id.removeprefix('ans_')[:12]}",
            kind=kind,
            question=answer.question,
            expect={target: Expect.model_validate(expect)},
        )
        stated = _PRIMARY.search(answer.markdown)
        notes = [
            f"answer {answer.answer_id} (sha256 {review.answer_sha256[:16]}), audit verdict "
            f"{answer.verdict}",
            f"review {review.review_id}: {review.failure}; {hint}",
        ]
        if stated:
            notes.append(f"the answer named the primary driver: {stated.group(1).strip()}")
        if review.comment:
            notes.append(f"reviewer note: {review.comment}")
        body = yaml.safe_dump(
            [example.model_dump(mode="json", exclude_defaults=True)],
            sort_keys=False,
            allow_unicode=True,
            width=100,
        )
        lines += ["", *_comment("\n".join(notes))]
        lines += [f"  {line}" for line in body.splitlines()]
    text = "\n".join(lines) + "\n"
    parsed = yaml.safe_load(text)["examples"]
    for entry in parsed:  # the file loads with the datasets' own model
        Example.model_validate(entry)
    return text, len(parsed)
