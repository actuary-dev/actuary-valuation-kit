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
        ("cut a third of expenses", 2 / 3),
        ("take a fifth off the lapse rates", 0.8),
        ("take the lapse rates to a fifth of today's", 0.2),
        ("What would a 10% saving in costs give us?", 0.9),
        ("lapses down by three quarters", 0.25),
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


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("lapses up 10% for the next 3 years", "3"),
        ("run a stress", "stress"),
        ("lapses up 10% each year", "each year"),
        ("lapses up between 10 and 20%", "between 10"),
        ("interest 1% higher in relative terms", "relative"),
        ("run all products with deaths up 10%", "all products"),
        ("expenses up 5 per policy", "per policy"),
        ("expenses 3 points higher", "3 points"),
        ("deaths up 10% in November", "november"),
        ("chart profit with deaths up 10%", "chart"),
    ],
)
def test_a_limit_or_another_kind_of_size_is_asked_about(text: str, word: str) -> None:
    heard = hear(text, KNOWN)
    assert not heard.asks and f'"{word}"' in heard.question


@pytest.mark.parametrize("text", ["a 10% change in lapses", "stress lapses by 10%", "lapses 10%"])
def test_a_direction_is_never_assumed(text: str) -> None:
    heard = hear(text, KNOWN)
    assert heard.question == "Up or down by 10%?"
    assert heard.buttons == ["Lapses up 10%", "Lapses down 10%"]


@pytest.mark.parametrize(
    "text", ["what if 10% of people lapse", "what if half the customers leave"]
)
def test_a_share_of_the_people_is_not_a_change_of_the_rate(text: str) -> None:
    assert not hear(text, KNOWN).asks


def test_what_is_ruled_out_and_not_changed_needs_no_question() -> None:
    for text in (
        "deaths up 10% but leave lapses alone",
        "no change to lapses, deaths up 10%",
        "lapses don't change but deaths go up by a tenth",
        "deaths up 10%, everything else flat",
    ):
        assert [change["assumption"] for change in changed(text)] == ["mortality"], text
    ((_, given),) = hear("deaths up 10% on credit life, not term", KNOWN).asks
    assert given["product"] == "CREDIT_LIFE"


def test_a_limit_said_afterwards_belongs_to_the_one_change() -> None:
    (change,) = changed("twice as many people leave, but only in year one")
    assert (change["from_year"], change["to_year"], change["multiply_by"]) == (1, 1, 2)


def test_a_result_of_another_date_is_not_shown() -> None:
    heard = hear("Give me the numbers at 31 March 2026 instead of year end", KNOWN)
    assert not heard.asks and "31 march 2026" in heard.question
    ((tool, given),) = hear(heard.buttons[0], KNOWN).asks
    assert tool == "propose_repeat" and given["date"]


def test_a_second_change_that_was_not_read_offers_no_half_reading() -> None:
    heard = hear("lapses down 10% if expenses rise 5%", KNOWN)
    assert not heard.asks and "Lapses down 10%" not in heard.buttons


CARELESS = [
    (case["say"], case["wrong"])
    for name in ("traps.yaml", "unseen.yaml")
    for case in scoring.load(scoring.REQUESTS.with_name(name))
    if "wrong" in case and "after" not in case
]


@pytest.mark.parametrize(("text", "wrong"), CARELESS)
def test_a_careless_proposal_of_a_model_is_never_shown(
    text: str, wrong: dict[str, Any], studio: FakeStudio, tmp_path: Path
) -> None:
    call = ("propose_run", wrong)
    talk, _ = live(studio, tmp_path, [("", [call]), ("", [call])])
    events = talk.say(text)
    assert not of(events, "proposal") and said(events) and of(events, "suggestions")
