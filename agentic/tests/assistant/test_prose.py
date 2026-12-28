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


SIGNED = [
    cards.card("metric", "Profit", "INR", {"value": -12_345.0}, []),
    cards.card("metric", "Reserve", "INR", {"value": 88_000.0}, []),
    cards.card("comparison", "Cash", "INR", {"rows": [cards.row("Cash", 50_000.0, 43_000.0)]}, []),
]


@pytest.mark.parametrize(
    ("text", "right"),
    [
        ("Profit was -12,345.", True),
        ("Profit was INR \u221212,345.", True),
        ("Profit was minus 12,345.", True),
        ("There is a loss of 12,345.", True),
        ("The loss was about 12,000.", True),
        ("It lost 12,345.", True),
        ("Profit was 12,345.", False),
        ("There is a profit of 12,345.", False),
        ("There is a profit of twelve thousand.", False),
        ("The reserve is 88,000.", True),
        ("With lower lapses the reserve is 88,000.", True),
        ("The reserve is -88,000.", False),
        ("That is a loss of 88,000.", False),
        ("Cash fell by 7,000 (14%), from 50,000 to 43,000.", True),
        ("Cash fell from 50,000 to 43,000, a drop of 7,000.", True),
        ("Cash is 7,000 lower, or 14% down.", True),
        ("Cash fell by 7,000, or 14%.", True),
        ("Cash is 7,000 lower (about 14%).", True),
        ("Cash rose by 7,000, or 14%.", False),
        ("Cash is down by 14 percent.", True),
        ("Cash is down by fourteen percent.", True),
        ("The change is -7,000.", True),
        ("Fewer deaths reduced the profit by INR 7,000.", True),
        ("More deaths raised the profit by INR 7,000.", False),
        ("There is a 12,345 loss.", True),
        ("The two differ by 7,000.", True),
        ("Cash rose by 7,000.", False),
        ("Cash is 7,000 higher.", False),
        ("Cash went up 14%.", False),
        ("Cash rose by fourteen percent.", False),
        ("Lapses went up, so cash fell by 7,000.", True),
    ],
)
def test_a_figure_keeps_its_sign(text: str, right: bool) -> None:
    held = Shown()
    held.add(SIGNED)
    prose = Prose(held)
    assert prose.feed(text) + prose.end() == (text if right else f"\n\n{LEFT_OUT}")


@pytest.mark.parametrize(
    ("asked", "text", "right"),
    [
        ("What if deaths go up 15%?", "You asked for 15% more deaths.", True),
        ("Knock 10% off lapses", "You asked for lapses 10% lower.", True),
        ("lapses down 10%", "You asked for a 10% cut in lapses.", True),
        ("lapses down 10%", "You asked for lapses up 10%.", False),
        ("Why is profit -500?", "Profit is -500 because of claims.", True),
        ("Why is profit -500?", "Profit is 500.", False),
        ("ages 40-60", "You asked for ages 40 to 60.", True),
    ],
)
def test_what_a_person_wrote_keeps_its_sign(asked: str, text: str, right: bool) -> None:
    held = Shown()
    held.add_said(asked)
    prose = Prose(held)
    assert prose.feed(text) + prose.end() == (text if right else f"\n\n{LEFT_OUT}")


def test_only_the_sentence_with_the_figure_goes_however_it_arrives() -> None:
    text = "Profit fell to 906,452. That is 12.5% of assets. Look at the policies next."
    for size in (1, 3, 200):
        prose = Prose(shown())
        got = "".join(prose.feed(text[n : n + size]) for n in range(0, len(text), size))
        got += prose.end()
        assert got == f"Profit fell to 906,452. Look at the policies next.\n\n{LEFT_OUT}"
