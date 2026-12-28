"""A report from finished runs, and the table of what assumption changes do."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from avk_agents.assistant.comparing import RUN_AVK
from avk_agents.assistant.site import create_site
from avk_agents.assistant.tools import Toolbox
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.store import Plugs
from avk_agents.plugs.talk import ModelError

from .conftest import BASE, PROFIT, WORSE, Events, FakeStudio, Json, Talk, of, said
from .test_conversation import live
from .test_site import console

KEY = "k" * 40


def written(talk: Talk, events: Events) -> tuple[Json, str]:
    """Approve a report; its card and its page."""
    (proposal,) = of(events, "proposal")
    assert proposal["confirm_label"] == "Write it"
    done = talk.decide(proposal, "approve")
    assert of(done, "error") == []
    (card,) = of(done, "card")
    assert card["kind"] == "report"
    page = talk.http.get(card["data"]["url"])
    assert (
        page.status_code == 200 and "default-src 'none'" in page.headers["content-security-policy"]
    )
    return card, page.text


def words(page: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", page.partition("<body>")[2]))


def test_a_change_is_written_up_for_somebody_else(talk: Talk, studio: FakeStudio) -> None:
    events = talk.say("Explain the change in profit to my CFO")
    (proposal,) = of(events, "proposal")
    assert "no policy numbers" in proposal["summary"]
    assert 'from "Base" to "More deaths"' in proposal["summary"]
    assert studio.started == []  # nothing is written before the approval
    card, page = written(talk, events)
    text = words(page)
    assert card["data"]["policies_named"] == 0 and card["data"]["pack_id"] == "pack1"
    assert {item["run_id"] for item in card["sources"]} == {BASE, WORSE}
    # The answer comes first, then its parts in the order a reader needs them.
    places = [
        text.index(part)
        for part in (
            "fell by INR 160,000 (20.0%), from INR 800,000 to INR 640,000",
            "Main results",
            "The policies behind it",
            "Assumptions and changes",
            "Limits and open points",
            "How to check it",
        )
    ]
    assert places == sorted(places)
    assert "Term at 31 December 2025: change in present value of future profits" in text
    assert "INR 640,000 at 31 December 2025." in text and "Main results at 31 December 2025" in text
    assert "-20.0%" in text and "Whether they are right is not judged" in text
    assert "Look here. Do it." in text and "1 of 1 control totals agree" in text
    assert BASE in text and WORSE in text and PROFIT in text and "abc123" in text
    assert not re.search(r"\bP[1-4]\b", text)
    assert "<script" not in page and "http" not in page.replace("charset", "")


def test_the_page_can_be_saved_under_its_own_name(talk: Talk) -> None:
    card, _ = written(talk, talk.say("Write this up"))
    saved = talk.http.get(card["data"]["download_url"])
    assert card["data"]["file_name"] in saved.headers["content-disposition"]
    assert card["data"]["file_name"].endswith(".html")
    assert talk.http.get("/api/assistant/reports/nothing").status_code == 404
    assert talk.http.get("/api/assistant/reports/..%2Fkeys").status_code == 404


def test_one_run_is_written_up_on_its_own(talk: Talk, studio: FakeStudio) -> None:
    events = talk.say("What should I tell the auditor about this run?", run_id=BASE)
    card, page = written(talk, events)
    text = words(page)
    assert "for the auditor" in text and "The change in steps" not in text
    assert "4 policies were valued" in text and "No assumption was changed" in text
    assert "Why it changes" not in text and "does not say how far the result moves" in text
    assert "reference" not in studio.started[-1] and studio.started[-1]["run"] == BASE
    assert card["data"]["audience"] == "the auditor"


def test_an_invented_book_is_called_invented_in_its_report(talk: Talk, studio: FakeStudio) -> None:
    studio.workspaces[0]["origin"] = "demo:TERM"
    paths = {"TERM": {"ids": ["1", "2"], "weights": [0.5, 0.5]}}
    studio.held[BASE]["record"] = {"workload": {"policies": 1200}, "scenario_sets": paths}
    _, page = written(talk, talk.say("Write a report on this run", run_id=BASE))
    assert "Its policies and rates are invented." in words(page)
    assert "Demo Term with 1,200 policies, valued at 31 December 2025." in words(page)
    assert "weighted means over 2 economic paths" in words(page)
    assert "no decision about real business can rest on these figures" in words(page)


def test_settings_that_are_not_used_are_named_in_the_limits(talk: Talk, studio: FakeStudio) -> None:
    told = "TERM does not use these settings of the basis: Tax_Rate"
    note = {"code": "basis.unread_parameter", "message": told, "product": "TERM"}
    for run in (BASE, WORSE):
        studio.held[run]["record"] = {"findings": [note | {"severity": "warning"}]}
    _, page = written(talk, talk.say("Write this up"))
    assert words(page).count(told) == 1


def test_two_dates_stand_beside_their_figures(talk: Talk, studio: FakeStudio) -> None:
    studio.held[WORSE]["run"]["valuation_date"] = "2026-01-31"
    _, page = written(talk, talk.say("Explain the change in profit to my CFO"))
    text = words(page)
    assert "INR 640,000, between 31 December 2025 and 31 January 2026." in text
    assert "A is Demo Term, valued at 31 December 2025. B is Demo Term, valued at 31 J" in text
    assert "A. Base, 31 December 2025" in text and "B. More deaths, 31 January 2026" in text


def test_the_largest_cause_comes_first_with_its_reason(
    talk: Talk, studio: FakeStudio, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Of changes tried one at a time, and in a run whose changes build on each other."""
    names = ["Lapses up 10pct", "Deaths up 10pct", "Expenses down 10pct"]
    key = "20260301-100000-dddd"
    studio._add(key, "Sensitivities", names, scale=1)
    lines = studio.held[key]["headline"]
    base = dict(lines[0]["values"])
    for line, scale in zip(lines, (1, 0.98, 0.9, 1.05), strict=True):
        line["values"] = {name: value * scale for name, value in base.items()}
    _, page = written(talk, talk.say("Write a report on profit for the board", run_id=key))
    text = words(page)
    assert "sensitivities of" in text and "Deaths up 10% matters most: INR -80,000 (10.0%)" in text
    assert "The largest rise comes from Expenses down 10%: INR 40,000." in text
    chart = text[text.index("What each change does on its own") :]
    assert chart.index("Deaths up") < chart.index("Expenses down") < chart.index("Lapses up")
    assert "Why it changes Deaths up 10%: " in text and "Each change was tried on its own" in text
    monkeypatch.setattr(Toolbox, "in_order", lambda self, run: run == key)
    _, page = written(talk, talk.say("Write a report on profit for the board", run_id=key))
    text = words(page)
    assert "The causes, largest first: Expenses down 10%, INR 120,000; Deaths up 10%, IN" in text
    assert "The steps follow the order shown" in text
    why = text[text.index("Why it changes") :]
    assert why.index("Expenses down 10%: ") < why.index("Deaths up 10%: ")


def test_policies_are_named_only_when_asked_for(talk: Talk) -> None:
    events = talk.say("Write up what moved profit with policy numbers")
    (proposal,) = of(events, "proposal")
    assert "It names these policies: P4, P3, P2, P1." in proposal["summary"]
    card, page = written(talk, events)
    assert card["data"]["policies_named"] == 4 and "P4" in words(page)


def test_a_policy_number_in_the_name_of_a_run_stays_out(talk: Talk, studio: FakeStudio) -> None:
    studio.held[WORSE]["run"]["label"] = "Without P3"
    _, page = written(talk, talk.say("Explain the change in profit to my CFO"))
    assert "P3" not in page and "Without (a policy)" in page


def test_a_figure_that_left_its_result_file_stops_the_report(
    talk: Talk, studio: FakeStudio
) -> None:
    (proposal,) = of(talk.say("Explain the change in profit to my CFO"), "proposal")
    studio.drifted = 1.001
    events = talk.decide(proposal, "approve")
    assert "I did not write the report" in of(events, "error")[0]["message"]
    assert of(events, "card") == [] and studio.started == []


def test_without_an_earlier_run_the_change_cannot_be_written_up(
    talk: Talk, studio: FakeStudio
) -> None:
    del studio.held[WORSE]
    events = talk.say("Explain the change in reserves to my CFO")
    assert of(events, "proposal") == [] and "no earlier run of this product" in said(events)


def test_write_this_up_means_what_was_just_compared(talk: Talk, studio: FakeStudio) -> None:
    studio._add("20260103-100000-dddd", "Newest", [], scale=2.0)
    talk.say("Compare Base with More deaths")
    (proposal,) = of(talk.say("Write this up for the board"), "proposal")
    assert 'from "Base" to "More deaths"' in proposal["summary"]


def test_a_model_words_the_opening_and_its_invented_figure_is_removed(
    studio: FakeStudio, tmp_path: Path
) -> None:
    ask = {"about": "change", "audience": "the CFO", "measure": "profit"}
    opening = "Profit fell by 160,000. That is 3.2% of premiums. **More deaths** cost money."
    talk, model = live(studio, tmp_path, [("", [("propose_report", ask)]), opening, "It is ready."])
    card, page = written(talk, talk.say("Explain the change in profit to my CFO"))
    text = words(page)
    assert "Profit fell by 160,000. More deaths cost money." in text and "3.2%" not in text
    assert card["data"]["worded_by_model"] and "An AI model worded the opening" in text
    assert "P4" not in model.sent[1]  # a model never gets a policy number for a report


def test_a_model_that_fails_leaves_a_complete_report(studio: FakeStudio, tmp_path: Path) -> None:
    ask = {"about": "change", "measure": "profit"}
    broken = ModelError("Busy.", "retry")
    talk, _ = live(studio, tmp_path, [("", [("propose_report", ask)]), broken, "Done."])
    card, page = written(talk, talk.say("Write up the change in profit"))
    assert not card["data"]["worded_by_model"] and "fell by INR 160,000" in words(page)


# The table of impacts -----------------------------------------------------------------------


def test_each_change_alone_all_together_and_the_difference(talk: Talk, studio: FakeStudio) -> None:
    events = talk.say("Impact of 10% more deaths and 10% more lapses on profit")
    (proposal,) = of(events, "proposal")
    done = talk.decide(proposal, "approve")
    (setup,) = studio.started
    assert [case["Name"] for case in setup["settings"]["Cases"]] == [
        "Deaths up 10pct",
        "Lapses up 10pct",
        "All together",
    ]
    assert set(setup["settings"]["Cases"][2]["Shocks"]) == {"mortality", "lapse"}
    (card,) = of(done, "card")
    rows = {row["label"]: row["p0"] for row in card["data"]["rows"]}
    first, second = 800_000 / 1.1 - 800_000, 800_000 / 1.2 - 800_000
    both = 800_000 / 1.3 - 800_000
    assert rows["Deaths up 10%"] == pytest.approx(first)
    assert rows["Sum of each alone"] == pytest.approx(first + second)
    assert rows["All together"] == pytest.approx(both)
    assert rows["Difference"] == pytest.approx(both - first - second)
    assert {item["column"] for item in card["sources"]} == {PROFIT}
    # The same run reads the same way later, and its report ends at the figure with all changes.
    again = talk.say("What moved profit?", run_id=max(studio.held))
    assert of(again, "card")[0]["data"]["rows"] == card["data"]["rows"]
    _, page = written(talk, talk.say("Write this up", run_id=max(studio.held)))
    assert "The changes acting on each other" in words(page)
    assert "It tried these changes, and the files stay as they are: Deaths up 10%" in words(page)


def test_a_part_of_a_table_and_a_product_that_is_left_out(talk: Talk, studio: FakeStudio) -> None:
    events = talk.say(
        "Impact of deaths up 10% for ages 40 to 60 and lapses up 10% for term and unit linked"
    )
    (proposal,) = of(events, "proposal")
    assert "None of your books has a valuation of Unit Linked" in proposal["summary"]
    talk.decide(proposal, "approve")
    deaths, _, whole = studio.started[-1]["settings"]["Cases"]
    place = deaths["Overrides"]["Tables"]["mortality"]["Path"]
    assert whole["Overrides"]["Tables"]["mortality"]["Path"] == place and "lapse" in whole["Shocks"]
    assert "45,female,0.0495" in Path(place).read_text(encoding="utf-8")


def test_a_product_without_changed_assumptions_says_so(talk: Talk, studio: FakeStudio) -> None:
    studio.takes_cases = False
    events = talk.say("Impact of 10% more deaths and 10% more lapses on profit")
    assert "does not try changed assumptions on Term" in said(events)


def test_a_report_of_the_real_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """From an empty Studio: value, change, write up. The page agrees with the result files."""
    monkeypatch.setattr("avk_agents.assistant.comparing.RUN_AVK", RUN_AVK)
    plugs = Plugs(tmp_path, keys=FileKeys(tmp_path / "k.json"), environment={})
    site = create_site(tmp_path, console(), access_key=KEY, plugs=plugs)
    with TestClient(site, base_url="http://127.0.0.1") as http:
        assert http.post("/api/access", json={"key": KEY}).status_code == 200
        talk = Talk(http)
        for text in (
            "Make a demo book of 20 term policies",
            "Impact of 10% more deaths, 10% more lapses and 10% higher expenses on future profit",
        ):
            (proposal,) = of(talk.say(text), "proposal")
            assert of(talk.decide(proposal, "approve"), "error") == []
        (run, first) = http.get("/api/runs").json()["runs"]
        card, page = written(talk, talk.say("What should I tell the auditor about this run?"))
        text = words(page)
        line = http.get(f"/api/runs/{run['id']}").json()["headline"]
        for item in line:
            if item["case"] in ("Base", "All together"):
                assert f"{item['values'][PROFIT]:,.0f}" in text
        assert "The steps add up to the whole change." in text and "DEMO" not in page
        assert "Its policies and rates are invented." in text
        assert "Example of a rate in the book Deaths × 1.1" in text
        why = text[text.index("Why it changes") :]
        assert "Death benefits (the sum assured on each death) went up" in why
        assert "IFRS 17 best estimate liability" in why and "what raises one lowers" in why
        assert re.search(r"(\d+) of \1 control totals agree", text)
        packs = http.get("/api/packs/").json()["packs"]
        assert [pack["id"] for pack in packs] == [card["data"]["pack_id"]]
        assert packs[0]["digest"] in page
        # Two runs, where the engine itself splits the change into causes.
        (proposal,) = of(talk.say("Deaths up 10% for ages 40 to 60"), "proposal")
        assert of(talk.decide(proposal, "approve"), "error") == []
        _, page = written(talk, talk.say("Explain the change in future profit to my CFO"))
        text = words(page)
        assert "New assumptions: mortality" in text and first["label"] in text
        assert "The engine worked out the steps" in text and "DEMO" not in page
