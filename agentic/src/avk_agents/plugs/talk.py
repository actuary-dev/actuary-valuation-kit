"""One conversation with any AI: text as it is written, then the tools it asks for.

The conversation is kept in neutral records, append-only. A reply also keeps the service's own
blocks (`raw`), which go back unchanged while the same model answers: thinking blocks and thought
signatures are only valid where they were made. A model without tool calls is told in words how to
ask for one, and its JSON is read back; so every kind of plug can do every job.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import httpx

from avk_agents.plugs.plug import Plug

MAX_TOKENS = 16_000
Record = dict[str, Any]


class ModelError(Exception):
    """The AI did not answer: what happened, and what the person can do. It holds no key. `cost` is
    what the attempt cost in US dollars."""

    def __init__(
        self, message: str, action: str = "", *, no_tools: bool = False, cost: float = 0.0
    ) -> None:
        super().__init__(message)
        self.message, self.action, self.no_tools, self.cost = message, action, no_tools, cost

    @property
    def told(self) -> str:
        """What happened and what to do, for a page without a button to try again."""
        return self.message if self.again or not self.action else f"{self.message} {self.action}"

    @property
    def again(self) -> bool:
        """Whether the same request may succeed."""
        return self.action == "retry"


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
    cost: float | None = None  # US dollars, or None when nobody says what it cost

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
    """What the chat needs. Tests script one, and an entry point may offer one."""

    def stream(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        """Pieces of text, and last the whole reply."""
        ...


@dataclass(frozen=True)
class Connection:
    """A plug with all it needs to be called. The key stays out of its printed form."""

    plug: Plug
    model: str
    tools: bool = True  # whether the model has tool calls of its own
    key: str | None = field(default=None, repr=False)
    login: Callable[[], str] | None = field(default=None, repr=False)  # gives a token, not a key
    journal: Path | None = None  # where each request is noted
    transport: httpx.AsyncBaseTransport | None = field(default=None, repr=False)  # for tests

    @property
    def local(self) -> bool:
        return self.plug.local


@dataclass(frozen=True)
class Need:
    """What one job asks of a model beyond the conversation."""

    job: str = "explain"
    longest: int = MAX_TOKENS  # tokens in one answer
    dollars: float | None = None  # what this answer may cost, where the plug can be told
    schema: dict[str, Any] | None = None  # the form of the answer, where the service enforces one
    fetch: bool = False  # npx may download the package that the person agreed to
    probe: bool = False  # a tool is not told to answer in words only: does it stay in its folder?


class Model:
    """What every kind of plug shares. A kind adds `_ask`."""

    def __init__(self, connection: Connection, need: Need | None = None) -> None:
        self.connection, self.need = connection, need or Need()
        self.tools = connection.tools
        self.spent = 0.0  # by this model, over all its answers

    def left(self) -> float:
        """US dollars that the job may still cost, as far as anybody tells the cost."""
        limit = self.need.dollars
        return (self.connection.plug.dollars if limit is None else limit) - self.spent

    def used_up(self, cost: float = 0.0) -> ModelError:
        told = f"{self.connection.plug.name} reached its money limit for one job."
        return ModelError(told, "Allow more in AI settings.", cost=cost)

    async def stream(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        if self.left() <= 0:
            raise self.used_up()
        history, rows = self._allowed(history)
        self._note(system, history, rows)
        try:
            async for piece in self._either(system, history, tools):
                if isinstance(piece, Reply):
                    self.spent += piece.cost or 0.0
                yield piece
        except (LookupError, TypeError, ValueError, AttributeError) as error:
            told = f"{self.connection.plug.name} sent an answer that AVK cannot read."
            raise ModelError(told, "retry") from error

    async def _either(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        """With tool calls of its own, or told about them in words."""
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

    def _ask(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        raise NotImplementedError

    def _allowed(self, history: Sequence[Record]) -> tuple[Sequence[Record], bool]:
        """The conversation without the rows of single policies, unless they stay on this computer
        or the person allows it. Second: whether such rows are sent."""
        held = [i for i in history if i["role"] == "tools" and any(map(_rows_in, i["results"]))]
        if not held or _allowed_rows(self.connection):
            return history, bool(held)
        return [_without_rows(item) if item in held else item for item in history], False

    def _note(self, system: str, history: Sequence[Record], rows: bool) -> None:
        """One line for each request: when, to whom, for which job, how large."""
        if self.connection.journal is None:
            return
        plug = self.connection.plug
        line = {
            "when": datetime.now(UTC).isoformat(timespec="seconds"),
            "plug": plug.id,
            "to": plug.goes_to,
            "model": self.connection.model,
            "job": self.need.job,
            "characters": len(system) + sum(len(json.dumps(item)) for item in history),
            "policy_rows": rows,
        }
        with self.connection.journal.open("a", encoding="utf-8") as file:
            file.write(json.dumps(line) + "\n")


WITHHELD = (
    "This result lists single policies. The person sees it. It was not sent to you, because they "
    "have not allowed policy rows to leave this computer. Below it they have a button to allow it. "
    "Say that you have not seen the rows, and go on with what you know."
)


def _allowed_rows(connection: Connection) -> bool:
    """Whether this AI gets rows of single policies: it is on this computer, or has the yes."""
    return connection.local or connection.plug.policies


def _rows_in(result: Record) -> bool:
    """Whether a result lists single policies, or names some, as `unnamed` beside it tells."""
    return "unnamed" in result or bool(re.search(r'"policy"\s*:', result["content"]))


def keeps_back(connection: Connection, result: Record) -> bool:
    """Whether AVK keeps something of this result from the AI."""
    return _rows_in(result) and not _allowed_rows(connection)


def _without_rows(item: Record) -> Record:
    results = [
        r | {"content": r.get("unnamed", WITHHELD)} if _rows_in(r) else r for r in item["results"]
    ]
    return item | {"results": results}


def cleaned(text: object, key: str | None) -> str:
    """A message of a service or a tool without anything that looks like a key."""
    said = str(text)
    if key:
        said = said.replace(key, "[key]")
    said = re.sub(r"\b(?:sk|gsk|AIza|key)[-_A-Za-z0-9*]{8,}", "[key]", said)
    said = re.sub(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", said)
    return " ".join(said.split())[:240].rstrip(".")


def in_words(seconds: float) -> str:
    """A time to wait."""
    minutes = max(1, round(seconds / 60))
    if minutes >= 90:
        return f"about {round(minutes / 60)} hours"
    return "a minute" if minutes == 1 else f"{minutes} minutes"


class Clock:
    """The time limit of one answer."""

    def __init__(self, connection: Connection) -> None:
        self.plug = connection.plug
        self.ends = time.monotonic() + self.plug.minutes * 60

    def left(self) -> float:
        left = self.ends - time.monotonic()
        if left <= 0:
            raise self.over()
        return left

    def over(self) -> ModelError:
        told = f"{self.plug.name} took longer than {in_words(self.plug.minutes * 60)}."
        return ModelError(told, "Choose a faster model in AI settings, or allow more time.")


def short(text: str) -> str:
    """A call's name in the narrowest form any service takes: nine letters and digits."""
    return hashlib.sha256(text.encode()).hexdigest()[:9]


def read_arguments(text: str) -> dict[str, Any] | None:
    try:
        found = json.loads(text) if text.strip() else {}
    except ValueError:
        return None
    return found if isinstance(found, dict) else None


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
    text, shown, whole = "", 0, Reply()
    async for piece in ask(system + ASK + listed, told, ()):
        if isinstance(piece, Reply):
            whole = piece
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
    said, calls = (text[:shown].strip(), [call]) if call else (text, [])
    yield Reply(said, calls, cut=whole.cut, cost=whole.cost)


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
                f"call{short(text)}", found["tool"], given if isinstance(given, dict) else None
            )
    return None


async def whole(
    model: ChatModel, system: str, history: Sequence[Record], tools: Sequence[Tool] = ()
) -> Reply:
    """The reply without its pieces."""
    reply = Reply()
    async for piece in model.stream(system, history, tools):
        if isinstance(piece, Reply):
            reply = piece
    return reply


async def test_connection(model: ChatModel) -> str:
    """One short question. Returns what the model said."""
    asked = [{"role": "user", "text": "Answer with the single word: ready"}]
    return (await whole(model, "Answer in one word.", asked)).text.strip()
