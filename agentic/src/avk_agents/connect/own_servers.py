"""The user's own MCP servers (databases, drives, chat, spreadsheets) for the assistant.

`<home>/mcp.json` is a standard `mcpServers` file, so an entry can be pasted from any server's
instructions. An entry with a `url` and an `openapi` description is an ordinary web API: each of
its operations becomes a tool, and a GET counts as read-only. A server listed there does nothing
until the user switches it on, and then offers only the tools it declares read-only; the user can
allow others by name. A server whose entry changes is off again until the user looks at it. What a
server returns is data from outside: callers must fence it and never follow instructions in it. A
build uses a server only if the user said so when they switched it on, and then only its read-only
tools, for nobody watches a build.

    async with connected(home) as own:
        own.tools                                   # offered tools, named <server>__<tool>
        await own.call("warehouse__query", {...})   # compact JSON text of limited size
        own.problems                                # servers that did not start, and why
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
from fastmcp import Client, FastMCP
from fastmcp.client.transports import (
    ClientTransport,
    FastMCPTransport,
    SSETransport,
    StdioTransport,
    StreamableHttpTransport,
)
from fastmcp.utilities.openapi import HTTPRoute
from mcp.types import TextContent, ToolAnnotations

from avk_agents.plugs.files import fingerprint, replace_text

from .clients import ConnectError
from .server import personal_settings, result_text

FILE = "mcp.json"
SWITCHES = "mcp-switches.json"
START_SECONDS = 30.0
CALL_SECONDS = 60.0
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,40}$")
_VARIABLE = re.compile(r"\$\{(\w+)(?::-([^}]*))?\}")


@dataclass(frozen=True)
class OwnServer:
    name: str
    entry: Mapping[str, Any] = field(repr=False)  # may hold secrets: never shown or logged
    on: bool
    allowed: tuple[str, ...]  # tools allowed although not declared read-only
    changed: bool  # it was on, and its entry has changed since
    builds: bool = False  # the AI that writes products may use it too

    def view(self) -> dict[str, Any]:
        """What may be shown: no arguments, addresses' queries or values of variables."""
        url = urlsplit(str(self.entry.get("url", "")))
        return {
            "name": self.name,
            "runs": self.entry.get("command") or f"{url.scheme}://{url.hostname}{url.path}",
            "variables": sorted({**self.entry.get("env", {}), **self.entry.get("headers", {})}),
            "on": self.on,
            "changed": self.changed,
            "allowed": list(self.allowed),
            "builds": self.builds,
        }


def _json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ConnectError(f"{path} cannot be read as JSON: {error}") from error
    if not isinstance(value, dict):
        raise ConnectError(f"{path} must hold one JSON object.")
    return value


def servers(home: Path) -> list[OwnServer]:
    """The servers of `<home>/mcp.json` with their switches; a new one is off."""
    path = home / FILE
    entries = _json(path).get("mcpServers", {})
    switches = _json(home / SWITCHES)
    if not isinstance(entries, dict):
        raise ConnectError(f"`mcpServers` in {path} must be an object of servers.")
    found = []
    for name, entry in entries.items():
        if not _NAME.match(name):
            raise ConnectError(f"{path}: use a short name of letters and digits, not {name!r}.")
        if not isinstance(entry, dict) or ("command" in entry) == ("url" in entry):
            raise ConnectError(f"{path}: {name} needs either a `command` or a `url`.")
        switch = switches.get(name, {})
        same = switch.get("entry") == fingerprint(entry)
        found.append(
            OwnServer(
                name,
                entry,
                on=bool(switch.get("on")) and same,
                allowed=tuple(switch.get("allowed", ())) if same else (),
                changed=bool(switch.get("on")) and not same,
                builds=bool(switch.get("builds")) and same,
            )
        )
    return found


def _named(home: Path, held: Sequence[OwnServer], name: str) -> OwnServer:
    for server in held:
        if server.name == name:
            return server
    known = ", ".join(sorted(server.name for server in held)) or "none yet"
    raise ConnectError(f"There is no server {name} in {home / FILE} (it lists: {known}).")


def switch(
    home: Path, name: str, on: bool, allowed: Sequence[str] = (), *, builds: bool = False
) -> OwnServer:
    """Switch a server on or off. `allowed` replaces the tools allowed beyond read-only, and
    `builds` lets the AI that writes products read from it."""
    held = _named(home, servers(home), name)
    switches = _json(home / SWITCHES)
    switches[name] = {
        "on": on,
        "entry": fingerprint(held.entry),
        "allowed": sorted(set(allowed)) if on else [],
        "builds": on and builds,
    }
    replace_text(home / SWITCHES, json.dumps(switches, indent=2) + "\n")
    return next(server for server in servers(home) if server.name == name)


def _filled(value: Any, env: Mapping[str, str]) -> Any:
    """`${NAME}` and `${NAME:-default}` from the environment, so that keys stay out of files."""

    def variable(match: re.Match[str]) -> str:
        name, default = match.groups()
        found = env.get(name) or default
        if found is None:
            raise ConnectError(f"Set the environment variable {name} and start AVK again.")
        return found

    if isinstance(value, str):
        return _VARIABLE.sub(variable, value)
    if isinstance(value, dict):
        return {key: _filled(item, env) for key, item in value.items()}
    return [_filled(item, env) for item in value] if isinstance(value, list) else value


def _transport(entry: Mapping[str, Any], env: Mapping[str, str]) -> ClientTransport:
    filled = _filled(dict(entry), env)
    if "command" in filled:
        return StdioTransport(
            filled["command"],
            list(filled.get("args", [])),
            env=dict(filled.get("env", {})),
            cwd=filled.get("cwd"),
        )
    if "openapi" in filled:
        return FastMCPTransport(_api(filled))
    kind = SSETransport if filled.get("type") == "sse" else StreamableHttpTransport
    return kind(filled["url"], headers=dict(filled.get("headers", {})))


def _api(entry: Mapping[str, Any]) -> FastMCP:
    """A web API as a server: one tool for each operation of its OpenAPI description."""
    where, headers = str(entry["openapi"]), dict(entry.get("headers", {}))
    try:
        if where.startswith(("https://", "http://")):
            told = httpx.get(where, headers=headers, timeout=START_SECONDS).raise_for_status().text
        else:
            told = Path(where).expanduser().read_text(encoding="utf-8")
        described = json.loads(told)
    except (OSError, ValueError, httpx.HTTPError) as error:
        raise ConnectError(
            f"The API's description cannot be read as JSON ({type(error).__name__})."
        ) from error

    def mark(route: HTTPRoute, tool: Any) -> None:
        tool.annotations = ToolAnnotations(readOnlyHint=route.method == "GET")

    client = httpx.AsyncClient(base_url=entry["url"], headers=headers, timeout=CALL_SECONDS)
    return FastMCP.from_openapi(described, client, mcp_component_fn=mark, validate_output=False)


@dataclass(frozen=True)
class OwnTool:
    name: str  # <server>__<tool>, in the characters every model accepts
    server: str
    tool: str
    description: str
    parameters: Mapping[str, Any]
    read_only: bool


@dataclass
class Connections:
    tools: list[OwnTool] = field(default_factory=list)
    withheld: list[OwnTool] = field(default_factory=list)  # may change data; not allowed
    problems: dict[str, str] = field(default_factory=dict)
    clients: dict[str, Client[Any]] = field(default_factory=dict, repr=False)
    builds: bool = False  # for a build, which nobody watches: no text of a failure is passed on

    async def call(self, name: str, arguments: Mapping[str, Any]) -> str:
        """Run one offered tool. A withheld or unknown tool is refused here, whoever asks."""
        tool = next((tool for tool in self.tools if tool.name == name), None)
        if tool is None:
            raise ConnectError(f"{name} is not one of the tools you switched on.")
        result = await self.clients[tool.server].call_tool(
            tool.tool, dict(arguments), timeout=CALL_SECONDS, raise_on_error=False
        )
        if result.is_error and self.builds:
            raise ConnectError(f"{name} answered with an error.")
        if result.structured_content is not None:
            value: Any = result.structured_content
        else:
            value = "\n".join(p.text for p in result.content if isinstance(p, TextContent))
        return result_text({"error": value} if result.is_error else {"result": value})


def _reason(error: BaseException) -> str:
    """The kind of failure only: messages of other programs can repeat a key."""
    if isinstance(error, ConnectError):
        return str(error)
    if isinstance(error, TimeoutError):
        return f"It did not answer within {START_SECONDS:.0f} seconds."
    if isinstance(error, FileNotFoundError):
        return "Its command was not found. Install it, or give the full path."
    return f"It did not start ({type(error).__name__}). Try its command in a terminal."


@asynccontextmanager
async def connected(
    home: Path, env: Mapping[str, str] = os.environ, *, builds: bool = False, only: str = ""
) -> AsyncIterator[Connections]:
    """Connections to every server that is on, for `builds` to those that a build may read, or to
    `only` one, on or off. One that fails is reported, not raised."""
    own = Connections(builds=builds)

    async def start(server: OwnServer) -> None:
        try:
            client: Client[Any] = Client(_transport(server.entry, env), timeout=CALL_SECONDS)
            async with asyncio.timeout(START_SECONDS):
                await client.__aenter__()  # type: ignore[no-untyped-call]
                own.clients[server.name] = client
                offered = await client.list_tools()
        except Exception as error:
            own.problems[server.name] = _reason(error)
            return
        for tool in offered:
            read_only = bool(tool.annotations and tool.annotations.readOnlyHint)
            name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{server.name}__{tool.name}")[:64]
            described = OwnTool(
                name,
                server.name,
                tool.name,
                tool.description or "",
                tool.inputSchema,
                read_only,
            )
            usable = read_only or (tool.name in server.allowed and not builds)
            (own.tools if usable else own.withheld).append(described)

    try:
        held = servers(home)
        used = [s for s in held if s.on and (s.builds or not builds)]
        if only:
            used = [_named(home, held, only)]
        await asyncio.gather(*(start(server) for server in used))
        own.tools.sort(key=lambda tool: tool.name)
        yield own
    finally:
        closing = (
            client.__aexit__(None, None, None)  # type: ignore[no-untyped-call]
            for client in own.clients.values()
        )
        await asyncio.gather(*closing, return_exceptions=True)


# `avk connect mine` ---------------------------------------------------------------------------


async def _try(home: Path, name: str) -> None:
    async with connected(home, only=name) as own:
        for tool in own.tools:
            print(f"  {tool.name}" + ("" if tool.read_only else "  (may change data; allowed)"))
        for tool in own.withheld:
            print(f"  {tool.name}  not offered: it may change data. Allow it: --allow {tool.tool}")
        for name, reason in own.problems.items():
            print(f"  {name}: {reason}")


def main(argv: Sequence[str], home: Path | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="avk connect mine",
        description="Your own MCP servers for the AVK assistant. Each is off until you switch it "
        "on, and then offers only the tools it declares read-only.",
    )
    parser.add_argument("action", nargs="?", choices=("list", "on", "off", "try"), default="list")
    parser.add_argument("name", nargs="?", help="the server, as it is named in the file")
    parser.add_argument(
        "--allow", action="append", default=[], metavar="TOOL", help="also offer this tool"
    )
    parser.add_argument(
        "--builds", action="store_true", help="let the AI that writes products read from it too"
    )
    args = parser.parse_args(argv)
    home = home or personal_settings(os.environ).home
    try:
        if args.action in ("on", "off"):
            if args.name is None:
                parser.error(f"name the server to switch {args.action}")
            held = switch(home, args.name, args.action == "on", args.allow, builds=args.builds)
            also = " A build may read from it too." if held.builds else ""
            print(f"{args.name} is {args.action}.{also}")
        elif args.action == "try":
            asyncio.run(_try(home, args.name or ""))
        else:
            listed = servers(home)
            if not listed:
                print(f"No servers yet. Put them in {home / FILE}, for example:")
                print('  {"mcpServers": {"files": {"command": "...", "args": ["..."]}}}')
            for server in listed:
                view = server.view()
                on = "on, also for builds" if server.builds else "on"
                state = on if server.on else "changed, so off" if server.changed else "off"
                print(f"  {server.name}: {state}  ({view['runs']})")
    except ConnectError as error:
        print(error, file=sys.stderr)
        return 1
    return 0
