"""Answers of an agreed form, as a build asks for them, from every kind of plug."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from importlib.metadata import EntryPoint
from typing import Any

import httpx
import pytest

from avk_agents.builder.shapes import Code, Second, Spec
from avk_agents.plugs import ask as asking
from avk_agents.plugs.ask import Shaped, model_for
from avk_agents.plugs.plug import Plug
from avk_agents.plugs.talk import ChatModel, Connection, ModelError, Reply, whole

from ..builder.scripted import spec
from .test_address import block, chunk, connection, delta, service, sse

SAID = spec().model_dump_json()
TALK = [{"role": "user", "content": "brief"}]
USED = {"input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000}


def message(text: str, stop: str = "end_turn") -> httpx.Response:
    start = {"type": "message_start", "message": {"model": "claude-opus-5-6", "usage": USED}}
    end = {"type": "message_delta", "delta": {"stop_reason": stop}}
    return httpx.Response(
        200,
        content=sse(
            start,
            block(0, type="thinking", thinking="", signature="c2ln"),
            block(1, type="text", text=""),
            delta(1, "text_delta", text=text),
            end | {"usage": {"output_tokens": 100_000}},
        ),
    )


def anthropic(*answers: httpx.Response) -> tuple[Shaped, list[httpx.Request]]:
    transport, seen = service(*answers)
    return Shaped(connection("anthropic", transport, "claude-opus-5-6")), seen


def test_anthropic_holds_the_answer_to_the_form() -> None:
    model, seen = anthropic(message(SAID), message(SAID))
    reply = model.ask("system", TALK, Spec, 9.0)
    assert reply.answer == spec() and reply.cost == pytest.approx(4.0 + 0.2 + 2.0)
    body = json.loads(seen[0].content)
    assert body["output_config"]["format"]["schema"] == Spec.model_json_schema()
    assert body["max_tokens"] == 64_000 and "tools" not in body
    turns = [*TALK, {"role": "assistant", "content": reply.turn}, {"role": "user", "content": "x"}]
    with pytest.raises(ModelError, match="money limit"):
        model.ask("system", turns, Spec, 0.1)
    model.ask("system", turns, Spec, 0.5)
    again = json.loads(seen[1].content)
    assert again["messages"][1]["content"][0]["type"] == "thinking"  # its own blocks, unchanged
    assert 20_000 < again["max_tokens"] < 25_000  # what 50 cents buy


@pytest.mark.parametrize(
    ("given", "told", "again"),
    [
        (message("", "refusal"), "declined", False),
        (message("{", "max_tokens"), "before its answer was complete", True),
        (message("{}"), "agreed form", True),
    ],
)
def test_an_unusable_answer_is_told_with_its_cost(
    given: httpx.Response, told: str, again: bool
) -> None:
    model, _ = anthropic(given)
    with pytest.raises(ModelError, match=told) as caught:
        model.ask("system", TALK, Spec, 9.0)
    assert caught.value.again is again and caught.value.cost == model.spent > 0


def test_another_service_answers_through_a_tool() -> None:
    given = {"name": "answer", "arguments": SAID}
    calls = [{"index": 0, "id": "a", "function": given}]
    transport, seen = service(
        httpx.Response(200, content=sse(chunk("tool_calls", tool_calls=calls))),
        httpx.Response(200, content=sse(chunk("stop", content=f"```json\n{SAID}\n```"))),
    )
    model = Shaped(connection("groq", transport))
    reply = model.ask("system", TALK, Spec, 1.0)
    assert reply.answer == spec() and reply.cost == 0.0
    talk = [*TALK, {"role": "assistant", "content": reply.turn}, {"role": "user", "content": "x"}]
    assert model.ask("system", talk, Spec, 1.0).answer == spec()
    sent = json.loads(seen[1].content)
    assert [tool["function"]["name"] for tool in sent["tools"]] == ["answer"]
    assert [item["role"] for item in sent["messages"]] == ["system", "user", "assistant", "user"]


def test_a_model_without_tools_is_told_the_form_in_words() -> None:
    transport, seen = service(httpx.Response(200, content=sse(chunk("stop", content=SAID))))
    model = Shaped(connection("ollama", transport, tools=False))
    assert model.ask("system", TALK, Spec, 1.0).answer == spec()
    assert '"questions"' in json.loads(seen[0].content)["messages"][0]["content"]


@pytest.mark.parametrize("shape", [Spec, Code, Second])
def test_every_form_is_a_schema_the_service_accepts(shape: Any) -> None:
    def closed(node: Any) -> bool:
        if isinstance(node, list):
            return all(map(closed, node))
        if not isinstance(node, dict):
            return True
        whole = node.get("type") != "object" or (
            node["additionalProperties"] is False and set(node["required"]) == {*node["properties"]}
        )
        return whole and all(map(closed, node.values()))

    assert closed(shape.model_json_schema())


class Theirs:
    """A model of another package."""

    def __init__(self, connection: Connection, need: Any) -> None:
        self.said = f"{connection.model} for {need.job}"

    async def stream(self, system: str, history: Any, tools: Any) -> Any:
        yield Reply(self.said)


def test_another_package_can_offer_a_model(monkeypatch: pytest.MonkeyPatch) -> None:
    held = Connection(Plug("theirs", "Theirs", "python", entry="theirs"), "m")

    def said(model: ChatModel) -> str:
        import asyncio

        return asyncio.run(whole(model, "", [{"role": "user", "text": "?"}], ())).text

    with pytest.raises(ModelError, match="No installed package offers theirs"):
        said(model_for(held))
    entry = EntryPoint("theirs", f"{__name__}:Theirs", asking.ENTRIES)
    monkeypatch.setattr(asking, "entry_points", lambda group, name: [entry])
    assert said(model_for(held)) == "m for explain"
    assert replace(held, key="k").key == "k" and "'k'" not in repr(replace(held, key="k"))


class Silent:
    """An AI that never says anything."""

    async def stream(self, *_: Any) -> AsyncIterator[str | Reply]:
        await asyncio.sleep(60)
        yield Reply()


def test_a_question_ends_with_the_time_of_its_job() -> None:
    model = Shaped(connection("groq"), lambda *_: Silent())
    started = time.monotonic()
    with pytest.raises(ModelError, match="time of this job is over"):
        model.ask("system", TALK, Spec, 1.0, None, 0.1)
    assert time.monotonic() - started < 5


def test_an_answer_that_cannot_be_read_is_told_in_words() -> None:
    model, _ = anthropic(httpx.Response(200, content=sse(delta(3, "text_delta", text="x"))))
    with pytest.raises(ModelError, match="sent an answer that AVK cannot read"):
        model.ask("system", TALK, Spec, 9.0)
