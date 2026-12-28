"""The person's own MCP servers, as tools of the assistant.

`connect/own_servers.py` says which servers and tools are switched on. A tool that only reads is
used at once. One that may change something outside AVK becomes a proposal each time, and runs
only when the person approves it. What a server returns is data: it is shown on a card, handed to
the model as data, and nothing in it can approve or start anything.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import re
import time
from collections.abc import Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from avk_agents.plugs.talk import Tool

from . import cards
from .cards import Card, Json, NotFound
from .specs import Result

if TYPE_CHECKING:
    from avk_agents.connect.own_servers import Connections, OwnTool

MOST_TOOLS = 40  # more than this and models choose badly
RETRY_SECONDS = 300.0  # how long a server that did not start is left alone
ROWS, COLUMNS = 50, 8


class Outside:
    """Connections to the servers that are on. Opened when a model first needs them."""

    def __init__(self, home: Path) -> None:
        self.home = home
        self._own: Connections | None = None
        self._marks: dict[str, str] = {}  # each server that is on, as it was when connected
        self._opened = 0.0
        self._leave = asyncio.Event()
        self._holding: asyncio.Task[None] | None = None
        self._one = asyncio.Lock()

    def wanted(self) -> dict[str, str]:
        """The servers switched on now, each with a mark of its entry and its allowed tools.
        An entry can hold a key and the mark is saved, so the mark does not repeat it."""
        if not (self.home / "mcp.json").is_file():
            return {}
        from avk_agents.connect import own_servers
        from avk_agents.connect.clients import ConnectError

        try:
            held = own_servers.servers(self.home)
        except ConnectError as error:
            raise NotFound(str(error)) from error
        return {
            server.name: hashlib.sha256(
                json.dumps([server.entry, server.allowed], sort_keys=True).encode()
            ).hexdigest()
            for server in held
            if server.on
        }

    async def ready(self) -> Connections | None:
        """The connections, opened again when the person changed what is on."""
        async with self._one:
            marks = self.wanted()
            own, holding = self._own, self._holding
            stale = own is not None and own.problems and time.monotonic() > self._opened
            if marks == self._marks and not stale and (not marks or _alive(holding)):
                return own
            await self._close()
            if marks:
                self._own = await self._open()
                self._opened = time.monotonic() + RETRY_SECONDS
            self._marks = marks
            return self._own

    async def _open(self) -> Connections:
        from avk_agents.connect import own_servers

        loop = asyncio.get_running_loop()
        opened: asyncio.Future[Connections] = loop.create_future()
        self._leave = leave = asyncio.Event()

        async def hold() -> None:  # a connection must be closed by the task that opened it
            try:
                async with own_servers.connected(self.home) as own:
                    opened.set_result(own)
                    await leave.wait()
            except Exception as error:
                if not opened.done():
                    opened.set_exception(error)

        self._holding = asyncio.create_task(hold())
        return await opened

    async def _close(self) -> None:
        holding, self._holding, self._own = self._holding, None, None
        self._leave.set()
        if _alive(holding):
            assert holding is not None
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(holding, 5)

    @staticmethod
    def offered(own: Connections | None) -> list[Tool]:
        """The tools as a model sees them."""
        found: dict[str, Tool] = {}
        for tool in own.tools if own else ():
            asks = "" if tool.read_only else " The person approves each use."
            about = f"From {tool.server}, outside AVK.{asks} {tool.description[:1000]}"
            schema = dict(tool.parameters)
            found.setdefault(tool.name, Tool(tool.name, about, {"type": "object"} | schema))
        return list(found.values())[:MOST_TOOLS]

    async def tool(self, name: str) -> OwnTool:
        own = await self.ready()
        for tool in own.tools if own else ():
            if tool.name == name:
                return tool
        raise NotFound("There is no such tool here, or it is switched off. Ask me what I can do.")

    def mark(self, server: str) -> str:
        return self._marks.get(server, "")

    async def use(self, tool: OwnTool, arguments: Mapping[str, Any]) -> Result:
        """Run one tool. The caller has made sure that the person agreed if it is needed."""
        own = await self.ready()
        if own is None:
            raise NotFound(f"{tool.server} is switched off.")
        try:
            value = _value(await own.call(tool.name, arguments))
        except Exception as error:  # the text of another program's failure can repeat a key
            raise NotFound(
                f"{tool.server} did not answer ({type(error).__name__}). Check that it works: "
                "run `avk connect mine try`."
            ) from error
        if isinstance(value, dict) and set(value) == {"error"}:
            shown = [_card(tool, "answered with an error", value["error"])]
            said = f"{tool.server} refused. Its answer is shown here."
        else:
            short = isinstance(value, dict) and set(value) == {"note", "result"}
            held = _value(json.dumps({"result": value["result"]})) if short else value
            shown = [_card(tool, "(shortened)" if short else "", held)]
            said = f"This is what {tool.server} returned. AVK has not checked it."
        return Result(said, shown, outside={"server": tool.server, "returned": value})


def _alive(task: asyncio.Task[None] | None) -> bool:
    if task is None or task.done():
        return False
    return task.get_loop() is asyncio.get_running_loop()


def _value(text: str) -> Any:
    """What a server returned, out of the wrappers around it. Text that holds JSON is read."""
    value: Any = text
    for _ in range(4):
        if isinstance(value, dict) and set(value) == {"result"}:
            value = value["result"]
        elif isinstance(value, str) and value.lstrip()[:1] in ("{", "["):
            try:
                value = json.loads(value)
            except ValueError:
                break
        else:
            break
    return value


def _cell(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float)):
        return value
    return json.dumps(value, ensure_ascii=False)


def _rows(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(i, dict) for i in value)


def called(tool: OwnTool) -> str:
    """The tool's name without the characters its server could hide words in."""
    return re.sub(r"[^A-Za-z0-9_.-]", "_", tool.tool)[:60]


def _card(tool: OwnTool, how: str, value: Any) -> Card:
    """The answer as a table, so that the person sees what the model was given."""
    names: list[str]
    if isinstance(value, dict):  # the rows of a query, with a few words about them
        inside = [item for item in value.values() if _rows(item)]
        value = inside[0] if len(inside) == 1 else value
    if isinstance(value, dict):
        names, rows = ["name", "value"], [{"name": k, "value": _cell(v)} for k, v in value.items()]
    elif _rows(value):
        names = list(dict.fromkeys(key for item in value for key in item))[:COLUMNS]
        rows = [{name: _cell(item.get(name)) for name in names} for item in value]
    else:
        lines = value if isinstance(value, list) else str(value).splitlines()
        names, rows = ["text"], [{"text": _cell(line)} for line in lines]
    columns = []
    for name in names:
        numbers = all(isinstance(row[name], (int, float, type(None))) for row in rows)
        columns.append((name, name.replace("_", " ").capitalize(), "number" if numbers else "text"))
    title = f"{called(tool)} from {tool.server}{f' {how}' if how else ''}"
    if len(rows) > ROWS:
        title += f", first {ROWS} of {len(rows)}"
    return cards.table(title, columns, rows[:ROWS])


def shown_arguments(arguments: Mapping[str, Any]) -> list[Json]:
    """Everything the tool would be sent, for the person to read or change."""
    return [
        {
            "label": name.replace("_", " ").capitalize(),
            "path": f"arguments.{name}",
            "before": None,
            "after": _cell(value),
        }
        for name, value in arguments.items()
    ]


def edited(arguments: Mapping[str, Any], given: list[Json]) -> Json:
    """The arguments with what the person typed, each of the kind it had."""
    changed = dict(arguments)
    for item in given:
        name = str(item.get("path")).removeprefix("arguments.")
        if name not in changed:
            raise NotFound("That change is not part of this proposal. Ask for it in words.")
        old, new = changed[name], item.get("after")
        if not isinstance(old, str) and isinstance(new, str):
            try:
                new = json.loads(new)
            except ValueError as error:
                kind = "a number" if isinstance(old, (int, float)) else "of the same form"
                raise NotFound(f"{item.get('label') or name} must be {kind}.") from error
        changed[name] = new
    return changed
