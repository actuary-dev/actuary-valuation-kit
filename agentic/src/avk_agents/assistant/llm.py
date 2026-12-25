"""One small adapter to any chat model: text as it is written, then the tools it asks for.

Two wire formats cover every provider: Anthropic's Messages and OpenAI's Chat Completions. A
model without tool calls is told in words how to ask for one, and its JSON is read back.

The conversation is kept in neutral records, append-only. A reply also keeps the provider's own
blocks (`raw`), which go back unchanged while the same model answers: thinking blocks and
thought signatures are only valid where they were made.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from avk_agents.assistant.providers import Connection, headers, trust

MAX_TOKENS = 16_000
TRIES = 3
SOON = 90.0  # seconds: a longer wait means that an allowance is used up
FALLBACK_MODELS = ("claude-opus-5-6", "claude-opus-5-5", "claude-sonnet-5-6")
DONE = {"finished": True}  # the end mark of the chat format, passed on as an event
NO_TOOLS = re.compile(r"tool|function", re.IGNORECASE)
Record = dict[str, Any]


class ModelError(Exception):
    """The model did not answer: what happened, and what the person can do."""

    def __init__(self, message: str, action: str, *, no_tools: bool = False) -> None:
        super().__init__(message)
        self.message, self.action, self.no_tools = message, action, no_tools


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass(frozen=True)
class Call:
    id: str
    name: str
    arguments: dict[str, Any] | None  # None when the model's JSON could not be read


@dataclass
class Reply:
    text: str = ""
    calls: list[Call] = field(default_factory=list)
    raw: Any = None
    by: str = ""
    cut: bool = False  # the service stopped it at its length limit

    def record(self) -> Record:
        calls = [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in self.calls]
        return {
            "role": "assistant",
            "text": self.text,
            "calls": calls,
            "raw": self.raw,
            "by": self.by,
        }


class ChatModel(Protocol):
    """What the loop needs. Tests script one."""

    def stream(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        """Pieces of text, and last the whole reply."""
        ...


class HttpModel:
    """A model behind one of the two wire formats."""

    def __init__(
        self, connection: Connection, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.connection = connection
        self.transport = transport
        self.tools = connection.tools

    async def stream(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        if self.tools or not tools:
            try:
                async for piece in self._ask(system, history, tools):
                    yield piece
                return
            except ModelError as error:
                if not error.no_tools:
                    raise
                self.tools = False
        async for piece in _worded(self._ask, system, history, tools):
            yield piece

    async def _ask(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        seen = json.dumps([system, [[t.name, t.description, t.schema] for t in tools]])
        mark = hashlib.sha256(seen.encode()).hexdigest()[:12]
        by = f"{self.connection.base_url} {self.connection.model} {mark}"
        anthropic = self.connection.provider.kind == "anthropic"
        make, read = (_anthropic, _read_anthropic) if anthropic else (_openai, _read_openai)
        path, extra, body = make(self.connection, system, history, tools, by)
        async with httpx.AsyncClient(
            transport=self.transport,
            timeout=httpx.Timeout(self._patience(), connect=10.0),
            verify=await trust(self.connection.base_url),
        ) as client:
            async for piece in read(self._events(client, path, extra, body, bool(tools))):
                if isinstance(piece, Reply):
                    piece.by = by
                yield piece

    async def _events(
        self, client: httpx.AsyncClient, path: str, extra: dict[str, str], body: Any, tools: bool
    ) -> AsyncIterator[dict[str, Any]]:
        """The JSON events of the answer. A busy service is asked again before any arrived."""
        held = self.connection
        sent = headers(held.provider, held.key) | extra
        for attempt in range(1, TRIES + 1):
            try:
                async with client.stream(
                    "POST", f"{held.base_url}/{path}", headers=sent, json=body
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
                where = held.provider.label
                action = f"Start {where}, then press Ask again."
                if not held.local:
                    action = "Check your internet connection, then press Ask again."
                raise ModelError(f"{where} is not answering.", action) from error
            except httpx.ReadTimeout as error:
                raise ModelError(
                    f"{held.provider.label} sent nothing for {_long(self._patience())}.",
                    "Choose a faster model in AI settings.",
                ) from error
            except (httpx.HTTPError, ValueError) as error:
                raise ModelError(
                    f"The answer from {held.provider.label} broke off.", "retry"
                ) from error

    def _patience(self) -> float:
        """How long the line may be silent. A model on this computer first has to be loaded."""
        return 300.0 if self.connection.local else 120.0

    def _stopped(self, event: Mapping[str, Any]) -> None:
        """An error that arrives inside the stream."""
        found = event.get("error")
        if found:
            text = found.get("message", "") if isinstance(found, dict) else str(found)
            raise ModelError(
                f"{self.connection.provider.label} stopped: {self._clean(text)}", "retry"
            )

    def _clean(self, text: object) -> str:
        """A provider's message without anything that looks like a key."""
        said = str(text)
        if self.connection.key:
            said = said.replace(self.connection.key, "[key]")
        said = re.sub(r"\b(?:sk|gsk|AIza|key)[-_A-Za-z0-9*]{8,}", "[key]", said)
        return " ".join(said.split())[:240].rstrip(".")

    def _refused(self, response: httpx.Response, tools: bool) -> ModelError:
        try:
            body = response.json()
            body = body[0] if isinstance(body, list) and body else body
            found = body.get("error", body)
            said = found.get("message", "") if isinstance(found, dict) else str(found)
        except (ValueError, AttributeError):
            said = ""
        said, status = self._clean(said), response.status_code
        label, model = self.connection.provider.label, self.connection.model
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
            when = f"Ask again in {_long(wait)}" if wait > SOON else "Ask again in a minute"
            what = "has no free requests left for now" if wait > SOON else "is busy with requests"
            return ModelError(f"{label} {what}. {when}.", "Or choose another in AI settings.")
        tail = f": {said}" if said else ""
        return ModelError(f"{label} answered with error {status}{tail}.", "retry")


def _long(seconds: float) -> str:
    """A time to wait, in words."""
    minutes = max(1, round(seconds / 60))
    if minutes >= 90:
        return f"about {round(minutes / 60)} hours"
    return "a minute" if minutes == 1 else f"{minutes} minutes"


def _seconds(text: str | None, default: float) -> float:
    try:
        return max(0.0, float(text)) if text else default
    except ValueError:
        return default


def _arguments(text: str) -> dict[str, Any] | None:
    try:
        found = json.loads(text) if text.strip() else {}
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


# Anthropic Messages -----------------------------------------------------------------------


def _anthropic(
    held: Connection, system: str, history: Sequence[Record], tools: Sequence[Tool], by: str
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
                        "id": _short(c["id"]),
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
                            "tool_use_id": r["id"] if native else _short(r["id"]),
                            "content": r["content"],
                            "is_error": r["error"],
                        }
                        for r in item["results"]
                    ],
                }
            )
    body: dict[str, Any] = {
        "model": held.model,
        "max_tokens": MAX_TOKENS,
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
    if held.model in FALLBACK_MODELS and held.base_url == held.provider.base_url:
        # A declined request is answered by the model Anthropic recommends for it.
        body["fallbacks"] = "default"
        extra["anthropic-beta"] = "server-side-fallback-2026-07-01"
    return "messages", extra, body


async def _read_anthropic(
    events: AsyncIterator[dict[str, Any]],
) -> AsyncIterator[str | Reply]:
    blocks: dict[int, dict[str, Any]] = {}
    inputs: dict[int, str] = {}
    stop = None
    async for event in events:
        kind = event.get("type")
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
    if stop == "refusal":
        raise ModelError("The model declined to answer this.", "Word it differently.")
    if stop is None:
        raise ModelError("The answer broke off.", "retry")
    reply = Reply(cut=stop in ("max_tokens", "model_context_window_exceeded"))
    for index, block in sorted(blocks.items()):
        if block["type"] == "tool_use":
            given = _arguments(inputs.get(index, "")) if index in inputs else block.get("input")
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


def _short(text: str) -> str:
    """A call's name in the narrowest form any service takes: nine letters and digits."""
    return hashlib.sha256(text.encode()).hexdigest()[:9]


def _native(history: Sequence[Record], results: Record, by: str) -> bool:
    """Whether the reply these results answer goes back in the provider's own form."""
    place = next(i for i, item in enumerate(history) if item is results)
    before = next(item for item in reversed(history[:place]) if item["role"] == "assistant")
    return bool(before["by"] == by)


def _openai(
    held: Connection, system: str, history: Sequence[Record], tools: Sequence[Tool], by: str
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
                        "id": _short(c["id"]),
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
                    "tool_call_id": r["id"] if native else _short(r["id"]),
                    "content": r["content"],
                }
                for r in item["results"]
            ]
    body: dict[str, Any] = {"model": held.model, "messages": messages, "stream": True}
    if held.local:
        body["temperature"] = 0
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


async def _read_openai(events: AsyncIterator[dict[str, Any]]) -> AsyncIterator[str | Reply]:
    text, thought = "", ""
    details: list[Any] = []
    calls: list[dict[str, Any]] = []
    places: dict[Any, dict[str, Any]] = {}
    finish = None
    visible = _Visible()
    ended = False
    async for event in events:
        ended = ended or event is DONE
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
                _arguments(c["function"]["arguments"]) if usable else None,
            )
            for c in calls
        ],
        raw,
        cut=finish == "length",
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


# Models without tool calls ----------------------------------------------------------------

ASK = """

You can use these tools. To use one, answer with one JSON object and nothing else:
{"tool": "<name>", "arguments": {...}}
You then get its result. When you need no tool, answer in plain words without JSON.

"""


async def _worded(
    ask: Any, system: str, history: Sequence[Record], tools: Sequence[Tool]
) -> AsyncIterator[str | Reply]:
    """The same conversation for a model that is told about tools in words."""
    listed = "\n".join(f"- {t.name}: {t.description} {json.dumps(t.schema)}" for t in tools)
    told: list[Record] = []
    for item in history:
        if item["role"] == "assistant":
            asked = [
                json.dumps({"tool": c["name"], "arguments": c["arguments"] or {}})
                for c in item["calls"]
            ]
            text = "\n".join(filter(None, [item["text"], *asked]))
            told.append({"role": "assistant", "text": text, "calls": [], "raw": None, "by": ""})
        elif item["role"] == "tools":
            text = "\n".join(f"Result of {r['name']}: {r['content']}" for r in item["results"])
            told.append({"role": "user", "text": text})
        else:
            told.append(item)
    text, shown = "", 0
    async for piece in ask(system + ASK + listed, told, ()):
        if isinstance(piece, Reply):
            continue
        text += piece
        # Text goes out up to where a tool request could begin.
        found = re.search(r"[{`]", text)
        ready = found.start() if found else len(text)
        if ready > shown:
            yield text[shown:ready]
            shown = ready
    call = _asked(text, {t.name for t in tools})
    if call is None and len(text) > shown:
        yield text[shown:]
        shown = len(text)
    yield Reply(text[:shown].strip() if call else text, [call] if call else [])


def _asked(text: str, names: set[str]) -> Call | None:
    decoder = json.JSONDecoder()
    for place in (m.start() for m in re.finditer(r"\{", text)):
        try:
            found, _ = decoder.raw_decode(text, place)
        except ValueError:
            continue
        if isinstance(found, dict) and found.get("tool") in names:
            given = found.get("arguments", {})
            return Call(
                f"call{_short(text)}", found["tool"], given if isinstance(given, dict) else None
            )
    return None


async def test_connection(model: ChatModel) -> str:
    """One short question. Returns what the model said."""
    asked = [{"role": "user", "text": "Answer with the single word: ready"}]
    said = ""
    async for piece in model.stream("Answer in one word.", asked, ()):
        said = piece.text if isinstance(piece, Reply) else said
    return said.strip()
