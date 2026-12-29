"""Write the stdio startup answers that ship with avk-mcp.

python scripts/write_mcp_answers.py
python scripts/write_mcp_answers.py --check
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastmcp import Client
from mcp.shared.version import SUPPORTED_PROTOCOL_VERSIONS

from avk_agents.config import Settings
from avk_agents.connect import server

ANSWERS = Path(__file__).resolve().parents[1] / "src/avk_agents/connect/answers.json"


async def document(home: Path) -> dict[str, Any]:
    settings = Settings.from_env(home / "assistant")
    tools: dict[str, Any] = {}
    variants = {}
    for mode in ("everyday", "all"):
        for docs in (False, True):
            with patch.object(server, "_docs_commit", return_value="HEAD" if docs else None):
                built = server.build_server(settings, studio=home, everything=mode == "all")
            async with Client(built) as client:
                session = client.session
                results = {
                    "initialize": client.initialize_result,
                    "tools/list": await session.list_tools(),
                    "prompts/list": await session.list_prompts(),
                    "resources/list": await session.list_resources(),
                    "resources/templates/list": await session.list_resource_templates(),
                }
            answers = {
                method: result.model_dump(mode="json", by_alias=True, exclude_none=True)
                for method, result in results.items()
                if result is not None
            }
            names = []
            for tool in answers["tools/list"]["tools"]:
                name = tool["name"]
                if tools.setdefault(name, tool) != tool:
                    raise ValueError(f"Different definitions of {name}")
                names.append(name)
            answers["tools/list"]["tools"] = names
            variants[mode + ("-docs" if docs else "")] = answers
    return {"protocol_versions": SUPPORTED_PROTOCOL_VERSIONS, "tools": tools, "variants": variants}


def render() -> str:
    """One tool or one kind of list to a line, so that a change shows where it is."""
    with tempfile.TemporaryDirectory() as home:
        held = asyncio.run(document(Path(home)))
    parts = [f'"protocol_versions": {json.dumps(held["protocol_versions"])}']
    for name in ("tools", "variants"):
        lines = (f"{json.dumps(k)}: {json.dumps(v, sort_keys=True)}" for k, v in held[name].items())
        parts.append(f'"{name}": {{\n' + ",\n".join(sorted(lines)) + "\n}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    text = render()
    if args.check:
        if not ANSWERS.is_file() or ANSWERS.read_text(encoding="utf-8") != text:
            print(
                "Startup answers are stale. Run python scripts/write_mcp_answers.py",
                file=sys.stderr,
            )
            return 1
    else:
        ANSWERS.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
