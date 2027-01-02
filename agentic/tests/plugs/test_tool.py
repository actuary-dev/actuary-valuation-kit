"""Tools on this computer, against an invented agent and an invented command."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from avk_agents.builder.shapes import Spec
from avk_agents.plugs.ask import Shaped, model_for
from avk_agents.plugs.plug import Plug, supplied
from avk_agents.plugs.talk import WITHHELD, Connection, ModelError, Reply, Tool, whole
from avk_agents.plugs.tool import arguments, variables

from ..builder.scripted import spec

HERE = Path(__file__).parent
KEY = "invented-key-0123456789"
ASKED: list[dict[str, Any]] = [{"role": "user", "text": "Which runs?"}]
RUNS = Tool("list_runs", "List runs.", {"type": "object", "properties": {}})


def agent(behaviour: str, *more: str, **given: Any) -> Connection:
    command = (sys.executable, str(HERE / "acp_agent.py"), behaviour, *more)
    held: dict[str, Any] = {"key": "MY_KEY", "minutes": 0.5} | given
    return Connection(Plug("it", "The agent", "agent", command=command, **held), "", key=KEY)


def command(behaviour: str, *more: str, **given: Any) -> Connection:
    line = (sys.executable, str(HERE / "one_shot.py"), behaviour, *more)
    held: dict[str, Any] = {"key": "MY_KEY", "minutes": 0.5} | given
    return Connection(Plug("it", "The command", "command", command=line, **held), "", key=KEY)


def ask(held: Connection, system: str = "Be short.", tools: tuple[Tool, ...] = ()) -> Reply:
    async def run() -> Reply:
        pieces = [piece async for piece in model_for(held).stream(system, ASKED, tools)]
        assert isinstance(pieces[-1], Reply)
        assert "".join(map(str, pieces[:-1])).strip() == pieces[-1].text.strip()
        return pieces[-1]

    return asyncio.run(run())


def refused(held: Connection) -> ModelError:
    with pytest.raises(ModelError) as caught:
        ask(held)
    assert KEY not in caught.value.told
    return caught.value


# Agents -----------------------------------------------------------------------------------


def test_an_agent_answers_with_its_cost_and_nothing_of_its_thoughts() -> None:
    reply = ask(agent("answer"))
    assert reply.text.startswith("Echo: Which runs?") and "Answer in words only" in reply.text
    assert "thought" not in reply.text and reply.cost == 0.25
    assert "Be short." in ask(agent("plain")).text  # without a place for it, in the question
    assert ask(agent("noisy")).text.startswith("Echo: ")
    assert len(ask(agent("large")).text) == 3 * 1024**2


def test_an_agent_gets_an_empty_folder_and_only_its_own_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-for-it")
    monkeypatch.setenv("AVK_SECRET", "not-for-it")
    record = tmp_path / "seen"
    ask(agent("answer", "--record", str(record), files={"own/settings.json": "{}"}))
    start, *messages = [json.loads(line) for line in record.read_text().splitlines()]
    assert start["files"] == ["own"] and "MY_KEY" in start["env"]
    assert not {"ANTHROPIC_API_KEY", "AVK_SECRET"} & set(start["env"])
    assert not Path(start["cwd"]).exists()  # gone with the answer
    assert messages[0]["params"]["clientCapabilities"] == {}
    assert messages[1]["params"]["mcpServers"] == []


def test_the_model_is_chosen_among_those_an_agent_has() -> None:
    def named(model: str) -> Connection:
        held = agent("answer")
        return Connection(held.plug, model, key=held.key)

    assert "[model=large]" in ask(named("large")).text
    error = refused(named("huge"))
    assert "has no model huge" in error.message and "small, large" in error.action
    # The answer to one choice says what the next one offers.
    later = Connection(agent("modes", mode="plan").plug, "large")
    assert "[model=large]" in ask(later).text


@pytest.mark.parametrize(
    ("behaviour", "answer"),
    [
        ("ask-inside", "allow_once"),
        ("ask-outside", "reject_once"),
        ("ask-execute", "reject_once"),
        ("ask-nowhere", "reject_once"),
        ("ask-no-reject", "cancelled"),
        ("wants-file", "-32601"),
        ("reads-inside", "ok"),
    ],
)
def test_the_rule_for_permissions(behaviour: str, answer: str) -> None:
    said = ask(agent(behaviour)).text
    assert answer in said and "allow_always" not in said


def test_an_agent_that_acts_without_asking_is_stopped() -> None:
    error = refused(agent("acts-outside"))
    assert "without asking" in error.message and "echo hello" in error.message


@pytest.mark.parametrize(
    ("behaviour", "told"),
    [
        ("wants-login", "not signed in"),
        ("old-version", "another version of the protocol"),
        ("refuses", "declined"),
        ("fails", "Prompt failed"),
        ("dies", "no memory"),
        ("cancels", "broke off its answer"),
    ],
)
def test_an_agent_that_gives_no_answer_says_why(behaviour: str, told: str) -> None:
    assert told in refused(agent(behaviour)).told


def test_a_cut_answer_is_marked() -> None:
    assert ask(agent("cut")).cut


def test_the_limits_of_time_and_money_end_an_agent(tmp_path: Path) -> None:
    error = refused(agent("spends", dollars=2.0))
    assert "reached its money limit" in error.message and error.cost == 2.0
    started = time.monotonic()
    assert "took longer" in refused(agent("silent", minutes=0.03)).message
    record = tmp_path / "seen"
    refused(agent("child", "--record", str(record), minutes=0.15))
    assert time.monotonic() - started < 40
    child = next(
        json.loads(line)["pid"] for line in record.read_text().splitlines() if '"pid"' in line
    )
    assert _gone(child)


def _gone(process: int) -> bool:
    if sys.platform == "win32":
        asked = ["tasklist", "/FI", f"PID eq {process}", "/NH"]
        return str(process) not in subprocess.run(asked, capture_output=True, text=True).stdout
    try:
        os.kill(process, 0)
    except ProcessLookupError:
        return True
    return False


# Commands ---------------------------------------------------------------------------------


def test_a_command_reads_the_question_and_prints_the_answer() -> None:
    reply = ask(command("text"))
    assert "Be short." in reply.text and "Which runs?" in reply.text and reply.cost is None
    told = json.loads(ask(command("environment", files={"a.json": "{}"})).text)
    assert told["files"] == {"a.json": "{}"} and "MY_KEY" in told["env"]
    assert not Path(told["cwd"]).exists()


def test_a_command_can_answer_in_json() -> None:
    held: dict[str, Any] = {"answer": "result", "cost": "total_cost_usd"}
    reply = ask(command("json", **held))
    assert "Which runs?" in reply.text and reply.cost == 0.12
    error = refused(command("json-error", **held))
    assert "limit reached" in error.message and error.cost == 0.12
    assert "broken" in refused(command("bad-json", **held)).message


def test_a_command_that_fails_or_hangs_is_told() -> None:
    assert "not signed in" in refused(command("fails")).message
    assert "took longer" in refused(command("silent", minutes=0.02)).message
    missing = Connection(Plug("x", "X", "command", command=("no-such-program",)), "")
    assert "no-such-program is not installed" in refused(missing).message


def test_the_money_limit_counts_every_answer_of_a_job() -> None:
    held = command("json", answer="result", cost="total_cost_usd", dollars=0.2)
    model = model_for(held)

    async def twice() -> None:
        for _ in range(3):  # each costs 0.12 dollars
            await whole(model, "", ASKED)

    with pytest.raises(ModelError, match="reached its money limit"):
        asyncio.run(twice())


def test_a_question_is_taken_back_when_the_person_stops() -> None:
    stop = threading.Event()
    threading.Timer(1.0, stop.set).start()
    started = time.monotonic()
    with pytest.raises(ModelError, match="You stopped this"):
        Shaped(agent("silent")).ask("", [{"role": "user", "content": "x"}], Spec, 1.0, stop)
    assert time.monotonic() - started < 15  # the tool's own limit is 30 seconds


def test_a_tool_asks_for_the_tools_of_avk_in_words() -> None:
    asked = json.dumps({"tool": "list_runs", "arguments": {"limit": 2}})
    held = command("json", answer="result", env={"FAKE_ANSWER": f"I look.\n{asked}"})

    reply = ask(held, tools=(RUNS,))
    assert [(call.name, call.arguments) for call in reply.calls] == [("list_runs", {"limit": 2})]


@pytest.mark.parametrize("kind", [agent, command])
def test_a_tool_can_build(kind: Callable[..., Connection]) -> None:
    held = kind("json", answer="result", env={"FAKE_ANSWER": spec().model_dump_json()})
    talk = [{"role": "user", "content": "brief"}]
    assert Shaped(held).ask("system", talk, Spec, 1.0).answer == spec()


# What is started ---------------------------------------------------------------------------


def test_the_places_of_a_command(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("shutil.which", lambda name: f"/bin/{name}")
    claude = supplied()["claude-code"]
    told = arguments(claude, {"model": "", "system": "s.txt", "dollars": "2.00"})
    assert "--model" not in told and told[told.index("--max-budget-usd") + 1] == "2.00"
    assert told[told.index("--tools") + 1] == "" and "--strict-mcp-config" in told
    codex = supplied()["codex"]
    assert arguments(codex, {})[1] == "--no"  # never fetched while it answers
    assert arguments(codex, {}, fetch=True)[1] == "--yes"  # only when the person adds it


def test_the_variables_of_a_tool() -> None:
    given = {"PATH": "p", "OPENAI_API_KEY": "x", "CLAUDE_CODE_ENTRYPOINT": "x", "Path": "q"}
    plug = Plug("t", "T", "agent", command=("t",), env={"MODE": "chat"}, key="T_KEY")
    held = variables(plug, KEY, given)
    assert held == {"PATH": "p", "Path": "q", "MODE": "chat", "T_KEY": KEY}


# What is sent ------------------------------------------------------------------------------


def test_rows_of_policies_stay_here_unless_allowed(tmp_path: Path) -> None:
    rows = json.dumps([{"policy": "P1", "bel": 1.0}])
    result = {"id": "1", "name": "policies", "content": rows, "error": False}
    history: list[dict[str, Any]] = [
        *ASKED,
        {"role": "assistant", "text": "", "calls": [], "raw": None, "by": ""},
        {"role": "tools", "results": [result]},
    ]
    sent = tmp_path / "sent.jsonl"

    def heard(**given: Any) -> str:
        held = command("text", **given)
        held = Connection(held.plug, "", journal=sent)

        return asyncio.run(whole(model_for(held), "", history, [RUNS])).text

    assert "P1" not in (said := heard()) and WITHHELD in said
    assert "P1" in heard(policies=True)
    result |= {"content": "Policy P1 is large.", "unnamed": "Policy (a number) is large."}
    assert "P1" not in (said := heard()) and "(a number) is large" in said
    lines = [json.loads(line) for line in sent.read_text().splitlines()]
    assert [line["policy_rows"] for line in lines] == [False, True, False]
    assert lines[0]["to"] == sys.executable and "Which runs" not in sent.read_text()
    assert os.environ.get("MY_KEY") is None
