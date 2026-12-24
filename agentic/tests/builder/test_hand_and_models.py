"""The hand calculation, and what is sent to and read from a model."""

import json
import subprocess
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import anthropic
import pytest
from anthropic import transform_schema

from avk_agents.builder import models
from avk_agents.builder.hand import HandError, work_out
from avk_agents.builder.models import AnthropicModel, CommandModel, ModelError, find_model
from avk_agents.builder.shapes import Code, Hand, Second, Spec

from .scripted import spec

TABLES = {"mortality": [{"age": "40", "value": "0.001"}, {"age": "41", "value": "0.002"}]}


def hand(formula: str, **where: str) -> Hand:
    picked = [{"column": k, "value": v} for k, v in (where or {"age": "40.0"}).items()]
    return Hand.model_validate(
        {
            "inputs": [
                {
                    "name": "rate",
                    "meaning": "Death rate",
                    "table": "mortality",
                    "where": picked,
                    "column": "value",
                }
            ],
            "steps": [{"name": "claim", "meaning": "Claims", "formula": formula}],
            "figures": [{"name": "claim", "column": "CASHFLOWS_X_BE", "policy": "HAND", "step": 3}],
        }
    )


def test_code_does_the_arithmetic_of_the_hand_calculation() -> None:
    figures, shown = work_out(hand("max(rate * 1000, 0.5) ** 2 / 4"), TABLES, "Plan")
    assert figures.splitlines()[1] == "CASHFLOWS_X_BE,3,0.25,0.005,HAND"
    assert "`claim = max(rate * 1000, 0.5) ** 2 / 4` = **0.25**" in shown


@pytest.mark.parametrize(
    ("made", "told"),
    [
        (hand("other + 1"), "other is not an input"),
        (hand("__import__('os')"), "only"),
        (hand("rate.real"), "only"),
        (hand("1 / 0"), "division by zero"),
        (hand("(0 - 1) ** 0.5"), "no finite value"),
        (hand("9.0 ** 9.0 ** 9.0"), "Step claim"),
        (hand("1", age="50"), "0 rows"),
        (hand("1", value="x"), "0 rows"),
    ],
)
def test_a_step_that_cannot_be_worked_out_says_why(made: Hand, told: str) -> None:
    with pytest.raises(HandError, match=told):
        work_out(made, TABLES, "Plan")


class Client:
    """The part of the SDK's client that is used, answering from a list."""

    def __init__(self, *responses: Any) -> None:
        self.responses = list(responses)
        self.requests: list[dict[str, Any]] = []
        self.api_key = self.auth_token = self.credentials = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    @contextmanager
    def _stream(self, **request: Any) -> Any:
        self.requests.append(request)
        yield SimpleNamespace(get_final_message=lambda: self.responses.pop(0))


def anthropic_model(client: Any) -> AnthropicModel:
    return AnthropicModel(client=client)


def response(text: str, stop: str = "end_turn", model: str = "claude-opus-5-6") -> Any:
    usage = SimpleNamespace(
        input_tokens=1_000_000,
        output_tokens=100_000,
        cache_read_input_tokens=1_000_000,
        cache_creation_input_tokens=0,
    )
    content = [
        SimpleNamespace(type="thinking", thinking=""),
        SimpleNamespace(type="text", text=text),
    ]
    return SimpleNamespace(content=content, stop_reason=stop, usage=usage, model=model)


def ask(model: Any, dollars: float = 5.0) -> Any:
    return model.ask("system", [{"role": "user", "content": "brief"}], Spec, dollars)


def test_an_answer_is_read_priced_and_kept_whole() -> None:
    client = Client(response(spec().model_dump_json()))
    reply = ask(anthropic_model(client))
    assert reply.answer == spec()
    assert [block.type for block in reply.turn] == ["thinking", "text"]
    assert reply.cost == pytest.approx(4.0 + 0.2 + 2.0)
    sent = client.requests[0]
    assert sent["model"] == "claude-opus-5-6"
    assert sent["output_config"]["effort"] == "high"
    assert "thinking" not in sent and "tool_choice" not in sent


@pytest.mark.parametrize(
    ("given", "told", "again"),
    [
        (response("", "refusal"), "declined", False),
        (response("{", "max_tokens"), "before its answer was complete", True),
        (response("", "schema_enforcement_failed"), "before its answer was complete", True),
        (response("{}"), "agreed form", True),
    ],
)
def test_an_unusable_answer_is_told_with_its_cost(given: Any, told: str, again: bool) -> None:
    with pytest.raises(ModelError, match=told) as caught:
        ask(anthropic_model(Client(given)))
    assert caught.value.again is again and caught.value.cost > 0


def test_no_request_is_sent_when_the_money_is_used_up() -> None:
    client = Client()
    with pytest.raises(ModelError, match="money limit"):
        ask(anthropic_model(client), dollars=0.1)
    assert not client.requests


@pytest.mark.parametrize("shape", [Spec, Code, Second])
def test_every_shape_is_a_schema_the_service_accepts(shape: Any) -> None:
    def closed(node: Any) -> bool:
        if isinstance(node, list):
            return all(map(closed, node))
        if not isinstance(node, dict):
            return True
        whole = node.get("type") != "object" or (
            node["additionalProperties"] is False and set(node["required"]) == {*node["properties"]}
        )
        return whole and all(map(closed, node.values()))

    assert closed(transform_schema(shape))


@pytest.fixture
def command(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Record how a command is started and give it an answer."""
    held: dict[str, Any] = {"code": 0, "out": ""}

    def run(arguments: list[str], **options: Any) -> Any:
        held.update(options, arguments=arguments)
        return subprocess.CompletedProcess(arguments, held["code"], held["out"], "signed out")

    monkeypatch.setattr("shutil.which", lambda name: f"/bin/{name}")
    monkeypatch.setattr("subprocess.run", run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    return held


def test_claude_code_answers_without_tools_or_key(command: dict[str, Any]) -> None:
    said = f"```json\n{spec().model_dump_json()}\n```"
    command["out"] = json.dumps({"result": said, "is_error": False, "total_cost_usd": 0.4})
    reply = ask(CommandModel("claude"))
    assert (reply.answer, reply.cost) == (spec(), 0.4)
    arguments = command["arguments"]
    assert arguments[arguments.index("--tools") + 1] == ""
    assert "ANTHROPIC_API_KEY" not in command["env"]
    assert "brief" in command["input"] and "brief" not in " ".join(arguments)


def test_a_command_that_fails_says_so(command: dict[str, Any]) -> None:
    command["code"] = 1
    with pytest.raises(ModelError, match="opencode gave no answer: signed out"):
        ask(CommandModel("opencode"))


def test_the_person_chooses_the_model(
    command: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AVK_BUILDER", "claude")
    assert find_model().label == "claude (claude-opus-5-6)"
    monkeypatch.setenv("AVK_BUILDER_MODEL", "x & del")
    with pytest.raises(ModelError, match="not a model name"):
        find_model()
    monkeypatch.setenv("AVK_BUILDER", "other")
    with pytest.raises(ModelError, match="must be anthropic, claude or opencode"):
        find_model()


def test_without_a_key_the_builder_says_what_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AVK_BUILDER", raising=False)
    monkeypatch.setattr(models, "Anthropic", lambda **_: Client())
    with pytest.raises(ModelError, match="Add an Anthropic key"):
        find_model()


def test_a_connection_fault_is_told_plainly(monkeypatch: pytest.MonkeyPatch) -> None:
    client = Client()

    def fail(**_: Any) -> Any:
        raise anthropic.APIConnectionError(request=None)  # type: ignore[arg-type]

    client.beta.messages.stream = fail
    with pytest.raises(ModelError, match="cannot be reached"):
        ask(anthropic_model(client))
