"""The user's own MCP servers: off until switched on, read-only by default, secrets unseen."""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from avk_agents.connect import own_servers
from avk_agents.connect.clients import ConnectError

SERVER = """
import os
from fastmcp import FastMCP
from mcp.types import ToolAnnotations
server = FastMCP("invented")
@server.tool(annotations=ToolAnnotations(readOnlyHint=True))
def rows(count: int) -> dict:
    return {"rows": list(range(count)), "key": os.environ["KEY"][:4]}
@server.tool(annotations=ToolAnnotations(readOnlyHint=False))
def delete(name: str) -> str:
    return "deleted " + name
@server.tool
def silent() -> str:
    return "says nothing about itself"
server.run(transport="stdio", show_banner=False)
"""
SECRET = "open-sesame-1234"


@pytest.fixture
def home(tmp_path: Path) -> Path:
    script = tmp_path / "invented.py"
    script.write_text(SERVER, encoding="utf-8")
    entry = {"command": sys.executable, "args": [str(script)], "env": {"KEY": "${DEMO_KEY}"}}
    write(tmp_path, {"my data": entry, "missing": {"command": "no-such-program-here"}})
    return tmp_path


def write(home: Path, entries: dict[str, Any]) -> None:
    (home / own_servers.FILE).write_text(json.dumps({"mcpServers": entries}), encoding="utf-8")


def test_a_listed_server_is_off_and_nothing_is_started(home: Path) -> None:
    assert [server.on for server in own_servers.servers(home)] == [False, False]

    async def go() -> None:
        async with own_servers.connected(home, {}) as own:
            assert not own.tools and not own.clients and not own.problems

    asyncio.run(go())
    assert own_servers.servers(home / "elsewhere") == []


def test_only_read_only_tools_are_offered_and_one_failure_stops_nothing(home: Path) -> None:
    own_servers.switch(home, "my data", True)
    own_servers.switch(home, "missing", True)

    async def go() -> None:
        async with own_servers.connected(home, {"DEMO_KEY": SECRET}) as own:
            assert [tool.name for tool in own.tools] == ["my_data__rows"]
            assert {tool.tool for tool in own.withheld} == {"delete", "silent"}
            assert set(own.problems) == {"missing"}
            answer = json.loads(await own.call("my_data__rows", {"count": 3}))
            assert answer == {"result": {"rows": [0, 1, 2], "key": SECRET[:4]}}
            long = await own.call("my_data__rows", {"count": 90_000})
            assert len(long) <= 12_000 and "Shortened" in long
            assert "error" in json.loads(await own.call("my_data__rows", {"count": "many"}))
            for name in ("my_data__delete", "delete", "other__rows"):
                with pytest.raises(ConnectError, match="switched on"):
                    await own.call(name, {"name": "x"})

    asyncio.run(go())


def test_a_tool_that_writes_is_offered_once_allowed_by_name(home: Path) -> None:
    own_servers.switch(home, "my data", True, ["delete"])

    async def go() -> None:
        async with own_servers.connected(home, {"DEMO_KEY": SECRET}) as own:
            assert [tool.name for tool in own.tools] == ["my_data__delete", "my_data__rows"]
            assert "deleted x" in await own.call("my_data__delete", {"name": "x"})

    asyncio.run(go())


def test_a_changed_entry_is_off_until_it_is_switched_on_again(home: Path) -> None:
    own_servers.switch(home, "missing", True, ["delete"])
    write(home, {"missing": {"command": "something-else"}})
    (server,) = own_servers.servers(home)
    assert (server.on, server.changed, server.allowed) == (False, True, ())
    assert own_servers.switch(home, "missing", True).on
    assert not own_servers.switch(home, "missing", False).on


def test_a_missing_variable_is_named_and_secrets_are_not_shown(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    own_servers.switch(home, "my data", True)

    async def go() -> dict[str, str]:
        async with own_servers.connected(home, {}) as own:
            return own.problems

    assert "DEMO_KEY" in asyncio.run(go())["my data"]
    remote = {
        "url": f"https://me:{SECRET}@data.example/mcp?key={SECRET}",
        "headers": {"X-Key": SECRET},
    }
    write(home, {"remote": remote})
    (server,) = own_servers.servers(home)
    assert SECRET not in repr(server) + json.dumps(server.view())
    assert server.view()["variables"] == ["X-Key"]
    assert own_servers.main([], home) == 0
    assert SECRET not in capsys.readouterr().out


@pytest.mark.parametrize(
    "entries", [{"a": {}}, {"a": {"command": "x", "url": "y"}}, {"../a": {"command": "x"}}, []]
)
def test_an_entry_that_cannot_work_is_explained(entries: Any, tmp_path: Path) -> None:
    write(tmp_path, entries)
    with pytest.raises(ConnectError):
        own_servers.servers(tmp_path)


def test_the_command_lists_and_switches(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert own_servers.main(["on", "missing"], home) == 0
    assert own_servers.main([], home) == 0
    assert "missing: on" in capsys.readouterr().out
    assert own_servers.main(["on", "nobody"], home) == 1
    assert "no server nobody" in capsys.readouterr().err
    assert own_servers.main([], home / "new") == 0
    assert "No servers yet" in capsys.readouterr().out
