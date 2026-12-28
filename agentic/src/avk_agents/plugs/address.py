"""A service at an address, in one of two wire formats: Anthropic's Messages and OpenAI's Chat
Completions. Between them they cover every service that AVK supplies."""

from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import re
import ssl
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from typing import Any

import httpx

from avk_agents.plugs.plug import Plug, origin, supplied
from avk_agents.plugs.talk import (
    Call,
    Clock,
    Connection,
    Model,
    ModelError,
    Need,
    Record,
    Reply,
    Tool,
    cleaned,
    in_words,
    read_arguments,
    short,
)

TRIES = 3
SOON = 90.0  # seconds: a longer wait means that an allowance is used up
FALLBACK_MODELS = ("claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6")
DONE = {"finished": True}  # the end mark of the chat format, passed on as an event
NO_TOOLS = re.compile(r"tool|function", re.IGNORECASE)
# What a Claude model counts at when the list has no price for it, so that no limit is passed
# unseen: the highest price Anthropic published for a model on sale in December 2026.
DEAREST = (10.0, 50.0, 1.0)
Events = AsyncIterator[dict[str, Any]]
Priced = Callable[[str, float, float, float], float | None]


@functools.cache
def _authorities() -> ssl.SSLContext:
    return httpx.create_ssl_context()


async def trust(url: str) -> ssl.SSLContext:
    """What a connection to `url` trusts. Reading the list of authorities is slow, so it is read
    once, off the event loop, and never for a plain address on this computer."""
    if url.startswith("http://"):
        return ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # trusts nobody, should it be redirected
    return await asyncio.to_thread(_authorities)


def headers(plug: Plug, key: str | None) -> dict[str, str]:
    if plug.format == "anthropic":
        return {"anthropic-version": "2026-10-21", **({"x-api-key": key} if key else {})}
    if plug.uses == "azure" and key:
        return {"api-key": key}
    return {"Authorization": f"Bearer {key}"} if key else {}


def is_anthropic(plug: Plug) -> bool:
    """Whether this is Anthropic's own service: others take its format but not every setting."""
    return origin(plug.address) == origin(supplied()["anthropic"].address)


enforces = is_anthropic  # only there is an answer held to a schema by the service


def price_of(held: Connection, model: str) -> tuple[float, ...]:
    """US dollars for a million tokens in, out and from the cache; empty when nobody told."""
    if held.plug.price:
        return held.plug.price
    listed = {item.id: item.price for item in held.plug.models}
    if model in listed or not is_anthropic(held.plug):
        return listed.get(model, ())
    return DEAREST


def cost_of(held: Connection, model: str, fresh: float, cached: float, out: float) -> float | None:
    price = price_of(held, model or held.model)
    if not price:
        return None
    first, last, kept = (*price, price[0])[:3]
    return float(fresh * first + cached * kept + out * last) / 1e6


class AddressModel(Model):
    """A model behind one of the two wire formats."""

    async def _ask(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        held, address = self.connection, self.connection.plug.address
        seen = json.dumps([system, [[t.name, t.description, t.schema] for t in tools]])
        mark = hashlib.sha256(seen.encode()).hexdigest()[:12]
        by = f"{address} {held.model} {mark}"
        anthropic = held.plug.format == "anthropic"
        make, read = (_anthropic, _read_anthropic) if anthropic else (_openai, _read_openai)
        path, extra, body = make(held, self.need, system, history, tools, by)
        async with httpx.AsyncClient(
            transport=held.transport,
            timeout=httpx.Timeout(self._patience(), connect=10.0),
            verify=await trust(address),
        ) as client:
            events = self._events(client, path, extra, body, bool(tools))
            async for piece in read(events, functools.partial(cost_of, held)):
                if isinstance(piece, Reply):
                    piece.by = by
                yield piece

    async def _events(
        self, client: httpx.AsyncClient, path: str, extra: dict[str, str], body: Any, tools: bool
    ) -> AsyncIterator[dict[str, Any]]:
        """The JSON events of the answer. A busy service is asked again before any arrived."""
        held, clock = self.connection, Clock(self.connection)
        sent = headers(held.plug, held.key) | extra
        if held.login is not None:
            token = await asyncio.to_thread(held.login)
            flags = filter(None, ["oauth-2025-04-20", extra.get("anthropic-beta")])
            sent |= {"Authorization": f"Bearer {token}", "anthropic-beta": ",".join(flags)}
        for attempt in range(1, TRIES + 1):
            try:
                async with client.stream(
                    "POST", f"{held.plug.address}/{path}", headers=sent, json=body
                ) as response:
                    if response.status_code in (429, 500, 502, 503, 504, 529) and attempt < TRIES:
                        wait = _seconds(response.headers.get("retry-after"), 2.0 * attempt)
                        if wait <= 20:
                            await asyncio.sleep(wait)
                            continue
                    if response.status_code >= 400:
                        await response.aread()
                        raise self._refused(response, tools)
                    async for line in response.aiter_lines():
                        clock.left()
                        data = line[5:].strip() if line.startswith("data:") else ""
                        if data == "[DONE]":
                            yield DONE
                        elif data:
                            event = json.loads(data)
                            if isinstance(event, dict):
                                self._stopped(event)
                                yield event
                    return
            except (httpx.ConnectError, httpx.ConnectTimeout) as error:
                where = held.plug.name
                action = f"Start {where}, then press Ask again."
                if not held.local:
                    action = "Check your internet connection, then press Ask again."
                raise ModelError(f"{where} is not answering.", action) from error
            except httpx.ReadTimeout as error:
                raise ModelError(
                    f"{held.plug.name} sent nothing for {in_words(self._patience())}.",
                    "Choose a faster model in AI settings.",
                ) from error
            except (httpx.HTTPError, ValueError) as error:
                raise ModelError(f"The answer from {held.plug.name} broke off.", "retry") from error

    def _patience(self) -> float:
        """How long the line may be silent. A model on this computer first has to be loaded."""
        return 300.0 if self.connection.local else 120.0

    def _stopped(self, event: Mapping[str, Any]) -> None:
        """An error that arrives inside the stream."""
        found = event.get("error")
        if found:
            text = found.get("message", "") if isinstance(found, dict) else str(found)
            raise ModelError(
                f"{self.connection.plug.name} stopped: {cleaned(text, self.connection.key)}",
                "retry",
            )

    def _refused(self, response: httpx.Response, tools: bool) -> ModelError:
        try:
            body = response.json()
            body = body[0] if isinstance(body, list) and body else body
            found = body.get("error", body)
            said = found.get("message", "") if isinstance(found, dict) else str(found)
        except (ValueError, AttributeError):
            said = ""
        said, status = cleaned(said, self.connection.key), response.status_code
        label, model = self.connection.plug.name, self.connection.model
        if tools and status in (400, 404, 422, 501) and NO_TOOLS.search(said):
            return ModelError(
                f"{model} cannot use tools.", "Choose another in AI settings.", no_tools=True
            )
        if status in (401, 403):
            return ModelError(f"{label} did not accept the key.", "Check it in AI settings.")
        if status == 402:
            return ModelError(
                f"{label} says there is no credit left.", "Choose a free model in AI settings."
            )
        if status == 404:
            return ModelError(f"{label} has no model {model}.", "Choose one in AI settings.")
        if status == 429:
            wait = _seconds(response.headers.get("retry-after"), 0.0)
            when = f"Ask again in {in_words(wait)}" if wait > SOON else "Ask again in a minute"
            what = "has no free requests left for now" if wait > SOON else "is busy with requests"
            return ModelError(f"{label} {what}. {when}.", "Or choose another in AI settings.")
        tail = f": {said}" if said else ""
        return ModelError(f"{label} answered with error {status}{tail}.", "retry")


def _seconds(text: str | None, default: float) -> float:
    try:
        return max(0.0, float(text)) if text else default
    except ValueError:
        return default


# Anthropic Messages -----------------------------------------------------------------------


def _anthropic(
    held: Connection,
    need: Need,
    system: str,
    history: Sequence[Record],
    tools: Sequence[Tool],
    by: str,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    messages: list[dict[str, Any]] = []
    for item in history:
        if item["role"] == "user":
            messages.append({"role": "user", "content": item["text"]})
        elif item["role"] == "assistant":
            if item["by"] == by:
                content = item["raw"]
            else:
                content = [{"type": "text", "text": item["text"]}] if item["text"] else []
                content += [
                    {
                        "type": "tool_use",
                        "id": short(c["id"]),
                        "name": c["name"],
                        "input": c["arguments"] or {},
                    }
                    for c in item["calls"]
                ]
            if content:
                messages.append({"role": "assistant", "content": content})
        else:
            native = _native(history, item, by)
            messages.append(
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": r["id"] if native else short(r["id"]),
                            "content": r["content"],
                            "is_error": r["error"],
                        }
                        for r in item["results"]
                    ],
                }
            )
    body: dict[str, Any] = {
        "model": held.model,
        "max_tokens": need.longest,
        "stream": True,
        "cache_control": {"type": "ephemeral"},
        "system": system,
        "messages": messages,
    }
    if tools:
        body["tools"] = [
            {"name": t.name, "description": t.description, "input_schema": t.schema} for t in tools
        ]
    extra = {}
    if need.schema is not None and enforces(held.plug):
        body["output_config"] = {
            "effort": "high",
            "format": {"type": "json_schema", "schema": need.schema},
        }
    if held.model in FALLBACK_MODELS and is_anthropic(held.plug):
        # A declined request is answered by the model Anthropic recommends for it.
        body["fallbacks"] = "default"
        extra["anthropic-beta"] = "server-side-fallback-2026-07-01"
    return "messages", extra, body


async def _read_anthropic(events: Events, priced: Priced) -> AsyncIterator[str | Reply]:
    blocks: dict[int, dict[str, Any]] = {}
    inputs: dict[int, str] = {}
    stop, model = None, ""
    used: dict[str, Any] = {}
    async for event in events:
        kind = event.get("type")
        told = event.get("message") or {} if kind == "message_start" else event
        used |= {k: v for k, v in (told.get("usage") or {}).items() if v is not None}
        model = told.get("model") or model
        if kind == "content_block_start":
            blocks[event["index"]] = dict(event["content_block"])
        elif kind == "content_block_delta":
            block, delta = blocks[event["index"]], event["delta"]
            if delta["type"] == "text_delta":
                block["text"] = block.get("text", "") + delta["text"]
                yield delta["text"]
            elif delta["type"] == "input_json_delta":
                inputs[event["index"]] = inputs.get(event["index"], "") + delta["partial_json"]
            elif delta["type"] == "thinking_delta":
                block["thinking"] = block.get("thinking", "") + delta["thinking"]
            elif delta["type"] == "signature_delta":
                block["signature"] = delta["signature"]
        elif kind == "message_delta":
            stop = event["delta"].get("stop_reason") or stop
    cached, written = (used.get(f"cache_{k}_input_tokens", 0) for k in ("read", "creation"))
    fresh = used.get("input_tokens", 0) + 1.25 * written
    cost = priced(model, fresh, cached, used.get("output_tokens", 0)) if used else None
    if stop == "refusal":
        told = "The model declined to answer this."
        raise ModelError(told, "Word it differently.", cost=cost or 0.0)
    if stop is None:
        raise ModelError("The answer broke off.", "retry")
    reply = Reply(cut=stop in ("max_tokens", "model_context_window_exceeded"), cost=cost)
    for index, block in sorted(blocks.items()):
        if block["type"] == "tool_use":
            given = read_arguments(inputs.get(index, "")) if index in inputs else block.get("input")
            block["input"] = given or {}
            # A call that was cut off can parse as a shorter one, so it is never run.
            usable = given if stop == "tool_use" else None
            reply.calls.append(Call(block["id"], block["name"], usable))
        elif block["type"] == "text":
            reply.text += block.get("text", "")
    # The service refuses an empty text block in a later request.
    reply.raw = [b for _, b in sorted(blocks.items()) if b["type"] != "text" or b.get("text")]
    yield reply


# OpenAI Chat Completions ------------------------------------------------------------------


def _native(history: Sequence[Record], results: Record, by: str) -> bool:
    """Whether the reply these results answer goes back in the provider's own form."""
    place = next(i for i, item in enumerate(history) if item is results)
    before = next(item for item in reversed(history[:place]) if item["role"] == "assistant")
    return bool(before["by"] == by)


def _openai(
    held: Connection,
    need: Need,
    system: str,
    history: Sequence[Record],
    tools: Sequence[Tool],
    by: str,
) -> tuple[str, dict[str, str], dict[str, Any]]:
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for item in history:
        if item["role"] == "user":
            messages.append({"role": "user", "content": item["text"]})
        elif item["role"] == "assistant":
            if item["by"] == by:
                messages.append(item["raw"])
                continue
            message: dict[str, Any] = {"role": "assistant", "content": item["text"] or None}
            if item["calls"]:
                message["tool_calls"] = [
                    {
                        "id": short(c["id"]),
                        "type": "function",
                        "function": {
                            "name": c["name"],
                            "arguments": json.dumps(c["arguments"] or {}),
                        },
                    }
                    for c in item["calls"]
                ]
            if item["text"] or item["calls"]:
                messages.append(message)
        else:
            native = _native(history, item, by)
            messages += [
                {
                    "role": "tool",
                    "tool_call_id": r["id"] if native else short(r["id"]),
                    "content": r["content"],
                }
                for r in item["results"]
            ]
    body: dict[str, Any] = {"model": held.model, "messages": messages, "stream": True}
    if held.local:
        body["temperature"] = 0
    if price_of(held, held.model):  # else the count is of no use, and not every service knows it
        body["stream_options"] = {"include_usage": True}
        own = held.plug.uses in ("openai", "azure")
        body["max_completion_tokens" if own else "max_tokens"] = need.longest
    if tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.schema,
                },
            }
            for t in tools
        ]
    return "chat/completions", {}, body


async def _read_openai(events: Events, priced: Priced) -> AsyncIterator[str | Reply]:
    text, thought = "", ""
    details: list[Any] = []
    calls: list[dict[str, Any]] = []
    places: dict[Any, dict[str, Any]] = {}
    finish = None
    visible = _Visible()
    ended, cost = False, None
    async for event in events:
        ended = ended or event is DONE
        if used := event.get("usage"):
            asked, out = used.get("prompt_tokens") or 0, used.get("completion_tokens") or 0
            cached = (used.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
            said = used.get("cost")  # some services say what it cost
            cost = float(said) if said else priced("", asked - cached, cached, out)
        for choice in (event.get("choices") or [])[:1]:
            delta = choice.get("delta") or {}
            finish = choice.get("finish_reason") or finish
            if delta.get("content"):
                piece = visible.feed(str(delta["content"]))
                text += piece
                if piece:
                    yield piece
            thought += delta.get("reasoning_content") or ""
            details += delta.get("reasoning_details") or []
            for part in delta.get("tool_calls") or []:
                index = part.get("index")
                # A service that gives no index starts each call with a new id.
                key = index if index is not None else part.get("id") or len(calls) - 1
                if key not in places:
                    places[key] = {
                        "id": "",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    }
                    calls.append(places[key])
                call, said = places[key], part.get("function") or {}
                call["id"] = call["id"] or part.get("id") or ""
                call["function"]["name"] = call["function"]["name"] or said.get("name") or ""
                given = said.get("arguments")
                call["function"]["arguments"] += (
                    given if isinstance(given, str) else json.dumps(given) if given else ""
                )
                for extra in part.keys() - {"index", "id", "type", "function"}:
                    call[extra] = part[extra]  # for example a thought signature
    rest = visible.end()
    if rest:
        text += rest
        yield rest
    if finish is None and not text and not calls:
        raise ModelError("The answer was empty.", "retry")
    if finish is None and not ended:  # the line closed in the middle, without saying so
        raise ModelError("The answer broke off.", "retry")
    for number, call in enumerate(calls):
        call["id"] = call["id"] or f"call{number}"
        call["function"]["arguments"] = call["function"]["arguments"] or "{}"
    raw: dict[str, Any] = {"role": "assistant", "content": text or None}
    if calls:
        raw["tool_calls"] = calls
    if thought:
        raw["reasoning_content"] = thought
    if details:
        raw["reasoning_details"] = details
    usable = finish != "length"
    yield Reply(
        text,
        [
            Call(
                c["id"],
                c["function"]["name"],
                read_arguments(c["function"]["arguments"]) if usable else None,
            )
            for c in calls
        ],
        raw,
        cut=finish == "length",
        cost=cost,
    )


class _Visible:
    """Leaves out the reasoning that some local models write between think tags."""

    def __init__(self) -> None:
        self.held, self.inside = "", False

    def feed(self, piece: str) -> str:
        self.held += piece
        out = ""
        while True:
            tag = "</think>" if self.inside else "<think>"
            before, found, after = self.held.partition(tag)
            if not found:
                break
            out += "" if self.inside else before
            self.held, self.inside = after, not self.inside
        # Keep back what could be the start of a tag.
        keep = next((n for n in range(len(tag) - 1, 0, -1) if self.held.endswith(tag[:n])), 0)
        ready, self.held = self.held[: len(self.held) - keep], self.held[len(self.held) - keep :]
        return out + ("" if self.inside else ready)

    def end(self) -> str:
        return "" if self.inside else self.held
