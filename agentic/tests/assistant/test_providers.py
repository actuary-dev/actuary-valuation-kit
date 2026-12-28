"""Providers, keys and the model adapter, against scripted services. Nothing leaves the machine."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import httpx
import pytest

from avk_agents.assistant import llm
from avk_agents.assistant.llm import Call, HttpModel, ModelError, Reply, Tool
from avk_agents.assistant.providers import (
    BY_ID,
    Connection,
    FileKeys,
    ProviderError,
    Providers,
    checked_url,
)

SECRET = "sk-test-0123456789abcdef"
TOOLS = [Tool("list_runs", "List runs.", {"type": "object", "properties": {}})]
ASKED = [{"role": "user", "text": "Which runs are there?"}]


def sse(*events: dict[str, Any]) -> bytes:
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events).encode() + b"data: [DONE]\n\n"


def service(*answers: httpx.Response) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    waiting: list[httpx.Response] = list(answers)
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return waiting.pop(0)

    return httpx.MockTransport(answer), seen


def connection(provider: str, **changes: Any) -> Connection:
    held = BY_ID[provider]
    given = {"base_url": held.base_url or "https://host.example.com/v1", "model": "m"} | changes
    return Connection(held, key=SECRET, **given)


def ask(model: HttpModel, history: Sequence[dict[str, Any]] = ASKED) -> tuple[list[str], Reply]:
    async def run() -> list[str | Reply]:
        return [piece async for piece in model.stream("Be short.", history, TOOLS)]

    *text, reply = asyncio.run(run())
    assert isinstance(reply, Reply)
    return [str(piece) for piece in text], reply


def chunk(finish: str | None = None, **delta: Any) -> dict[str, Any]:
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def block(index: int, **content: Any) -> dict[str, Any]:
    return {"type": "content_block_start", "index": index, "content_block": content}


def delta(index: int, kind: str, **content: Any) -> dict[str, Any]:
    given = {"type": kind, **content}
    return {"type": "content_block_delta", "index": index, "delta": given}


ANTHROPIC = sse(
    {"type": "message_start", "message": {"id": "msg_1"}},
    block(0, type="thinking", thinking="", signature=""),
    delta(0, "signature_delta", signature="c2ln"),
    block(1, type="text", text=""),
    delta(1, "text_delta", text="Hi "),
    delta(1, "text_delta", text="there."),
    block(2, type="tool_use", id="toolu_1", name="list_runs", input={}),
    delta(2, "input_json_delta", partial_json='{"limit": '),
    delta(2, "input_json_delta", partial_json="2}"),
    {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {}},
    {"type": "message_stop"},
)


def test_anthropic_streams_text_and_calls_and_keeps_its_own_blocks() -> None:
    transport, seen = service(httpx.Response(200, content=ANTHROPIC))
    model = HttpModel(connection("anthropic", model="claude-opus-5-6"), transport)
    text, reply = ask(model)
    assert text == ["Hi ", "there."]
    assert reply.calls == [Call("toolu_1", "list_runs", {"limit": 2})]
    assert reply.raw[0] == {"type": "thinking", "thinking": "", "signature": "c2ln"}
    request, body = seen[0], json.loads(seen[0].content)
    assert request.headers["x-api-key"] == SECRET
    assert request.headers["anthropic-version"] == "2026-10-21"
    assert "temperature" not in body and body["fallbacks"] == "default"

    result = {"id": "toolu_1", "name": "list_runs", "content": "[]", "error": False}
    history = [*ASKED, reply.record(), {"role": "tools", "results": [result]}]
    _, _, again = llm._anthropic(model.connection, "Be short.", history, TOOLS, reply.by)
    assert again["messages"][1]["content"] == reply.raw  # unchanged, thinking included
    assert again["messages"][2]["content"][0]["tool_use_id"] == "toolu_1"
    # Another model gets the neutral record: no thinking, and names any service accepts.
    _, _, other = llm._openai(connection("mistral"), "Be short.", history, TOOLS, "other")
    call = other["messages"][2]["tool_calls"][0]
    assert len(call["id"]) == 9 and other["messages"][3]["tool_call_id"] == call["id"]


def test_a_call_that_was_cut_off_is_not_run() -> None:
    cut = ANTHROPIC.replace(b'"stop_reason": "tool_use"', b'"stop_reason": "max_tokens"')
    transport, _ = service(httpx.Response(200, content=cut))
    _, reply = ask(HttpModel(connection("anthropic"), transport))
    assert reply.calls[0].arguments is None


def test_chat_completions_joins_fragments_and_returns_extra_fields() -> None:
    def part(**given: Any) -> dict[str, Any]:
        return chunk(tool_calls=[{"index": 0, **given}])

    signature = {"google": {"thought_signature": "s"}}
    answer = sse(
        chunk(role="assistant", content="<thi"),
        chunk(content="nk>secret</think>Look"),
        chunk(content="ing."),
        part(
            id="abc",
            function={"name": "list_runs", "arguments": '{"li'},
            extra_content=signature,
        ),
        part(function={"arguments": 'mit": 3}'}),
        chunk("tool_calls"),
        {"choices": [], "usage": {"total_tokens": 9}},
    )
    transport, seen = service(httpx.Response(200, content=answer))
    text, reply = ask(HttpModel(connection("gemini"), transport))
    assert "".join(text) == reply.text == "Looking."
    assert reply.calls == [Call("abc", "list_runs", {"limit": 3})]
    assert reply.raw["tool_calls"][0]["extra_content"] == signature
    assert seen[0].headers["authorization"] == f"Bearer {SECRET}"
    assert str(seen[0].url).endswith("/v1beta/openai/chat/completions")


def test_a_model_without_tools_is_told_in_words() -> None:
    refused = httpx.Response(400, json={"error": {"message": "m does not support tools"}})
    asks = sse(
        chunk(content='Let me look.\n{"tool": "list_runs", '),
        chunk("stop", content='"arguments": {"limit": 1}}'),
    )
    transport, seen = service(refused, httpx.Response(200, content=asks))
    model = HttpModel(connection("ollama"), transport)
    text, reply = ask(model)
    assert "".join(text).strip() == "Let me look."
    assert [(c.name, c.arguments) for c in reply.calls] == [("list_runs", {"limit": 1})]
    assert not model.tools and "tools" not in json.loads(seen[1].content)


def test_an_answer_in_words_keeps_its_braces() -> None:
    answer = sse(chunk("stop", content="The set {a, b} is small."))
    transport, _ = service(httpx.Response(200, content=answer))
    text, reply = ask(HttpModel(connection("ollama", tools=False), transport))
    assert "".join(text) == reply.text == "The set {a, b} is small."
    assert not reply.calls


@pytest.mark.parametrize(
    ("status", "words"), [(401, "key"), (402, "credit"), (404, "no model"), (418, "error 418")]
)
def test_a_refusal_says_what_to_do_and_never_shows_the_key(status: int, words: str) -> None:
    body = {"error": {"message": f"Bad thing with {SECRET} and sk-live-abcdefgh12345"}}
    transport, _ = service(httpx.Response(status, json=body))
    with pytest.raises(ModelError) as caught:
        ask(HttpModel(connection("openai"), transport))
    said = f"{caught.value.message} {caught.value.action}"
    assert words in said and "sk-" not in said


def test_a_busy_service_is_asked_again() -> None:
    transport, seen = service(
        httpx.Response(429, headers={"retry-after": "0"}),
        httpx.Response(200, content=sse(chunk("stop", content="Yes."))),
    )
    assert ask(HttpModel(connection("groq"), transport))[1].text == "Yes."
    assert len(seen) == 2


# Settings and keys ------------------------------------------------------------------------


@pytest.fixture
def make(tmp_path: Path) -> Callable[..., Providers]:
    def providers(**given: Any) -> Providers:
        nobody = httpx.MockTransport(lambda r: httpx.Response(404))
        options: dict[str, Any] = {
            "keys": FileKeys(tmp_path / "k.json"),
            "environment": {},
            "transport": nobody,
        }
        return Providers(tmp_path, **(options | given))

    return providers


def test_a_choice_is_kept_and_its_key_is_not_in_the_settings(
    make: Callable[..., Providers], tmp_path: Path
) -> None:
    providers = make()
    assert providers.connection() is None
    with pytest.raises(ProviderError, match="Paste a key"):
        providers.save("groq", "openai/gpt-oss-120b")
    providers.save("groq", "openai/gpt-oss-120b", None, SECRET)
    held = make().connection()
    assert held is not None and held.key == SECRET and SECRET not in repr(held)
    assert SECRET not in (tmp_path / "providers.json").read_text(encoding="utf-8")
    assert SECRET not in json.dumps(asyncio.run(providers.listing()))
    providers.forget("groq")
    assert providers.connection() is None
    assert SECRET not in (tmp_path / "k.json").read_text(encoding="utf-8")


def test_a_key_does_not_follow_to_another_address(make: Callable[..., Providers]) -> None:
    providers = make(environment={"OPENAI_API_KEY": "from-the-environment"})
    providers.save("openai", "m", None, SECRET)
    with pytest.raises(ProviderError, match="Paste a key"):
        providers.save("openai", "m", "https://elsewhere.example.com/v1")
    providers.save("openai", "m", "https://elsewhere.example.com/v1", "another-key")
    held = providers.connection()
    assert held is not None and held.key == "another-key"


def test_a_key_of_an_earlier_version_goes_on_to_the_provider_only(
    make: Callable[..., Providers], tmp_path: Path
) -> None:
    providers = make()
    providers.save("openai", "m", None, SECRET)
    providers.keys = FileKeys(tmp_path / "old.json")
    providers.keys.set("openai", SECRET)  # as it was kept before: without an address
    held = providers.connection()
    assert held is not None and held.key == SECRET
    assert providers.keys.get("openai") is None and providers.missing_key() == ""

    settings = json.loads((tmp_path / "providers.json").read_text(encoding="utf-8"))
    settings["providers"]["openai"]["base_url"] = "https://gateway.example.com/v1"
    (tmp_path / "providers.json").write_text(json.dumps(settings), encoding="utf-8")
    providers.keys.set("openai", SECRET)
    assert providers.connection() is None
    assert "needs its key" in providers.missing_key()
    assert "gateway.example.com" in providers.missing_key()
    providers.save("openai", "m", None, SECRET)
    held = providers.connection()
    assert held is not None and held.key == SECRET and providers.missing_key() == ""


def test_an_address_without_a_key_does_not_get_the_one_of_an_earlier_version(
    make: Callable[..., Providers],
) -> None:
    providers = make()
    providers.save("custom", "m", "https://gateway.example.com/v1")
    assert providers.connection() is not None
    providers.keys.set("custom", SECRET)
    assert providers.connection() is None and "needs its key" in providers.missing_key()
    providers.save("custom", "m", None, SECRET)
    held = providers.connection()
    assert held is not None and held.key == SECRET


def test_the_list_says_whether_a_key_is_saved_for_the_address_in_use(
    make: Callable[..., Providers],
) -> None:
    providers = make()

    def saved() -> tuple[bool, bool]:
        rows = asyncio.run(providers.listing())
        assert SECRET not in json.dumps(rows)
        row = next(item for item in rows if item["id"] == "custom")
        return row["configured"], row["key_saved"]

    assert saved() == (False, False)
    providers.save("custom", "m", "https://gateway.example.com/v1", SECRET)
    assert saved() == (True, True)
    providers.save("custom", "m", "https://other.example.com/v1")
    assert saved() == (True, False)
    providers.save("custom", "m", None, SECRET)
    providers.forget("custom")
    assert saved() == (False, False)


def test_two_folders_of_settings_do_not_share_a_key(tmp_path: Path) -> None:
    keys = FileKeys(tmp_path / "k.json")
    one, two = (Providers(tmp_path / name, keys=keys, environment={}) for name in ("one", "two"))
    one.save("openai", "m", None, SECRET)
    with pytest.raises(ProviderError, match="Paste a key"):
        two.save("openai", "m")
    two.save("openai", "m", None, "another-key")
    two.forget("openai")
    held = one.connection()
    assert held is not None and held.key == SECRET


@pytest.mark.parametrize(
    ("address", "endpoint", "sent"),
    [
        ("https://mine.openai.azure.com/openai/v1", "", True),
        ("https://gateway.example.com/v1", "https://gateway.example.com/", True),
        ("https://gateway.example.com/v1", "", False),
        ("https://openai.azure.com.example.com/v1", "", False),
    ],
)
def test_the_azure_key_of_the_environment(
    address: str, endpoint: str, sent: bool, make: Callable[..., Providers]
) -> None:
    providers = make(
        environment={"AZURE_OPENAI_API_KEY": SECRET, "AZURE_OPENAI_ENDPOINT": endpoint}
    )
    if sent:
        providers.save("azure", "m", address)
        held = providers.connection()
        assert held is not None and held.key == SECRET
        return
    with pytest.raises(ProviderError, match="AZURE_OPENAI_ENDPOINT"):
        providers.save("azure", "m", address)
    assert providers.connection() is None


def test_addresses() -> None:
    assert checked_url("https://a.example.com/v1/chat/completions/") == "https://a.example.com/v1"
    assert checked_url("http://localhost:9000/v1") == "http://localhost:9000/v1"
    for bad in ("a.example.com", "http://a.example.com/v1", "https://u:p@a.example.com"):
        with pytest.raises(ProviderError):
            checked_url(bad)


def test_a_slow_program_does_not_hold_the_list(
    make: Callable[..., Providers], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("avk_agents.assistant.providers.LOOK_FOR", 0.02)
    ready = asyncio.Event()

    async def answer(request: httpx.Request) -> httpx.Response:
        if request.url.port != 11434:
            raise httpx.ConnectError("nothing there")
        await ready.wait()
        return httpx.Response(200, json={"models": [{"name": "a"}]})

    async def look() -> list[bool]:
        providers = make(transport=httpx.MockTransport(answer))
        first = await providers.listing()
        ready.set()
        await asyncio.sleep(0.01)
        second = await providers.listing()
        return [
            row["configured"] for rows in (first, second) for row in rows if row["id"] == "ollama"
        ]

    assert asyncio.run(look()) == [False, True]


def test_local_models_are_found_with_their_tools(make: Callable[..., Providers]) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.port == 11434 and request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "a"}, {"name": "b"}]})
        if request.url.path == "/api/show":
            able = json.loads(request.content)["model"] == "a"
            return httpx.Response(200, json={"capabilities": ["tools"] if able else ["vision"]})
        if request.url.port == 8080:  # some other program
            return httpx.Response(200, json={"data": [{"id": "x", "owned_by": "someone"}]})
        raise httpx.ConnectError("nothing there")

    rows = asyncio.run(make(transport=httpx.MockTransport(answer)).listing())
    found = {row["id"]: row for row in rows}
    assert [(m["id"], m["tools"]) for m in found["ollama"]["models"]] == [("a", True), ("b", False)]
    assert found["ollama"]["configured"] and not found["llamacpp"]["configured"]
    assert not found["lmstudio"]["configured"] and not found["anthropic"]["configured"]


def test_a_model_whose_requests_are_kept_says_so_and_is_not_the_default(tmp_path: Path) -> None:
    names = ["claude-fable-5-2", "claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6"]

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.host != "api.anthropic.com":
            raise httpx.ConnectError("off")
        return httpx.Response(200, json={"data": [{"id": name} for name in names]})

    held = Providers(
        tmp_path,
        keys=FileKeys(tmp_path / "k.json"),
        environment={},
        transport=httpx.MockTransport(answer),
    )
    held.save("anthropic", "claude-opus-5-5", None, "sk-invented")
    for _ in range(2):  # the built-in list and the one the service gives
        (shown,) = [p for p in asyncio.run(held.listing()) if p["id"] == "anthropic"]
        labels = {model["id"]: model["label"] for model in shown["models"]}
        assert shown["models"][0]["id"] == "claude-opus-5-5"
        assert "30 days" not in labels["claude-opus-5-5"]
        kept = [name for name in names[:2] if name in labels]
        assert kept and all("30 days" in labels[name] for name in kept)
