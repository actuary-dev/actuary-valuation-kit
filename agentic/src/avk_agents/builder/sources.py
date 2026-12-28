"""The person's own servers, read by the AI that writes a specification.

It asks in rounds, AVK calls the tools, and what comes back is data. Only servers that the person
switched on for builds are used, and only their read-only tools. The formulas' author and the
second author get the specification, not the servers.
"""

import asyncio
import json
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from avk_agents.builder.shapes import Call

if TYPE_CHECKING:
    from avk_agents.connect.own_servers import OwnTool

ROUNDS = 4
CALLS = 6  # in one round


class Sources:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.problems: list[str] = []  # servers that could not be read, and why

    def tools(self) -> str:
        """The tools with their arguments, in the words of their servers; empty without any."""

        async def look() -> Sequence["OwnTool"]:
            from avk_agents.connect.own_servers import connected

            async with connected(self.home, builds=True) as own:
                self.problems = [f"{name}: {why}" for name, why in own.problems.items()]
                return own.tools

        self.problems = []
        if not (self.home / "mcp.json").is_file():
            return ""
        try:
            tools = asyncio.run(look())
        except Exception as error:  # a build goes on without them
            self.problems = [f"mcp.json: {error}"]
            tools = []
        return "\n".join(
            f"- {tool.name}: {tool.description[:600]} Arguments: {json.dumps(tool.parameters)}"
            for tool in tools
        )

    def read(self, calls: Sequence[Call]) -> list[str]:
        """What the tools returned, or why one did not."""

        async def ask() -> list[str]:
            from avk_agents.connect.own_servers import connected

            async with connected(self.home, builds=True) as own:
                found = []
                for call in calls[:CALLS]:
                    try:
                        given = json.loads(call.arguments or "{}")
                        text = await own.call(call.tool, given)
                    except Exception as error:  # its text can repeat a key
                        text = f"It did not answer ({type(error).__name__})."
                    text = text.replace("</found", "< /found")
                    found.append(f"<found tool={call.tool!r}>\n{text}\n</found>")
                return found

        return asyncio.run(ask())
