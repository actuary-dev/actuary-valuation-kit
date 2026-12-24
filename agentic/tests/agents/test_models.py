"""The language-model paths with scripted fake chat models (plan 8.3, 8.6): no network.

A scripted model replies with its messages in order. The planner and the synthesiser fall back
to their templates when a reply does not validate; the critic runs inside the real audit and can
only add caveats, which turn a pass into `qualified` and wait for a reviewer's release; an LLM
specialist (`create_agent`) calls guarded tools, and its `submit_*` call stops at the
human-in-the-loop middleware until it is approved.
"""

from __future__ import annotations

import asyncio
import json
import threading
from collections.abc import Iterator, Sequence
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain_core.callbacks import CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import BaseModel, PrivateAttr

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway, run_id
from avk_agents.agents.models import ModelFactory, StructuredOutputError, parse_json_reply
from avk_agents.agents.runtime import Budget
from avk_agents.config import DEFAULT_MODELS, Settings
from avk_agents.schemas.plan import Plan
from avk_agents.schemas.tools import ComparisonResult

from . import support

pytestmark = pytest.mark.integration


class ScriptedChatModel(BaseChatModel):
    """Replies with the scripted messages in order; records what it was sent."""

    script: list[AIMessage]
    _cursor: int = PrivateAttr(default=0)
    _seen: list[list[BaseMessage]] = PrivateAttr(default_factory=list)

    @property
    def _llm_type(self) -> str:
        return "scripted"

    @property
    def seen(self) -> list[list[BaseMessage]]:
        return self._seen

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._seen.append(list(messages))
        if self._cursor >= len(self.script):
            raise AssertionError("the script ran out")
        message = self.script[self._cursor]
        self._cursor += 1
        return ChatResult(generations=[ChatGeneration(message=message)])

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> ScriptedChatModel:
        return self

    def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
        raise NotImplementedError  # the factory then asks for JSON and validates it


def text(content: str) -> AIMessage:
    return AIMessage(content=content)


def call(name: str, args: dict[str, Any], call_id: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


def report(findings: list[dict[str, Any]], caveats: Sequence[str] = (), *, n: int) -> AIMessage:
    return call("SpecialistReport", {"findings": findings, "caveats": list(caveats)}, f"r{n}")


def test_parse_json_reply_reads_a_fenced_object() -> None:
    plan = {
        "interpretation": "x",
        "tasks": [{"id": "t1", "agent": "methodology", "objective": "y"}],
    }
    parsed = parse_json_reply(text("Here:\n```json\n" + json.dumps(plan) + "\n```"), Plan)
    assert parsed.tasks[0].agent == "methodology"
    with pytest.raises(StructuredOutputError):
        parse_json_reply(text("no object here"), Plan)


def test_invalid_replies_fall_back_and_the_critic_qualifies(tmp_path: Path) -> None:
    critique = {"downgrade": False, "caveats": ["The closing assumptions apply to every step."]}
    strong = ScriptedChatModel(
        script=[text("I would rather chat."), text("{not json"), text(json.dumps(critique))]
    )
    events: list[dict[str, Any]] = []
    rt = support.runtime(
        tmp_path,
        events=events,
        models=ModelFactory(provider="offline", chat_models={"strong": strong}),
    )
    outcome = asyncio.run(support.ask(rt, support.Q1))
    # planner, synthesiser and critic each asked the strong tier once
    assert len(strong.seen) == 3
    errors = [e["message"] for e in events if e["kind"] == "error"]
    assert any("planner" in m or "template" in m for m in errors)
    assert outcome.status == "answered"
    assert [i["kind"] for i in outcome.interrupts] == ["approve_compute", "release_answer"]
    record = rt.ledger.answers("thread-1")[0]
    assert record.verdict == "qualified"
    assert "The closing assumptions apply to every step." in record.markdown
    assert record.models["strong"] == "ScriptedChatModel"


def test_a_valid_llm_plan_is_used(tmp_path: Path) -> None:
    plan = {
        "interpretation": "Cite the reserve lineage only.",
        "tasks": [
            {
                "id": "t1",
                "agent": "methodology",
                "objective": "Formula lineage of the reserve components and the floor rule",
                "inputs": {
                    "recipe": "lineage.reserves",
                    "product": "UNIT_LINKED",
                    "headline": "ul.total_reserve",
                },
            }
        ],
    }
    strong = ScriptedChatModel(
        script=[
            text(json.dumps(plan)),
            text("not a draft"),
            text(json.dumps({"downgrade": False, "caveats": []})),
        ]
    )
    rt = support.runtime(
        tmp_path, models=ModelFactory(provider="offline", chat_models={"strong": strong})
    )
    outcome = asyncio.run(support.ask(rt, support.Q1))
    assert [t.id for t in outcome.state["plan"].tasks] == ["t1"]
    assert outcome.status == "answered"
    assert outcome.state["audit"].verdict == "pass"


def _delta_id() -> str:
    world = DemoWorld()
    result = world.compare_runs(
        run_id("valuation-opening"), run_id("valuation-closing"), ["ul.total_reserve"]
    )
    assert isinstance(result, ComparisonResult)
    return result.rows[0].delta.evidence_id


def _script() -> Iterator[AIMessage]:
    opening, closing = run_id("valuation-opening"), run_id("valuation-closing")
    delta = _delta_id()
    # t1: one guarded tool call, then a finding whose figure is the delta's placeholder.
    yield call(
        "compare_runs",
        {"run_a": opening, "run_b": closing, "measures": ["ul.total_reserve"]},
        "c1",
    )
    yield report(
        [
            {
                "statement": "Between the opening and closing valuations the total reserve rose "
                f"by {{{{E:{delta}|money}}}}.",
                "kind": "movement",
                "direction": "increase",
            }
        ],
        n=1,
    )
    # t2: no tool call, a caveat only.
    yield report([], ["The attribution by dimension was not requested in this run."], n=2)
    # t3: asks to run the chained analysis; the middleware stops it for approval.
    request = {
        "opening_template_id": "ul-valuation-opening@v",
        "closing_template_id": "ul-valuation-closing@v",
        "steps": [{"name": "Economic", "switch_to_closing": ["economic"]}],
    }
    yield call("submit_aoc", {"request": request, "purpose": "Chained analysis"}, "c3")
    yield report([], n=3)
    # t3 again, with the completed chain in its brief.
    yield report([], ["The chain ran; its steps are not summarised here."], n=4)


def test_llm_specialist_uses_guarded_tools_and_stops_before_submit(tmp_path: Path) -> None:
    mid = ScriptedChatModel(script=list(_script()))
    gateway = WorldGateway(DemoWorld())
    rt = support.runtime(
        tmp_path, gateway, models=ModelFactory(provider="offline", chat_models={"mid": mid})
    )
    outcome = asyncio.run(support.ask(rt, support.Q1))
    kinds = [i["kind"] for i in outcome.interrupts]
    hitl = [i for i in outcome.interrupts if i["payload"].get("source") == "specialist"]
    assert kinds[0] == "approve_compute" and hitl
    assert hitl[0]["payload"]["action_requests"][0]["name"] == "submit_aoc"
    submits = [c.arguments for c in gateway.recorded if c.tool == "submit_aoc"]
    # Nothing was submitted before the approval; afterwards exactly once, with a token.
    assert [bool(a.get("approval_token")) for a in submits] == [True]
    assert len(gateway.world.jobs) == 1
    assert outcome.status == "answered", outcome.state.get("reason")
    assert "64,423,000.00" in outcome.state["markdown"]


def test_what_is_sent_to_anthropic(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Current models refuse a temperature and a forced tool call, and think before they answer."""
    sent: dict[str, Any] = {}
    calls = [{"type": "tool_use", "id": "t1", "name": "Reply", "input": {"word": "yes"}}]

    class Service(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            sent.update(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            answer = {
                "id": "m1", "type": "message", "role": "assistant", "model": sent["model"],
                "content": calls, "stop_reason": "tool_use", "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 1},
            }  # fmt: skip
            body = json.dumps(answer).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: Any) -> None: ...

    class Reply(BaseModel):
        word: str

    def look(run_id: str) -> str:
        """Look a run up."""
        return run_id

    server = HTTPServer(("127.0.0.1", 0), Service)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "invented")
    monkeypatch.delenv("AVK_AGENTS_MODEL_STRONG", raising=False)
    models = ModelFactory(Settings.from_env(tmp_path), provider="anthropic")

    def ask() -> Reply:
        asked = models.structured(
            "planner", Reply, [HumanMessage(content="?")], budget=Budget(), thread_id="t"
        )
        return asyncio.run(asked)[0]

    try:
        assert ask().word == "yes"
        assert sent["model"] == DEFAULT_MODELS["strong"]
        assert "temperature" not in sent and "tool_choice" not in sent and "thinking" not in sent
        assert sent["max_tokens"] >= 16_000
        calls[:] = [{"type": "text", "text": "I would rather not."}]
        with pytest.raises(StructuredOutputError):
            ask()

        calls[:] = [{"type": "text", "text": '{"word": "done"}'}]
        agent = create_agent(
            model=models.for_role("aoc"),
            tools=[look],
            response_format=models.answer_format("aoc", Reply),
        )
        result = asyncio.run(agent.ainvoke({"messages": [HumanMessage(content="?")]}))
        assert result["structured_response"].word == "done"
        assert "tool_choice" not in sent and sent["output_config"]["format"]["schema"]
    finally:
        server.shutdown()
