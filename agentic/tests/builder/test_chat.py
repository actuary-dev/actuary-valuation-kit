"""Asking for a product in the chat, through the whole site, with both models scripted."""

import json
from collections.abc import AsyncIterator, Iterator, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from avk_agents.assistant.llm import Call, Record, Reply, Tool
from avk_agents.assistant.outside import Outside
from avk_agents.assistant.providers import FileKeys, Providers
from avk_agents.assistant.site import create_site
from avk_agents.builder import engine
from avk_agents.builder.connect import ConnectedModel, builder_model
from avk_agents.builder.models import AnthropicModel, ModelError
from avk_agents.builder.shapes import Spec

from .scripted import Scripted, spec
from .test_builds import SOURCE, Checks, answers

Json = dict[str, Any]
BRIEF = "A term policy whose cover falls each year"


class Chat:
    """A chat model that answers from a list: text, or the tool it calls."""

    def __init__(self, *turns: str | tuple[str, Json]) -> None:
        self.turns = list(turns)
        self.heard: list[str] = []
        self.offered: list[str] = []

    async def stream(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        self.heard.append(json.dumps(list(history)))
        self.offered = [tool.name for tool in tools]
        turn = self.turns.pop(0)
        if isinstance(turn, str):
            yield turn
            yield Reply(text=turn, by="scripted")
        else:
            yield Reply(calls=[Call("c1", *turn)], by="scripted")


@pytest.fixture(autouse=True)
def checked(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(engine, "check_package", Checks())


def providers(home: Path, *, chosen: bool) -> Providers:
    held = Providers(home / "p", keys=FileKeys(home / "p" / "k.json"), environment={})
    if chosen:
        held.save("ollama", "small", None, None)
    return held


class App:
    """The site as the page uses it: one conversation and the builder's own paths."""

    def __init__(self, client: TestClient) -> None:
        self.http = client
        self.thread = client.post("/api/assistant/threads", json={}).json()["thread_id"]

    def _read(self, path: str, body: Json) -> list[tuple[str, Json]]:
        answer = self.http.post(f"/api/assistant/{path}", json=body)
        assert answer.status_code == 200, answer.text
        found = []
        for part in answer.text.strip().split("\n\n"):
            if part.startswith("event: "):
                name, _, data = part.partition("\n")
                found.append((name[7:], json.loads(data[6:])))
        return found

    def say(self, text: str) -> list[tuple[str, Json]]:
        return self._read(f"threads/{self.thread}/messages", {"text": text, "context": {}})

    def decide(self, proposal: Json, decision: str, **more: Any) -> list[tuple[str, Json]]:
        return self._read(f"proposals/{proposal['id']}", {"decision": decision} | more)


def of(events: list[tuple[str, Json]], name: str) -> list[Json]:
    return [data for event, data in events if event == name]


def said(events: list[tuple[str, Json]]) -> str:
    return "".join(data["delta"] for data in of(events, "text"))


def opened(tmp_path: Path, chat: Chat, builder: Scripted | None, chosen: bool = True) -> Any:
    site = create_site(
        tmp_path / "home",
        FastAPI(),
        providers=providers(tmp_path, chosen=chosen),
        model=lambda _: chat,
        builder=(lambda: builder) if builder else None,
    )
    return TestClient(site, base_url="http://127.0.0.1")


@pytest.fixture
def chat() -> Iterator[Chat]:
    yield Chat(("propose_product", {"brief": BRIEF}))


def test_a_product_is_built_only_after_the_person_approves(tmp_path: Path, chat: Chat) -> None:
    builder = Scripted(*answers())
    with opened(tmp_path, chat, builder) as client:
        app = App(client)
        first = app.say("Please make me a term product with falling cover")
        [proposal] = of(first, "proposal")
        assert proposal["kind"] == "build" and proposal["confirm_label"] == "Build it"
        assert of(first, "tool")[0]["label"] == "Preparing a new product"
        assert not builder.asked
        assert client.get("/api/assistant/builds").json()["builds"] == []
        done = app.decide(proposal, "approve")
        stages = [data["stage"] for data in of(done, "build")]
        assert stages[-1] == "ready"
        assert "press Use this product" in said(done)
        [build] = client.get("/api/assistant/builds").json()["builds"]
        assert (build["title"], build["enabled"]) == ("Decreasing term", False)


def test_the_persons_own_tools_are_offered_beside_the_builders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sales = SimpleNamespace(
        name="office__sales", server="office", read_only=True, description="", parameters={}
    )

    async def ready(self: Outside) -> SimpleNamespace:
        return SimpleNamespace(problems={}, tools=[sales])

    monkeypatch.setattr(Outside, "wanted", lambda self: {"office": "on"})
    monkeypatch.setattr(Outside, "ready", ready)
    chat = Chat("Hello.")
    with opened(tmp_path, chat, None) as client:
        App(client).say("Hello")
    assert {"propose_run", "propose_product", "office__sales"} <= set(chat.offered)
    assert len(chat.offered) == len(set(chat.offered))


def test_the_wording_can_be_changed_before_it_is_sent(tmp_path: Path, chat: Chat) -> None:
    builder = Scripted(*answers())
    with opened(tmp_path, chat, builder) as client:
        app = App(client)
        [proposal] = of(app.say("Make a product"), "proposal")
        changes = [{"label": "What you asked for", "path": "brief", "after": "Whole life"}]
        [again] = of(app.decide(proposal, "edit", changes=changes), "proposal")
        assert again["changes"][0]["after"] == "Whole life"
        app.decide(again, "approve")
        assert "Whole life" in str(builder.asked[0]) and BRIEF not in str(builder.asked[0])


def test_questions_are_asked_and_answered_in_the_chat(tmp_path: Path) -> None:
    question = {"question": "Level premium?", "why": "It moves the reserve.", "usual": "Yes."}
    builder = Scripted(spec(questions=[question]), *answers())
    chat = Chat(("propose_product", {"brief": BRIEF}))
    with opened(tmp_path, chat, builder) as client:
        app = App(client)
        asked = app.decide(of(app.say("Make it"), "proposal")[0], "approve")
        assert "1. Level premium? It moves the reserve. Usual: Yes." in said(asked)
        [build] = client.get("/api/assistant/builds").json()["builds"]
        shown = client.get(f"/api/assistant/builds/{build['build_id']}").json()
        assert "Level premium?" in shown["report_md"]
        chat.turns.append(("propose_product", {"brief": "Level.", "build": build["build_id"]}))
        [proposal] = of(app.say("Yes, level"), "proposal")
        assert build["build_id"] in chat.heard[-1]
        assert of(app.decide(proposal, "approve"), "build")[-1]["stage"] == "ready"


def test_without_a_model_the_app_says_what_to_do(tmp_path: Path) -> None:
    with opened(tmp_path, Chat(), None, chosen=False) as client:
        builder = client.get("/api/assistant/status").json()["builder"]
        assert builder["available"] is False
        assert "Choose one on the AI page" in builder["reason"]
        assert "avk extend new" in builder["reason"]
        answer = client.post("/api/assistant/builds", json={"brief": BRIEF})
        assert answer.status_code == 409 and "No AI model" in answer.json()["detail"]
        [place] = of(App(client).say("Build a new product"), "open")
        assert place["screen"] == "builds"


def test_the_builder_is_behind_the_same_key(tmp_path: Path) -> None:
    site = create_site(tmp_path / "home", FastAPI(), access_key="k")
    client = TestClient(site, base_url="http://127.0.0.1")
    assert client.get("/api/assistant/builds").status_code == 401
    assert client.post("/api/assistant/builds", json={"brief": BRIEF}).status_code == 401


def test_the_chosen_provider_answers_the_builder(tmp_path: Path) -> None:
    held = providers(tmp_path, chosen=True).connection()
    chat = Chat(("answer", spec().model_dump()), json.dumps(spec().model_dump()), "No idea")
    model = builder_model(held, lambda _: chat)
    assert isinstance(model, ConnectedModel)
    messages = [
        {"role": "user", "content": "brief"},
        {"role": "assistant", "content": "{}"},
        {"role": "user", "content": "again"},
    ]
    assert model.ask("system", messages, Spec, 1.0).answer == spec()
    assert model.ask("system", messages, Spec, 1.0).answer == spec()
    with pytest.raises(ModelError, match="agreed form") as caught:
        model.ask("system", messages, Spec, 1.0)
    assert caught.value.again and chat.offered == ["answer"]


def test_an_anthropic_key_is_used_with_the_schema_enforced(tmp_path: Path) -> None:
    held = providers(tmp_path, chosen=False)
    held.save("anthropic", "claude-opus-5-6", None, "a-test-value")
    model = builder_model(held.connection())
    assert isinstance(model, AnthropicModel) and model.model == "claude-opus-5-6"
    assert str(model._client.base_url).rstrip("/") == "https://api.anthropic.com"


def test_a_new_product_brings_a_book_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = engine.new_package(tmp_path, "my-term", "TERM", policies=6)
    monkeypatch.setattr(engine, "require_proof", lambda _: {"changed": [{"name": "X"}]})
    book = engine.write_book(folder, tmp_path / "books")
    settings = json.loads((book / "valuation.json").read_text())
    assert settings["Products_to_run"] == ["MY_TERM"]
    assert [p.name for p in sorted(book.glob("*.json"))] == [
        "valuation.json",
        "valuation_term.json",
    ]
    usual = json.loads((book / "valuation_term.json").read_text())
    assert usual["Products_to_run"] == ["TERM"] and usual["Inputs"] == settings["Inputs"]
    assert engine.write_book(folder, tmp_path / "books") == book
    (book / "policies.csv").write_text("changed by the person")
    assert engine.write_book(folder, tmp_path / "books").name == "my-term-2"
    assert SOURCE.startswith("src/")


def test_the_chat_lists_the_columns_that_a_product_needs(tmp_path: Path) -> None:
    waiting = engine.PolicyColumn("Waiting Months", "months", "Months without cover.", default=0)
    folder = engine.new_package(tmp_path, "waiting-term", "TERM", columns=[waiting])
    engine.enable(engine.read_package(folder))
    ask = ("policy_columns", {"product": "waiting term"})
    with opened(tmp_path, Chat(ask, "Those are the columns."), None) as client:
        events = App(client).say("Which columns does my waiting term product need?")
    (table,) = [c["data"] for c in of(events, "card") if "policy columns" in c["title"]]
    rows = {row["column"]: row for row in table["rows"]}
    assert rows["Waiting Months"] == {
        "column": "Waiting Months",
        "needed": "No",
        "meaning": "Months without cover.",
        "allowed": "Months. It holds a whole number of 0 or more. Where it is missing, 0 is used.",
        "added": "Added by this product",
    }
    assert (rows["Sum Assured"]["needed"], rows["Sum Assured"]["allowed"]) == ("Yes", "Money")
    assert not rows["Sum Assured"]["added"]
