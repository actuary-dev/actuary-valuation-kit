"""`avk plug`, with an invented registry and invented tools."""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from avk_agents.plugs.cli import main, registry
from avk_agents.plugs.keys import FileKeys
from avk_agents.plugs.plug import PlugError
from avk_agents.plugs.store import Jobs, Plugs

SECRET = "sk-test-0123456789abcdef"
ONE_SHOT = Path(__file__).with_name("one_shot.py")
LISTED = {
    "agents": [
        {
            "id": "helper",
            "name": "Helper",
            "license": "MIT",
            "distribution": {"npx": {"package": "helper@1.2.3", "args": ["--acp"], "env": {}}},
        },
        {"id": "loose", "name": "L", "distribution": {"npx": {"package": "loose@latest"}}},
        {"id": "binary", "name": "B", "distribution": {"binary": {}}},
    ]
}


def answering(status: int = 200) -> httpx.MockTransport:
    return httpx.MockTransport(lambda _: httpx.Response(status, json=LISTED))


@pytest.fixture
def plugs(tmp_path: Path) -> Plugs:
    return Plugs(tmp_path, keys=FileKeys(tmp_path / "k.json"), environment={})


@pytest.fixture
def run(plugs: Plugs, capsys: pytest.CaptureFixture[str]) -> Callable[..., tuple[int, str]]:
    def run(*argv: str, agrees: bool = True, key: str = "") -> tuple[int, str]:
        code = main(
            argv,
            plugs=plugs,
            agrees=lambda _: agrees,
            ask_key=lambda _: key,
            agents=lambda: registry(answering()),
        )
        shown = capsys.readouterr()
        assert SECRET not in shown.out + shown.err
        return code, shown.out + shown.err

    return run


def test_nothing_is_added_without_a_yes(run: Callable[..., tuple[int, str]], plugs: Plugs) -> None:
    code, told = run("add", "codex", agrees=False)
    assert code == 1 and "Nothing was added" in told and not plugs.held()
    assert "codex-acp@" in told and "not a sandbox" in told and "single policies are left" in told


def test_a_service_is_added_tested_and_removed(
    run: Callable[..., tuple[int, str]], plugs: Plugs
) -> None:
    assert "Paste a key" in run("add", "groq")[1]
    assert run("add", "groq", "--model", "m", "--dollars", "2", key=SECRET)[0] == 0
    held = plugs.connection("groq")
    assert held is not None and held.key == SECRET and held.plug.dollars == 2.0
    assert "write, explain" in run("list")[1]
    assert run("add", "mine", "--address", "http://localhost:9/v1")[1].startswith("Name a model")
    assert run("add", "mine", "--address", "http://localhost:9/v1", "--model", "m")[0] == 0
    assert run("remove", "groq")[0] == 0 and plugs.jobs() == Jobs(write="mine", explain="mine")
    assert "There is no plug called groq" in run("jobs", "--write", "groq")[1]
    assert run("add", "deepseek", "--format", "anthropic", key=SECRET)[0] == 0
    assert plugs.connection("deepseek") is not None  # read back as it was agreed to
    assert "not known to take" in run("add", "groq", "--format", "anthropic", key=SECRET)[1]


def test_a_tool_of_your_own_is_added_and_answers(run: Callable[..., tuple[int, str]]) -> None:
    line = f'"{sys.executable}" "{ONE_SHOT}" text'
    assert run("add", "echo", "--command", line)[0] == 0
    assert "never sees the code" in run("jobs")[1]
    assert "at least one other AI" in run("jobs", "--second", "others", "--check", "echo")[1]
    assert run("add", "again", "--command", line)[0] == 0  # the one saved last has the jobs
    told = run("jobs", "--second", "others", "--check", "echo")[1]
    assert "Second check: echo" in told and "check" in run("list")[1]
    code, told = run("test", "again")
    assert code == 0 and "again answered. Five small tasks follow." in told
    assert "did not use a tool" in told and "It did not keep to the form" in told
    assert "again is not offered to write new products." in told
    assert "Write: -" in run("jobs")[1] and "Second check: echo" in run("jobs")[1]


def test_the_registry_offers_exact_versions_only(run: Callable[..., tuple[int, str]]) -> None:
    assert list(registry(answering())) == ["helper"]
    code, told = run("list", "--agents")
    assert code == 0 and "helper@1.2.3" in told and "loose" not in told
    assert "licence: MIT" in run("add", "helper", agrees=False)[1]
    assert "Neither AVK nor the public registry" in run("add", "binary")[1]
    with pytest.raises(PlugError, match="cannot be read now"):
        registry(answering(500))
