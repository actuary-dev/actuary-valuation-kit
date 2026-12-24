"""The WP2 MCP surface in memory and through the installed stdio entry point."""

import asyncio
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from avk_agents.config import Settings
from avk_agents.mcp_servers import entry_point
from avk_agents.mcp_servers.actuarial_data.server import build_server
from avk_agents.schemas.tools import Principal, ToolError
from tests.conftest import REPOSITORY

TOOLS = {
    "list_runs",
    "describe_run",
    "list_measures",
    "get_measure",
    "compare_runs",
    "get_rollforward",
    "check_identity",
    "attribute_movement",
    "list_assumption_sets",
    "diff_assumptions",
    "get_assumption_table",
    "run_analytic",
    "get_evidence",
    "query_sql",
}


def test_server_surface_and_structured_results(tmp_path: Path) -> None:
    settings = Settings(
        tmp_path, REPOSITORY, Principal(user_id="test", products=("UNIT_LINKED",)), "offline"
    )

    async def exercise() -> None:
        async with Client(build_server(settings)) as client:
            tools = await client.list_tools()
            assert {tool.name for tool in tools} == TOOLS
            for tool in tools:
                ratings = tool.annotations
                assert (
                    tool.outputSchema
                    and ratings
                    and ratings.readOnlyHint
                    and ratings.idempotentHint
                )
                assert ratings.openWorldHint is False and ratings.destructiveHint is False
            listed = await client.call_tool("list_measures", {})
            assert isinstance(listed.data, list) and listed.data
            assert {m["product"] for m in listed.data} == {"UNIT_LINKED"}
            missing = await client.call_tool("get_evidence", {"evidence_id": "ev_123456789abc"})
            assert ToolError.model_validate(missing.structured_content).code == "not_found"

    asyncio.run(exercise())


@pytest.mark.integration
def test_stdio_entrypoint(tmp_path: Path) -> None:
    executable = entry_point("avk-data-mcp")
    assert executable
    transport = StdioTransport(
        executable,
        [],
        env={
            "AVK_AGENTS_HOME": str(tmp_path),
            "AVK_AGENTS_REPO": str(REPOSITORY),
            "AVK_AGENTS_MODEL_PROVIDER": "offline",
            "FASTMCP_CHECK_FOR_UPDATES": "off",
        },
    )

    async def exercise() -> None:
        async with Client(transport, timeout=45) as client:
            tools = await client.list_tools()
            assert {tool.name for tool in tools} == TOOLS
            result = await client.call_tool("list_measures", {"product": "UNIT_LINKED"})
            assert isinstance(result.data, list) and any(
                row["key"] == "ul.total_reserve" for row in result.data
            )

    asyncio.run(exercise())
