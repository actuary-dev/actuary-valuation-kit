"""`avk connect`: every tool's file and format, the copy kept, and the way back. Only temporary
folders are used; the settings of the computer running the tests are never read or written."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from avk import start

from avk_agents.connect import cli, clients
from avk_agents.connect.clients import CLIENTS, Command, Machine

COMMAND = Command("/opt/avk/bin/avk-mcp", {"AVK_CACHE_DIR": "/data/kernels"})
FILES = {
    "claude-desktop": ".config/Claude/claude_desktop_config.json",
    "claude-code": ".claude.json",
    "cursor": ".cursor/mcp.json",
    "vscode": ".copilot/mcp-config.json",
    "opencode": ".config/opencode/opencode.json",
    "gemini-cli": ".gemini/settings.json",
}


# Where each tool's own documentation puts the file: one place, or one for each system. Read on
# 25 December 2026. Cursor's page could not be read that day: its address led to another site.
DOCUMENTED: dict[str, tuple[str, str | dict[str, str]]] = {
    "claude-desktop": (
        "https://modelcontextprotocol.io/docs/develop/connect-local-servers",
        {
            "darwin": "Library/Application Support/Claude/claude_desktop_config.json",
            "linux": ".config/Claude/claude_desktop_config.json",
            "win32": "AppData/Roaming/Claude/claude_desktop_config.json",
        },
    ),
    "claude-code": ("https://code.claude.com/docs/en/settings", ".claude.json"),
    "cursor": ("https://cursor.com/docs/mcp", ".cursor/mcp.json"),
    "vscode": (
        "https://code.visualstudio.com/docs/agents/reference/mcp-configuration",
        ".copilot/mcp-config.json",
    ),
    "opencode": ("https://opencode.ai/docs/config", ".config/opencode/opencode.json"),
    "gemini-cli": ("https://geminicli.com/docs/reference/configuration", ".gemini/settings.json"),
}
# A variable that moves the file, where the tool documents one, and the file below its folder.
MOVED = {
    # https://code.claude.com/docs/en/claude-directory
    "claude-code": ("CLAUDE_CONFIG_DIR", ".claude.json"),
    "vscode": ("COPILOT_HOME", "mcp-config.json"),
    "gemini-cli": ("GEMINI_CLI_HOME", ".gemini/settings.json"),
}


@pytest.mark.parametrize("system", ["darwin", "linux", "win32"])
@pytest.mark.parametrize("tool", sorted(CLIENTS))
def test_the_settings_file_is_where_the_tool_documents_it(
    tool: str, system: str, tmp_path: Path
) -> None:
    _, places = DOCUMENTED[tool]
    place = places if isinstance(places, str) else places[system]
    assert CLIENTS[tool].file(Machine(tmp_path, {}, system)) == tmp_path / place
    if tool in MOVED:
        variable, below = MOVED[tool]
        elsewhere = tmp_path / "elsewhere"
        machine = Machine(tmp_path, {variable: str(elsewhere)}, system)
        assert CLIENTS[tool].file(machine) == elsewhere / below


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path, {}, "linux")


def connect(tool: str, machine: Machine, *options: str) -> int:
    def never(question: str) -> bool:
        raise AssertionError("asked although --yes was given")

    return cli.main([tool, *options], machine=machine, command=COMMAND, agrees=never)


def held(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("tool", sorted(CLIENTS))
def test_connect_and_undo_leave_no_trace_on_a_new_computer(tool: str, machine: Machine) -> None:
    path = machine.home / FILES[tool]
    assert connect(tool, machine, "--yes") == 0
    entry = held(path)
    for key in CLIENTS[tool].keys:
        entry = entry[key]
    assert COMMAND.program in str(entry["avk"]["command"])
    assert COMMAND.env in entry["avk"].values()
    assert connect(tool, machine, "--undo") == 0
    assert not path.exists() and not clients._backups(path)


@pytest.mark.parametrize("tool", sorted(CLIENTS))
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_undo_gives_the_old_file_back_byte_for_byte(
    tool: str, newline: str, machine: Machine
) -> None:
    path = machine.home / FILES[tool]
    path.parent.mkdir(parents=True, exist_ok=True)
    other = {"theme": "dark ✓", CLIENTS[tool].keys[0]: {}, "zoom": 1.50}
    old = json.dumps(other, indent=4, ensure_ascii=False).replace("\n", newline).encode()
    path.write_bytes(old)
    assert connect(tool, machine, "--yes") == 0
    new = path.read_bytes()
    assert new != old and (b"\r\n" in new) == (newline == "\r\n")
    assert held(path)["theme"] == "dark ✓"
    (copy,) = clients._backups(path)
    assert copy.read_bytes() == old
    assert connect(tool, machine, "--undo") == 0
    assert path.read_bytes() == old


def test_undo_keeps_what_changed_since(machine: Machine) -> None:
    path = machine.home / FILES["cursor"]
    path.parent.mkdir(parents=True)
    path.write_text('{"mcpServers": {"files": {"command": "files"}}}', encoding="utf-8")
    connect("cursor", machine, "--yes")
    settings = held(path)
    settings["mcpServers"]["mail"] = {"command": "mail"}
    path.write_text(json.dumps(settings), encoding="utf-8")
    connect("cursor", machine, "--undo")
    assert set(held(path)["mcpServers"]) == {"files", "mail"}


def test_connecting_again_changes_nothing_and_a_new_place_replaces_the_entry(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    path = machine.home / FILES["claude-code"]
    path.write_text('{"projects": {}}', encoding="utf-8")
    old = path.read_bytes()
    connect("claude-code", machine, "--yes")
    first = path.read_bytes()
    capsys.readouterr()
    assert connect("claude-code", machine, "--yes") == 0
    assert "already connected" in capsys.readouterr().out
    assert path.read_bytes() == first and len(clients._backups(path)) == 1
    moved = Command("/new/avk-mcp", {})
    assert cli.main(["claude-code", "--yes"], machine=machine, command=moved) == 0
    assert "replaces the AVK entry" in capsys.readouterr().out
    assert held(path)["mcpServers"]["avk"]["command"] == "/new/avk-mcp"
    connect("claude-code", machine, "--undo")
    assert path.read_bytes() == old


def test_nothing_is_written_without_a_yes(
    machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    path = machine.home / FILES["gemini-cli"]
    asked: list[str] = []

    def no(question: str) -> bool:
        asked.append(question)
        return False

    assert cli.main(["gemini-cli"], machine=machine, command=COMMAND, agrees=no) == 1
    shown = capsys.readouterr().out
    assert asked and str(path) in shown and COMMAND.program in shown
    assert connect("gemini-cli", machine, "--show") == 0
    assert not path.parent.exists()


@pytest.mark.parametrize("text", ['{\n  // my note\n  "mcp": {}\n}', "{", "[]", '{"mcp": 3}'])
def test_a_file_avk_cannot_keep_intact_is_left_alone(
    text: str, machine: Machine, capsys: pytest.CaptureFixture[str]
) -> None:
    path = (machine.home / FILES["opencode"]).with_suffix(".jsonc")
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    assert connect("opencode", machine, "--yes") == 1
    assert path.read_text(encoding="utf-8") == text
    assert list(path.parent.iterdir()) == [path]
    assert "Not connected" in capsys.readouterr().err


def test_opencode_before_version_2_keeps_its_own_layout(machine: Machine) -> None:
    path = machine.home / FILES["opencode"]
    path.parent.mkdir(parents=True)
    old = '{\n  "mcp": {\n    "files": {\n      "type": "local"\n    }\n  }\n}\n'
    path.write_bytes(old.encode())
    connect("opencode", machine, "--yes")
    entry = held(path)["mcp"]["avk"]
    assert entry["enabled"] is True and entry["timeout"] == 60_000
    connect("opencode", machine, "--undo")
    assert path.read_bytes() == old.encode()


def test_a_change_between_showing_and_writing_is_not_overwritten(machine: Machine) -> None:
    path = machine.home / FILES["cursor"]
    planned = clients.plan("cursor", COMMAND, machine)
    path.parent.mkdir()
    path.write_text("{}", encoding="utf-8")
    with pytest.raises(clients.ConnectError, match="changed in the meantime"):
        clients.apply(planned)
    assert path.read_text(encoding="utf-8") == "{}"


def test_settings_folders_follow_the_platform_and_its_variables(tmp_path: Path) -> None:
    def file(tool: str, platform: str, **env: str) -> Path:
        return CLIENTS[tool].file(Machine(tmp_path, env, platform))

    name = "claude_desktop_config.json"
    mac = tmp_path / "Library" / "Application Support" / "Claude" / name
    assert file("claude-desktop", "darwin") == mac
    roaming = str(tmp_path / "R")
    local = tmp_path / "L"
    windows = {"APPDATA": roaming, "LOCALAPPDATA": str(local)}
    assert file("claude-desktop", "win32", **windows) == tmp_path / "R" / "Claude" / name
    packaged = local / "Packages" / "Claude_abc" / "LocalCache" / "Roaming" / "Claude"
    packaged.mkdir(parents=True)
    assert file("claude-desktop", "win32", **windows) == packaged / name
    assert file("vscode", "linux", COPILOT_HOME=str(local)) == local / "mcp-config.json"
    assert file("claude-code", "linux", CLAUDE_CONFIG_DIR=str(local)) == local / ".claude.json"


def test_a_temporary_uvx_copy_is_not_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "prefix", str(Path("/cache/uv/archive-v0/x1")))
    with pytest.raises(clients.ConnectError, match="uv tool install"):
        cli.this_command()


def test_both_packages_name_one_source() -> None:
    assert cli.SOURCE == start.SOURCE
