"""The worded requests a model is scored on, and what the parser does with them."""

from __future__ import annotations

import asyncio
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from avk_agents.assistant import scoring
from avk_agents.assistant.hearing import hear

from .conftest import FakeStudio, Talk, of, said
from .test_conversation import Scripted

CASES = scoring.load()
KNOWN = scoring.products()


@pytest.mark.parametrize("case", CASES, ids=[case["say"] for case in CASES])
def test_each_request_offline(case: dict[str, Any]) -> None:
    assert scoring.verdict(case, *scoring.offline(case, KNOWN)) == ""
    if "ask" in case:  # the question names what is missing
        assert case["ask"] in scoring.offline(case, KNOWN)[1].lower()


def test_the_set_is_what_it_says() -> None:
    assert len(CASES) >= 60
    kinds = Counter(
        "after" if "after" in case else "ask" if "ask" in case else "then" if "then" in case else ""
        for case in CASES
    )
    assert min(kinds["after"], kinds["then"]) >= 5 and kinds["ask"] >= 3


@pytest.mark.parametrize(
    ("answer", "right"),
    [
        (
            ("", [("propose_run", {"changes": [{"assumption": "mortality", "multiply_by": 1.1}]})]),
            1,
        ),
        (
            ("", [("propose_run", {"changes": [{"assumption": "mortality", "multiply_by": 1.2}]})]),
            0,
        ),
        ("Done.", 0),
    ],
)
def test_a_model_is_scored_on_its_calls(answer: Any, right: int) -> None:
    case = {
        "say": "deaths +10%",
        "tool": "propose_run",
        "with": {"changes": [{"assumption": "mortality", "multiply_by": 1.1}]},
    }
    (wrong,) = asyncio.run(scoring.score([case], Scripted([answer])))
    assert (wrong == "") == bool(right)


def test_a_model_may_look_first_and_must_ask_when_it_should() -> None:
    first = {"after": ["run term"], "say": "open it", "tool": "open_screen"}
    model = Scripted([("", [("list_runs", {})]), ("", [("open_screen", {"screen": "results"})])])
    assert asyncio.run(scoring.score([first], model)) == [""]
    vague = {"say": "15% up", "ask": "which"}
    assert asyncio.run(scoring.score([vague], Scripted(["Which one?"]))) == [""]
    called = Scripted([("", [("propose_run", {})])])
    assert "instead of asking" in asyncio.run(scoring.score([vague], called))[0]


def test_the_command(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch,
                     tmp_path: Path) -> None:  # fmt: skip
    assert scoring.main(["--offline"]) == 0
    assert f"{len(CASES)} of {len(CASES)} right, 0 asked back, 0 wrong" in capsys.readouterr().out


def test_a_second_wish_waits_for_the_first(talk: Talk, studio: FakeStudio) -> None:
    events = talk.say("Run term with 10% more deaths and show me which policies changed most")
    (held,) = of(events, "proposal")
    assert "I go on with the rest" in said(events) and studio.started == []
    events = talk.decide(held, "approve")
    assert len(studio.started) == 1
    labels = [step["label"] for step in of(events, "tool")]
    assert labels == ["Finding the policies behind it"] * 2


def test_a_declined_first_wish_ends_the_second(talk: Talk) -> None:
    (held,) = of(talk.say("Run term with 10% more deaths and show me what moved"), "proposal")
    assert not of(talk.decide(held, "decline"), "card")


def test_it_follows_the_conversation(talk: Talk, studio: FakeStudio) -> None:
    talk.say("run term with 10% more deaths")
    (held,) = of(talk.say("make it 20%"), "proposal")
    assert "20%" in held["summary"] and "10%" not in held["summary"]
    events = talk.say("yes go ahead")
    assert "Use the buttons" in said(events) and studio.started == []


def test_what_was_read_or_left_out_is_said(talk: Talk) -> None:
    assert 'I read "mortalty" as "mortality".' in said(talk.say("mortalty up 10%"))
    events = talk.say("mortality up 10% for smokers")
    assert 'I cannot use "smokers"' in said(events) and not of(events, "proposal")
    assert of(events, "suggestions")[0]["items"] == ["Deaths up 10%"]


@pytest.mark.parametrize("text", ["Compare Bas with More deaths", "Compare Exposure with Base"])
def test_the_name_of_a_run_is_not_corrected(text: str) -> None:
    named = text.lower().split()[1]
    ((tool, given),) = hear(text, KNOWN).asks
    assert tool == "compare_runs" and given["run_a"] == named
