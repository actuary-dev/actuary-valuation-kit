"""Requests in plain English, answered without a model."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any

import pytest

from avk_agents.assistant import language
from avk_agents.assistant.cards import NotFound
from avk_agents.assistant.language import EXAMPLES, guesses, understand
from avk_agents.assistant.loop import Assistant
from avk_agents.assistant.meaning import COMMON, PAGES

from .conftest import TERM, UNIT_LINKED, FakeStudio, Json, Talk, of, said

PRODUCTS = {"TERM": TERM, "UNIT_LINKED": UNIT_LINKED}


def deaths(**given: Any) -> dict[str, Any]:
    return {"assumption": "mortality", **given}


def lapses(**given: Any) -> dict[str, Any]:
    return {"assumption": "lapse", **given}


# What a person types, the tool it means, and the arguments the tool gets.
ASKED: list[tuple[str, str, dict[str, Any]]] = [
    ("Run my term book", "propose_run", {"product": "TERM"}),
    (
        "run term with 15% more deaths",
        "propose_run",
        {"product": "TERM", "changes": [deaths(multiply_by=1.15)]},
    ),
    (
        "Raise lapses by 10% and expenses by 5%",
        "propose_run",
        {"changes": [lapses(multiply_by=1.1), {"assumption": "expense", "multiply_by": 1.05}]},
    ),
    (
        "lapses and deaths down 10%",
        "propose_run",
        {"changes": [lapses(multiply_by=0.9), deaths(multiply_by=0.9)]},
    ),
    (
        "What if interest rates fall by 50 bps?",
        "propose_run",
        {"changes": [{"assumption": "interest", "add": -0.005}]},
    ),
    (
        "What happens to profit if interest rates go up 1%?",
        "propose_run",
        {"changes": [{"assumption": "interest", "add": 0.01}], "measure": "profit"},
    ),
    (
        "increase mortality by 10% for ages 40 to 60",
        "propose_run",
        {"changes": [deaths(multiply_by=1.1, from_age=40, to_age=60)]},
    ),
    (
        "20% fewer lapses in the first 3 years",
        "propose_run",
        {"changes": [lapses(multiply_by=0.8, from_year=1, to_year=3)]},
    ),
    (
        "double the deaths for women over 60",
        "propose_run",
        {"changes": [deaths(multiply_by=2.0, from_age=61, column="female")]},
    ),
    ("Try the standard sensitivities", "propose_sensitivities", {}),
    (
        "How sensitive is profit to lapses up and down 20%?",
        "propose_sensitivities",
        {"changes": [lapses(multiply_by=1.2), lapses(multiply_by=0.8)], "measure": "profit"},
    ),
    ("compare the last two runs", "compare_runs", {"run_a": "previous", "run_b": "latest"}),
    ("Compare Base with More deaths", "compare_runs", {"run_a": "base", "run_b": "more deaths"}),
    ("what moved?", "explain_movement", {}),
    (
        "Why did the reserve change between the last two runs?",
        "explain_movement",
        {"measure": "reserve", "run_a": "previous", "run_b": "latest"},
    ),
    (
        "Explain the change in reserves to my CFO",
        "propose_report",
        {"about": "change", "audience": "the CFO", "measure": "reserve"},
    ),
    ("Write this up", "propose_report", {}),
    (
        "What should I tell the auditor about this run?",
        "propose_report",
        {"audience": "the auditor"},
    ),
    ("Write this up with policy numbers", "propose_report", {"policies": 10}),
    (
        "Prepare a memo for management without policy numbers",
        "propose_report",
        {"audience": "management"},
    ),
    (
        "Impact of 10% more deaths and 10% more lapses on profit for term and unit linked",
        "propose_impacts",
        {
            "changes": [deaths(multiply_by=1.1), lapses(multiply_by=1.1)],
            "products": ["TERM", "UNIT_LINKED"],
            "measure": "profit",
        },
    ),
    (
        "Show the effect of the assumption changes for all products",
        "propose_impacts",
        {"products": ["all"]},
    ),
    ("Which policies changed most?", "largest_policies", {}),
    (
        "show me the top 5 policies behind the change in profit",
        "largest_policies",
        {"count": 5, "measure": "profit"},
    ),
    ("How is the liability calculated?", "trace_figure", {"measure": "liabilit"}),
    ("Show profit over time", "show_series", {"measure": "profit"}),
    ("Show the mortality rates", "show_table", {"table": "mortality"}),
    ("List my runs", "list_runs", {}),
    ("What books do I have?", "list_books", {}),
    ("What were the results of the last run?", "describe_run", {}),
    ("Tell me about unit linked", "describe_product", {"product": "UNIT_LINKED"}),
    ("How does this product work?", "describe_product", {}),
    ("Which columns does my product need?", "policy_columns", {}),
    ("What columns must the policy file of term have?", "policy_columns", {"product": "TERM"}),
    ("How does unit linked work?", "describe_product", {"product": "UNIT_LINKED"}),
    ("What does each parameter do?", "explain_parameters", {}),
    ("What does the inflation parameter do?", "explain_parameters", {"parameter": "inflation"}),
    ("Explain the parameters of term", "explain_parameters", {"product": "TERM"}),
    ("What is the best estimate liability?", "explain_term", {"term": "best estimate liability"}),
    ("Make an Excel workbook for 3 policies", "propose_workbook", {"first": 3}),
    (
        "Make a demo book of 500 term policies",
        "propose_demo",
        {"product": "TERM", "policies": 500},
    ),
    ("Open the compare page", "open_screen", {"screen": "compare"}),
    ("Build a new product", "open_screen", {"screen": "builds"}),
]


@pytest.mark.parametrize(("text", "tool", "arguments"), ASKED, ids=[item[0] for item in ASKED])
def test_a_worded_request_means_one_tool(text: str, tool: str, arguments: dict[str, Any]) -> None:
    assert understand(text, PRODUCTS) == (tool, arguments)


@pytest.mark.parametrize("text", [item[0] for item in ASKED])
def test_offline_mode_answers_each_request(text: str, talk: Talk) -> None:
    events = talk.say(text)
    assert not of(events, "error")
    assert [step["status"] for step in of(events, "tool")] == ["running", "done"], said(events)
    assert said(events)
    assert of(events, "card") or of(events, "proposal") or of(events, "open") or "liab" in text
    assert events[-1] == ("done", {})


def test_the_examples_offered_are_understood() -> None:
    assert all(understand(text, PRODUCTS) for text in EXAMPLES)


@pytest.mark.parametrize("text", ["write me a poem", "hello there", "?"])
def test_what_is_not_understood_is_asked(text: str, talk: Talk) -> None:
    events = talk.say(text)
    assert said(events) == "What would you like to do?"
    assert of(events, "suggestions") == [{"items": list(EXAMPLES[:3])}]


@pytest.mark.parametrize(
    ("text", "change"),
    [
        ("mortality -5%", deaths(multiply_by=0.95)),
        ("halve the lapses", lapses(multiply_by=0.5)),
        ("lapses times 1.3", lapses(multiply_by=1.3)),
        ("add 0.5 points to interest", {"assumption": "interest", "add": 0.005}),
        ("deaths up 10% between 40 and 60", deaths(multiply_by=1.1, from_age=40, to_age=60)),
        ("deaths under 30 up 10%", deaths(multiply_by=1.1, to_age=29)),
    ],
)
def test_amounts_and_ranges(text: str, change: dict[str, Any]) -> None:
    assert understand(text, PRODUCTS) == ("propose_run", {"changes": [change]})


def test_parameters_are_explained_from_the_formulas(talk: Talk) -> None:
    events = talk.say("What does each parameter do?")
    (card,) = of(events, "card")
    into = {row["name"]: row["into"] for row in card["data"]["rows"]}
    assert into["Inflation"] == "Renewal expenses"
    assert "](https://github.com/" in said(events)
    asked = talk.say("What does the colour parameter do?")
    assert "no parameter like" in said(asked)


def test_the_pages_linked_to_exist() -> None:
    docs = Path(__file__).parents[3] / "docs"
    for _, link in [*PAGES.values(), *COMMON]:
        page, _, heading = link.partition("#")
        lines = (docs / page).read_text(encoding="utf-8").lower().splitlines()
        anchors = {
            re.sub(r"[^a-z0-9 -]", "", line.lstrip("#").strip()).replace(" ", "-")
            for line in lines
            if line.startswith("#")
        }
        assert not heading or heading in anchors, link


@pytest.mark.parametrize(
    "text", ["what does that mean for the reserve", "which parameters and formulas mean most"]
)
def test_a_tool_without_an_offer_is_left_out_of_the_guesses(text: str) -> None:
    assert all(understand(each.lower(), PRODUCTS) for each in guesses(text, PRODUCTS))


@pytest.mark.parametrize("words", ["TERM_NPR_2", "term npr 2", "Term reserves 2"])
def test_a_product_whose_name_ends_in_a_digit_is_not_another(
    words: str, assistant: Assistant, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch
) -> None:
    held = {
        "TERM_NPR": TERM | {"code": "TERM_NPR", "label": "Term reserves"},
        "TERM_NPR_2": TERM | {"code": "TERM_NPR_2", "label": "Term reserves 2"},
    }

    async def products() -> dict[str, Json]:
        return held

    monkeypatch.setattr(studio, "products", products)
    assert asyncio.run(assistant.tools._product(words))["code"] == "TERM_NPR_2"
    assert language._product(words.lower(), held) == "TERM_NPR_2"
    assert language._product("term npr with 2% more deaths", held) == "TERM_NPR"
    assert language._product("term_npr_3", held) is None
    with pytest.raises(NotFound):
        asyncio.run(assistant.tools._product("TERM_NPR_3"))
