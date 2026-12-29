"""The cached discovery replies and their handoff to the real stdio server."""

import asyncio
import json
import os
import runpy
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from threading import Event
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from avk_agents.connect import front, server

ANSWERS = Path(front.__file__).with_name("answers.json")


def wire(**message: Any) -> bytes:
    return json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n"


class Peer:
    def __init__(self) -> None:
        self.requests: Queue[bytes] = Queue()
        self.replies: Queue[bytes] = Queue()
        self.release = Event()

    def send(self, **message: Any) -> None:
        self.requests.put(wire(**message))

    def receive(self) -> Any:
        return json.loads(self.replies.get(timeout=5))

    def run(self) -> int:
        stdin = SimpleNamespace(buffer=iter(self.requests.get, b""))
        stdout = SimpleNamespace(buffer=SimpleNamespace(write=self.replies.put, flush=lambda: None))
        with patch.object(sys, "stdin", stdin), patch.object(sys, "stdout", stdout):
            return front.main([])


@pytest.fixture
def peer() -> Peer:
    return Peer()


def test_answers_match_the_server() -> None:
    script = Path(__file__).resolve().parents[2] / "scripts/write_mcp_answers.py"
    render = runpy.run_path(str(script))["render"]
    assert ANSWERS.read_text(encoding="utf-8") == render(), (
        "Run python scripts/write_mcp_answers.py"
    )


@pytest.mark.parametrize("version", ["2024-11-05", "unknown"])
def test_discovery_then_byte_for_byte_handoff(
    peer: Peer, monkeypatch: pytest.MonkeyPatch, version: str
) -> None:
    cached = json.loads(ANSWERS.read_bytes())
    early = b'{ "id": "1", "method": "tools/call" }\r\n'
    cursor = wire(id=8, method="tools/list", params={"cursor": "next"})
    later = b'{ "id": 9, "method": "ping" }\r\n'
    tool_reply = b'{ "id": "1", "result": {} }\r\n'
    later_reply = b'{ "id": 9, "result": {} }\r\n'

    def slow_main(argv: list[str]) -> int:
        assert peer.release.wait(5)
        incoming, outgoing = sys.stdin.buffer, sys.stdout.buffer
        assert json.loads(incoming.readline())["id"] == 1
        assert incoming.readline() == early
        assert incoming.readline() == cursor
        # The string ID must pass even while the numeric ID is still marked for suppression.
        outgoing.write(tool_reply[:8])
        outgoing.flush()
        outgoing.write(tool_reply[8:] + wire(id=1, result={}) + wire(id=8, result={"tools": []}))
        outgoing.flush()
        assert incoming.readline() == later
        # A bare list now goes through the real server as well.
        assert incoming.readline() == wire(id=10, method="tools/list")
        outgoing.write(later_reply + wire(id=10, result={"tools": []}))
        outgoing.flush()
        assert incoming.readline() == incoming.readline() == b""
        return 0

    monkeypatch.setattr(server, "main", slow_main)
    with ThreadPoolExecutor() as pool:
        running = pool.submit(peer.run)
        try:
            peer.send(id=0, method="server/discover", params={"_meta": {}})  # Codex asks this first
            assert "error" in peer.receive()  # only then does it go on with initialize
            peer.send(id=1, method="initialize", params={"protocolVersion": version})
            initialize = peer.receive()["result"]
            newest = cached["variants"]["everyday"]["initialize"]["result"]["protocolVersion"]
            assert initialize["protocolVersion"] == (newest if version == "unknown" else version)
            peer.requests.put(early)
            peer.requests.put(cursor)
            for ident, method, key in (
                (3, "prompts/list", "prompts"),
                (4, "resources/list", "resources"),
                (5, "resources/templates/list", "resourceTemplates"),
                (6, "tools/list", "tools"),
            ):
                peer.send(id=ident, method=method, params=None)
                reply = peer.receive()
                assert reply["id"] == ident and key in reply["result"]
            peer.release.set()
            assert peer.replies.get(timeout=5) == tool_reply
            assert peer.receive()["id"] == 8
            peer.requests.put(later)
            peer.send(id=10, method="tools/list")
            assert peer.replies.get(timeout=5) == later_reply
            assert peer.receive()["result"] == {"tools": []}
        finally:
            peer.release.set()
            peer.requests.put(b"")
        assert running.result(timeout=5) == 0


@pytest.mark.parametrize("exception", [SystemExit("Engine missing"), ValueError("Engine missing")])
def test_startup_failure_replies_to_waiting_and_later_requests(
    peer: Peer, monkeypatch: pytest.MonkeyPatch, exception: BaseException
) -> None:
    def broken_main(argv: list[str]) -> int:
        raise exception

    monkeypatch.setattr(server, "main", broken_main)
    expected = (
        "Engine missing"
        if isinstance(exception, SystemExit)
        else "AVK could not start: Engine missing"
    )
    with ThreadPoolExecutor() as pool:
        running = pool.submit(peer.run)
        try:
            peer.send(id=1, method="initialize")
            assert peer.receive()["id"] == 1
            peer.send(id=2, method="tools/call")
            peer.send(id=3, method="tools/list")
            assert peer.receive()["id"] == 3
            error = {"isError": True, "content": [{"type": "text", "text": expected}]}
            assert peer.receive() == json.loads(wire(id=2, result=error))
            peer.send(id=4, method="tools/call")
            assert peer.receive() == json.loads(wire(id=4, result=error))
            peer.send(id=1, method="ping")
            assert peer.receive()["error"]["message"] == expected
        finally:
            peer.requests.put(b"")
        assert running.result(timeout=5) == 1


def test_eof_while_loading(peer: Peer, monkeypatch: pytest.MonkeyPatch) -> None:
    started = Event()

    def slow_main(argv: list[str]) -> int:
        started.set()
        assert peer.release.wait(5)
        assert sys.stdin.buffer.read() == b""
        return 0

    monkeypatch.setattr(server, "main", slow_main)
    with ThreadPoolExecutor() as pool:
        running = pool.submit(peer.run)
        try:
            peer.send(id=1, method="tools/list")
            assert peer.receive()["id"] == 1
            assert started.wait(5)
        finally:
            peer.requests.put(b"")
            peer.release.set()
        assert running.result(timeout=5) == 0


@pytest.mark.integration
def test_installed_stdio_launcher(tmp_path: Path) -> None:
    launcher = Path(sys.executable).with_name("avk-mcp.exe" if os.name == "nt" else "avk-mcp")
    if not launcher.is_file():
        pytest.skip("avk-mcp is not installed beside Python")

    async def call() -> None:
        transport = StdioTransport(
            command=str(launcher),
            args=[],
            env={
                **os.environ,
                "AVK_AGENTS_HOME": str(tmp_path / "assistant"),
                "AVK_STUDIO_HOME": str(tmp_path / "studio"),
            },
        )
        async with Client(transport, timeout=60, init_timeout=60) as client:
            assert any(tool.name == "describe_capabilities" for tool in await client.list_tools())
            result = await client.call_tool("describe_capabilities", {})
            assert result.content

    asyncio.run(call())
