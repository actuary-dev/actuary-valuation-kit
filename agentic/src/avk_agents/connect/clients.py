"""The MCP settings of popular tools: where each keeps them and how an AVK entry reads.

Nothing here writes without being asked: `plan` works out the new file, the caller shows it and
then calls `apply`, which keeps a copy of the old file beside it. `disconnect` takes the entry
out again. Files and formats follow each tool's own documentation (`docs/connect.md` links it).
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import tomllib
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


def _codex_entry(command: Command) -> Entry:
    entry = {**_plain(command), "startup_timeout_sec": 60}
    if not command.env:
        del entry["env"]
    return entry


CLIENTS: dict[str, Client] = {
    "codex": Client(
        "Codex",
        lambda machine: machine.folder("CODEX_HOME", machine.home / ".codex") / "config.toml",
        _codex_entry,
        "Start Codex again. The first time, wait until /mcp shows the server before you ask.",
        ("mcp_servers",),
    ),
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

    def shown(self) -> str:
        if self.path.suffix == ".toml":
            return _toml_block(self.entry["mcp_servers"][ENTRY])
        return json.dumps(self.entry, indent=2, ensure_ascii=False)


# Codex keeps its settings in TOML, with comments that people write. AVK never writes that file
# anew: it adds one block of text or cuts it out, and `_check_toml` compares the result first.


def _toml_block(entry: Entry) -> str:
    def quoted(value: str) -> str:
        return json.dumps(value, ensure_ascii=False)

    block = f"[mcp_servers.avk]\ncommand = {quoted(entry['command'])}\nargs = []\n"
    block += "startup_timeout_sec = 60"
    if "env" in entry:
        env = ", ".join(f"{key} = {quoted(value)}" for key, value in entry["env"].items())
        block += "\nenv = { " + env + " }"
    return block


def _toml_prefix(raw: bytes) -> bytes:
    """The text with an empty line at its end, for the block to follow."""
    if not raw.removeprefix(b"\xef\xbb\xbf") or raw.endswith((b"\n\n", b"\n\r\n")):
        return raw
    newline = b"\r\n" if b"\r\n" in raw else b"\n"
    return raw + (newline if raw.endswith(b"\n") else newline * 2)


def _cut_toml(raw: bytes, path: Path, wanted: str) -> bytes:
    """The text without the AVK tables. A comment above the table that follows stays."""

    def boundary(offset: int) -> bool:
        # Inside a multiline value the text before this line cannot parse on its own.
        try:
            tomllib.loads(raw[:offset].decode("utf-8-sig"))
        except ValueError:
            return False
        return True

    start = None
    for match in re.finditer(rb"(?m)(?:^|\A\xef\xbb\xbf)([ \t]*\[[^\n]*)", raw):
        offset = match.start(1)
        if not boundary(offset):
            continue
        header = match[1].removesuffix(b"\r").decode()
        avk = tomllib.loads(header).get("mcp_servers", {}).get(ENTRY)
        if avk == {}:
            start = offset
        elif start is not None and avk is None:
            comments = re.search(rb"(?m)(?:^[ \t]*\#[^\n]*\n)+\Z", raw[start:offset])
            end = start + comments.start() if comments else offset
            while end < offset and not boundary(end):
                end = raw.index(b"\n", end) + 1
            return raw[:start] + raw[end:]
    if start is not None:
        return raw[:start]
    raise ConnectError(f"{path} was left alone. {wanted}")


def _check_toml(raw: bytes, settings: Entry, path: Path, wanted: str) -> None:
    """Refuse a new text that says anything else than `settings`."""
    parsed = _parse(raw, path, wanted, toml=True)
    if settings.get("mcp_servers") == {} and "mcp_servers" not in parsed:
        del settings["mcp_servers"]  # The parent may have existed only through the AVK table.
    if parsed != settings:
        raise ConnectError(f"{path} was left alone. {wanted}")


def _parse(raw: bytes, path: Path, wanted: str, *, toml: bool = False) -> Entry:
    if not raw.strip():
        return {}
    try:
        settings = (tomllib.loads if toml else json.loads)(raw.decode("utf-8-sig"))
    except ValueError as error:
        problem = "could not be read" if toml else "has comments or an error in it"
        raise ConnectError(f"{path} {problem}, so it was left alone. {wanted}") from error
    if toml and not isinstance(settings.get("mcp_servers", {}), dict):
        raise ConnectError(f"{path} was left alone. {wanted}")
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
    toml = name == "codex"
    block = _toml_block(entry) if toml else json.dumps(_nested(client.keys, entry), indent=2)
    by_hand = "Add this yourself:\n" + block
    raw = before or b""
    settings = _parse(raw, path, by_hand, toml=toml)
    keys = _keys(client, settings)
    if keys == ("mcp",):  # OpenCode before version 2: one number, and 5 seconds when left out
        entry = {**entry, "timeout": 60_000, "enabled": True}
    servers = _servers(settings, keys, path)
    held = servers.get(ENTRY)
    rest = _cut_toml(raw, path, by_hand) if toml and held is not None else raw
    if held == entry and before is not None:
        return Plan(client, path, before, before, _nested(keys, entry), False)
    servers[ENTRY] = entry
    if toml:
        newline = b"\r\n" if b"\r\n" in raw else b"\n"
        after = _toml_prefix(rest) + block.encode().replace(b"\n", newline)
        if not raw.removeprefix(b"\xef\xbb\xbf") or raw.endswith(b"\n"):
            after += newline
        _check_toml(after, settings, path, by_hand)
    else:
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
    toml = name == "codex"
    wanted = f"Remove `{ENTRY}` from it yourself."
    now = _read(path)
    settings = _parse(now or b"", path, wanted, toml=toml)
    keys = _keys(client, settings)
    servers = _servers(settings, keys, path)
    if now is None or ENTRY not in servers:
        return f"{client.label} is not connected to AVK; nothing was changed."
    entry = servers.pop(ENTRY)
    after = _cut_toml(now, path, wanted) if toml else b""
    if toml:
        _check_toml(after, settings, path, wanted)
    for copy in reversed(_backups(path)):
        old = copy.read_bytes()
        try:
            held = _parse(old, copy, "", toml=toml)
            before = _servers(held, keys, copy)
        except ConnectError:
            continue
        if ENTRY in before:
            continue  # made when an earlier AVK entry was replaced
        before[ENTRY] = entry
        if toml:
            unchanged = after == _toml_prefix(old) and now.startswith(after)
        else:
            unchanged = _format(held, old) == now
        if unchanged:
            _write(path, old)
            return f"{path} is as it was before AVK was connected."
        break
    if not toml and not servers:  # leave no empty section that was not there
        _prune(settings, keys)
    if not settings and not after.removeprefix(b"\xef\xbb\xbf") and not _backups(path):
        path.unlink()
        return f"{path} held only the AVK entry and was removed."
    _backup(path, now)
    _write(path, after if toml else _format(settings, now))
    return f"The AVK entry was taken out of {path}. Everything else in it stays."


def _prune(settings: dict[str, Any], keys: tuple[str, ...]) -> None:
    for depth in range(len(keys), 0, -1):
        parent = settings
        for key in keys[: depth - 1]:
            parent = parent[key]
        if parent[keys[depth - 1]]:
            return
        del parent[keys[depth - 1]]
