"""valuation-engine over MCP: tools, annotations, structured results and stdio (plan 6.0, 6.1).

In memory, two servers share one workspace: the requester's and a reviewer's. A job that
needs approval waits until the requester passes back the reviewer's token, and nothing runs
before that (P5). No engine runs here.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import sys
from pathlib import Path
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.client.transports import StdioTransport

from avk_agents.config import Settings
from avk_agents.jobs.limits import Limits
from avk_agents.mcp_servers.valuation_engine.server import build_server
from avk_agents.schemas.engine import CapabilityMatrix, JobTicket
from avk_agents.schemas.plan import ApprovalRecord
from avk_agents.schemas.tools import ToolError

from .conftest import ServiceFactory, Templates

TOOLS = {
    "describe_capabilities",
    "validate_run_spec",
    "estimate_cost",
    "list_templates",
    "submit_run",
    "submit_cohort_rerun",
    "submit_shock_ladder",
    "submit_aoc",
    "get_job",
    "wait_job",
    "cancel_job",
    "list_jobs",
    "get_run",
    "get_cashflow_vectors",
    "get_aoc_result",
    "get_ladder_result",
    "issue_approval",
    "run_sandboxed_script",
}
SUBMITS = {"submit_run", "submit_cohort_rerun", "submit_shock_ladder", "submit_aoc"}
READS = TOOLS - SUBMITS - {"cancel_job", "issue_approval"}


def test_tools_and_approval_over_mcp(
    demo_templates: Templates, make_service: ServiceFactory, settings: Settings
) -> None:
    cold_allowed = Limits().with_role("requester", allow_cold_compile=True)

    def cold(products: Any) -> list[str]:
        return ["TERM"]

    alice = build_server(settings, service=make_service(cold=cold, limits=cold_allowed))
    bob = build_server(settings, service=make_service(user="bob", role="reviewer", cold=cold))
    spec = {
        "template_id": demo_templates.opening("TERM"),
        "run_type": "Valuation",
        "product": "TERM",
    }

    async def exercise() -> None:
        async with Client(alice) as requester, Client(bob) as reviewer:
            tools = {tool.name: tool for tool in await requester.list_tools()}
            assert set(tools) == TOOLS
            for name, tool in tools.items():
                a = tool.annotations
                assert a is not None and a.openWorldHint is False, name
                assert tool.meta is not None and tool.meta.get("version") == "1.0.0", name
                if name in READS:
                    assert a.readOnlyHint and a.idempotentHint and not a.destructiveHint, name
                elif name in SUBMITS:
                    # Submits create jobs but are idempotent: one spec, one job.
                    assert not a.readOnlyHint and a.idempotentHint and not a.destructiveHint, name
            assert tools["cancel_job"].annotations.destructiveHint
            assert not tools["issue_approval"].annotations.readOnlyHint

            matrix = await requester.call_tool("describe_capabilities", {})
            capabilities = CapabilityMatrix.model_validate(matrix.structured_content)
            assert not capabilities.product("UNIT_LINKED").native_cases

            submitted = await requester.call_tool(
                "submit_run", {"spec": spec, "purpose": "cold opening run"}
            )
            waiting = JobTicket.model_validate(submitted.structured_content)
            assert waiting.state == "awaiting_approval"
            assert waiting.estimate.requires_approval_by == "reviewer"

            refused = await requester.call_tool(
                "issue_approval", {"spec_sha256": waiting.spec_sha256, "decision": "approve"}
            )
            assert ToolError.model_validate(refused.structured_content).code == "not_entitled"
            approved = await reviewer.call_tool(
                "issue_approval", {"spec_sha256": waiting.spec_sha256, "decision": "approve"}
            )
            record = ApprovalRecord.model_validate(approved.structured_content)
            assert record.decided_by == "bob" and record.approval_token

            status = await requester.call_tool(
                "wait_job", {"job_id": waiting.job_id, "timeout_s": 1}
            )
            assert status.structured_content is not None
            assert status.structured_content["state"] == "awaiting_approval"

            released = await requester.call_tool(
                "submit_run",
                {
                    "spec": spec,
                    "purpose": "cold opening run",
                    "approval_token": record.approval_token,
                },
            )
            queued = JobTicket.model_validate(released.structured_content)
            assert queued.job_id == waiting.job_id and queued.state == "queued"

            cancelled = await requester.call_tool("cancel_job", {"job_id": waiting.job_id})
            assert cancelled.structured_content is not None
            assert cancelled.structured_content["state"] == "cancelled"

            missing = await requester.call_tool("get_job", {"job_id": "job_0000000000000000"})
            missing_error = ToolError.model_validate(missing.structured_content)
            assert missing_error.code == "not_found"
            assert missing_error.tool == "valuation-engine/get_job@1.0.0"
            not_aoc = await requester.call_tool("get_aoc_result", {"job_id": waiting.job_id})
            assert ToolError.model_validate(not_aoc.structured_content).code == "invalid_argument"
            unknown_evidence = await requester.call_tool(
                "run_sandboxed_script",
                {"script": "outputs['x'] = 1.0", "evidence_ids": ["ev_missing"], "purpose": "t"},
            )
            assert ToolError.model_validate(unknown_evidence.structured_content).code == "not_found"

    asyncio.run(exercise())


def _executable() -> str:
    found = shutil.which("avk-engine-mcp")
    if found is not None:
        return found
    scripts = Path(sys.executable).parent
    for name in ("avk-engine-mcp.exe", "avk-engine-mcp"):
        if (scripts / name).is_file():
            return str(scripts / name)
    raise AssertionError("the avk-engine-mcp entry point is not installed")


@pytest.mark.integration
def test_stdio_entrypoint(demo_templates: Templates, settings: Settings) -> None:
    environment = {
        "AVK_AGENTS_HOME": str(settings.home),
        "AVK_AGENTS_REPO": str(settings.repo_root),
        "AVK_AGENTS_USER": "alice",
        "AVK_AGENTS_ROLE": "requester",
        "AVK_AGENTS_MODEL_PROVIDER": "offline",
        "AVK_AGENTS_ENGINE_WORKER": "0",  # serve only; this test starts no engine run
        "PATH": os.environ.get("PATH", ""),
    }
    for key in ("SYSTEMROOT", "TEMP", "TMP", "USERPROFILE", "HOME", "AVK_CACHE_DIR"):
        if key in os.environ:
            environment[key] = os.environ[key]
    transport = StdioTransport(command=_executable(), args=[], env=environment)

    async def exercise() -> None:
        async with Client(transport) as client:
            assert {tool.name for tool in await client.list_tools()} == TOOLS
            matrix = await client.call_tool("describe_capabilities", {})
            assert "TERM" in CapabilityMatrix.model_validate(matrix.structured_content).products
            jobs = await client.call_tool("list_jobs", {})
            assert jobs.structured_content == {"result": []}

    asyncio.run(exercise())
