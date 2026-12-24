"""Language-model specialists (plan section 8.3): LangChain `create_agent` subgraphs.

Each specialist gets its fixed tool list (`agents.tools.SPECIALIST_TOOLS`), wrapped so every
call passes through the tool-result guard; results reach the model as truncated JSON in which
passages are fenced as data (R7). The response format is `SpecialistReport`: findings whose
figures are evidence placeholders. `HumanInTheLoopMiddleware` interrupts before any `submit_*`
tool runs; when a reviewer approves (or edits) the call, the tool asks the engine server for a
signed approval bound to the request's digest and only then submits it. The graph's job waiter
then waits for the job, and the task runs again with the completed runs in its brief.
"""

from __future__ import annotations

import json
import time
from typing import Any, Literal

from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware
from langchain.agents.middleware.human_in_the_loop import InterruptOnConfig
from langchain_core.messages import HumanMessage
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, ConfigDict, Field

from avk_agents.agents.gateway import ToolCallFailed, model_view
from avk_agents.agents.prompts import system_prompt
from avk_agents.agents.specialists.base import Work, request_sha256
from avk_agents.agents.state import ComputeRequest
from avk_agents.agents.tools import ENGINE, SPECIALIST_TOOLS, SUBMIT_TOOLS, TOOLS, ToolSpec
from avk_agents.schemas.engine import JobTicket
from avk_agents.schemas.plan import ApprovalRecord


class ReportedFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statement: str = Field(description="One claim; every figure is a {{E:ev_...|fmt}} placeholder")
    kind: Literal[
        "movement", "driver", "identity", "mechanism", "asymmetry", "definition", "caveat"
    ] = "movement"
    direction: Literal["increase", "decrease", "none"] | None = None
    rank: int | None = None
    citations: list[str] = []


class SpecialistReport(BaseModel):
    """The structured response of every specialist agent."""

    model_config = ConfigDict(extra="forbid")

    findings: list[ReportedFinding]
    caveats: list[str] = []


def interrupt_config() -> InterruptOnConfig:
    return InterruptOnConfig(allowed_decisions=["approve", "edit", "reject"])


def _tool(work: Work, spec: ToolSpec) -> BaseTool:
    async def call(**arguments: Any) -> str:
        try:
            if spec.name in SUBMIT_TOOLS:
                return await _submit(work, spec.name, arguments)
            value = await work.call(spec.server, spec.name, **arguments)
            return model_view(value)
        except ToolCallFailed as failed:
            return json.dumps({"tool_error": failed.error.model_dump(mode="json")})

    return StructuredTool.from_function(
        coroutine=call,
        name=spec.name,
        description=spec.description or spec.name.replace("_", " "),
        args_schema=spec.args,
    )


def _payload(value: Any) -> dict[str, Any]:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return dict(value)


async def _submit(work: Work, tool: str, arguments: dict[str, Any]) -> str:
    """Runs only after the human-in-the-loop middleware let the call through (approve/edit)."""
    argument = "spec" if tool in ("submit_run", "submit_cohort_rerun") else "request"
    payload = _payload(arguments[argument])
    purpose = str(arguments.get("purpose", work.task.objective))
    digest = request_sha256(tool, payload)
    approval: ApprovalRecord = await work.call(
        ENGINE,
        "issue_approval",
        spec_sha256=digest,
        decision="approve",
        note=f"approved in review of task {work.task.id}",
    )
    work.approvals.append(approval)
    ticket: JobTicket = await work.call(
        ENGINE,
        tool,
        **{argument: payload},
        purpose=purpose,
        approval_token=approval.approval_token,
    )
    number = len(work.my_compute()) + len(work.requests) + 1
    status = "submitted" if ticket.state not in ("failed", "cancelled", "timed_out") else "failed"
    if ticket.state == "awaiting_approval":
        status = "failed"
    work.requests.append(
        ComputeRequest.model_validate(
            {
                "request_id": f"{work.attempt}:{work.task.id}:{number}",
                "task_id": work.task.id,
                "agent": work.task.agent,
                "tool": tool,
                "request": payload,
                "purpose": purpose,
                "spec_sha256": digest,
                "estimate": ticket.estimate,
                "requires_approval_by": ticket.estimate.requires_approval_by,
                "status": status,
                "approval_token": approval.approval_token,
                "job_id": ticket.job_id,
                "job_state": ticket.state,
                "run_ids": ticket.run_ids,
                "error": "approval token refused" if ticket.state == "awaiting_approval" else None,
            }
        )
    )
    work.status = "awaiting_job"
    return model_view(ticket) + (
        "\nThe graph waits for this job and runs this task again with its runs. Finish now "
        "with the findings you have."
    )


def brief(work: Work) -> str:
    """The task as the specialist reads it: objective, scope, runs and evidence so far."""
    scope = work.scope
    runs = {
        key.split(":", 1)[1]: value
        for key, value in scope.get("run_ids", {}).items()
        if key.startswith(f"{work.product}:")
    }
    known = [
        {
            "evidence_id": item.evidence_id,
            "label": item.label,
            "measure": item.measure,
            "unit": item.unit,
            "runs": list(item.provenance.run_ids),
        }
        for item in list(work.packet["evidence"].values())[:60]
    ]
    completed = [
        {
            "request": r.request_id,
            "tool": r.tool,
            "status": r.status,
            "runs": [ref.get("run_id") for ref in r.completed_runs],
        }
        for r in work.my_compute()
    ]
    body = {
        "question": work.packet["question"],
        "task": work.task.model_dump(mode="json"),
        "interpretation": scope.get("interpretation", ""),
        "runs": runs,
        "evidence_so_far": known,
        "compute": completed,
    }
    return "Carry out this task with your tools and report your findings.\n" + json.dumps(
        body, ensure_ascii=False, default=str
    )


async def run_llm(work: Work) -> None:
    runtime = work.run.runtime
    agent_name = work.task.agent
    specs = [TOOLS[key] for key in SPECIALIST_TOOLS[agent_name]]
    tools = [_tool(work, spec) for spec in specs]
    prompt = system_prompt(
        agent_name,
        semantic=runtime.semantic,
        capabilities=runtime.capabilities,
        products=[work.product] if work.product else [],
        response_model=SpecialistReport,
        overrides=runtime.settings.prompt_text,
    )
    middleware = [
        HumanInTheLoopMiddleware(
            interrupt_on={
                spec.name: interrupt_config() for spec in specs if spec.name in SUBMIT_TOOLS
            }
        )
    ]
    agent = create_agent(
        model=runtime.models.for_role(agent_name),
        tools=tools,
        system_prompt=prompt.text,
        response_format=runtime.models.answer_format(agent_name, SpecialistReport),
        middleware=middleware,
        name=f"{agent_name}_{work.task.id}",
    )
    runtime.budget.check_model_time(work.run.thread_id)
    started = time.monotonic()
    try:
        result = await agent.ainvoke({"messages": [HumanMessage(content=brief(work))]})
    finally:
        elapsed = time.monotonic() - started
        runtime.budget.add_model_time(work.run.thread_id, elapsed)
        work.run.add_model_seconds(elapsed)
    report = result.get("structured_response")
    if not isinstance(report, SpecialistReport):
        work.fail("the specialist returned no structured report")
        return
    for finding in report.findings:
        work.finding(
            finding.statement,
            citations=tuple(finding.citations),
            kind=finding.kind,
            direction=finding.direction,
            rank=finding.rank,
            lint=False,
        )
    for caveat in report.caveats:
        work.caveat(caveat, lint=False)
