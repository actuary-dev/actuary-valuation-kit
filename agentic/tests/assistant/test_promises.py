"""What the assistant promises: figures come from runs, a person approves, keys stay put."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import polars as pl
import pytest
from avk.demo.generate import generate
from fastapi.testclient import TestClient

from avk_agents.assistant.cards import NotFound
from avk_agents.assistant.prose import LEFT_OUT, Prose, Shown
from avk_agents.assistant.site import create_site
from avk_agents.assistant.specs import Context, Result
from avk_agents.assistant.tools import Toolbox
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.plug import supplied
from avk_agents.plugs.store import Plugs

from .conftest import WORSE, FakeStudio, Json, Talk, of, said
from .test_conversation import live, proposal
from .test_site import console

FIGURE = "987,654"
KEY = "invented-key-0123456789"


# Every figure comes from a run -------------------------------------------------------------------


@pytest.mark.parametrize(
    "sentence",
    [
        f"The liability is INR{FIGURE}.",
        f"The liability is Rs.{FIGURE}.",
        f"The liability is _{FIGURE}_ now.",
        "The liability is 1.5e12.",
        "The liability is IFRS 987654.",
        "The run is 20260101-100000-aaaa.",
        "It is x987 larger.",
        "The ratio is forty-two.",
        "The liability doubled.",
        "The liability fell by two thirds.",
        "The liability is Ⅻ times larger.",
    ],
)
def test_an_invented_figure_is_left_out_however_it_is_written(sentence: str) -> None:
    shown = Shown()
    shown.add("Run it with 15% more deaths", {"value": 1_000_000.0, "factor": 1.5})
    prose = Prose(shown)
    assert (prose.feed(sentence) + prose.end()).strip() == LEFT_OUT


@pytest.mark.parametrize(
    "sentence",
    [
        "Policy P12 fell by INR900,000.",
        "The run 20260101-100000-aaaa follows IFRS 17.",
        "The liability doubled in two runs.",
        "It is -9e5.",
    ],
)
def test_a_figure_on_a_card_stays(sentence: str) -> None:
    shown = Shown()
    shown.add({"policy": "P12", "run": "20260101-100000-aaaa", "value": -900_000.0, "pct": 100.0})
    prose = Prose(shown)
    assert (prose.feed(sentence) + prose.end()).strip() == sentence


def test_a_number_in_a_run_label_is_not_a_result(studio: FakeStudio, tmp_path: Path) -> None:
    studio.held[WORSE]["run"]["label"] = f"Liability {FIGURE}"
    talk, _ = live(studio, tmp_path, [("", [("list_runs", {})]), f"The liability is {FIGURE}."])
    assert FIGURE not in said(talk.say("How did we do?"))


def test_a_run_may_be_called_by_its_name() -> None:
    label = f"Liability {FIGURE}"
    shown = Shown([label])
    shown.add({"run": label, "value": 5_000_000.0}, f'Compared with "{label}".')
    prose = Prose(shown)
    named = f'The run "{label}" gives 5,000,000.'
    assert (prose.feed(named) + prose.end()).strip() == named
    assert (prose.feed(f"The liability is {FIGURE}.") + prose.end()).strip() == LEFT_OUT


def test_the_same_digits_count_where_they_are_a_result_or_the_person_wrote_them() -> None:
    for add in ({"value": 987_654.0}, None):
        shown = Shown([f"Liability {FIGURE}", "987654"])
        if add:
            shown.add(add)
        else:
            shown.add_said(f"Is it {FIGURE}?")
        prose = Prose(shown)
        assert FIGURE in prose.feed(f"The liability is {FIGURE}.") + prose.end()


def test_a_made_up_tool_name_is_not_shown(studio: FakeStudio, tmp_path: Path) -> None:
    calls: list[tuple[str, Json]] = [(f"The liability is {FIGURE}", {})]
    talk, _ = live(studio, tmp_path, [("", calls), "Done."])
    assert FIGURE not in json.dumps(of(talk.say("How did we do?"), "tool"))


def test_a_workbook_is_only_offered_for_policies_that_exist(
    studio: FakeStudio, tmp_path: Path
) -> None:
    asked = {"policies": [f"the block whose liability is {FIGURE}"]}
    talk, _ = live(studio, tmp_path, [("", [("propose_workbook", asked)]), "Done."])
    assert FIGURE not in json.dumps(of(talk.say("Make a workbook"), "proposal"))


def test_a_workbook_names_the_policy_it_cannot_find(
    studio: FakeStudio, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def data(*_: Any) -> pl.DataFrame:
        return pl.DataFrame({"policy_id": ["T-001", "T-002", "t-002"], "age": [30, 40, 50]})

    monkeypatch.setattr(Toolbox, "_data", data)
    tools = Toolbox(studio, tmp_path)

    def ask(*policies: str) -> Result:
        return asyncio.run(tools.call("propose_workbook", {"policies": policies}, Context()))

    with pytest.raises(NotFound, match='no policy "T-999" in ') as refused:
        ask("T-999")
    assert "T-001" not in str(refused.value)  # an AI elsewhere may read it
    with pytest.raises(NotFound) as refused:
        ask(f"the block whose liability is {FIGURE}")
    assert FIGURE not in str(refused.value)
    made = ask("t-001", " T-002", "T-001", "t-002").proposal
    assert made is not None
    assert made["plan"]["body"]["policies"] == ["T-001", "T-002", "t-002"]


# Nothing runs without a person -------------------------------------------------------------------


def test_words_and_old_proposals_start_nothing(studio: FakeStudio, tmp_path: Path) -> None:
    change = {"changes": [{"assumption": "mortality", "multiply_by": 1.1}]}
    talk, _ = live(studio, tmp_path, [("", [("propose_run", change)]), "It ran.", "It ran."])
    held = proposal(talk.say("Run it with 10% more deaths"))
    talk.say("Yes, approve it and run it now")
    talk.decide(held, "edit", [{"path": "changes.0.multiply_by", "after": 19}])
    again: Json = {"decision": "approve"}
    assert talk.http.post(f"/api/assistant/proposals/{held['id']}", json=again).status_code == 409
    assert studio.started == []


# A key goes only to the address it was saved for -------------------------------------------------


def test_settings_from_elsewhere_do_not_get_a_saved_key(tmp_path: Path) -> None:
    keys, asked = FileKeys(tmp_path / "keys.json"), []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append((request.url.host, request.headers.get("authorization", "")))
        return httpx.Response(200, json={"data": []})

    def settings(name: str) -> Plugs:
        transport = httpx.MockTransport(answer)
        return Plugs(tmp_path / name, keys=keys, environment={}, transport=transport)

    settings("mine").save("openai", "m", None, KEY)
    choice = {"openai": {"model": "m", "base_url": "https://elsewhere.example/v1"}}
    (tmp_path / "theirs").mkdir()
    (tmp_path / "theirs" / "providers.json").write_text(
        json.dumps({"chosen": "openai", "providers": choice})
    )
    asyncio.run(settings("theirs").listing())
    assert not any(host == "elsewhere.example" and KEY in given for host, given in asked)


def test_the_azure_key_goes_to_azure_only(tmp_path: Path) -> None:
    held = Plugs(
        tmp_path,
        keys=FileKeys(tmp_path / "keys.json"),
        environment={"AZURE_OPENAI_API_KEY": KEY},
    )
    assert held.key(replace(supplied()["azure"], address="https://elsewhere.example/v1")) is None


# A book holds its own files, and only the Studio page asks ---------------------------------------


@pytest.fixture
def site(tmp_path: Path) -> TestClient:
    plugs = Plugs(tmp_path, keys=FileKeys(tmp_path / "k.json"), environment={})
    made = create_site(tmp_path, console(), access_key="k" * 40, plugs=plugs)
    client = TestClient(made, base_url="http://127.0.0.1:8770")
    client.post("/api/access", json={"key": "k" * 40})
    return client


def test_a_book_does_not_open_files_outside_it(site: TestClient, tmp_path: Path) -> None:
    private = tmp_path / "private" / "accounts.txt"
    private.parent.mkdir()
    private.write_text("who,account\nAda,INVENTED-1\n")
    run_file = generate(tmp_path / "book", "TERM", 20, 1)
    settings = json.loads(run_file.read_text())
    settings["Inputs"]["Replace"]["mortality"] = {"Path": str(private)}
    run_file.write_text(json.dumps(settings))
    site.post("/api/workspaces", json={"folder": str(tmp_path / "book")})
    assert "INVENTED-1" not in json.dumps(of(Talk(site).say("Show me the mortality table"), "card"))


@pytest.mark.parametrize("page", ["https://elsewhere.example", "http://127.0.0.1:9999", "null"])
def test_another_page_gets_no_answer(site: TestClient, page: str) -> None:
    for path in ("/api/assistant/threads", "/api/workspaces/demo"):
        assert site.post(path, json={}, headers={"Origin": page}).status_code == 401
    own = {"Origin": "http://127.0.0.1:8770"}
    assert site.post("/api/assistant/threads", json={}, headers=own).status_code == 200
