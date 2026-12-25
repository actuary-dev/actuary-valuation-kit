"""Ask a language model for one shaped answer: through the Anthropic API with the person's own
key, or through a coding command that is installed and signed in under their own login.

A build needs only `Model`. Another provider joins by offering the same `ask`."""

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from pydantic import ValidationError

from avk_agents.builder.shapes import Shape

if TYPE_CHECKING:  # the package takes seconds to load, so it waits for the first build
    from anthropic import Anthropic

DEFAULT_MODEL = "claude-opus-5-6"
CHOICE = "AVK_BUILDER"  # anthropic, claude or opencode
MODEL = "AVK_BUILDER_MODEL"
LONGEST = 64_000  # tokens in one answer
SHORTEST = 8_000  # below this an answer would be cut off
MINUTES = 20
# US dollars for a million tokens in, out and read from the cache, from the published prices of
# December 2026. A model that is not listed counts at the highest price here, so that a limit is
# not passed unseen.
PRICES = {
    "claude-opus-5-6": (4.0, 20.0, 0.2),
    "claude-opus-5-5": (4.0, 20.0, 0.2),
    "claude-opus-5": (5.0, 25.0, 0.5),
    "claude-opus-4-8": (5.0, 25.0, 0.5),
    "claude-sonnet-5-6": (2.0, 10.0, 0.1),
    "claude-sonnet-5-5": (2.0, 10.0, 0.1),
    "claude-fable-5-2": (8.0, 40.0, 0.2),
    "claude-fable-5-1": (10.0, 50.0, 1.0),
}


class ModelError(Exception):
    """The model gave no usable answer. The message is for the person; it holds no key.
    `cost` is what the attempt cost, and `again` says that the same request may succeed."""

    def __init__(self, message: str, *, cost: float = 0.0, again: bool = False) -> None:
        super().__init__(message)
        self.cost, self.again = cost, again


@dataclass(frozen=True)
class Reply[T: Shape]:
    answer: T
    turn: Any  # the assistant message to put back into the conversation, unchanged
    cost: float  # estimated US dollars


class Model(Protocol):
    label: str

    def ask[T: Shape](
        self, system: str, messages: list[dict[str, Any]], shape: type[T], dollars: float
    ) -> Reply[T]:
        """The answer to a conversation, for at most `dollars`."""
        ...


def read_answer[T: Shape](text: str, shape: type[T], cost: float) -> T:
    try:
        return shape.model_validate_json(text)
    except ValidationError as error:
        first = error.errors(include_input=False, include_url=False)[0]
        place = ".".join(map(str, first["loc"])) or "the answer"
        told = f"The model's answer does not have the agreed form ({place}: {first['msg']})."
        raise ModelError(told, cost=cost, again=True) from error


class AnthropicModel:
    """The Messages API, streamed, with the answer's schema enforced."""

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        *,
        api_key: str | None = None,
        client: "Anthropic | None" = None,
    ) -> None:
        from anthropic import Anthropic

        self.model = self.label = model
        self._client = client or Anthropic(api_key=api_key, timeout=MINUTES * 60)

    @property
    def signed_in(self) -> bool:
        held = self._client
        return any((held.api_key, held.auth_token, getattr(held, "credentials", None)))

    def _cost(self, response: Any) -> float:
        price = PRICES.get(response.model, max(PRICES.values()))
        usage = response.usage
        read = usage.cache_read_input_tokens or 0
        written = usage.cache_creation_input_tokens or 0
        paid = (usage.input_tokens + 1.25 * written) * price[0] + read * price[2]
        return float(paid + usage.output_tokens * price[1]) / 1e6

    def ask[T: Shape](
        self, system: str, messages: list[dict[str, Any]], shape: type[T], dollars: float
    ) -> Reply[T]:
        price = PRICES.get(self.model, max(PRICES.values()))
        size = len(system) + sum(len(str(item["content"])) for item in messages)
        left = dollars - size / 3 * 1.25 * price[0] / 1e6  # about three characters to a token
        longest = min(LONGEST, int(left * 1e6 / price[1]))
        if longest < SHORTEST:
            raise ModelError("The money limit of this build is reached.")
        import anthropic

        try:
            with self._client.beta.messages.stream(
                model=self.model,
                max_tokens=longest,
                system=system,
                messages=messages,  # type: ignore[arg-type]
                cache_control={"type": "ephemeral"},
                output_config={
                    "effort": "high",
                    "format": {"type": "json_schema", "schema": anthropic.transform_schema(shape)},
                },
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            ) as stream:
                response = stream.get_final_message()
        except anthropic.AuthenticationError as error:
            raise ModelError("Anthropic did not accept the key. Check it and try again.") from error
        except anthropic.NotFoundError as error:
            raise ModelError(f"Your account cannot use the model {self.model}.") from error
        except anthropic.RateLimitError as error:
            raise ModelError("Anthropic's rate limit is reached. Try again later.") from error
        except anthropic.APIStatusError as error:
            told = f"Anthropic answered with error {error.status_code}: {error.message}"
            raise ModelError(told[:400]) from error
        except anthropic.APIConnectionError as error:
            raise ModelError("Anthropic cannot be reached. Check your connection.") from error
        cost = self._cost(response)
        if response.stop_reason == "refusal":
            raise ModelError("The model declined this request. Describe it differently.", cost=cost)
        if response.stop_reason != "end_turn":
            told = f"The model stopped before its answer was complete ({response.stop_reason})."
            raise ModelError(told, cost=cost, again=True)
        texts = [block.text for block in response.content if block.type == "text"]
        answer = read_answer(texts[-1] if texts else "", shape, cost)
        return Reply(answer, response.content, cost)


class CommandModel:
    """An installed `claude` or `opencode` command, used only to answer: it gets no tools, an
    empty folder and no API key, so it works under the person's own login."""

    def __init__(self, program: str, model: str | None = None) -> None:
        found = shutil.which(program)
        if program not in ("claude", "opencode") or found is None:
            raise ModelError(f"The command {program} is not installed.")
        if model is not None and not re.fullmatch(r"[A-Za-z0-9._:/\[\]-]+", model):
            raise ModelError(f"{model!r} is not a model name.")
        self._found, self._program = found, program
        self._model = model or (DEFAULT_MODEL if program == "claude" else None)
        self.label = f"{program} ({self._model})" if self._model else program

    def _arguments(self, dollars: float) -> list[str]:
        named = ["--model", self._model] if self._model else []
        if self._program == "opencode":
            return [self._found, "run", *named]
        return [
            *(self._found, "--print", "--output-format", "json", *named),
            *("--tools", "", "--strict-mcp-config", "--safe-mode", "--disable-slash-commands"),
            *("--no-session-persistence", "--max-budget-usd", f"{dollars:.2f}"),
        ]

    def ask[T: Shape](
        self, system: str, messages: list[dict[str, Any]], shape: type[T], dollars: float
    ) -> Reply[T]:
        if dollars < 0.05:
            raise ModelError("The money limit of this build is reached.")
        spoken = "\n\n".join(f"<{m['role']}>\n{m['content']}\n</{m['role']}>" for m in messages)
        schema = json.dumps(shape.model_json_schema())
        prompt = (
            f"{system}\n\n{spoken}\n\nUse no tools. Answer the last message with one JSON object "
            f"and nothing else. It must follow this JSON schema:\n{schema}\n"
        )
        kept = {k: v for k, v in os.environ.items() if not k.startswith(("ANTHROPIC_", "CLAUDE"))}
        with tempfile.TemporaryDirectory(prefix="avk-builder-") as folder:
            if self._program == "opencode":
                rule = {"action": "*", "resource": "*", "effect": "deny"}
                Path(folder, "opencode.json").write_text(json.dumps({"permissions": [rule]}))
            try:
                done = subprocess.run(  # noqa: S603
                    self._arguments(dollars),
                    input=prompt,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    cwd=folder,
                    env=kept,
                    timeout=MINUTES * 60,
                )
            except subprocess.TimeoutExpired as error:
                raise ModelError(f"{self._program} took longer than {MINUTES} minutes.") from error
        text, cost = done.stdout, 0.0
        if self._program == "claude":
            try:
                told = json.loads(text)
                text, cost = str(told.get("result", "")), float(told.get("total_cost_usd") or 0)
                failed = bool(told.get("is_error"))
            except (ValueError, AttributeError):
                failed = True
        else:
            failed = done.returncode != 0
        if failed or done.returncode:
            why = " ".join((text or done.stderr).split())[:300]
            raise ModelError(f"{self._program} gave no answer: {why}", cost=cost)
        start, end = text.find("{"), text.rfind("}")
        inner = text[start : end + 1]
        return Reply(read_answer(inner, shape, cost), inner, cost)


def find_model() -> Model:
    """The model the person has set up, or `ModelError` with what to do."""
    choice, model = os.environ.get(CHOICE, "anthropic"), os.environ.get(MODEL) or None
    if choice in ("claude", "opencode"):
        return CommandModel(choice, model)
    if choice != "anthropic":
        raise ModelError(f"{CHOICE} must be anthropic, claude or opencode.")
    found = AnthropicModel(model or DEFAULT_MODEL)
    if not found.signed_in:
        raise ModelError(
            f"The builder needs a model. Add an Anthropic key, or set {CHOICE}=claude to use "
            "Claude Code under your own login."
        )
    return found
