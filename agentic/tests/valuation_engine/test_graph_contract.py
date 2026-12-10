"""valuation-engine driven the way the graph drives it (interfaces.md 5.2, plan 8.5).

The graph's own pieces are used: `FastMCPGateway` over the server in memory, its result
schemas (`agents.gateway.validate`), its argument models (`agents.tools`) and its approval
digest (`agents.specialists.base.request_sha256`). The flow is the compute gate's: submit
without a token (the job waits with its estimate), `issue_approval` on the request digest,
submit again with the token, then poll. Nothing projects here (fake engine build and gate).
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from avk_agents.agents.gateway import FastMCPGateway, ToolCallFailed, validate
from avk_agents.agents.specialists.base import request_sha256
from avk_agents.agents.tools import ENGINE, SubmitAocArgs, SubmitLadderArgs, SubmitRunArgs
from avk_agents.config import Settings
from avk_agents.mcp_servers.valuation_engine.server import build_server
from avk_agents.schemas.engine import (
    AocRequest,
    AocStep,
    CapabilityMatrix,
    CostEstimate,
    JobStatus,
    JobTicket,
    RunSpec,
    ShockLadderRequest,
    ValidationReport,
)
from avk_agents.schemas.plan import ApprovalRecord

from .conftest import ServiceFactory, Templates

PRODUCT = "UNIT_LINKED"


def test_the_graphs_compute_gate(
    demo_templates: Templates, make_service: ServiceFactory, settings: Settings
) -> None:
    server = build_server(settings, service=make_service())
    base = RunSpec(
        template_id=demo_templates.opening(PRODUCT), run_type="Valuation", product=PRODUCT
    )
    aoc = AocRequest(
        opening_template_id=demo_templates.opening(PRODUCT),
        closing_template_id=demo_templates.closing(PRODUCT),
        steps=(
            AocStep(
                name="Data roll-forward", switch_to_closing=("valuation_date_and_policy_data",)
            ),
            AocStep(name="Economic", switch_to_closing=("economic",)),
            AocStep(name="Demographic", switch_to_closing=("demographic",)),
        ),
    )
    ladder = ShockLadderRequest(base=base, risk="interest", magnitudes=(-0.01, 0.01))

    async def call(gateway: FastMCPGateway, tool: str, arguments: dict[str, Any]) -> Any:
        return validate(ENGINE, tool, await gateway.call(ENGINE, tool, arguments))

    async def gate(gateway: FastMCPGateway, tool: str, arguments: dict[str, Any]) -> JobTicket:
        # The graph's Work.submit, then await_approval (agents/nodes/compute.py).
        argument = "spec" if tool in ("submit_run", "submit_cohort_rerun") else "request"
        payload = arguments[argument]
        parked: JobTicket = await call(gateway, tool, arguments)
        assert parked.state == "awaiting_approval"
        digest = request_sha256(tool, payload)
        assert parked.spec_sha256 == digest  # the server reports the same digest
        approval: ApprovalRecord = await call(
            gateway,
            "issue_approval",
            {"spec_sha256": digest, "decision": "approve", "note": "approved for task t3"},
        )
        assert approval.interrupt == "approve_compute" and approval.approval_token
        assert approval.spec_sha256 == digest and approval.decided_by == "alice"
        ticket: JobTicket = await call(
            gateway, tool, {**arguments, "approval_token": approval.approval_token}
        )
        assert ticket.job_id == parked.job_id and ticket.state == "queued"
        return ticket

    async def exercise() -> None:
        async with FastMCPGateway({ENGINE: server}) as gateway:
            assert {"get_aoc_result", "get_ladder_result"} <= set(gateway.list_tools(ENGINE))
            matrix = await call(gateway, "describe_capabilities", {})
            assert isinstance(matrix, CapabilityMatrix)
            templates = await call(gateway, "list_templates", {"product": PRODUCT})
            assert {t.template_id for t in templates} == set(demo_templates.ids[PRODUCT].values())
            spec_arguments = SubmitRunArgs(spec=base, purpose="check").model_dump(mode="json")
            report = await call(gateway, "validate_run_spec", {"spec": spec_arguments["spec"]})
            assert isinstance(report, ValidationReport) and report.ok
            estimate = await call(gateway, "estimate_cost", {"spec": spec_arguments["spec"]})
            assert isinstance(estimate, CostEstimate) and estimate.compute_class == "light"

            aoc_job = await gate(
                gateway,
                "submit_aoc",
                SubmitAocArgs(request=aoc, purpose="H2 movement").model_dump(mode="json"),
            )
            ladder_job = await gate(
                gateway,
                "submit_shock_ladder",
                SubmitLadderArgs(request=ladder, purpose="rates").model_dump(mode="json"),
            )
            assert len(ladder_job.run_ids) == 3  # base and two derived-curve valuations

            status = await call(gateway, "wait_job", {"job_id": aoc_job.job_id, "timeout_s": 1})
            assert isinstance(status, JobStatus) and status.state == "queued"
            with pytest.raises(ToolCallFailed) as pending:
                await call(gateway, "get_aoc_result", {"job_id": aoc_job.job_id})
            assert pending.value.error.code == "unavailable" and pending.value.error.retryable
            with pytest.raises(ToolCallFailed) as wrong_kind:
                await call(gateway, "get_ladder_result", {"job_id": aoc_job.job_id})
            assert wrong_kind.value.error.code == "invalid_argument"
            with pytest.raises(ToolCallFailed) as missing:
                await call(
                    gateway,
                    "get_cashflow_vectors",
                    {"run_id": ladder_job.run_ids[0], "columns": ["MCEV_bel_MC"], "steps": [1, 12]},
                )
            assert missing.value.error.code == "not_found"
            # An approval of an unseen request finds nothing to approve.
            with pytest.raises(ToolCallFailed) as unseen:
                await call(
                    gateway,
                    "issue_approval",
                    {"spec_sha256": "f" * 64, "decision": "approve", "note": "x"},
                )
            assert unseen.value.error.code == "not_found"

    asyncio.run(exercise())
