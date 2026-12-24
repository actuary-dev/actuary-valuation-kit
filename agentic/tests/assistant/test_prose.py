"""A figure in the assistant's words must be one the person can see."""

from __future__ import annotations

import pytest

from avk_agents.assistant import cards
from avk_agents.assistant.prose import LEFT_OUT, Prose, Shown

CARD = cards.card(
    "comparison",
    "Base and More deaths",
    "INR",
    {"rows": [cards.row("Profit", 961_514.16, 906_451.98)], "a_label": "A", "b_label": "B"},
    [cards.source("20260101-100000-aaaa", "f", None, 987, "Base")],
)


def shown() -> Shown:
    held = Shown()
    held.add(CARD, "What if deaths go up 15%?")
    return held


@pytest.mark.parametrize(
    "text",
    [
        "Profit fell from 961,514 to 906,452.",
        "Profit fell by 5.7%, to 0.91 million.",
        "It fell by about 55,000.",
        "It is now 9.06 lakh.",
        "You asked for 15% more deaths.",
        "Under IFRS 17 this is a loss.",
        "1. Look at the policies.\n2. Look at the lapses.\n",
        "Nothing here is a figure.",
        "About nine hundred thousand is left.",
    ],
)
def test_supported_text_stays(text: str) -> None:
    prose = Prose(shown())
    assert prose.feed(text) + prose.end() == text


@pytest.mark.parametrize(
    "text",
    [
        "Profit fell to 906,453.",
        "Profit fell by 6.2%.",
        "It is 2 million.",
        "It is two million.",
        "Solvency is a comfortable 180 percent.",
        "It dropped fifty percent.",
        "The run is dated 2025-12-31.",
        "The value sits at step 987.",
        "The gap is roughly 70,000.",
        "| Profit | 1,234 |",
    ],
)
def test_unsupported_figures_are_removed(text: str) -> None:
    prose = Prose(shown())
    assert prose.feed(text) + prose.end() == f"\n\n{LEFT_OUT}"


def test_only_the_sentence_with_the_figure_goes_however_it_arrives() -> None:
    text = "Profit fell to 906,452. That is 12.5% of assets. Look at the policies next."
    for size in (1, 3, 200):
        prose = Prose(shown())
        got = "".join(prose.feed(text[n : n + size]) for n in range(0, len(text), size))
        got += prose.end()
        assert got == f"Profit fell to 906,452. Look at the policies next.\n\n{LEFT_OUT}"
