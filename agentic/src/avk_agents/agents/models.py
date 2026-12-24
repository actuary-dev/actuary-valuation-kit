"""Model tiers and the offline deterministic mode (interfaces.md section 5; plan 8.3).

`ModelFactory` maps the tiers `strong`, `mid` and `small` to `langchain_anthropic.ChatAnthropic`
when `Settings.model_provider == "anthropic"`; the model ids come from `Settings.models`, never
from code. Otherwise the graph runs in the **offline deterministic mode**: rule-based intake, a
template planner, deterministic specialist recipes and a template synthesiser. Offline is a
first-class path (tests, evaluations and demonstrations without a key), not a stub.

Tests inject LangChain fake chat models through `chat_models`, which selects the language-model
path without any network call.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, TypeVar

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.output_parsers import PydanticToolsParser
from langchain_core.runnables import Runnable
from pydantic import BaseModel, ValidationError

from avk_agents.agents.runtime import Budget
from avk_agents.config import ModelProvider, Settings

if TYPE_CHECKING:
    from langchain.agents.structured_output import ProviderStrategy

Tier = Literal["strong", "mid", "small"]
TIERS: tuple[Tier, ...] = ("strong", "mid", "small")
M = TypeVar("M", bound=BaseModel)

# Which tier each role uses (plan section 8.3).
ROLE_TIERS: dict[str, Tier] = {
    "intake": "small",
    "planner": "strong",
    "aoc": "mid",
    "cross_basis": "strong",
    "sensitivity": "mid",
    "data_analyst": "mid",
    "methodology": "small",
    "synthesiser": "strong",
    "critic": "strong",
}
MAX_TOKENS = 16_000  # current models think before they answer, and the thinking counts


class StructuredOutputError(ValueError):
    """A model's reply did not validate into the requested schema."""


class ModelFactory:
    """Tier -> chat model, or the offline deterministic mode."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        provider: ModelProvider | None = None,
        chat_models: Mapping[str, BaseChatModel] | None = None,
        model_ids: Mapping[str, str] | None = None,
    ) -> None:
        self.provider: ModelProvider = provider or (
            settings.model_provider if settings is not None else "offline"
        )
        self._ids = dict(model_ids or (settings.models if settings is not None else {}))
        self._models: dict[str, BaseChatModel] = dict(chat_models or {})
        self._injected_tiers = frozenset(self._models)
        self._role_ids = {
            role: value
            for role in ROLE_TIERS
            if settings is not None
            and isinstance(value := settings.tuning_value(f"model.{role}"), str)
        }
        self._role_models: dict[str, BaseChatModel] = {}

    @property
    def offline(self) -> bool:
        return self.provider == "offline" and not self._models

    def uses_llm(self, role: str) -> bool:
        """Whether a role runs on a chat model (else its offline deterministic path)."""
        if self.provider == "anthropic":
            return True
        return ROLE_TIERS[role] in self._models

    def provider_for_role(self, role: str) -> ModelProvider | Literal["scripted"]:
        """The effective provider, accounting for injected chat models (plan 8.3)."""
        if not self.uses_llm(role):
            return "offline"
        return "scripted" if ROLE_TIERS[role] in self._injected_tiers else self.provider

    def configured_id(self, tier: Tier) -> str | None:
        """The configured model for a tier, even if the offline path is active (plan 8.3)."""
        return self._ids.get(tier)

    def generation_settings(self, role: str) -> tuple[float | None, int | None]:
        """Temperature and output-token limit without constructing a model (plan 8.3)."""
        provider = self.provider_for_role(role)
        if provider == "anthropic":
            return None, MAX_TOKENS  # current models refuse a temperature
        if provider == "scripted":
            model = self._models[ROLE_TIERS[role]]
            temperature = getattr(model, "temperature", None)
            max_tokens = getattr(model, "max_tokens", None)
            return (
                temperature if isinstance(temperature, (int, float)) else None,
                max_tokens if isinstance(max_tokens, int) else None,
            )
        return None, None

    def chat(self, tier: Tier) -> BaseChatModel:
        if tier in self._models:
            return self._models[tier]
        if self.provider != "anthropic":
            raise RuntimeError("no chat model in the offline deterministic mode")
        model_id = self.configured_id(tier)
        if not model_id:
            raise RuntimeError(f"no model id configured for tier {tier!r}")
        self._models[tier] = self._chat_model(model_id)
        return self._models[tier]

    @staticmethod
    def _chat_model(model_id: str) -> BaseChatModel:
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic.model_validate({"model": model_id, "max_tokens": MAX_TOKENS})

    def for_role(self, role: str) -> BaseChatModel:
        if self.provider_for_role(role) != "anthropic" or role not in self._role_ids:
            return self.chat(ROLE_TIERS[role])
        if role not in self._role_models:
            self._role_models[role] = self._chat_model(self._role_ids[role])
        return self._role_models[role]

    def answer_format(self, role: str, schema: type[M]) -> type[M] | ProviderStrategy[M]:
        """How an agent is asked for its last answer. Left to choose, the library forces a tool
        call on a model it does not know, and current models refuse that."""
        if self.provider_for_role(role) == "anthropic":
            from langchain.agents.structured_output import ProviderStrategy

            return ProviderStrategy(schema)
        return schema

    def model_ids(self) -> dict[str, str]:
        """For the AnswerRecord: tier -> model id, or "offline"."""
        if self.offline:
            return {tier: "offline" for tier in TIERS}
        ids: dict[str, str] = {}
        for tier in TIERS:
            if tier in self._models:
                model = self._models[tier]
                ids[tier] = str(
                    getattr(model, "model", None)
                    or getattr(model, "model_name", None)
                    or type(model).__name__
                )
            else:
                ids[tier] = self._ids.get(tier, "unconfigured")
        if self.provider == "anthropic":
            ids.update(
                {
                    f"role.{role}": model_id
                    for role, model_id in self._role_ids.items()
                    if self.provider_for_role(role) == "anthropic"
                }
            )
        return ids

    async def structured(
        self,
        role: str,
        schema: type[M],
        messages: Sequence[BaseMessage],
        *,
        budget: Budget,
        thread_id: str,
    ) -> tuple[M, float]:
        """Ask the role's model for `schema`; returns the result and the model seconds used.

        Uses the provider's structured output where the model supports it, and otherwise asks
        for JSON and validates it, so fake chat models exercise the same path.
        """
        budget.check_model_time(thread_id)
        model = self.for_role(role)
        started = time.monotonic()
        messages = list(messages)
        runnable: Runnable[Any, Any] | None
        try:
            try:
                if self.provider_for_role(role) == "anthropic":
                    # Current models refuse a forced tool call, so the call is asked for in words.
                    parser = PydanticToolsParser(tools=[schema], first_tool_only=True)
                    runnable = model.bind_tools([schema]) | parser
                    messages.append(
                        HumanMessage(content=f"Answer with one call of the {schema.__name__} tool.")
                    )
                else:
                    runnable = model.with_structured_output(schema)
            except NotImplementedError:
                runnable = None
            if runnable is not None:
                try:
                    result = await runnable.ainvoke(list(messages))
                    value = result if isinstance(result, schema) else schema.model_validate(result)
                except (ValidationError, ValueError) as exc:  # parser errors are ValueErrors
                    raise StructuredOutputError(
                        f"structured output does not match {schema.__name__}"
                    ) from exc
            else:
                instruction = HumanMessage(
                    content="Reply with one JSON object only, matching this schema:\n"
                    + json.dumps(schema.model_json_schema(), sort_keys=True)
                )
                reply = await model.ainvoke([*messages, instruction])
                value = parse_json_reply(reply, schema)
        finally:
            seconds = time.monotonic() - started
            budget.add_model_time(thread_id, seconds)
        return value, seconds


_FENCED = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def message_text(message: BaseMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    parts: list[str] = []
    for part in content:
        if isinstance(part, str):
            parts.append(part)
        elif isinstance(part, Mapping) and part.get("type") == "text":
            parts.append(str(part.get("text", "")))
    return "".join(parts)


def parse_json_reply[T: BaseModel](reply: BaseMessage | str, schema: type[T]) -> T:
    """The first JSON object in a reply, validated into `schema`."""
    text = reply if isinstance(reply, str) else message_text(reply)
    fenced = _FENCED.search(text)
    candidate = fenced.group(1) if fenced else text
    start, end = candidate.find("{"), candidate.rfind("}")
    if start < 0 or end <= start:
        raise StructuredOutputError(f"no JSON object in the reply for {schema.__name__}")
    try:
        return schema.model_validate_json(candidate[start : end + 1])
    except ValidationError as exc:
        raise StructuredOutputError(f"reply does not match {schema.__name__}: {exc}") from exc


def system_and_user(system: str, user: str) -> list[BaseMessage]:
    return [SystemMessage(content=system), HumanMessage(content=user)]


def last_ai_text(messages: Sequence[Any]) -> str:
    for message in reversed(messages):
        if isinstance(message, AIMessage):
            return message_text(message)
    return ""
