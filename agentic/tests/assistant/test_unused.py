"""No word with a meaning is left out without a question, whoever read the request."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from avk_agents.assistant import scoring
from avk_agents.assistant.hearing import hear

from .conftest import FakeStudio, Talk, of, said
from .test_conversation import live

KNOWN = scoring.products()


def changed(text: str) -> list[dict[str, Any]]:
    ((_, given),) = hear(text, KNOWN).asks
    found: list[dict[str, Any]] = given["changes"]
    return found


@pytest.mark.parametrize(
    ("text", "factor"),
    [
        ("how bad is it if half as many people again surrender", 1.5),
        ("a third as many lapses again", 1 + 0.333333),
        ("as many people again die", 2),
        ("twice as many lapses", 2),
        ("lapses halved", 0.5),
        ("raise lapses not by 10% but by 20%", 1.2),
        ("cut expenses to 90%", 0.9),
        ("cut expenses by 90%", 0.1),
        ("don't touch lapses, raise deaths by 10%", 1.1),
    ],
)
def test_a_size_is_read_as_it_is_meant(text: str, factor: float) -> None:
    (change,) = changed(text)
    assert change["multiply_by"] == pytest.approx(factor, abs=1e-4)


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("deaths up 10% except for women", "except for women"),
        ("deaths up 10% for smokers", "smokers"),
        ("deaths up 10% at 31 March 2026", "31 march 2026"),
        ("run term and annuity with 10% more deaths", "annuity"),
        ("deaths up 10%, lapses 5% the other way", "the other way"),
        ("run term without lapses", "without lapses"),
        ("raise expenses to 90%", "raise"),
        ("deaths up 10 per mille", "per mille"),
        ("deaths up 10% in Scotland", "scotland"),
        ("What if inflation makes running this 12% dearer?", "inflation"),
    ],
)
def test_an_unused_word_is_asked_about(text: str, word: str) -> None:
    heard = hear(text, KNOWN)
    assert not heard.asks and f'"{word}"' in heard.question and heard.buttons
    for button in heard.buttons:
        assert hear(button, KNOWN).asks, button


def test_a_level_and_an_unclear_multiple_have_two_answers() -> None:
    assert hear("lapses from 10% to 15%", KNOWN).buttons == [
        "Lapses up 50%",
        "Lapses up 5 percentage points",
    ]
    assert not hear("three times more lapses", KNOWN).asks


def test_what_a_question_did_not_use_is_said_beside_the_answer(talk: Talk) -> None:
    assert 'I did not use "last quarter"' in said(talk.say("what moved since last quarter"))


def test_a_proposal_says_the_change_in_both_forms(talk: Talk) -> None:
    (held,) = of(talk.say("lapses up 50%"), "proposal")
    assert "Lapses up 50%" in held["summary"]
    assert "Lapses × 1.5, so 5% becomes 7.5%" in held["summary"]
    (held,) = of(talk.say("lapses up 2 percentage points"), "proposal")
    assert "Lapses + 2 percentage points, so 5% becomes 7%" in held["summary"]
    (held,) = of(talk.say("deaths up 10% and lapses down 20%, together and each alone"), "proposal")
    assert "Deaths × 1.1, so 4.5% becomes 4.95% (age 45" in held["summary"]
    assert "Lapses × 0.8, so 5% becomes 4%" in held["summary"]


HALF = ("propose_run", {"changes": [{"assumption": "lapse", "multiply_by": 0.5}]})
MORE = ("propose_run", {"changes": [{"assumption": "lapse", "multiply_by": 1.5}]})


def test_a_model_gets_one_more_try(studio: FakeStudio, tmp_path: Path) -> None:
    talk, model = live(studio, tmp_path, [("", [HALF]), ("", [MORE])])
    events = talk.say("half as many people again surrender")
    (held,) = of(events, "proposal")
    assert "× 1.5" in held["summary"]
    assert "half as many people again" in model.sent[1]


def test_a_model_that_leaves_a_word_out_twice_is_not_shown(
    studio: FakeStudio, tmp_path: Path
) -> None:
    talk, _ = live(studio, tmp_path, [("", [HALF]), ("", [HALF])])
    events = talk.say("half as many people again surrender")
    assert not of(events, "proposal")
    assert '"half as many people again"' in said(events)
    assert of(events, "suggestions")[0]["items"]


def test_a_model_may_propose_two_things_and_use_its_own_words(
    studio: FakeStudio, tmp_path: Path
) -> None:
    talk, _ = live(studio, tmp_path, [("", [MORE])])
    assert of(talk.say("Folks bail out 50% more often, on paper"), "proposal")
