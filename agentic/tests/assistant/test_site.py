"""The Studio, the Agent Console and the assistant as one site."""

from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

import pytest
from avk.ui.studio import drafts
from fastapi import FastAPI
from fastapi.testclient import TestClient

from avk_agents.assistant.site import create_site, opened_site
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.store import Plugs
from avk_agents.service import cli
from avk_agents.service.later import later

from .conftest import Talk, of, said


def console() -> FastAPI:
    app = FastAPI()

    @app.get("/")
    async def page() -> str:
        return "console page"

    @app.get("/api/runs")
    async def runs() -> str:
        return "console runs"

    @app.get("/api/agents/runs")
    async def agent_runs() -> str:
        return "agent runs"

    return app


def test_each_part_has_its_place(tmp_path: Path) -> None:
    client = TestClient(create_site(tmp_path, console()), base_url="http://127.0.0.1")
    assert client.get("/api/health").json()["home"] == str(tmp_path)
    assert client.get("/api/runs").json() == {"runs": []}
    assert client.get("/console").json() == "console page"
    page = {"Referer": "http://127.0.0.1/console/"}
    assert client.get("/api/runs", headers=page).json() == "console runs"
    assert client.get("/api/agents/runs").json() == "agent runs"
    elsewhere = {"Referer": "http://127.0.0.1/results?from=/console/"}
    assert client.get("/api/runs", headers=elsewhere).json() == {"runs": []}
    assert client.get("/api/assistant/status", headers=page).json()["available"] is True


def test_every_part_asks_for_the_studio_key(tmp_path: Path) -> None:
    site, link = opened_site(tmp_path, console(), "127.0.0.1", 8770)
    key = drafts.access_key(tmp_path)
    assert link == f"http://127.0.0.1:8770/#key={key}"
    client = TestClient(site, base_url="http://127.0.0.1")
    page = {"Referer": "http://127.0.0.1/console/"}
    assert client.get("/api/assistant/status").status_code == 401
    assert client.get("/api/runs").status_code == 401
    assert client.get("/api/runs", headers=page).status_code == 401
    assert client.get("/api/agents/runs").status_code == 401
    assert client.get("/console/api/runs").status_code == 404
    assert client.post("/api/access", json={"key": key}).status_code == 200
    assert client.get("/api/assistant/status").status_code == 200
    assert client.get("/api/runs", headers=page).json() == "console runs"


def test_only_this_computer_gets_the_studio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alone, served = console(), []
    monkeypatch.setattr("avk_agents.service.app.create_app", lambda *_, **__: alone)
    monkeypatch.setattr(cli, "ensure_docs_index", lambda _: None)
    monkeypatch.setattr("uvicorn.run", lambda app, **_: served.append(app))
    monkeypatch.setenv("AVK_STUDIO_HOME", str(tmp_path / "books"))
    for options in (["--host", "0.0.0.0"], ["--console-only"], []):
        assert cli.main(["serve", *options]) == 0
    assert served[:2] == [alone, alone] and served[2] is not alone
    assert (tmp_path / "books" / "access.key").is_file()


def test_the_console_is_prepared_behind_the_studio(tmp_path: Path) -> None:
    loaded = threading.Event()
    site = create_site(tmp_path, later(loaded.wait, console))
    page = {"Referer": "http://127.0.0.1/console/"}
    with TestClient(site, base_url="http://127.0.0.1") as client:
        assert client.get("/api/health").status_code == 200  # the Console is not there yet
        threading.Timer(0.2, loaded.set).start()
        assert client.get("/api/runs", headers=page).json() == "console runs"


def test_a_console_that_cannot_start_says_so(tmp_path: Path) -> None:
    def fail() -> None:
        raise RuntimeError("no engine")

    with TestClient(create_site(tmp_path, later(fail, console)), base_url="http://127.0.0.1") as c:
        assert c.get("/console/").status_code == 503
        assert c.get("/api/assistant/status").status_code == 200


@pytest.mark.engine
def test_a_real_book_from_nothing_to_what_moved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.undo()  # the real movement command
    plugs = Plugs(tmp_path, keys=FileKeys(tmp_path / "k.json"), environment={})
    site = create_site(tmp_path, console(), access_key="k" * 40, plugs=plugs)
    with TestClient(site, base_url="http://127.0.0.1") as client:
        client.post("/api/access", json={"key": "k" * 40})
        talk = Talk(client)

        def approved(text: str) -> list[tuple[str, dict[str, object]]]:
            (held,) = of(talk.say(text), "proposal")
            events = talk.decide(held, "approve")
            assert not of(events, "error"), of(events, "error")
            return events

        # An empty Studio: one approval leads from "Value my policies" to a valued book.
        (held,) = of(talk.say("Value my policies"), "proposal")
        events = talk.decide(held, "approve")
        (table,) = of(events, "card")
        assert table["kind"] == "table" and "is made and valued. Best estimate" in said(events)
        cards = of(approved("Run it with 15% more deaths and 10% more lapses"), "card")
        assert [card["kind"] for card in cards] == ["comparison", "waterfall"]
        events = talk.say("Which policies changed most?")
        assert of(events, "card") and "do not add up" not in said(events)

        # An edited table is a second book of rates, which the engine splits into its causes.
        approved("Deaths up 10% for ages 40 to 60")
        events = talk.say("Compare the last two runs")
        assert of(events, "card")
        runs = [run["id"] for run in client.get("/api/runs").json()["runs"]]
        events = talk.say(f"What moved between {runs[-1]} and {runs[0]}?")
        (walk,) = of(events, "card")
        assert [bar["label"] for bar in walk["data"]["bars"]] == ["New assumptions: mortality"]
        moved = walk["data"]["end"]["value"] - walk["data"]["start"]["value"]
        assert walk["data"]["bars"][0]["value"] == pytest.approx(moved)
        assert "could not" not in said(events)
        told = said(talk.say("why?"))
        assert "Death benefits (the sum assured on each death) went up" in told
        assert "which lowers it; deaths went up" in told


def test_the_site_opens_without_the_packages_of_a_build_or_the_console() -> None:
    """They take seconds to load, and most starts need neither."""
    script = (
        "import sys, avk_agents.assistant.site\n"
        "slow = ('anthropic', 'langchain_core', 'langgraph', 'fastmcp')\n"
        "print([name for name in slow if name in sys.modules])\n"
    )
    done = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, check=True
    )
    assert done.stdout.strip() == "[]"
