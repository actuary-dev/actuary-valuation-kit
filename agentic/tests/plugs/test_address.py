"""The two wire formats, against scripted services. Nothing leaves the machine."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Sequence
from dataclasses import replace
from typing import Any

import httpx
import pytest

from avk_agents.plugs import address
from avk_agents.plugs.address import AddressModel
from avk_agents.plugs.plug import supplied
from avk_agents.plugs.talk import Call, Connection, ModelError, Need, Reply, Tool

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


def connection(
    name: str, transport: httpx.MockTransport | None = None, model: str = "m", **changes: Any
) -> Connection:
    held = supplied()[name]
    held = replace(held, address=held.address or "https://host.example.com/v1")
    return Connection(held, model, key=SECRET, transport=transport, **changes)


def ask(model: AddressModel, history: Sequence[dict[str, Any]] = ASKED) -> tuple[list[str], Reply]:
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
    model = AddressModel(connection("anthropic", transport, model="claude-opus-5-6"))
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
    _, _, again = address._anthropic(
        model.connection, Need(), "Be short.", history, TOOLS, reply.by
    )
    assert again["messages"][1]["content"] == reply.raw  # unchanged, thinking included
    assert again["messages"][2]["content"][0]["tool_use_id"] == "toolu_1"
    # Another model gets the neutral record: no thinking, and names any service accepts.
    _, _, other = address._openai(
        connection("mistral"), Need(), "Be short.", history, TOOLS, "other"
    )
    call = other["messages"][2]["tool_calls"][0]
    assert len(call["id"]) == 9 and other["messages"][3]["tool_call_id"] == call["id"]


def test_a_call_that_was_cut_off_is_not_run() -> None:
    cut = ANTHROPIC.replace(b'"stop_reason": "tool_use"', b'"stop_reason": "max_tokens"')
    transport, _ = service(httpx.Response(200, content=cut))
    _, reply = ask(AddressModel(connection("anthropic", transport)))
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
    text, reply = ask(AddressModel(connection("gemini", transport)))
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
    model = AddressModel(connection("ollama", transport))
    text, reply = ask(model)
    assert "".join(text).strip() == "Let me look."
    assert [(c.name, c.arguments) for c in reply.calls] == [("list_runs", {"limit": 1})]
    assert not model.tools and "tools" not in json.loads(seen[1].content)


def test_an_answer_in_words_keeps_its_braces() -> None:
    answer = sse(chunk("stop", content="The set {a, b} is small."))
    transport, _ = service(httpx.Response(200, content=answer))
    text, reply = ask(AddressModel(connection("ollama", transport, tools=False)))
    assert "".join(text) == reply.text == "The set {a, b} is small."
    assert not reply.calls


@pytest.mark.parametrize(
    ("status", "words"), [(401, "key"), (402, "credit"), (404, "no model"), (418, "error 418")]
)
def test_a_refusal_says_what_to_do_and_never_shows_the_key(status: int, words: str) -> None:
    body = {"error": {"message": f"Bad thing with {SECRET} and sk-live-abcdefgh12345"}}
    transport, _ = service(httpx.Response(status, json=body))
    with pytest.raises(ModelError) as caught:
        ask(AddressModel(connection("openai", transport)))
    said = f"{caught.value.message} {caught.value.action}"
    assert words in said and "sk-" not in said


def test_a_busy_service_is_asked_again() -> None:
    transport, seen = service(
        httpx.Response(429, headers={"retry-after": "0"}),
        httpx.Response(200, content=sse(chunk("stop", content="Yes."))),
    )
    assert ask(AddressModel(connection("groq", transport)))[1].text == "Yes."
    assert len(seen) == 2


def test_the_cost_is_told_where_a_price_is_known() -> None:
    used = {"input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000, "output_tokens": 0}
    start = {"type": "message_start", "message": {"model": "claude-opus-5-5", "usage": used}}
    end = {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}
    answer = sse(start, end | {"usage": {"output_tokens": 100_000}})
    transport, _ = service(httpx.Response(200, content=answer))
    _, reply = ask(AddressModel(connection("anthropic", transport)))
    assert reply.cost == pytest.approx(4.0 + 0.2 + 2.0)

    count = {"choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5}}
    answers = [httpx.Response(200, content=sse(chunk("stop", content="Yes."), count))] * 2
    transport, seen = service(*answers)
    held = connection("mistral", transport)
    assert ask(AddressModel(held))[1].cost is None  # nobody told a price, so nobody guesses
    priced = replace(held, plug=replace(held.plug, price=(1e5, 2e5)))
    assert ask(AddressModel(priced, Need(longest=9_000, dollars=3.0)))[1].cost == pytest.approx(2.0)
    assert json.loads(seen[1].content)["max_tokens"] == 9_000  # what the money allows
    assert "stream_options" not in json.loads(seen[0].content)
    assert json.loads(seen[1].content)["stream_options"] == {"include_usage": True}


def test_a_login_is_sent_as_a_token_and_not_as_a_key() -> None:
    transport, seen = service(httpx.Response(200, content=ANTHROPIC))
    held = connection("anthropic", transport, "claude-opus-5-6")
    ask(AddressModel(replace(held, key=None, login=lambda: "a-token")))
    sent = seen[0].headers
    assert sent["authorization"] == "Bearer a-token" and "x-api-key" not in sent
    assert sent["anthropic-beta"].startswith("oauth-") and "fallback" in sent["anthropic-beta"]
