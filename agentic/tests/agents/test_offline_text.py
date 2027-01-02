"""P1 for the offline paths (plan 8.6, A1): no template writes a figure outside a placeholder.

Every interpretation the offline intake offers, and every finding, caveat and draft the offline
specialists and synthesiser write, passes the audit's own number lint: no digit, number word
or currency sign outside `{{E:...}}` placeholders, citations and whitelisted names.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from avk_agents.agents.offline.intake import classify
from avk_agents.agents.text import assert_no_free_digits, free_digits
from avk_agents.governance._language import lint_numbers

from . import support
from .test_walkthroughs import VARIANTS

QUESTIONS = (
    support.Q1,
    support.Q2,
    support.Q3,
    *VARIANTS,
    "Tell me about the unit-linked reserves",
    "Why is the unit-linked equity sensitivity asymmetric?",
    "Why did the unit-linked reserves rise in the last quarter, using existing runs only?",
    "Explain how the unit-linked general-fund reserve floor works.",
    "Why did the term reserves increase?",
    "List the policy numbers of the unit-linked policyholders",
)


def test_the_lint_sees_digits_and_words() -> None:
    """The check itself: a digit, a number word and a currency sign are each caught; a
    placeholder, a citation and a whitelisted name are not."""
    assert free_digits("rose by 12 percent") == ["1", "2"]
    assert lint_numbers("rose by twelve million")
    assert lint_numbers("rose by £ a lot")
    clean = "Rose by {{E:ev_0123456789ab|money}} under IFRS 17 [[C:ps_0123456789ab]]."
    assert assert_no_free_digits(clean, "clean") == clean


@pytest.mark.parametrize("question", QUESTIONS)
def test_intake_readings_carry_no_figures(question: str) -> None:
    result = classify(question, user=support.REQUESTER)
    texts = [result.ambiguity or "", result.refusal or "", *result.notes]
    for reading in result.interpretations:
        texts.extend((reading.label, reading.description))
    for text in texts:
        assert_no_free_digits(text, question)


@pytest.mark.parametrize("question", QUESTIONS)
def test_offline_answers_carry_no_figures(tmp_path: Path, question: str) -> None:
    outcome = asyncio.run(support.ask(support.runtime(tmp_path), question))
    state = outcome.state
    texts = [str(state.get("scope", {}).get("interpretation", ""))]
    texts.extend(finding.statement for finding in state.get("findings", []))
    draft = state.get("draft")
    if draft is not None:
        texts.extend((draft.markdown, *draft.caveats))
    if outcome.status in ("refused", "clarify"):
        texts.append(state["markdown"])  # written without evidence: no figure at all
    for text in texts:
        assert_no_free_digits(text, question)


@pytest.mark.parametrize(
    "question",
    (
        "What is the best estimate liability of the demo term book?",
        "What is the best-estimate reserve of Term, and did it change?",
        "How large are the term reserves?",
    ),
)
def test_a_question_about_an_amount_needs_no_choice(question: str) -> None:
    """It is read like the movement between two valuations, which states the closing amount."""
    result = classify(question, user=support.REQUESTER)
    assert result.ambiguity is None and result.family == "movement_driver"
