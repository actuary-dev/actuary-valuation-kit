"""Files outside a book are opened only after the person allowed them."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from avk.demo.generate import generate
from fastapi.testclient import TestClient

from avk_agents.assistant.opening import Allowed, NotOpen, outside
from avk_agents.assistant.providers import FileKeys, Providers
from avk_agents.assistant.site import create_site
from avk_agents.assistant.specs import Context
from avk_agents.assistant.tools import Toolbox

from .conftest import FakeStudio, Json, Talk, of, said
from .test_conversation import Scripted, proposal
from .test_site import console

SHOW = "Show me the mortality table"
MARK = "INVENTED-1"


@pytest.fixture
def book(tmp_path: Path) -> Path:
    """A book whose mortality lies in another folder. Returns its run file."""
    private = tmp_path / "shared" / "rates.csv"
    private.parent.mkdir()
    private.write_text(f"who,account\nAda,{MARK}\n")
    run_file = generate(tmp_path / "book", "TERM", 20, 1)
    settings = json.loads(run_file.read_text())
    settings["Inputs"]["Replace"]["mortality"] = {"Path": "../shared/rates.csv"}
    run_file.write_text(json.dumps(settings))
    return run_file


def talk(home: Path, book: Path, model: Scripted | None = None) -> Talk:
    providers = Providers(home, keys=FileKeys(home / "k.json"), environment={})
    if model is not None:
        providers.save("groq", "m", None, "invented-key-0123456789")
    options: dict[str, Any] = {"model": lambda connection: model} if model else {}
    site = create_site(home, console(), access_key="k" * 40, providers=providers, **options)
    client = TestClient(site, base_url="http://127.0.0.1:8770")
    client.post("/api/access", json={"key": "k" * 40})
    client.post("/api/workspaces", json={"folder": str(book.parent)})
    return Talk(client)


def test_the_request_goes_on_once_the_file_is_allowed(tmp_path: Path, book: Path) -> None:
    chat = talk(tmp_path, book)
    events = chat.say(SHOW)
    held = proposal(events)
    assert str(tmp_path / "shared" / "rates.csv") in held["summary"]
    assert "Run setup page" in held["summary"]
    assert not of(events, "card") and MARK not in json.dumps(events)
    events = chat.decide(held, "approve")
    assert MARK in json.dumps(of(events, "card"))
    assert MARK in json.dumps(of(chat.say(SHOW), "card")), "it is asked once"


def test_a_file_that_is_not_allowed_stays_closed(tmp_path: Path, book: Path) -> None:
    chat = talk(tmp_path, book)
    events = chat.decide(proposal(chat.say(SHOW)), "decline")
    assert "did not open" in said(events)
    assert of(chat.say(SHOW), "proposal")


def test_another_file_is_asked_for_again(tmp_path: Path, book: Path) -> None:
    chat = talk(tmp_path, book)
    chat.decide(proposal(chat.say(SHOW)), "approve")
    book.write_text(book.read_text().replace("rates.csv", "others.csv"))
    (tmp_path / "shared" / "others.csv").write_text("who,account\nBo,INVENTED-2\n")
    assert "others.csv" in proposal(chat.say(SHOW))["summary"]


def test_a_model_sees_nothing_of_the_file_before(tmp_path: Path, book: Path) -> None:
    call = ("", [("show_table", {"table": "mortality"})])
    model = Scripted([call, call, "Here it is."])
    chat = talk(tmp_path, book, model)
    events = chat.say(SHOW)
    held = proposal(events)
    assert MARK not in json.dumps(events) and len(model.sent) == 1
    events = chat.decide(held, "approve")
    assert MARK not in model.sent[1]
    assert MARK in json.dumps(of(events, "card")) and "Here it is." in said(events)


def test_a_run_with_shared_assumptions_is_proposed_after_the_yes(
    tmp_path: Path, book: Path
) -> None:
    own = book.parent / "basis" / "mortality.csv"
    (tmp_path / "shared" / "rates.csv").write_bytes(own.read_bytes())
    chat = talk(tmp_path, book)
    held = proposal(chat.say("Run it with 10% more deaths"))
    assert "rates.csv" in held["summary"]
    after = proposal(chat.decide(held, "approve"))
    assert after["confirm_label"] == "Run it" and after["changes"]


def test_a_file_the_person_named_in_full_needs_no_second_yes(
    studio: FakeStudio, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = str(tmp_path / "new" / "policies.csv")
    studio.allowed = Allowed(tmp_path / "allowed.json")

    async def only_own(*_: Any, **__: Any) -> None:
        if left := studio.allowed.left("book", [path]):
            raise NotOpen("book", "Demo Term", left)

    monkeypatch.setattr(studio, "only_own", only_own)
    tools = Toolbox(studio, tmp_path)
    call = {"changes": [{"assumption": "mortality", "multiply_by": 1.1}]}

    def asked(words: str) -> str:
        made = asyncio.run(tools.call("propose_run", call, Context(), words)).proposal
        assert made is not None
        return str(made["plan"]["mode"])

    assert asked("Repeat the last run with policies.csv") == "files"
    assert asked(f"Repeat the last run with {path}") == "run"


def test_files_that_other_files_name(tmp_path: Path, book: Path) -> None:
    settings: Json = json.loads(book.read_text())
    settings["Inputs"]["Replace"]["mortality"] = {"Path": "basis/mortality.csv"}
    case = {"Name": "A", "Overrides": {"Policy_Data": {"TERM": {"Path": str(tmp_path / "b.csv")}}}}
    (book.parent / "stress.yaml").write_text(yaml.safe_dump({"Cases": [case]}))
    settings["Sensitivities"] = {"Stress_Set": "stress.yaml"}
    (book.parent / "table.csv").write_text(f"Name,Overrides.X\nB,{tmp_path / 'c.csv'}\n")
    settings["Notes"] = {"CSV": "table.csv"}
    seen = type("Seen", (), {"declared": settings, "inputs": (), "scenarios": None})
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("avk_agents.assistant.opening.api.describe_run", lambda _: seen)
        found = outside(book, [book.parent])
    assert found == [str(tmp_path / "b.csv"), str(tmp_path / "c.csv")]


def test_a_link_out_of_the_folder_is_outside(tmp_path: Path, book: Path) -> None:
    link = book.parent / "linked.csv"
    try:
        link.symlink_to(tmp_path / "shared" / "rates.csv")
    except OSError:
        pytest.skip("this account may not make links")
    book.write_text(book.read_text().replace("../shared/rates.csv", "linked.csv"))
    assert outside(book, [book.parent]) == [str(link)]


def test_what_is_allowed_belongs_to_one_book(tmp_path: Path) -> None:
    allowed = Allowed(tmp_path / "allowed.json")
    path = str(tmp_path / "x.csv")
    allowed.add("one", [path])
    assert allowed.left("one", [path]) == [] and allowed.left("two", [path]) == [path]
