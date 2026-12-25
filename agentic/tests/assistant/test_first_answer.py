"""What a person meets first: a Studio with no book, and one approval to a first result."""

from __future__ import annotations

from pathlib import Path

import pytest

from .conftest import FakeStudio, Talk, of, said
from .test_conversation import live


@pytest.fixture
def empty(studio: FakeStudio) -> FakeStudio:
    studio.workspaces.clear()
    studio.held.clear()
    return studio


def ideas(events: list[tuple[str, dict[str, object]]]) -> list[object]:
    (found,) = of(events, "suggestions")
    return list(found["items"])


@pytest.mark.parametrize("text", ["What can you do?", "hi", "help", "How do I start?"])
def test_an_empty_studio_says_how_to_begin(text: str, talk: Talk, empty: FakeStudio) -> None:
    events = talk.say(text)
    assert "I value life policies" in said(events) and "no policies here yet" in said(events)
    assert "did not understand" not in said(events)
    assert not of(talk.say(str(ideas(events)[0])), "error")


def test_every_idea_for_an_empty_studio_works(talk: Talk, empty: FakeStudio) -> None:
    first, own, how = ideas(talk.say("What can you do?"))
    assert of(talk.say(str(first)), "proposal")[0]["changes"][0]["after"] == 200
    assert of(talk.say(str(own)), "open")[0]["screen"] == "import"
    assert of(talk.say(str(how)), "card")


def test_one_approval_makes_and_values_a_book(talk: Talk, empty: FakeStudio) -> None:
    events = talk.say("Value my policies")
    (held,) = of(events, "proposal")
    assert "Import policies" in said(events) and "Nothing runs until" in said(events)
    assert held["summary"] not in said(events)  # the card shows it
    assert ideas(events) == ["Import my own policies"] and empty.started == []

    events = talk.decide(held, "approve")
    made, valued = empty.started
    assert made["path"] == "/api/workspaces/demo" and valued["workspace"] == "new"
    assert 'The book "Demo" is made and valued. Present value' in said(events)
    assert of(events, "card") and of(events, "run")
    # With one plain run there is nothing to compare or to explain.
    assert not {"Compare the last two runs", "What moved?"} & set(ideas(events))


def test_a_change_goes_on_after_the_first_book(talk: Talk, empty: FakeStudio) -> None:
    (held,) = of(talk.say("Run term with 15% more deaths"), "proposal")
    assert held["confirm_label"] == "Make and value it"
    (then,) = of(talk.decide(held, "approve"), "proposal")
    assert "deaths up 15%" in then["title"] and len(empty.started) == 2


def test_a_book_that_cannot_be_valued_is_still_said_to_be_made(
    talk: Talk, empty: FakeStudio
) -> None:
    (held,) = of(talk.say("Value my policies"), "proposal")
    empty.outcome = "failed"
    words = said(talk.decide(held, "approve"))
    assert "is made, but valuing it did not finish" in words


def test_a_model_that_runs_nothing_there_is_leads_to_the_same_approval(
    empty: FakeStudio, tmp_path: Path
) -> None:
    talk, _ = live(empty, tmp_path, [("", [("propose_run", {})]), "Here is the first result."])
    (held,) = of(talk.say("Value my policies"), "proposal")
    assert held["title"] == "Value an invented Term book" and empty.started == []
    assert "Here is the first result." in said(talk.decide(held, "approve"))
