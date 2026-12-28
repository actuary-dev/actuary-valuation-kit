"""The builder's model from the provider that the person chose in the app."""

import asyncio
import json
import os
from collections.abc import Callable
from typing import Any

from avk_agents.assistant.llm import ChatModel, HttpModel, Tool
from avk_agents.assistant.llm import ModelError as ChatError
from avk_agents.assistant.llm import Reply as ChatReply
from avk_agents.assistant.providers import Connection
from avk_agents.builder.models import (
    CHOICE,
    MINUTES,
    AnthropicModel,
    Model,
    ModelError,
    Reply,
    find_model,
    read_answer,
)
from avk_agents.builder.shapes import Shape

BY_HAND = "avk extend new my-product --from TERM"
NO_MODEL = (
    "No AI model is connected. Choose one on the AI page. You can also make a product by hand: "
    f"run `{BY_HAND}` and follow docs/extending.md."
)
ANSWER = "answer"


class ConnectedModel:
    """Any provider of the app, asked to give its answer as the arguments of one tool."""

    def __init__(self, connection: Connection, chat: Callable[[Connection], ChatModel]) -> None:
        self.label = f"{connection.model} ({connection.provider.label})"
        self._connection, self._chat = connection, chat

    def ask[T: Shape](
        self, system: str, messages: list[dict[str, Any]], shape: type[T], dollars: float
    ) -> Reply[T]:
        from anthropic import transform_schema

        tool = Tool(ANSWER, "Give the complete answer.", transform_schema(shape))
        told = f"{system}\nGive your answer once, as the arguments of the tool `{ANSWER}`."
        history: list[dict[str, Any]] = []
        for item in messages:
            if item["role"] == "assistant":
                said_before = {"role": "assistant", "text": item["content"], "calls": []}
                history.append(said_before | {"raw": None, "by": ""})
            else:
                history.append({"role": "user", "text": item["content"]})

        async def answer() -> ChatReply:
            reply = ChatReply()
            async for piece in self._chat(self._connection).stream(told, history, [tool]):
                if isinstance(piece, ChatReply):
                    reply = piece
            return reply

        async def in_time() -> ChatReply:
            return await asyncio.wait_for(answer(), MINUTES * 60)

        try:
            reply = asyncio.run(in_time())
        except ChatError as error:
            action = "" if error.action == "retry" else f" {error.action}"
            raise ModelError(f"{error.message}{action}", again=error.action == "retry") from error
        except TimeoutError as error:
            raise ModelError(f"The model took longer than {MINUTES} minutes.") from error
        given = next((call.arguments for call in reply.calls if call.name == ANSWER), None)
        said = json.dumps(given) if given is not None else reply.text
        said = said[said.find("{") : said.rfind("}") + 1]
        return Reply(read_answer(said, shape, 0.0), said, 0.0)


def builder_model(
    connection: Connection | None, chat: Callable[[Connection], ChatModel] = HttpModel
) -> Model:
    """The model that builds, or `ModelError` with what the person can do."""
    if os.environ.get(CHOICE):
        return find_model()
    if connection is None:
        raise ModelError(NO_MODEL)
    if connection.provider.kind == "anthropic" and chat is HttpModel:
        from anthropic import Anthropic

        root = connection.base_url.removesuffix("/v1")
        client = Anthropic(api_key=connection.key, base_url=root, timeout=MINUTES * 60)
        return AnthropicModel(connection.model, client=client)
    return ConnectedModel(connection, chat)
