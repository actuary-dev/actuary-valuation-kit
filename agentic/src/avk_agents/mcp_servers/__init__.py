"""MCP servers (plan section 6). Each subpackage has a plain service class whose methods are the
tools (testable in process) and a `server.py` that wraps it with FastMCP."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

SERVER_ENTRY_POINTS = {
    "actuarial-data": "avk-data-mcp",
    "valuation-engine": "avk-engine-mcp",
    "methodology-docs": "avk-docs-mcp",
}


def entry_point(name: str) -> str | None:
    """The installed console script `name`, preferring the one beside this interpreter.

    `shutil.which` alone finds a script only when its folder is on PATH (as under `uv run`);
    a process started with the virtual environment's interpreter directly would miss it, or
    find another environment's copy first.
    """
    scripts = Path(sys.executable).parent
    for candidate in (f"{name}.exe", name) if sys.platform == "win32" else (name,):
        if (scripts / candidate).is_file():
            return str(scripts / candidate)
    return shutil.which(name)
