"""A tool installed on this computer: an agent that speaks the Agent Client Protocol, or a command
that answers one question.

AVK wants words from a tool and nothing else. Each answer runs in a new empty folder that is deleted
afterwards, with a short list of system variables and the one key that belongs to the tool. AVK
offers it no file and no terminal service, allows only what stays inside its folder, and stops it
when it reports anything else. This is not a sandbox: a tool runs with the person's own rights, and
the protocol leaves it to the tool to ask first."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections.abc import AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from avk_agents.plugs.plug import RUNNERS, Plug
from avk_agents.plugs.talk import Clock, Model, ModelError, Record, Reply, Tool, cleaned

# What a program needs to start, find its login and reach the network through the person's proxy.
PASSED = (
    ("PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "OS", "TERM", "SHELL")
    + ("HOME", "USER", "LOGNAME", "USERNAME", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "LANG")
    + ("APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "LC_ALL")
    + ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR")
    + ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR")
    + ("NODE_EXTRA_CA_CERTS", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
)
LINE = 32 * 1024 * 1024  # the longest message a tool may send, in bytes
VERSION = 1  # of the protocol
LOGIN = -32000  # the protocol's error for a tool that is not signed in
SIGN_IN = "Give its key in AI settings, or set it up outside AVK, then try again."
WORDS_ONLY = (
    "Answer in words only. Use no tools, read no files, run no commands and search nothing: "
    "everything you need is here."
)
WITHIN = ("read", "edit", "search", "think", "switch_mode")  # these may stay inside the folder


class Outside(ModelError):
    """AVK stopped a tool that began to act outside its folder."""


class Declined(ModelError):
    """The tool ended the turn without an answer."""


def variables(plug: Plug, key: str | None, given: Mapping[str, str]) -> dict[str, str]:
    """The environment of a tool: what every program needs, its settings and its own key."""
    kept = {k: v for k, v in given.items() if k.upper() in PASSED}
    return kept | dict(plug.env) | ({plug.key: key} if plug.key and key else {})


def found(program: str) -> str:
    path = shutil.which(program)
    if path is None:
        raise ModelError(f"The program {program} is not installed.", "Install it, then try again.")
    return path


def arguments(plug: Plug, values: Mapping[str, str], *, fetch: bool = False) -> list[str]:
    """The command with its places filled in. A place without a value goes, with the option that
    names it. A runner may fetch a package only while the person tests the plug."""
    program, *rest = plug.command
    told = [found(program)]
    if Path(program).stem.lower() in RUNNERS:
        told.append("--yes" if fetch else "--no")
    for part in rest:
        name = part.strip("{}") if re.fullmatch(r"\{\w+\}", part) else ""
        if name in values and not values[name]:
            if told[-1].startswith("-"):
                told.pop()
            continue
        told.append(values.get(name, part))
    return told


async def end(process: asyncio.subprocess.Process) -> None:
    """Stop a tool and everything it started."""
    if sys.platform == "win32":
        if process.returncode is None:
            taskkill = Path(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "taskkill.exe")
            ended = await asyncio.create_subprocess_exec(
                *(taskkill, "/PID", str(process.pid), "/T", "/F"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            await ended.wait()
    else:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    if process.returncode is None:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
    await process.wait()


class ToolModel(Model):
    """What an agent and a command share: a folder, a process, its limits and its end."""

    def _told(self, system: str) -> str:
        return system if self.need.probe else f"{system}\n\n{WORDS_ONLY}"

    @asynccontextmanager
    async def _running(
        self, system: str
    ) -> AsyncIterator[tuple[asyncio.subprocess.Process, Path, Path]]:
        """The started tool, its empty folder and the file with its messages of errors."""
        held = self.connection
        with tempfile.TemporaryDirectory(prefix="avk-tool-", ignore_cleanup_errors=True) as outer:
            folder, log = Path(outer, "work").resolve(), Path(outer, "errors.txt")
            folder.mkdir()
            for name, text in held.plug.files.items():
                path = folder / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            asked = Path(outer, "system.txt")
            asked.write_text(self._told(system), encoding="utf-8")
            values = {"model": held.model, "system": str(asked), "dollars": f"{self.left():.2f}"}
            with log.open("wb") as errors:
                try:
                    process = await asyncio.create_subprocess_exec(
                        *arguments(held.plug, values, fetch=self.need.fetch),
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=errors,
                        cwd=folder,
                        env=variables(held.plug, held.key, os.environ),
                        limit=LINE,
                        start_new_session=sys.platform != "win32",
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                except OSError as error:
                    told = f"{held.plug.name} could not be started: {error.strerror}."
                    raise ModelError(told) from error
                try:
                    yield process, folder, log
                finally:
                    await asyncio.shield(end(process))

    def _failed(self, said: str, log: Path, cost: float = 0.0) -> ModelError:
        """The end of a tool that gave no answer, with its own last words."""
        if not said.strip():
            tail = log.read_bytes()[-2000:].decode("utf-8", errors="replace").strip()
            said = tail.splitlines()[-1] if tail else "it said nothing"
        if "missing packages" in said:  # npx, which may not download now
            told = f"{self.connection.plug.name} is not downloaded."
            return ModelError(told, "Test it in AI settings: that downloads it.")
        told = cleaned(said, self.connection.key)
        return ModelError(f"{self.connection.plug.name} gave no answer: {told}.", "", cost=cost)


def spoken(history: Sequence[Record]) -> str:
    """The conversation as one text. The last message is the one to answer."""
    if len(history) == 1:
        return str(history[0]["text"])
    parts = [f"<{item['role']}>\n{item['text']}\n</{item['role']}>" for item in history]
    return "\n\n".join([*parts, "Answer the last message as the assistant."])


class CommandModel(ToolModel):
    """A tool that reads one question from stdin and prints one answer."""

    async def _ask(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        if tools:
            raise ModelError("A command has no tool calls.", no_tools=True)
        plug, clock = self.connection.plug, Clock(self.connection)
        question = spoken(history)
        if "{system}" not in plug.command:
            question = f"{self._told(system)}\n\n{question}"
        async with self._running(system) as (process, _, log):
            try:
                async with asyncio.timeout(clock.left()):
                    said, _ = await process.communicate(question.encode())
            except TimeoutError as error:
                raise clock.over() from error
            text, cost, failed = self._read(said.decode("utf-8", errors="replace"))
            if failed or process.returncode or not text.strip():
                raise self._failed(text, log, cost or 0.0)
        yield text
        yield Reply(text, cost=cost)

    def _read(self, said: str) -> tuple[str, float | None, bool]:
        """The answer, its cost and whether the tool calls it a failure."""
        plug = self.connection.plug
        if not plug.answer:
            return said, None, False
        try:
            told = json.loads(said)
            cost = told.get(plug.cost) if plug.cost else None
            return str(told[plug.answer]), cost and float(cost), bool(told.get("is_error"))
        except (ValueError, KeyError, TypeError, AttributeError):
            return said, None, True


# The Agent Client Protocol ----------------------------------------------------------------


class AgentModel(ToolModel):
    """An agent asked through version 1 of the protocol: JSON messages, one on each line."""

    async def _ask(
        self, system: str, history: Sequence[Record], tools: Sequence[Tool]
    ) -> AsyncIterator[str | Reply]:
        if tools:
            raise ModelError("An agent is told about tools in words.", no_tools=True)
        async with self._running(system) as (process, folder, log):
            line = Line(self, process, folder, log)
            hello = await line.call(
                "initialize",
                {
                    "protocolVersion": VERSION,
                    "clientCapabilities": {},  # no files and no terminal from AVK
                    "clientInfo": {"name": "avk", "title": "Actuary Valuation Kit", "version": "1"},
                },
            )
            name = self.connection.plug.name
            if hello.get("protocolVersion") != VERSION:
                raise ModelError(f"{name} speaks another version of the protocol.", "Update it.")
            able = (hello.get("agentCapabilities") or {}).get("sessionCapabilities") or {}
            request: dict[str, Any] = {"cwd": str(folder), "mcpServers": []}
            question, system = spoken(history), self._told(system)
            if able.get("systemPrompt") is not None:
                words = [{"type": "text", "text": system}]
                request["systemPrompt"] = {"mode": "append", "content": words}
            else:
                question = f"{system}\n\n{question}"
            session = await line.call("session/new", request)
            held = str(session["sessionId"])
            await self._choose(line, held, session)
            text = ""
            prompt = {"sessionId": held, "prompt": [{"type": "text", "text": question}]}
            async for told in line.exchange("session/prompt", prompt):
                if "stopReason" in told:
                    stop = told["stopReason"]
                    break
                text += told["text"]
                yield told["text"]
            if stop == "refusal":
                raise Declined(
                    f"{name} declined to answer this.", "Word it differently.", cost=line.cost or 0
                )
            if stop == "cancelled":
                raise Declined(f"{name} broke off its answer.", "retry", cost=line.cost or 0)
            if not text.strip():
                raise self._failed("", log, line.cost or 0.0)
            yield Reply(text, cut=stop.startswith("max_"), cost=line.cost)

    async def _choose(self, line: Line, session: str, told: Mapping[str, Any]) -> None:
        """Set the model and the mode, where the agent offers them."""
        for category, wanted in (
            ("mode", self.connection.plug.mode),
            ("model", self.connection.model),
        ):
            if not wanted:
                continue
            for option in told.get("configOptions") or []:
                if option.get("category") != category or option.get("type") != "select":
                    continue
                values = _values(option.get("options") or [])
                if wanted not in values:
                    if category == "mode":
                        break
                    raise ModelError(
                        f"{self.connection.plug.name} has no model {cleaned(wanted, None)}.",
                        f"It has: {', '.join(values[:12])}.",
                    )
                setting = {"sessionId": session, "configId": option["id"], "value": wanted}
                told = {**told, **await line.call("session/set_config_option", setting)}
                break


def _values(options: Sequence[Mapping[str, Any]]) -> list[str]:
    return [
        str(item["value"])
        for option in options
        for item in (option["options"] if "options" in option else [option])
    ]


class Line:
    """The messages between AVK and one agent."""

    def __init__(
        self, model: ToolModel, process: asyncio.subprocess.Process, folder: Path, log: Path
    ) -> None:
        self.model, self.process, self.folder, self.log = model, process, folder, log
        self.plug, self.clock = model.connection.plug, Clock(model.connection)
        self.sent = 0
        self.calls: dict[object, dict[str, Any]] = {}  # what the agent says it does
        self.cost: float | None = None  # US dollars so far, where the agent tells

    async def _send(self, message: Mapping[str, Any]) -> None:
        assert self.process.stdin is not None
        try:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}).encode() + b"\n")
            async with asyncio.timeout(self.clock.left()):
                await self.process.stdin.drain()
        except TimeoutError as error:
            raise self.clock.over() from error
        except ConnectionError as error:
            raise await self._ended() from error

    async def _ended(self) -> ModelError:
        with contextlib.suppress(TimeoutError):  # so that its last words are written
            async with asyncio.timeout(2):
                await self.process.wait()
        return self.model._failed("", self.log, self.cost or 0.0)

    async def _next(self) -> dict[str, Any]:
        """The next message. A line that is not one, such as a greeting, is passed over."""
        assert self.process.stdout is not None
        while True:
            try:
                async with asyncio.timeout(self.clock.left()):
                    line = await self.process.stdout.readline()
            except TimeoutError as error:
                raise self.clock.over() from error
            except ValueError as error:  # longer than any message may be
                raise ModelError(f"{self.plug.name} sent a message that is too long.") from error
            if not line:
                raise await self._ended()
            with contextlib.suppress(ValueError):
                message = json.loads(line)
                if isinstance(message, dict):
                    return message

    async def call(self, method: str, params: Mapping[str, Any]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        async for told in self.exchange(method, params):
            result = told
        return result

    async def exchange(
        self, method: str, params: Mapping[str, Any]
    ) -> AsyncIterator[dict[str, Any]]:
        """Send a request; the text that arrives before its result, then the result."""
        self.sent += 1
        number = self.sent
        await self._send({"id": number, "method": method, "params": params})
        while True:
            message = await self._next()
            asked = message.get("method")
            if asked is None:
                if message.get("id") != number:
                    continue
                if error := message.get("error"):
                    raise self._refused(error)
                yield message.get("result") or {}
                return
            given = message.get("params") or {}
            if "id" in message:
                await self._answer(message["id"], str(asked), given)
            elif asked == "session/update":
                if text := self._update(given.get("update") or {}):
                    yield {"text": text}

    def _refused(self, error: Mapping[str, Any]) -> ModelError:
        if error.get("code") == LOGIN:
            return ModelError(f"{self.plug.name} is not signed in.", SIGN_IN)
        data = error.get("data")
        more = data.get("message") or data.get("details") if isinstance(data, dict) else data
        said = f"{error.get('message', '')} {more or ''}"
        return self.model._failed(said, self.log, self.cost or 0.0)

    async def _answer(self, number: object, asked: str, given: Mapping[str, Any]) -> None:
        """AVK's rule for what an agent asks: only a permission, and only inside its folder."""
        if asked != "session/request_permission":
            refusal = {"code": -32601, "message": "AVK does not offer this."}
            await self._send({"id": number, "error": refusal})
            return
        wanted = "allow_once" if inside(given.get("toolCall") or {}, self.folder) else "reject_once"
        options = given.get("options") or []
        option = next((o["optionId"] for o in options if o.get("kind") == wanted), None)
        outcome = (
            {"outcome": "cancelled"}
            if option is None
            else {"outcome": "selected", "optionId": option}
        )
        await self._send({"id": number, "result": {"outcome": outcome}})

    def _update(self, update: Mapping[str, Any]) -> str:
        """The text of an update. An agent that acts outside its folder unasked is stopped."""
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content") or {}
            return str(content.get("text", "")) if content.get("type") == "text" else ""
        if kind == "usage_update" and (cost := update.get("cost")):
            if cost.get("currency") == "USD":
                self.cost = float(cost.get("amount") or 0)
            if self.cost and self.cost >= self.model.left():
                raise self.model.used_up(self.cost)
        if kind not in ("tool_call", "tool_call_update"):
            return ""
        call = self.calls.setdefault(update.get("toolCallId"), {"kind": "other"})
        call |= {name: value for name, value in update.items() if value is not None}
        if call.get("status") in ("in_progress", "completed") and outside(call, self.folder):
            told = cleaned(call.get("title") or call["kind"], None)
            raise Outside(
                f"AVK stopped {self.plug.name}: without asking, it began to act outside its "
                f"folder ({told}).",
                "Switch its own tools off, or choose another AI.",
                cost=self.cost or 0.0,
            )
        return ""


def _places(call: Mapping[str, Any], folder: Path) -> list[bool]:
    """For each place an action names: whether it lies inside the folder."""
    found = []
    for place in call.get("locations") or []:
        path = str(place.get("path", ""))
        if path.startswith("file:"):
            path = unquote(urlsplit(path).path)
            path = path.lstrip("/") if re.match(r"/[A-Za-z]:", path) else path
        found.append(bool(path) and (folder / path).resolve().is_relative_to(folder))
    return found


def inside(call: Mapping[str, Any], folder: Path) -> bool:
    """Whether a permission may be given: reading or editing, at named places, all of them in the
    tool's own folder."""
    places = _places(call, folder)
    return call.get("kind") in ("read", "edit") and bool(places) and all(places)


def outside(call: Mapping[str, Any], folder: Path) -> bool:
    """Whether an action that has begun is one AVK would not have allowed."""
    return call["kind"] not in WITHIN or not all(_places(call, folder))
