"""Files outside a book are opened only after the person allowed them."""

from __future__ import annotations

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
import yaml
from avk.demo.generate import generate
from fastapi.testclient import TestClient

from avk_agents.assistant.opening import Allowed, NotOpen, outside
from avk_agents.assistant.site import create_site
from avk_agents.assistant.specs import Context
from avk_agents.assistant.tools import Toolbox
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.store import Plugs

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
    plugs = Plugs(home, keys=FileKeys(home / "k.json"), environment={})
    if model is not None:
        plugs.save("groq", "m", None, "invented-key-0123456789")
    options: dict[str, Any] = {"model": lambda connection: model} if model else {}
    site = create_site(home, console(), access_key="k" * 40, plugs=plugs, **options)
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


@pytest.mark.parametrize(
    ("words", "counts"),
    [
        ("What is in {}?", True),
        ('Use "{}", please.', True),
        ("I keep it in {}.", True),
        ("My old copy is {}.bak", False),
        ("My old copy is {}-old", False),
        ("My old copy is {} old.csv", False),
        ("Use {} and C:/other/rates.csv", True),
        ('My old copy is "{} old.csv"', False),
        ("Look at D:/old{}", False),
    ],
)
def test_only_the_whole_name_of_a_file_counts_as_a_yes(
    tmp_path: Path, book: Path, words: str, counts: bool
) -> None:
    chat = talk(tmp_path, book)
    chat.say(words.format(tmp_path / "shared" / "rates.csv"))
    events = chat.say(SHOW)
    assert bool(of(events, "proposal")) != counts
    assert (MARK in json.dumps(events)) == counts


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


def from_database(book: Path, connection: Json) -> None:
    """Let the run file name a table of a database for its mortality."""
    settings = json.loads(book.read_text())
    settings["Inputs"]["Connections"] = {"own": connection}
    table = {"Source": "sql", "Connection": "own", "Table": "mortality"}
    settings["Inputs"]["Replace"]["mortality"] = table
    book.write_text(json.dumps(settings))


def database(path: Path) -> Json:
    with closing(sqlite3.connect(path)) as made:
        made.execute("CREATE TABLE mortality (who, account)")
        made.execute("INSERT INTO mortality VALUES ('Ada', ?)", (MARK,))
        made.commit()
    return {"Kind": "sqlite", "Host": "localhost", "Database": str(path)}


# The engine refuses a table of a database, wherever it lies. The day it reads one, the last line of
# the next two tests fail: a database on a server then needs the question that a file gets.


def test_a_database_in_the_book_needs_no_question(tmp_path: Path, book: Path) -> None:
    from_database(book, database(book.parent / "rates.db"))
    events = talk(tmp_path, book).say(SHOW)
    assert not of(events, "proposal")
    assert "not yet supported" in said(events) and MARK not in json.dumps(events)


def test_a_database_on_a_server_is_not_read(tmp_path: Path, book: Path) -> None:
    from_database(book, {"Kind": "postgresql", "Host": "db.example", "Database": "rates"})
    events = talk(tmp_path, book).say(SHOW)
    assert "not yet supported" in said(events) and not of(events, "card")


def test_a_database_outside_the_book_is_asked_for_and_a_no_leaves_it_unread(
    tmp_path: Path, book: Path
) -> None:
    from_database(book, database(tmp_path / "shared" / "rates.db"))
    chat = talk(tmp_path, book)
    events = chat.say(SHOW)
    held = proposal(events)
    assert str(tmp_path / "shared" / "rates.db") in held["summary"]
    events += chat.decide(held, "decline")
    assert "did not open" in said(events) and not of(events, "card")
    assert MARK not in json.dumps(events)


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
    """The person is asked about the link and about the file that it leads to."""
    link, leads_to = book.parent / "linked.csv", tmp_path / "shared" / "rates.csv"
    try:
        link.symlink_to(leads_to)
    except OSError:
        pytest.skip("this account may not make links")
    book.write_text(book.read_text().replace("../shared/rates.csv", "linked.csv"))
    assert outside(book, [book.parent]) == [str(link), str(leads_to)]


def test_what_is_allowed_belongs_to_one_book(tmp_path: Path) -> None:
    allowed = Allowed(tmp_path / "allowed.json")
    path = str(tmp_path / "x.csv")
    allowed.add("one", [path])
    assert allowed.left("one", [path]) == [] and allowed.left("two", [path]) == [path]
