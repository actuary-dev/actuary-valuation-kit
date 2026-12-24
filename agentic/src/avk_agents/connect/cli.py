"""`avk connect`: put AVK into the MCP settings of a tool, or take it out again."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from avk_agents.mcp_servers import entry_point

from .clients import CLIENTS, Command, ConnectError, Machine, apply, disconnect, plan

SOURCE = "https://github.com/actuary-dev/actuary-valuation-kit/archive/refs/heads/main.zip"
INSTALL = (
    f'uv tool install "actuary-valuation-kit[ui] @ {SOURCE}" '
    f'--with "avk-agents @ {SOURCE}#subdirectory=agentic"'
)
SKILL = Path(__file__).with_name("skill")
# Passed on when the user has set them: a desktop tool does not see a terminal's variables.
PASSED_ON = ("AVK_STUDIO_HOME", "AVK_AGENTS_HOME", "AVK_CACHE_DIR")


def this_command() -> Command:
    if any(part.startswith(("archive-v", "environments-v")) for part in Path(sys.prefix).parts):
        raise ConnectError(
            "AVK is running from uvx's temporary copy, which another tool cannot rely on. "
            f"Install it first, then connect again:\n  {INSTALL}"
        )
    program = entry_point("avk-mcp")
    if program is None:
        raise ConnectError(f"The avk-mcp command is not installed. Install it with:\n  {INSTALL}")
    env = {name: os.environ[name] for name in PASSED_ON if os.environ.get(name)}
    return Command(program, env)


def _agrees(question: str) -> bool:
    try:
        return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _skill(argv: Sequence[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="avk connect skill",
        description="Copy the AVK skill into a coding agent's skills folder.",
    )
    parser.add_argument("folder", type=Path, help="for example .claude/skills or .agents/skills")
    target: Path = parser.parse_args(argv).folder.expanduser() / "avk"
    if target.exists():
        print(f"{target} exists; nothing was changed. Remove it to copy again.", file=sys.stderr)
        return 1
    try:
        shutil.copytree(SKILL, target)
    except OSError as error:
        print(f"The skill was not copied: {error}", file=sys.stderr)
        return 1
    print(f"The AVK skill is in {target}. Start the agent again to use it.")
    return 0


def main(
    argv: Sequence[str] | None = None,
    *,
    machine: Machine | None = None,
    command: Command | None = None,
    agrees: Callable[[str], bool] = _agrees,
) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["mine"]:
        from .own_servers import main as own_servers

        return own_servers(argv[1:])
    if argv[:1] == ["skill"]:
        return _skill(argv[1:])
    parser = argparse.ArgumentParser(
        prog="avk connect",
        description="Give a tool you already use the AVK tools. Shows the change and asks first.",
        epilog="Also: `avk connect skill FOLDER` teaches a coding agent to use AVK, and "
        "`avk connect mine` manages your own MCP servers for the AVK assistant.",
    )
    parser.add_argument("tool", choices=sorted(CLIENTS), help="the tool to connect")
    parser.add_argument("--undo", action="store_true", help="take AVK out of the tool again")
    parser.add_argument("--yes", action="store_true", help="do not ask before writing")
    parser.add_argument("--show", action="store_true", help="show the change and write nothing")
    args = parser.parse_args(argv)
    machine = machine or Machine.this()
    try:
        if args.undo:
            print(disconnect(args.tool, machine))
            return 0
        planned = plan(args.tool, command or this_command(), machine)
        if not planned.changes:
            print(f"{planned.client.label} is already connected. Nothing was changed.")
            return 0
        verb = "replaces the AVK entry in" if planned.replaces else "is added to"
        print(f"This {verb} {planned.path}:\n")
        print(json.dumps(planned.entry, indent=2, ensure_ascii=False) + "\n")
        if args.show:
            return 0
        if not args.yes and not agrees("Write it?"):
            print("Nothing was written. Add --yes to write without asking.")
            return 1
        copy = apply(planned)
    except (ConnectError, OSError) as error:
        print(f"Not connected. {error}", file=sys.stderr)
        return 1
    print(f"Connected. {planned.client.after}")
    if copy is not None:
        print(f"The old settings are kept in {copy}")
    print('Then ask, for example: "Which AVK runs do I have?"')
    print(f"To undo: avk connect {args.tool} --undo")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
