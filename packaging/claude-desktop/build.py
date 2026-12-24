"""Build the Claude Desktop extension: one file that adds the AVK tools to Claude Desktop.

    uv run --project agentic python packaging/claude-desktop/build.py

The file holds the two AVK wheels, a lock of everything they need and a manifest. Claude Desktop
installs the rest with uv. The build ends with a trial: it unpacks the file into a temporary
folder and starts it with the manifest's own command. Claude Desktop's settings are not touched.
"""

import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tomllib
from pathlib import Path
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REPOSITORY = "https://github.com/actuary-dev/actuary-valuation-kit"
SERVER = '''"""Start the AVK tools for Claude Desktop."""

from avk_agents.connect.server import main

if __name__ == "__main__":
    raise SystemExit(main())
'''
MANIFEST: dict[str, Any] = {
    "manifest_version": "0.4",
    "name": "actuary-valuation-kit",
    "display_name": "Actuary Valuation Kit",
    "description": "Run, compare and explain life insurance valuations on this computer.",
    "long_description": (
        "Ask in plain words. AVK runs the valuation on this computer and Claude reports the "
        "figures: the language model never works one out itself. What the tools answer becomes "
        "part of your conversation with Claude, so follow your company's rules before you use "
        "real policy data.\n\nThe first start downloads the Python packages and can take "
        "several minutes."
    ),
    "author": {"name": "Actuary Valuation Kit contributors", "url": REPOSITORY},
    "repository": {"type": "git", "url": REPOSITORY + ".git"},
    "documentation": REPOSITORY + "/blob/main/docs/connect.md",
    "support": REPOSITORY + "/issues",
    "license": "Apache-2.0",
    "icon": "icon.png",
    "keywords": ["actuarial", "life insurance", "valuation", "IFRS 17"],
    "server": {
        "type": "uv",
        "entry_point": "server.py",
        "mcp_config": {
            "command": "uv",
            "args": ["run", "--locked", "--directory", "${__dirname}", "server.py"],
        },
    },
}


def uv(*args: str, cwd: Path) -> None:
    environment = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    subprocess.run(["uv", *args], cwd=cwd, env=environment, check=True)


def stage(folder: Path) -> tuple[str, str]:
    """Everything but the manifest; the version and the supported Pythons."""
    for project in (ROOT, ROOT / "agentic"):
        uv("build", "-q", "--wheel", "--out-dir", str(folder / "wheels"), cwd=project)
    (folder / "wheels" / ".gitignore").unlink(missing_ok=True)
    (engine,) = (folder / "wheels").glob("actuary_valuation_kit-*.whl")
    (agents,) = (folder / "wheels").glob("avk_agents-*.whl")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    (folder / "pyproject.toml").write_text(
        f"""[project]
name = "avk-claude-desktop"
version = "{project["version"]}"
description = "The AVK tools for Claude Desktop"
requires-python = "{project["requires-python"]}"
dependencies = ["actuary-valuation-kit", "avk-agents"]

[tool.uv]
package = false

[tool.uv.sources]
actuary-valuation-kit = {{ path = "wheels/{engine.name}" }}
avk-agents = {{ path = "wheels/{agents.name}" }}
""",
        encoding="utf-8",
    )
    (folder / "server.py").write_text(SERVER, encoding="utf-8")
    shutil.copy(HERE / "icon.png", folder)
    shutil.copy(ROOT / "LICENSE", folder)
    uv("lock", "-q", cwd=folder)
    return project["version"], project["requires-python"]


async def tools(folder: Path, home: Path) -> list[dict[str, str]]:
    """Start the server in `folder` the way the manifest says, and use it once."""
    from fastmcp import Client
    from fastmcp.client.transports import StdioTransport

    config = MANIFEST["server"]["mcp_config"]
    environment = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    environment |= {"AVK_AGENTS_HOME": str(home), "AVK_STUDIO_HOME": str(home / "studio")}
    transport = StdioTransport(
        config["command"],
        [part.replace("${__dirname}", str(folder)) for part in config["args"]],
        env=environment,
        cwd=str(home),
        log_file=home / "server.log",
    )
    async with Client(transport, init_timeout=900) as client:
        listed = await client.list_tools()
        await client.call_tool("describe_capabilities", {"product": "TERM"})
    return [{"name": tool.name, "description": tool.description or ""} for tool in listed]


def pack(folder: Path, target: Path) -> None:
    """The same files give the same bytes: sorted names and one fixed time."""
    with ZipFile(target, "w") as archive:
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            name = path.relative_to(folder).as_posix()
            if not name.startswith((".venv/", "__pycache__/")):
                archive.writestr(
                    ZipInfo(name, (1980, 1, 1, 0, 0, 0)), path.read_bytes(), ZIP_DEFLATED, 9
                )


def main() -> int:
    parser = argparse.ArgumentParser(description="Build the Claude Desktop extension file.")
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "claude-desktop")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="avk-ext-", ignore_cleanup_errors=True) as temporary:
        staged, installed, home = (Path(temporary) / n for n in ("staged", "installed", "home"))
        for folder in (staged, installed, home):
            folder.mkdir()
        print("Building the wheels and the lock", flush=True)
        version, pythons = stage(staged)
        print("Reading the tools from the server", flush=True)
        manifest = MANIFEST | {
            "version": version,
            "tools": asyncio.run(tools(staged, home)),
            "tools_generated": True,  # `use_tool` reaches more
            "compatibility": {
                "platforms": ["win32", "darwin", "linux"],
                "runtimes": {"python": pythons},
            },
        }
        text = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
        (staged / "manifest.json").write_text(text, encoding="utf-8")
        target = args.out / f"actuary-valuation-kit-{version}.mcpb"
        pack(staged, target)
        print("Trying the finished file in a temporary folder", flush=True)
        with ZipFile(target) as archive:
            archive.extractall(installed)
        began = time.monotonic()
        listed = asyncio.run(tools(installed, home))
        if listed != manifest["tools"]:
            print("The installed extension lists other tools than its manifest", file=sys.stderr)
            return 1
        print(
            f"{target} ({target.stat().st_size / 1e6:.1f} MB): installed, started and answered "
            f"with {len(listed)} tools in {time.monotonic() - began:.0f} s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
