"""No word with a meaning is left out without a question, whoever read the request."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from avk_agents.assistant import scoring
from avk_agents.assistant.hearing import hear
from avk_agents.assistant.parts import check
from avk_agents.assistant.unused import untold
from avk_agents.builder.builds import Builds
from avk_agents.builder.chat import BuildingToolbox

from ..builder.scripted import Scripted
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
        ("run term and annuity with 10% more deaths", "Term"),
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
    for name in ("traps.yaml", "unseen.yaml", "guards.yaml")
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


GUARDS = scoring.load(scoring.REQUESTS.with_name("guards.yaml"))


def test_every_guarded_sentence_is_heard_as_written() -> None:
    wrong = {}
    for case in GUARDS:
        if why := scoring.verdict(case, *scoring.offline(case, KNOWN)):
            wrong[case["say"]] = why
        if case.get("tool") == "propose_run" and "before" not in case:
            asks = [("propose_run", case.get("with", {}))]
            if check(case["say"], asks, KNOWN, {})[0]:
                wrong[case["say"]] = "a model that reads it right is held back"
    assert wrong == {}


NET = {"product": "TERM", "name": "Net premium reserve", "key": "npr", "method": "net premium"}
GROSS = NET | {"name": "Gross premium reserve", "key": "gpr", "method": "gross premium"}


def left_in_basis(text: str, **settings: Any) -> list[str]:
    base = NET if "net" in text else GROSS
    return untold(text, [("propose_basis", base | {"floor": "zero"} | settings)], KNOWN).words


@pytest.mark.parametrize(
    ("text", "settings"),
    [
        ("Add a gross premium reserve with 20% on deaths", {"mortality_margin": 20.0}),
        ("a net premium reserve for term at 3% interest", {"interest_rate": 3.0}),
        ("gross premium basis without lapses, never below zero", {"lapses": False}),
        (
            "gross premium reserve, deaths x 1.2 and expenses 10% higher",
            {"mortality_margin": 20.0, "expense_margin": 10.0},
        ),
        (
            "gross premium reserve on the vroi curve less 50 bps",
            {"curve": "vroi", "interest_margin": -0.5},
        ),
        ("gross premium reserve with 4% inflation", {"expense_inflation": 4.0}),
    ],
)
def test_a_basis_that_uses_every_word_is_proposed(text: str, settings: dict[str, Any]) -> None:
    assert left_in_basis(text, **settings) == []


@pytest.mark.parametrize(
    ("text", "settings", "words"),
    [
        ("gross premium reserve with 20% on deaths", {}, ["deaths", "20%"]),
        ("gross premium reserve with 20% on deaths", {"expense_margin": 20.0}, ["deaths", "20%"]),
        ("gross premium reserve, lapses down 20%", {"lapse_margin": 20.0}, ["down"]),
        ("gross premium reserve without lapses", {"lapses": True}, ["without lapses"]),
        (
            "gross premium reserve, 20% on deaths and 10% on expenses",
            {"mortality_margin": 10.0, "expense_margin": 20.0},
            ["20%", "10%"],
        ),
        (
            "gross premium reserve, 20% on deaths of smokers",
            {"mortality_margin": 20.0},
            ["smokers"],
        ),
        ("a net premium reserve", {"method": "gross premium", "name": "Reserve"}, ["net"]),
    ],
)
def test_a_basis_says_which_word_it_left_out(
    text: str, settings: dict[str, Any], words: list[str]
) -> None:
    assert left_in_basis(text, **settings) == words


@pytest.mark.parametrize(
    ("text", "brief", "words"),
    [
        ("a term product with falling cover", "A term product with falling cover", []),
        ("term cover that falls 5% a year", "Term cover that falls 5% every year", []),
        ("term cover that falls 5% a year", "Term cover that falls every year", ["5%"]),
        ("term cover that rises 5% a year", "Term cover that falls 5% every year", ["rises"]),
        ("a savings plan with no surrender value", "A savings plan", ["no surrender value"]),
        ("a savings plan for smokers only", "A savings plan", ["smokers"]),
    ],
)
def test_a_brief_holds_what_the_person_said(text: str, brief: str, words: list[str]) -> None:
    left = untold(text, [("propose_product", {"brief": brief, "build": None})], KNOWN)
    assert left.words == words


def build_chat(studio: FakeStudio, folder: Path, *calls: Any) -> tuple[Talk, Any]:
    """The chat with the builder's own tools beside the usual ones."""
    tools = BuildingToolbox(studio, folder, Builds(folder / "work", model=lambda: Scripted()))
    return live(studio, folder, [("", [call]) for call in calls], tools)


@pytest.mark.parametrize(
    ("text", "short", "whole"),
    [
        (
            "Build term cover that falls 5% a year, without a surrender value",
            ("propose_product", {"brief": "Term cover that falls every year"}),
            (
                "propose_product",
                {"brief": "Term cover that falls 5% a year, without a surrender value"},
            ),
        ),
        (
            "Add a gross premium reserve with 20% on deaths",
            ("propose_basis", GROSS | {"interest_rate": 3}),
            ("propose_basis", GROSS | {"interest_rate": 3, "mortality_margin": 20}),
        ),
    ],
)
def test_the_builder_proposals_pass_the_same_check(
    text: str, short: Any, whole: Any, studio: FakeStudio, tmp_path: Path
) -> None:
    talk, model = build_chat(studio, tmp_path / "a", short, whole)
    events = talk.say(text)
    assert [step["status"] for step in of(events, "tool")][-1] == "done"
    assert len(of(events, "proposal")) == 1
    assert "does not use these words" in str(model.sent[-1])

    talk, _ = build_chat(studio, tmp_path / "b", short, short)
    events = talk.say(text)
    assert not of(events, "proposal") and "I did not use" in said(events)
    (buttons,) = of(events, "suggestions")
    assert buttons["items"][0].startswith("Leave out")


@pytest.mark.parametrize("builder", [True, False])
def test_a_tool_name_that_a_model_made_up_is_refused(
    builder: bool, studio: FakeStudio, tmp_path: Path
) -> None:
    made_up, right = (
        ("propose_everything", {"all": 1}),
        (
            "propose_run",
            {"changes": [{"assumption": "mortality", "multiply_by": 1.1}]},
        ),
    )
    calls = [("", [made_up, right]), ("", [made_up]), ("", [("propose_run", {"book": 7})])]
    tools = BuildingToolbox(studio, tmp_path, Builds(tmp_path / "work")) if builder else None
    talk, model = live(studio, tmp_path, [*calls, "Sorry."], tools)
    events = talk.say("Deaths up 10% and lapses down 5%")
    assert not of(events, "proposal") and not of(events, "error") and events[-1][0] == "done"
