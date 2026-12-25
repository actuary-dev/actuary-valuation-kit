"""Requests in several parts with a scripted model, and turns that must not end in silence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from avk_agents.assistant import scoring
from avk_agents.assistant.llm import ModelError
from avk_agents.assistant.parts import check, split

from .conftest import FakeStudio, Json, of, said
from .test_conversation import live

PRODUCTS = scoring.products()
PLAIN = ("propose_run", {"product": "TERM"})
MORE = [{"assumption": "mortality", "multiply_by": 1.15}]
DEATHS = ("propose_run", {"product": "TERM", "changes": MORE})
COMPARE: tuple[str, Json] = ("compare_runs", {})


def last_buttons(events: list[tuple[str, Json]]) -> list[str]:
    return [str(item) for item in of(events, "suggestions")[-1]["items"]]


FORMS = [
    "Value the usual term product on the same policies, then compare the two",
    "Value term, and after that compare the two",
    "Value term. Compare the two.",
    "1. value term\n2. compare the two",
    "- Value term\n- Compare the two",
    "1. value term 2. compare the two",
]


@pytest.mark.parametrize("text", FORMS)
def test_the_first_part_is_proposed_and_the_rest_done_after_approval(
    text: str, studio: FakeStudio, tmp_path: Path
) -> None:
    talk, model = live(studio, tmp_path, [("", [PLAIN]), ("", [COMPARE]), "They differ."])
    events = talk.say(text)
    (held,) = of(events, "proposal")
    assert 'I go on with "compare the two"' in said(events).replace("Compare", "compare")
    assert studio.started == []

    events = talk.decide(held, "approve")
    assert len(studio.started) == 1
    assert "do it now" in model.sent[1] and "ompare the two" in model.sent[1]
    assert any(card["kind"] == "comparison" for card in of(events, "card"))
    assert "They differ." in said(events) and "Still open" not in said(events)


@pytest.mark.parametrize("text", FORMS)
def test_the_program_does_the_rest_when_the_model_forgets_it(
    text: str, studio: FakeStudio, tmp_path: Path
) -> None:
    talk, _ = live(studio, tmp_path, [("", [PLAIN]), "It is done."])
    (held,) = of(talk.say(text), "proposal")
    events = talk.decide(held, "approve")
    assert any(card["kind"] == "comparison" for card in of(events, "card")), said(events)


def test_a_later_part_that_needs_approval_waits_again(studio: FakeStudio, tmp_path: Path) -> None:
    report: tuple[str, Json] = ("propose_report", {})
    turns = [("", [PLAIN]), ("", [COMPARE, report]), "Written."]
    talk, _ = live(studio, tmp_path, turns)
    (held,) = of(talk.say("Value term, then compare the two, then write it up"), "proposal")
    events = talk.decide(held, "approve")
    (second,) = of(events, "proposal")
    assert second["id"] != held["id"] and "I go on with" not in said(events)


def test_a_declined_proposal_names_the_rest(studio: FakeStudio, tmp_path: Path) -> None:
    talk, _ = live(studio, tmp_path, [("", [PLAIN])])
    (held,) = of(talk.say(FORMS[0]), "proposal")
    events = talk.decide(held, "decline")
    assert '"compare the two"' in said(events)
    assert last_buttons(events) == ["compare the two"]


def test_another_message_drops_the_rest(studio: FakeStudio, tmp_path: Path) -> None:
    talk, _ = live(studio, tmp_path, [("", [PLAIN]), "Hello.", "Done."])
    (held,) = of(talk.say(FORMS[0]), "proposal")
    talk.say("Thanks")
    assert "compare" not in said(talk.decide(held, "approve")).lower()


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("Value term at 3.75%, then compare the two", "3.75%"),
        ("Value term with fewer lapses, then compare the two", "fewer"),
        ("Value term, then with 10% more deaths", "10%"),
        ("Value term and run it with 10% more deaths", "10%"),
        ("1. value term with lapses down 5%\n2. compare the two", "5%"),
        ("Value term. After that do 7.5 for women", "7.5"),
        ("Value term with deaths up 10%. Then lower it to 5%", "5%"),
    ],
)
def test_a_word_that_no_part_uses_still_stops_the_proposal(
    text: str, word: str, studio: FakeStudio, tmp_path: Path
) -> None:
    talk, _ = live(studio, tmp_path, [("", [PLAIN]), ("", [PLAIN])])
    events = talk.say(text)
    assert not of(events, "proposal")
    assert word in said(events) and last_buttons(events)


def test_what_is_a_part_of_a_request() -> None:
    assert [part for part, _ in split("Show my runs, then value term. My boss wants it.")] == [
        "Show my runs",
        "value term. My boss wants it.",
    ]
    held, rest = check("Show my runs, then value term with 15% more deaths", [DEATHS], PRODUCTS, {})
    assert held is None and rest == []


# No turn ends without an answer ----------------------------------------------------------------


HELD = "deaths up 10%"  # and the model proposes 15%


@pytest.mark.parametrize(
    "after",
    ["", "All right.", ("", [COMPARE]), ModelError("It is busy.", "Try again."), ("", [DEATHS])],
)
def test_a_held_back_proposal_says_why_and_what_to_press(
    after: Any, studio: FakeStudio, tmp_path: Path
) -> None:
    talk, _ = live(studio, tmp_path, [("", [DEATHS]), after, "They differ."])
    events = talk.say(HELD)
    assert not of(events, "proposal")
    assert "Nothing is set up yet." in said(events) and "10%" in said(events)
    assert "Press an answer below" in said(events) and last_buttons(events)
    assert any("Not shown to you" in tool["summary"] for tool in of(events, "tool"))


def test_the_question_of_the_model_is_not_asked_twice(studio: FakeStudio, tmp_path: Path) -> None:
    talk, _ = live(
        studio, tmp_path, [("", [DEATHS]), "Do you mean more deaths by the amount said?"]
    )
    events = talk.say(HELD)
    assert "Nothing is set up yet." not in said(events) and last_buttons(events)


def test_a_model_that_only_talks_about_a_run(studio: FakeStudio, tmp_path: Path) -> None:
    talk, _ = live(studio, tmp_path, ["I will look into that for you."])
    events = talk.say("Run term with 15% more deaths")
    assert "Nothing is set up yet." in said(events)
    assert last_buttons(events) == ["Deaths up 15% for term"]


def test_a_refusal_is_said_when_the_model_says_nothing(studio: FakeStudio, tmp_path: Path) -> None:
    wrong = ("propose_run", {"product": "NO_SUCH"})
    talk, _ = live(studio, tmp_path, [("", [("list_runs", {})]), ("", [wrong]), ""])
    events = talk.say("Value the whale product")
    (failed,) = [tool for tool in of(events, "tool") if tool["status"] == "failed"]
    assert failed["summary"] in said(events)
