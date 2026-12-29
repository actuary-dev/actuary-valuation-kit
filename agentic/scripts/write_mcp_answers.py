"""Write the stdio startup answers that ship with avk-mcp.

python scripts/write_mcp_answers.py
python scripts/write_mcp_answers.py --check
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastmcp import Client
from mcp.shared.memory import create_client_server_memory_streams
from mcp.shared.message import SessionMessage
from mcp.shared.version import SUPPORTED_PROTOCOL_VERSIONS
from mcp.types import JSONRPCMessage, JSONRPCRequest

from avk_agents.config import Settings
from avk_agents.connect import server

ANSWERS = Path(__file__).resolve().parents[1] / "src/avk_agents/connect/answers.json"


async def first_try(built: Any) -> dict[str, Any]:
    """What the server says to `server/discover`, which the client library cannot ask."""
    logging.disable(logging.WARNING)  # the library warns at length about a question it cannot know
    asked = JSONRPCRequest(jsonrpc="2.0", id=0, method="server/discover", params={"_meta": {}})
    async with create_client_server_memory_streams() as ((answers, questions), (read, write)):
        low = built._mcp_server
        running = asyncio.create_task(low.run(read, write, low.create_initialization_options()))
        await questions.send(SessionMessage(JSONRPCMessage(asked)))
        told = await answers.receive()
        running.cancel()
    logging.disable(logging.NOTSET)
    if isinstance(told, Exception):
        raise told
    said = told.message.model_dump(mode="json", by_alias=True, exclude_none=True)
    return {key: said[key] for key in ("result", "error") if key in said}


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
                method: {"result": result.model_dump(mode="json", by_alias=True, exclude_none=True)}
                for method, result in results.items()
                if result is not None
            }
            answers["server/discover"] = await first_try(built)
            names = []
            for tool in answers["tools/list"]["result"]["tools"]:
                name = tool["name"]
                if tools.setdefault(name, tool) != tool:
                    raise ValueError(f"Different definitions of {name}")
                names.append(name)
            answers["tools/list"]["result"]["tools"] = names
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
