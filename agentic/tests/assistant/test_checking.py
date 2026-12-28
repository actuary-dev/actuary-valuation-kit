"""Whether anything is odd in a run, and the same run again with new policies."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from avk_agents.assistant import language, repeating, scoring
from avk_agents.assistant.cards import NotFound
from avk_agents.assistant.checking import Odd, _columns
from avk_agents.assistant.hearing import _sizes, hear
from avk_agents.assistant.site import create_site
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.store import Plugs

from .conftest import BASE, WORSE, FakeStudio, Talk, of, said
from .test_site import console

KEY = "k" * 40

KNOWN = scoring.products()
NAMES = {
    "Demo Term, no changes": {"run": BASE, "book": "book", "named_run": True},
    "Deaths up 10%": {"run": WORSE, "book": "book", "named_run": True},
    "More deaths": {"run": WORSE, "book": "book", "named_run": True},
    "Demo Term": {"run": WORSE, "book": "book", "named_run": False},
}

# Names, files and questions ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "tool", "given"),
    [
        ("Write a report on Demo Term, no changes", "propose_report", {"run_b": BASE}),
        ('Why did "Deaths up 10%" move?', "explain_movement", {"run_b": WORSE}),
        ("Deaths up 10%", "propose_run", None),  # as good a request as a name
        ("Is anything odd in Demo Term, no changes?", "check_run", {"run": BASE}),
        ("Compare more deaths with Demo Term, no changes", "compare_runs", None),
        ("Impact of 10% more deaths and 10% more lapses", "propose_impacts", None),
        ("Run term with 15% more deaths", "propose_run", None),
        ("Value Demo Term", "propose_run", {"book": "book"}),
        ("Make a demo book", "propose_demo", {"product": "TERM"}),
        ("Repeat the last run with Demo Term", "propose_repeat", {"policies": "Demo Term"}),
        (
            r"Do the same as last month with C:\My Data\Policies Jan.csv at 31 January 2026",
            "propose_repeat",
            {"policies": r"C:\My Data\Policies Jan.csv", "date": "31 january 2026"},
        ),
    ],
)
def test_a_name_is_not_read_as_a_request(text: str, tool: str, given: Any) -> None:
    ((called, arguments),) = hear(text, KNOWN, (), NAMES).asks
    assert called == tool
    assert given is None or arguments == given


@pytest.mark.parametrize("tool", list(language.OFFERS))
def test_every_offered_button_is_understood(tool: str) -> None:
    text = language.OFFERS[tool].format(m="profit", f="mortality")
    expected = "open_screen" if tool in ("import", "builds") else tool
    assert [name for name, _ in hear(text, KNOWN).asks] == [expected]


@pytest.mark.parametrize("family", ["mortality", "morbidity", "lapse", "expense", "interest"])
def test_every_offered_size_is_understood(family: str) -> None:
    for text in ("", "up", "down"):
        for button in _sizes(family, text):
            ((tool, given),) = hear(button, KNOWN).asks
            assert tool == "propose_run" and given["changes"][0]["assumption"] == family


@pytest.mark.parametrize(
    "text", ["What if a lot more people cancel?", "blah blah", "make it worse"]
)
def test_an_unsure_answer_asks_with_buttons(talk: Talk, studio: FakeStudio, text: str) -> None:
    events = talk.say(text)
    (offered,) = of(events, "suggestions")
    assert said(events).endswith("?") and said(events).count("?") == 1
    assert 1 <= len(offered["items"]) <= 3 and "understand" not in said(events)
    assert studio.started == []


# Anything odd -----------------------------------------------------------------------------------


def odd(values: list[Any]) -> list[Odd]:
    ids = pl.Series([f"P{n}" for n in range(len(values))])
    return list(_columns(pl.DataFrame({"Sum Assured": values}), ids, "policy data"))


def test_missing_and_extreme_values_are_found() -> None:
    usual = [100_000.0 + 10_000 * (n % 9) for n in range(40)]
    assert odd(usual) == []
    (missing,) = odd([None, *usual])
    assert (missing.policies, missing.figure) == (1, "no value") and "P0" in missing.look
    (large,) = odd([*usual, 140_000_000.0])
    assert large.policies == 1 and "140,000,000" in large.figure and "P40" in large.look
    assert len(odd([*usual, 14.0])) == 1
    assert odd([float(n % 4) for n in range(40)]) == []  # codes
    assert odd([1.0, 2.0, 1_000_000.0]) == []  # too few policies to call one extreme


def test_a_sound_run_is_said_to_be_sound(talk: Talk, studio: FakeStudio) -> None:
    studio.held[WORSE]["headline"][0]["values"] = studio.held[BASE]["headline"][0]["values"]
    events = talk.say("Is anything odd in this run?")
    assert "I found nothing odd" in said(events) and "not a review" in said(events)
    assert "I could not look at the policy data" in said(events)
    assert not of(events, "card") and studio.started == []


def test_results_that_moved_the_wrong_way(talk: Talk, studio: FakeStudio) -> None:
    detail = studio.held[WORSE]
    line = detail["headline"][0]
    more, less = (
        line
        | {"case": case, "values": {name: value * by for name, value in line["values"].items()}}
        for case, by in (("Plus 10pct deaths", 1.1), ("Minus 10pct deaths", 1.2))
    )
    same = line | {"case": "Other"}
    detail["headline"] += [more, less, same]
    detail["run_file"] = {
        "Cases": [
            {"Name": "Plus 10pct deaths", "Shocks": {"mortality": {"Multiplicative": 1.1}}},
            {"Name": "Minus 10pct deaths", "Shocks": {"mortality": {"Multiplicative": 0.9}}},
            {"Name": "Other", "Shocks": {"lapse": {"Multiplicative": 1.1}}},
        ]
    }
    (card,) = of(talk.say("Is anything odd in this run?"), "card")
    told = " | ".join(row["found"] for row in card["data"]["rows"])
    assert "against the direction" in told and "the same way" in told
    assert '"Other" changed none of the main results' in told
    assert card["sources"][0]["run_id"] == WORSE
    assert all(row["figure"] and row["look"] for row in card["data"]["rows"])


def test_a_warning_of_the_engine_is_passed_on(talk: Talk, studio: FakeStudio) -> None:
    warning = {"severity": "warning", "message": "3 policies are past their term.", "count": 3}
    note = {"severity": "info", "message": "One path is used."}
    studio.held[WORSE]["record"] = {"findings": [note, warning]}
    (card,) = of(talk.say("Is anything odd in this run?"), "card")
    first = card["data"]["rows"][0]
    assert (first["found"], first["policies"]) == ("3 policies are past their term", 3)


WASTED = {
    "severity": "warning",
    "code": "basis.unread_parameter",
    "message": "TERM does not use these settings of the basis: Tax_Rate, Spread",
    "action": "Do not rely on these settings",
    "count": 2,
    "product": "TERM",
}


def test_settings_that_are_not_used_are_no_sign_of_anything_odd(
    talk: Talk, studio: FakeStudio
) -> None:
    studio.held[WORSE]["headline"][0]["values"] = studio.held[BASE]["headline"][0]["values"]
    studio.held[WORSE]["record"] = {"findings": [WASTED]}
    events = talk.say("Is anything odd in this run?")
    assert said(events).startswith("I found nothing odd") and not of(events, "card")
    assert said(events).endswith("The basis holds 2 settings that Term does not use.")
    assert "Tax_Rate" not in said(events)
    asked = of(events, "suggestions")[0]["items"][0]
    assert "Tax_Rate, Spread" in said(talk.say(asked))


def test_what_is_odd_comes_before_the_settings_that_are_not_used(
    talk: Talk, studio: FakeStudio
) -> None:
    other = {"severity": "warning", "message": "3 policies are past their term.", "count": 3}
    studio.held[WORSE]["record"] = {"findings": [WASTED, other]}
    events = talk.say("Is anything odd in this run?")
    (card,) = of(events, "card")
    rows = card["data"]["rows"]
    assert rows[0]["found"] == "3 policies are past their term"
    assert "settings" not in json.dumps(rows) and f"{len(rows)} thing" in said(events)
    assert said(events).endswith("The basis holds 2 settings that Term does not use.")


@pytest.mark.parametrize(
    "words",
    [
        "Which settings are not used?",
        "which settings does term not use",
        "What settings doesn't this product read?",
        "show me the unused settings",
    ],
)
def test_the_names_of_settings_can_be_asked_for(talk: Talk, studio: FakeStudio, words: str) -> None:
    studio.held[WORSE]["record"] = {"findings": [WASTED]}
    assert "Tax_Rate, Spread" in said(talk.say(words))


# The same again ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("words", "meant"),
    [
        ("31 january 2026", "2026-01-31"),
        ("31/03/2026", "2026-03-31"),
        ("2026-02-28", "2026-02-28"),
        ("june 30, 2026", "2026-06-30"),
        ("march 2026", "2026-03-31"),
        ("january", "2026-01-31"),
        ("next month", None),
        (None, None),
    ],
)
def test_dates_in_words(words: str | None, meant: str | None) -> None:
    assert repeating.valuation_date(words, "2025-12-31") == meant


def test_a_date_that_does_not_exist_is_refused() -> None:
    with pytest.raises(NotFound, match="not a date"):
        repeating.valuation_date("31 February 2026", "2025-12-31")
    assert repeating.next_month_end("2025-12-31") == "2026-01-31"
    assert repeating.next_month_end("2026-01-31") == "2026-02-28"


def test_what_differs_between_two_scopes() -> None:
    old = {"inputs": {"mortality": 1, "policies_term": 1}, "projection_term": 30, "settings": {}}
    new = {"inputs": {"mortality": 2, "policies_term": 2}, "projection_term": 31}
    assert list(repeating.differences(old, new)) == [
        ("Mortality", "as the last run read it", "the file has changed since"),
        ("Projection term", "30", "31"),
    ]


@pytest.mark.engine
def test_a_month_later_on_the_real_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    plugs = Plugs(tmp_path, keys=FileKeys(tmp_path / "k.json"), environment={})
    site = create_site(tmp_path, console(), access_key=KEY, plugs=plugs)
    with TestClient(site, base_url="http://127.0.0.1") as client:
        client.post("/api/access", json={"key": KEY})
        talk = Talk(client)
        (held,) = of(talk.say("Make a demo book of 40 term policies"), "proposal")
        talk.decide(held, "approve")
        assert "I found nothing odd" in said(talk.say("Is anything odd in this run?"))

        events = talk.say("Do the same as last month")
        assert "I need the new policies" in said(events) and not of(events, "proposal")
        assert of(events, "suggestions")[0]["items"] == ["Import my policies"]

        (place,) = (tmp_path / "books").iterdir()
        old = pl.read_csv(place / "policies.csv")
        sums = [value * (1000 if n == 5 else 1) for n, value in enumerate(old["Sum Assured"])]
        new = old.with_columns(pl.Series("Sum Assured", sums)).head(38)
        new.write_csv(place / "January policies.csv")
        before = {path: path.read_bytes() for path in place.rglob("*") if path.is_file()}

        events = talk.say("Do the same as last month")
        (held,) = of(events, "proposal")
        (card,) = of(events, "card")
        rows = {row["what"]: (row["last"], row["now"]) for row in card["data"]["rows"]}
        assert rows["Valuation date"] == ("2025-12-31", "2026-01-31")
        assert rows["Policies"] == ("40", "38") and rows["Policies that left"][1] == "2"
        assert rows["Policies with changed data"][1] == "1"
        assert held["changes"][0]["before"] == "2025-12-31"

        edit = [held["changes"][0] | {"after": "2026-02-28"}]
        (held,) = of(talk.decide(held, "edit", edit), "proposal")
        assert held["changes"][0]["after"] == "2026-02-28"
        events = talk.decide(held, "approve")
        assert not of(events, "error") and of(events, "card")
        assert {path: path.read_bytes() for path in before} == before

        (card,) = of(talk.say("Is anything odd in this run?"), "card")
        told = json.dumps(card["data"]["rows"])
        assert "Sum assured is far from the rest" in told and "One policy carries" in told


def test_a_policy_file_of_another_shape_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "short.csv"
    path.write_text("Policy Number\nA1\n", encoding="utf-8")
    with pytest.MonkeyPatch.context() as patch:
        old = pl.DataFrame({"Policy Number": ["A1"], "Gender": ["F"]})
        patch.setattr("avk.api.read_input", lambda *_: old)
        with pytest.raises(NotFound, match="it has no Gender"):
            repeating.compared(tmp_path / "run.json", "policies", path)
