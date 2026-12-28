"""A model for each kind of plug, and the answers of an agreed form that a build needs."""

from __future__ import annotations

import asyncio
import json
import math
import threading
import time
from collections.abc import AsyncIterator, Callable, Coroutine, Sequence
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any

from pydantic import BaseModel, ValidationError

from avk_agents.plugs.address import AddressModel, enforces, price_of
from avk_agents.plugs.talk import (
    MAX_TOKENS,
    ChatModel,
    Connection,
    Model,
    ModelError,
    Need,
    Record,
    Reply,
    Tool,
    whole,
)
from avk_agents.plugs.tool import AgentModel, CommandModel

ENTRIES = "avk_agents.plugs"  # the group of entry points that other packages can add to
ANSWER = "answer"
LONGEST = 64_000  # tokens in one answer of a build, from a service that is known to give them
SHORTEST = 8_000  # below this an answer would be cut off
LEAST = 0.05  # US dollars: with less no tool gives an answer
Make = Callable[..., ChatModel]  # called with a connection, and by a build with its need


class PythonModel(Model):
    """A model from another Python package. Its entry point is called with the connection and the
    need, and returns a `ChatModel`."""

    async def _ask(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        name = self.connection.plug.entry
        offered = next(iter(entry_points(group=ENTRIES, name=name)), None)
        if offered is None:
            raise ModelError(f"No installed package offers {name}.", "Install it, then try again.")
        async for piece in offered.load()(self.connection, self.need).stream(
            system, history, tools
        ):
            yield piece


KINDS: dict[str, type[Model]] = {
    "address": AddressModel,
    "agent": AgentModel,
    "command": CommandModel,
    "python": PythonModel,
}


def model_for(connection: Connection, need: Need | None = None) -> ChatModel:
    """The model behind a plug."""
    return KINDS[connection.plug.kind](connection, need)


class Malformed(ModelError):
    """The AI answered, but not in the agreed form."""


@dataclass(frozen=True)
class Answer[T: BaseModel]:
    answer: T
    turn: Any  # the assistant's turn, to put back into the conversation unchanged
    cost: float  # US dollars, as far as anybody told


class Shaped:
    """A plug asked for answers of an agreed form, for at most the money of one job."""

    def __init__(self, connection: Connection, make: Make = model_for, job: str = "write") -> None:
        self.connection, self.make, self.job, self.spent = connection, make, job, 0.0
        name = connection.plug.name
        self.label = f"{name} ({connection.model})" if connection.model else name

    def ask[T: BaseModel](
        self,
        system: str,
        messages: list[dict[str, Any]],
        shape: type[T],
        dollars: float,
        stop: threading.Event | None = None,
        seconds: float | None = None,
    ) -> Answer[T]:
        """The answer to a conversation of users' texts and earlier turns. `stop` ends it early,
        and so does the end of the `seconds` that the job has left."""
        plug, schema = self.connection.plug, shape.model_json_schema()
        enforced = plug.kind == "address" and enforces(plug)
        history = [
            item["content"]
            if item["role"] == "assistant"
            else {"role": "user", "text": item["content"]}
            for item in messages
        ]
        tools = []
        if not enforced and self.connection.tools and not plug.tool:
            tools = [Tool(ANSWER, "Give the complete answer.", schema)]
            system += f"\nGive your answer once, as the arguments of the tool `{ANSWER}`."
        elif not enforced:
            system += (
                "\n\nAnswer the last message with one JSON object and nothing else. It must follow "
                f"this JSON schema:\n{json.dumps(schema)}"
            )
        left = min(dollars, plug.dollars - self.spent)
        size = len(system) + sum(len(str(item)) for item in history)
        longest = self._longest(left, size, LONGEST if enforced else MAX_TOKENS)
        need = Need(self.job, longest, left, schema if enforced else None)
        try:
            asking = whole(self.make(self.connection, need), system, history, tools)
            reply = asyncio.run(_until(stop, seconds, asking))
        except ModelError as error:
            self.spent += error.cost
            raise
        cost = reply.cost or 0.0
        self.spent += cost
        if reply.cut:
            told = "The model stopped before its answer was complete."
            raise Malformed(told, "retry", cost=cost)
        given = next((call.arguments for call in reply.calls if call.name == ANSWER), None)
        if given is not None:  # said again in words, for a tool call would need a result
            reply = Reply(json.dumps(given))
        said = reply.text[reply.text.find("{") : reply.text.rfind("}") + 1]
        try:
            return Answer(shape.model_validate_json(said), reply.record(), cost)
        except ValidationError as error:
            first = error.errors(include_input=False, include_url=False)[0]
            place = ".".join(map(str, first["loc"])) or "the answer"
            told = f"The model's answer does not have the agreed form ({place}: {first['msg']})."
            raise Malformed(told, "retry", cost=cost) from error

    def _longest(self, dollars: float, size: int, most: int) -> int:
        """How many tokens the money allows, or `ModelError` when it is used up."""
        price = price_of(self.connection, self.connection.model)
        if price and price[1]:
            left = dollars - size / 3 * 1.25 * price[0] / 1e6  # about three characters to a token
            most = min(most, int(left * 1e6 / price[1]))
        if dollars < LEAST or most < SHORTEST:
            raise ModelError("The money limit of this build is reached.")
        return most


async def _until(
    stop: threading.Event | None, seconds: float | None, asking: Coroutine[Any, Any, Reply]
) -> Reply:
    """The reply, unless the person stops the job or its time is over: then the question is taken
    back."""
    task = asyncio.create_task(asking)
    ends = time.monotonic() + (math.inf if seconds is None else seconds)
    while not (await asyncio.wait([task], timeout=min(0.2, max(0, ends - time.monotonic()))))[0]:
        stopped = stop is not None and stop.is_set()
        if stopped or time.monotonic() >= ends:
            task.cancel()
            await asyncio.wait([task], timeout=10)
            raise ModelError("You stopped this." if stopped else "The time of this job is over.")
    return task.result()
