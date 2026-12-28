"""The MCP settings of popular tools: where each keeps them and how an AVK entry reads.

Nothing here writes without being asked: `plan` works out the new file, the caller shows it and
then calls `apply`, which keeps a copy of the old file beside it. `disconnect` takes the entry
out again. Files and formats follow each tool's own documentation (`docs/connect.md` links it).
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ENTRY = "avk"
BACKUP = "avk-backup"
Entry = dict[str, Any]


class ConnectError(Exception):
    """A reason the settings were left alone, with what to do instead."""


@dataclass(frozen=True)
class Machine:
    """Where this computer keeps settings; tests give a temporary folder."""

    home: Path
    env: Mapping[str, str]
    platform: str = sys.platform

    @classmethod
    def this(cls) -> Machine:
        return cls(Path.home(), os.environ)

    def folder(self, variable: str, default: Path) -> Path:
        return Path(self.env[variable]) if self.env.get(variable) else default


@dataclass(frozen=True)
class Command:
    program: str
    env: Mapping[str, str]


@dataclass(frozen=True)
class Client:
    label: str
    file: Callable[[Machine], Path]
    entry: Callable[[Command], Entry]
    after: str
    keys: tuple[str, ...] = ("mcpServers",)  # where the servers are in the file


def _claude_desktop(machine: Machine) -> Path:
    name = "claude_desktop_config.json"
    if machine.platform == "win32":
        # The packaged app reads its own private copy of the roaming folder.
        local = machine.folder("LOCALAPPDATA", machine.home / "AppData" / "Local")
        for folder in sorted(local.glob("Packages/Claude_*/LocalCache/Roaming/Claude")):
            return folder / name
        return machine.folder("APPDATA", machine.home / "AppData" / "Roaming") / "Claude" / name
    if machine.platform == "darwin":
        return machine.home / "Library" / "Application Support" / "Claude" / name
    return machine.folder("XDG_CONFIG_HOME", machine.home / ".config") / "Claude" / name


def _claude_code(machine: Machine) -> Path:
    return machine.folder("CLAUDE_CONFIG_DIR", machine.home) / ".claude.json"


def _opencode(machine: Machine) -> Path:
    folder = machine.folder("XDG_CONFIG_HOME", machine.home / ".config") / "opencode"
    commented = folder / "opencode.jsonc"
    return commented if commented.is_file() else folder / "opencode.json"


def _plain(command: Command) -> Entry:
    return {"command": command.program, "args": [], "env": dict(command.env)}


def _opencode_entry(command: Command) -> Entry:
    return {
        "type": "local",
        "command": [command.program],
        "environment": dict(command.env),
        "timeout": {"startup": 60_000},
    }


CLIENTS: dict[str, Client] = {
    "claude-desktop": Client(
        "Claude Desktop", _claude_desktop, _plain, "Quit Claude Desktop fully and open it again."
    ),
    "claude-code": Client(
        "Claude Code",
        _claude_code,
        lambda command: {"type": "stdio", **_plain(command)},
        "Start a new Claude Code session; /mcp shows the server.",
    ),
    "cursor": Client(
        "Cursor",
        lambda machine: machine.home / ".cursor" / "mcp.json",
        _plain,
        "Restart Cursor.",
    ),
    "vscode": Client(
        "VS Code (GitHub Copilot)",
        lambda machine: (
            machine.folder("COPILOT_HOME", machine.home / ".copilot") / "mcp-config.json"
        ),
        lambda command: {"type": "stdio", **_plain(command), "tools": ["*"]},
        "Start a new chat in VS Code and choose the AVK tools.",
    ),
    "opencode": Client(
        "OpenCode", _opencode, _opencode_entry, "Start OpenCode again.", ("mcp", "servers")
    ),
    "gemini-cli": Client(
        "Gemini CLI",
        lambda machine: (
            machine.folder("GEMINI_CLI_HOME", machine.home) / ".gemini" / "settings.json"
        ),
        _plain,
        "Start Gemini CLI again; /mcp shows the server.",
    ),
}


@dataclass(frozen=True)
class Plan:
    client: Client
    path: Path
    before: bytes | None  # None: there is no file yet
    after: bytes
    entry: Entry  # with the keys it goes under, as it is shown to the user
    replaces: bool  # an AVK entry is there and differs

    @property
    def changes(self) -> bool:
        return self.before != self.after


def _parse(raw: bytes, path: Path, wanted: str) -> dict[str, Any]:
    if not raw.strip():
        return {}
    try:
        settings = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as error:
        raise ConnectError(
            f"{path} has comments or an error in it, so it was left alone. {wanted}"
        ) from error
    if not isinstance(settings, dict):
        raise ConnectError(f"{path} is not a settings file AVK understands. {wanted}")
    return settings


def _format(settings: dict[str, Any], before: bytes | None) -> bytes:
    """The settings as JSON, with the indent, line ends and byte-order mark the file had."""
    text = (before or b"").decode("utf-8-sig", errors="replace")
    first = next((line for line in text.splitlines()[1:] if line.strip()), "  ")
    indent = first[: len(first) - len(first.lstrip())] or "  "
    out = json.dumps(settings, indent=indent, ensure_ascii=False)
    if before is None or text.endswith("\n") or not text:
        out += "\n"
    if "\r\n" in text:
        out = out.replace("\n", "\r\n")
    return (b"\xef\xbb\xbf" if (before or b"").startswith(b"\xef\xbb\xbf") else b"") + out.encode()


def _keys(client: Client, settings: dict[str, Any]) -> tuple[str, ...]:
    """Where the servers are. OpenCode before version 2 names them directly under `mcp`."""
    if client.keys != ("mcp", "servers"):
        return client.keys
    held = settings.get("mcp")
    if isinstance(held, dict) and "servers" not in held:
        if any(isinstance(item, dict) and "type" in item for item in held.values()):
            return ("mcp",)
    return client.keys


def _nested(keys: tuple[str, ...], entry: Entry) -> Entry:
    shown: Entry = {ENTRY: entry}
    for key in reversed(keys):
        shown = {key: shown}
    return shown


def _servers(settings: dict[str, Any], keys: tuple[str, ...], path: Path) -> dict[str, Any]:
    held = settings
    for key in keys:
        held = held.setdefault(key, {})
        if not isinstance(held, dict):
            raise ConnectError(f"`{key}` in {path} is not a list of servers; nothing was changed.")
    return held


def _read(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise ConnectError(f"{path} cannot be read ({error.strerror}).") from error


def plan(name: str, command: Command, machine: Machine) -> Plan:
    client = CLIENTS[name]
    path = client.file(machine)
    before = _read(path)
    entry = client.entry(command)
    by_hand = "Add this yourself:\n" + json.dumps(_nested(client.keys, entry), indent=2)
    settings = _parse(before or b"", path, by_hand)
    keys = _keys(client, settings)
    if keys == ("mcp",):  # OpenCode before version 2: one number, and 5 seconds when left out
        entry = {**entry, "timeout": 60_000, "enabled": True}
    servers = _servers(settings, keys, path)
    held = servers.get(ENTRY)
    if held == entry and before is not None:
        return Plan(client, path, before, before, _nested(keys, entry), False)
    servers[ENTRY] = entry
    after = _format(settings, before)
    return Plan(client, path, before, after, _nested(keys, entry), held is not None)


def _write(path: Path, data: bytes) -> None:
    """Replace the file in one step, so that a tool never reads half of it."""
    target = path.resolve()  # a linked settings file stays a link
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.")
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
        if target.exists():
            os.chmod(temporary, target.stat().st_mode)
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _backups(path: Path) -> list[Path]:
    return sorted(path.parent.glob(f"{path.name}.{BACKUP}-*"))


def _backup(path: Path, data: bytes) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    copy = path.with_name(f"{path.name}.{BACKUP}-{stamp}")
    number = 1
    while copy.exists():
        number += 1
        copy = path.with_name(f"{path.name}.{BACKUP}-{stamp}-{number}")
    _write(copy, data)
    return copy


def _unchanged(path: Path, seen: bytes | None) -> None:
    if _read(path) != seen:
        raise ConnectError(f"{path} changed in the meantime; nothing was written. Try again.")


def apply(planned: Plan) -> Path | None:
    """Write the planned file; the copy of the old one, if there was one."""
    _unchanged(planned.path, planned.before)
    copy = None if planned.before is None else _backup(planned.path, planned.before)
    _write(planned.path, planned.after)
    return copy


def disconnect(name: str, machine: Machine) -> str:
    """Take the entry out; what was done, in words.

    If nothing else has changed since AVK was connected, the old file comes back byte for byte.
    Otherwise only the AVK entry goes, and everything changed since stays."""
    client = CLIENTS[name]
    path = client.file(machine)
    now = _read(path)
    settings = _parse(now or b"", path, f"Remove `{ENTRY}` from it yourself.")
    keys = _keys(client, settings)
    servers = _servers(settings, keys, path)
    if now is None or ENTRY not in servers:
        return f"{client.label} is not connected to AVK; nothing was changed."
    entry = servers.pop(ENTRY)
    for copy in reversed(_backups(path)):
        old = copy.read_bytes()
        try:
            held = _parse(old, copy, "")
            before = _servers(held, keys, copy)
        except ConnectError:
            continue
        if ENTRY in before:
            continue  # made when an earlier AVK entry was replaced
        before[ENTRY] = entry
        if _format(held, old) == now:
            _write(path, old)
            return f"{path} is as it was before AVK was connected."
        break
    if not servers:  # leave no empty section that was not there
        _prune(settings, keys)
    if not settings and not _backups(path):
        path.unlink()
        return f"{path} held only the AVK entry and was removed."
    _backup(path, now)
    _write(path, _format(settings, now))
    return f"The AVK entry was taken out of {path}. Everything else in it stays."


def _prune(settings: dict[str, Any], keys: tuple[str, ...]) -> None:
    for depth in range(len(keys), 0, -1):
        parent = settings
        for key in keys[: depth - 1]:
            parent = parent[key]
        if parent[keys[depth - 1]]:
            return
        del parent[keys[depth - 1]]
