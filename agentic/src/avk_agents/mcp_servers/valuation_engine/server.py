"""valuation-engine MCP server and stdio entry point `avk-engine-mcp` (plan 6.0 and 6.1).

Tool annotations: the read tools are read-only and idempotent; the submit tools change state
(they create jobs) but are idempotent, because the same spec returns the same job; cancel is
destructive (it stops a job and quarantines its output). No tool reaches the open world.

`main()` serves over stdio and, unless `AVK_AGENTS_ENGINE_WORKER=0`, runs the engine worker in
a background thread of the same process, so queued jobs execute one run at a time under the
engine lock.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.http import StarletteWithLifespan
from mcp.types import ToolAnnotations

from avk_agents.config import Settings
from avk_agents.jobs.worker import EngineWorker
from avk_agents.mcp_servers.http import (
    http_app,
    register_tools,
    run_http,
    scoped_tools,
    server_args,
)
from avk_agents.schemas.tools import Principal

from .service import ValuationEngineService

WRITE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)
CANCEL = ToolAnnotations(
    readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
)
APPROVE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False
)


def build_server(
    settings: Settings,
    principal: Principal | None = None,
    *,
    service: ValuationEngineService | None = None,
    bind: Callable[[Callable[..., Any]], Callable[..., Any]] | None = None,
) -> FastMCP:
    """Expose the tools of interfaces.md section 4.2."""
    service = service or ValuationEngineService(settings, principal or settings.principal)
    server = FastMCP(
        "valuation-engine",
        instructions=(
            "Fill in RunSpec, ShockLadderRequest or AocRequest; never write run files. Submit "
            "tools return a job ticket; a job awaiting approval runs only after a valid "
            "approval token for its spec_sha256 is passed back to the same submit tool."
        ),
    )
    read_lists = (
        service.describe_capabilities,
        service.validate_run_spec,
        service.list_templates,
        service.list_jobs,
        service.get_cashflow_vectors,
        service.get_run_standing,
    )
    reads = (
        service.estimate_cost,
        service.get_job,
        service.wait_job,
        service.get_run,
        service.get_aoc_result,
        service.get_ladder_result,
        service.get_decision,
    )
    submits = (
        service.submit_run,
        service.submit_shock_ladder,
        service.submit_aoc,
        service.submit_cohort_rerun,
    )
    decisions = (service.issue_approval, service.revoke_decision)
    register_tools(server, read_lists, union=False, bind=bind)
    register_tools(server, reads, union=True, bind=bind)
    register_tools(server, submits, union=True, bind=bind, annotations=WRITE)
    register_tools(server, [service.cancel_job], union=True, bind=bind, annotations=CANCEL)
    register_tools(server, decisions, union=True, bind=bind, annotations=APPROVE)
    register_tools(server, [service.run_sandboxed_script], union=True, bind=bind)
    return server


def build_http_app(
    settings: Settings,
    *,
    path: str = "/mcp",
    resource: str | None = None,
    service_factory: Callable[[Principal], ValuationEngineService] | None = None,
) -> StarletteWithLifespan:
    """Serve valuation-engine as an HTTP resource server (plan sections 6.0 and 12)."""

    def service(principal: Principal) -> ValuationEngineService:
        return ValuationEngineService(
            settings.with_principal(principal), principal, enforce_run_entitlements=True
        )

    bound = scoped_tools("engine", service_factory or service)
    return http_app(build_server(settings, bind=bound), settings, "engine", path, resource)


def main(argv: Sequence[str] | None = None) -> None:
    """Serve valuation-engine with its optional background worker (plan sections 6.1 and 12)."""
    args = server_args("avk-engine-mcp", "engine", argv)
    settings = Settings.from_env()
    service = ValuationEngineService(settings, settings.principal)
    worker: EngineWorker | None = None
    if os.environ.get("AVK_AGENTS_ENGINE_WORKER", "1") != "0":
        worker = EngineWorker(
            settings,
            queue=service.queue,
            store=service.store,
            catalog=service.catalog,
            engine=service.engine,
            limits=service.limits,
        )
        worker.start()
    try:
        if args.transport == "http":
            run_http(args, build_http_app, settings)
        else:
            build_server(settings, service=service).run(transport="stdio", show_banner=False)
    finally:
        if worker is not None:
            worker.stop()


if __name__ == "__main__":
    main()
