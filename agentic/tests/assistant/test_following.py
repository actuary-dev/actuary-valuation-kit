"""Messages that lean on the ones before them, and the line that says what was understood."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from avk_agents.assistant import scoring, understood
from avk_agents.assistant.hearing import hear, held_back
from avk_agents.assistant.parts import check

from .conftest import FakeStudio, Talk, of, said
from .test_conversation import live, proposal

KNOWN = scoring.products()
DEATHS = {"assumption": "mortality", "multiply_by": 1.1}
LAPSES = {"assumption": "lapse", "multiply_by": 1.1}
TURNS = [
    turn
    for name in ("conversations.yaml", "newtalks.yaml")
    for turn in scoring.load(scoring.REQUESTS.with_name(name))
]
ASKED = {  # asking back is no mistake here
    "make that 15%, 25 is too harsh", "who is behind it", "show it over the years", "make it 65",
}  # fmt: skip


def run(*changes: Any, **more: Any) -> tuple[str, Any]:
    return "propose_run", {"changes": list(changes), **more}


def checked(turn: Any, given: Any) -> Any:
    """What the check of a model's proposal says about it at this place in a conversation."""
    past, _ = scoring.earlier(turn, KNOWN)
    earlier = " ; ".join(before["say"] for before in turn["before"])
    return held_back(
        turn["say"], [("propose_run", given)], KNOWN, {}, past, bool(turn["before"]), earlier
    )


def changed(talk: Talk, text: str) -> list[Any]:
    held = proposal(talk.say(text))
    return [(item["label"], item["after"]) for item in held["changes"]]


@pytest.mark.parametrize("turn", TURNS, ids=lambda turn: turn["say"])
def test_each_turn_of_the_conversations(turn: Any) -> None:
    calls, words = scoring.offline(turn, KNOWN)
    asked = turn["say"] in ASKED
    assert scoring.verdict(turn, calls, words) == (scoring.NO_TOOL if asked else "")


@pytest.mark.parametrize(
    "turn", [turn for turn in TURNS if "wrong" in turn], ids=lambda turn: turn["say"]
)
def test_a_careless_model_is_held_back_in_a_conversation(turn: Any) -> None:
    left = checked(turn, turn["wrong"])
    assert left is not None and left[1]


@pytest.mark.parametrize(
    "turn",
    [t for t in TURNS if t.get("tool") == "propose_run" and t["say"] not in ASKED],
    ids=lambda turn: turn["say"],
)
def test_a_model_that_reads_a_turn_right_is_not_held_back(turn: Any) -> None:
    assert checked(turn, turn["with"]) is None


@pytest.mark.parametrize("text", ["only for women", "twice that"])
def test_two_changes_and_one_limit_or_size_are_asked_about(text: str) -> None:
    heard = hear(text, KNOWN, [run(DEATHS, LAPSES | {"multiply_by": 1.2})])
    assert not heard.asks and heard.question == "Which change do you mean?" and heard.buttons
    for button in heard.buttons:
        assert hear(button, KNOWN).asks, button


def test_a_change_of_another_kind_is_not_given_the_same_size() -> None:
    heard = hear("interest too", KNOWN, [run(DEATHS)])
    assert not heard.asks and heard.question == "By how much should interest rates change?"


def test_a_new_request_starts_again_but_keeps_the_product() -> None:
    ((_, given),) = hear("lapses up 10%", KNOWN, [run(DEATHS, product="CREDIT_LIFE")]).asks
    assert given["changes"] == [LAPSES] and given["product"] == "CREDIT_LIFE"
    ((_, given),) = hear("run term", KNOWN, [run(DEATHS, product="CREDIT_LIFE")]).asks
    assert given["product"] == "TERM"


@pytest.mark.parametrize(
    "text",
    [
        "Value the usual term product on the same policies",
        "Value the usual term product on the same policies, then compare the two",
        "Value term on the same policies",
        "Run term with exactly the same book",
    ],
)
def test_the_same_policies_are_not_the_same_changes(text: str) -> None:
    past = [run(DEATHS, product="CREDIT_LIFE")]
    asks = hear(text, KNOWN, past).asks
    assert asks[0] == ("propose_run", {"product": "TERM"})
    assert check(text, asks[:1], KNOWN, {}, past, True, "deaths up 10%")[0] is None


def test_the_same_changes_on_the_same_policies_are_kept() -> None:
    past = [run(DEATHS, product="CREDIT_LIFE")]
    heard = hear("the same for term on the same policies", KNOWN, past)
    assert heard.asks == [run(DEATHS, product="TERM")]


def test_undo_goes_back_one_request_at_a_time(talk: Talk) -> None:
    changed(talk, "deaths up 10%")
    changed(talk, "also lapses up 10%")
    assert len(changed(talk, "and expenses up 5% too")) == 3
    assert len(changed(talk, "undo that")) == 2
    assert len(changed(talk, "undo that")) == 1
    events = talk.say("undo that")
    assert not of(events, "proposal") and "no request before" in said(events)


def test_an_answer_completes_the_question_before_it(talk: Talk) -> None:
    assert "Up or down" in said(talk.say("a 10% change in lapses"))
    assert changed(talk, "down") == changed(talk, "lapses down 10%")


def test_a_run_says_in_one_line_what_was_understood(talk: Talk) -> None:
    events = talk.say("Deaths up 10% for women above 50 and lapses down 5%")
    (line,) = [part for part in said(events).split("\n") if part.startswith("I understood")]
    assert "the 200 policies" in line and "valuation.json" in line
    assert "up 10% and lapses down 5%" in line and "deaths (female, ages 51 and over)" in line
    assert "Nothing else changes." in line and understood.CORRECT in line
    kinds = [name for name, _ in events]
    assert kinds.index("text") < kinds.index("proposal")


def test_the_line_names_the_date_the_term_and_cases_nobody_mentioned() -> None:
    scope = {
        "valuation_date": "2025-12-31",
        "projection_term": 31,
        "paths": {"TERM": {"count": 1000}},
        "cases": ["Base", "Lapse up", "Lapse down"],
    }
    seen = {"work": {"policies": 1200}, "scope": scope}
    assert understood.line([seen], ["Mine (Term)"], "cases.json") == (
        "I understood: value the 1,200 policies of Mine (Term) at 31 December 2025, 31 years "
        "ahead on 1,000 scenarios, with the settings in cases.json, and with its own cases Lapse "
        f"up and Lapse down. Nothing is changed. {understood.CORRECT}"
    )


def test_the_line_stands_beside_a_proposal_of_a_model(studio: FakeStudio, tmp_path: Path) -> None:
    talk, _ = live(studio, tmp_path, [("", [("propose_run", {"changes": [DEATHS]})])])
    events = talk.say("Deaths up 10%")
    assert of(events, "proposal") and "I understood: value" in said(events)
    # The next turn is read against it, also when a model answers.
    talk, _ = live(
        studio,
        tmp_path / "b",
        [
            ("", [("propose_run", {"changes": [DEATHS]})]),
            ("", [("propose_run", {"changes": [LAPSES]})]),
            ("", [("propose_run", {"changes": [LAPSES]})]),
        ],
    )
    talk.say("Deaths up 10%")
    events = talk.say("and now with lapses too")
    assert not of(events, "proposal")
    assert of(events, "suggestions")[-1]["items"] == ["Deaths up 10% and lapses up 10%"]
