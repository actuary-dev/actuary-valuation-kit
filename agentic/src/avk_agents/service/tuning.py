"""Build the read-only inventory from the runtime and its sources (plan 8, 12, 14, 15)."""

from __future__ import annotations

import os
from dataclasses import fields
from functools import cache
from inspect import signature
from typing import cast, get_args

from avk.testing.parity import CHANGE_PCT_ABSOLUTE_FLOOR, CLASS_RULES, VALUE_ABSOLUTE_FLOOR

from avk_agents.agents import gateway, interrupts, prompts, runtime
from avk_agents.agents.graph import build_graph
from avk_agents.agents.models import MAX_TOKENS, ROLE_TIERS, TEMPERATURE, TIERS, ModelFactory
from avk_agents.agents.nodes import intake, planning
from avk_agents.analytics.crossbasis import mapping_registry
from avk_agents.analytics.registry import ANALYTICS
from avk_agents.config import Settings
from avk_agents.evals import datasets
from avk_agents.governance import audit, pseudonymise, redaction
from avk_agents.jobs import approvals, limits
from avk_agents.mcp_servers.actuarial_data import sql_guard
from avk_agents.mcp_servers.sandbox import runner
from avk_agents.mcp_servers.valuation_engine.capabilities import aoc_config
from avk_agents.mcp_servers.valuation_engine.service import run_sandbox_process
from avk_agents.schemas.plan import CheckId
from avk_agents.schemas.tuning import TuningGroup, TuningItem, TuningValue, TuningView
from avk_agents.semantic.classes import exact_columns

from .threads import DECIDERS, RECURSION_LIMIT

SRC = "src/avk_agents"


def _item(name: str, value: TuningValue, source: str, affects: str, section: str) -> TuningItem:
    return TuningItem(name=name, value=value, source=source, affects=affects, plan_section=section)


def _presence(present: bool) -> str:
    return "set" if present else "not set"


def _models(factory: ModelFactory) -> tuple[TuningItem, ...]:
    path = f"{SRC}/agents/models.py"
    ids = factory.model_ids()
    items = [
        _item(
            "Default provider",
            factory.provider,
            "AVK_AGENTS_MODEL_PROVIDER",
            "Selects the model factory's default execution mode.",
            "12",
        ),
        _item(
            "Anthropic API key",
            _presence(bool(os.getenv("ANTHROPIC_API_KEY"))),
            "ANTHROPIC_API_KEY",
            "Supplies credentials for Anthropic model calls.",
            "12",
        ),
        _item(
            "Anthropic temperature",
            TEMPERATURE,
            f"{path}#TEMPERATURE",
            "Controls sampling for roles using the Anthropic defaults.",
            "8.3",
        ),
        _item(
            "Anthropic output token limit",
            MAX_TOKENS,
            f"{path}#MAX_TOKENS",
            "Caps generated tokens per Anthropic call.",
            "8.3",
        ),
    ]
    items.extend(
        _item(
            f"Configured {tier} model",
            factory.configured_id(tier),
            f"AVK_AGENTS_MODEL_{tier.upper()}",
            f"Model ID used by the {tier} tier when Anthropic is active.",
            "8.3",
        )
        for tier in TIERS
    )
    for role, tier in ROLE_TIERS.items():
        provider = factory.provider_for_role(role)
        scripted = provider == "scripted"
        label = role.replace("_", " ").capitalize()
        source = f"{path}#ModelFactory" if scripted else f"AVK_AGENTS_MODEL_{tier.upper()}"
        items.extend(
            (
                _item(
                    f"{label} provider",
                    provider,
                    f"{path}#ModelFactory" if scripted else "AVK_AGENTS_MODEL_PROVIDER",
                    f"Selects how {role} runs. The role uses the {tier} tier.",
                    "8.3",
                ),
                _item(
                    f"{label} model",
                    "offline" if provider == "offline" else ids.get(f"role.{role}", ids[tier]),
                    source,
                    f"Selects the model for {role} when model calls are enabled.",
                    "8.3",
                ),
            )
        )
        if scripted:
            temperature, max_tokens = factory.generation_settings(role)
            items.extend(
                (
                    _item(
                        f"{label} temperature",
                        temperature,
                        source,
                        f"Sampling temperature exposed by the injected model for {role}.",
                        "8.3",
                    ),
                    _item(
                        f"{label} output token limit",
                        max_tokens,
                        source,
                        f"Output token limit exposed by the injected model for {role}.",
                        "8.3",
                    ),
                )
            )
    return tuple(items)


def _prompts() -> tuple[TuningItem, ...]:
    items = []
    for name in prompts.PROMPT_NAMES:
        node = {
            "common": "planner, the specialists and synthesiser",
            "critic": "audit_gate (critic)",
        }.get(name, name)
        filename = f"{name}.md"
        items.append(
            _item(
                filename,
                prompts.load(name)[1],
                f"{SRC}/agents/prompts/{filename}",
                f"Prompt used by {node}. The value is its SHA-256 digest.",
                "8.3",
            )
        )
    return tuple(items)


@cache
def _graph_nodes() -> tuple[str, ...]:
    return tuple(build_graph().builder.nodes)


def _graph(current: runtime.AgentRuntime, graph_nodes: tuple[str, ...]) -> tuple[TuningItem, ...]:
    rt = f"{SRC}/agents/runtime.py"
    nodes = f"{SRC}/agents/nodes"
    items = [
        _item(
            "Nodes",
            graph_nodes,
            f"{SRC}/agents/graph.py#build_graph",
            "Registration order. Branches, parallel specialists and retries affect "
            "execution order.",
            "8.1",
        ),
        _item(
            "Specialists",
            planning.AGENTS,
            f"{nodes}/planning.py#AGENTS",
            "Agents available to the planner and dispatcher.",
            "8.3",
        ),
        _item(
            "Graph step limit",
            current.settings.graph_int("step_limit", RECURSION_LIMIT),
            f"{SRC}/service/threads.py#RECURSION_LIMIT",
            "Maximum LangGraph steps per console invocation.",
            "8.4",
        ),
        _item(
            "Clarifications",
            current.settings.graph_int("max_clarifications", intake.MAX_CLARIFICATIONS),
            f"{nodes}/intake.py#MAX_CLARIFICATIONS",
            "Maximum interactive clarification rounds.",
            "8.5",
        ),
        _item(
            "Plan rejections",
            current.settings.graph_int("max_rejections", planning.MAX_REJECTIONS),
            f"{nodes}/planning.py#MAX_REJECTIONS",
            "Stops a planner that repeatedly submits an invalid plan.",
            "8.4",
        ),
        _item(
            "Compute tasks per plan",
            current.settings.graph_int("max_compute_tasks", planning.MAX_COMPUTE_TASKS),
            f"{nodes}/planning.py#MAX_COMPUTE_TASKS",
            "Caps planned compute tasks.",
            "8.4",
        ),
        _item(
            "Audit re-plans",
            current.max_audit_replans,
            f"{rt}#MAX_AUDIT_REPLANS",
            "Allows a new plan after a failed audit or return for rework.",
            "8.6",
        ),
        _item(
            "Tool retries per task",
            current.budget.max_retries_per_task,
            f"{rt}#MAX_RETRIES_PER_TASK",
            "Caps each task's tool-error retries.",
            "8.4",
        ),
        _item(
            "Tool calls per question",
            current.budget.max_tool_calls,
            f"{rt}#MAX_TOOL_CALLS",
            "Caps tool calls across a question's branches.",
            "8.4",
        ),
        _item(
            "Model seconds per question",
            current.budget.max_model_seconds,
            f"{rt}#MAX_MODEL_SECONDS",
            "Caps model time across a question's branches.",
            "8.4",
        ),
        _item(
            "Job poll seconds",
            current.poll_seconds,
            f"{rt}#AgentRuntime.poll_seconds",
            "Long-poll duration of each job wait.",
            "8.4",
        ),
        _item(
            "Long job estimate seconds",
            current.long_job_seconds,
            f"{rt}#LONG_JOB_SECONDS",
            "Threshold for the job-running notice.",
            "8.4",
        ),
    ]
    triggers = {
        "clarify_scope": (
            "intake.py#intake",
            "Ambiguity that needs the requester to choose an interpretation.",
        ),
        "approve_compute": (
            "compute.py#approval_gate",
            "Pending compute that requires approval, including specialist submissions.",
        ),
        "approve_override": (
            "compute.py#card",
            "A compute request with an assumption or parameter override.",
        ),
        "release_answer": (
            "answer.py#audit_gate",
            "A qualified answer or one tagged external or regulatory.",
        ),
        "job_running": (
            "compute.py#job_waiter",
            "A job that has a long estimate and is still running.",
        ),
    }
    items.extend(
        _item(kind, kind, f"{nodes}/{triggers[kind][0]}", triggers[kind][1], "8.5")
        for kind in interrupts.KINDS
    )
    return tuple(items)


def _audit(factory: ModelFactory) -> tuple[TuningItem, ...]:
    path = f"{SRC}/governance/audit.py"
    checks = {
        "A1": "Every figure in the draft uses an evidence placeholder.",
        "A2": "Evidence exists on this thread and is within the selected scope.",
        "A3": "Re-fetches values and checks source digests. Uses the column parity class, "
        "with rate handling for ratio and percentage units.",
        "A4": "Recomputes derived evidence from its parents. Uses the registered analytic parity "
        "class where applicable, preserving decrement and exact column classes.",
        "A5": "Checks claimed units, direction, sensitivity and primary driver against evidence.",
        "A6": "Checks reproduction of official runs using the comparison's per-column parity.",
        "A7": "Requires a closure proof from the analytic or roll-forward, "
        "or disclosure of its unexplained residual.",
        "A8": "Checks engine build, kernel, lineage and basis comparability.",
        "A9": "Checks policy privacy, cell sizes and scope.",
        "A10": "Checks citations against the methodology passages at the run's commit.",
    }
    items = [
        _item(check, "Blocks release", f"{path}#_check_{check.lower()}", checks[check], "8.6")
        for check in get_args(CheckId)
        if check != "critic"
    ]
    items.extend(
        (
            _item(
                "Critic",
                "Advisory",
                f"{path}#audit",
                "Runs after deterministic checks pass. Safe caveats can qualify an answer.",
                "8.6",
            ),
            _item(
                "Critic enabled",
                factory.uses_llm("critic"),
                f"{SRC}/agents/nodes/answer.py#audit_gate",
                "Controls whether the gate runs the critic. See Models for the provider and model.",
                "8.6",
            ),
            _item(
                "Critic tier",
                ROLE_TIERS["critic"],
                f"{SRC}/agents/models.py#ROLE_TIERS",
                "Selects the model tier for advisory review.",
                "8.6",
            ),
        )
    )
    parity = "avk.testing.parity"
    items.extend(
        _item(
            f"{name} parity class",
            rule,
            f"{parity}.CLASS_RULES",
            "Relative coefficient and scaled absolute coefficient. "
            "Identifier, text and list comparisons are exact.",
            "8.6",
        )
        for name, rule in CLASS_RULES.items()
    )
    items.extend(
        (
            _item(
                "Monetary absolute floor",
                VALUE_ABSOLUTE_FLOOR,
                f"{parity}.VALUE_ABSOLUTE_FLOOR",
                "Sets the minimum allowed value-class currency difference.",
                "8.6",
            ),
            _item(
                "Percentage change absolute floor",
                CHANGE_PCT_ABSOLUTE_FLOOR,
                f"{parity}.CHANGE_PCT_ABSOLUTE_FLOOR",
                "Sets the minimum rate tolerance for change percentage columns.",
                "8.6",
            ),
        )
    )
    items.extend(
        _item(
            f"A4 {name}",
            spec.tolerance,
            f"{SRC}/analytics/{name.split('.')[0]}.py#{spec.function.__name__}",
            "Registered parity class for derived evidence produced by this analytic.",
            "8.6",
        )
        for name, spec in sorted(ANALYTICS.items())
    )
    return tuple(items)


def _guardrails(settings: Settings, compute_limits: limits.Limits) -> tuple[TuningItem, ...]:
    jobs = f"{SRC}/jobs"
    config = f"{SRC}/config.py#Settings"
    items = [
        _item(
            "Approval token lifetime (seconds)",
            settings.approval_ttl_seconds,
            f"{config}.approval_ttl_seconds",
            "Time an approval stays valid for its requester and job spec.",
            "8.5",
        ),
        _item(
            "Cold compile business hours",
            settings.business_hours,
            f"{config}.business_hours",
            "Local start and end hour of the cold compile restriction.",
            "6.1",
        ),
        _item(
            "Approval signing key",
            _presence((settings.keys / approvals.KEY_FILE).is_file()),
            f"{jobs}/approvals.py#KEY_FILE",
            "Signs and verifies job approval tokens.",
            "12",
        ),
        _item(
            "Pseudonymisation key",
            _presence((settings.keys / pseudonymise.KEY_FILE).is_file()),
            f"{SRC}/governance/pseudonymise.py#KEY_FILE",
            "Keys policy pseudonyms in tool errors.",
            "15",
        ),
        _item(
            "Product entitlements",
            settings.principal.products,
            "AVK_AGENTS_PRODUCTS",
            "Limits product access for the service principal. Null allows all products.",
            "15",
        ),
        _item(
            "Legal entity entitlements",
            settings.principal.legal_entities,
            f"{SRC}/schemas/tools.py#Principal.legal_entities",
            "Limits entity access where supported by tools. Null allows all entities.",
            "15",
        ),
        _item(
            "Minimum audited cell size",
            audit.AuditScope().min_cell,
            f"{SRC}/governance/audit.py#AuditScope.min_cell",
            "Protects small policy groupings in the released answer.",
            "8.6",
        ),
        _item(
            "Redacted fields",
            tuple(sorted(redaction.DENIED_FIELDS)),
            f"{SRC}/governance/redaction.py#DENIED_FIELDS",
            "Filters private identifiers and credentials from text, payloads and evidence.",
            "15",
        ),
    ]
    for required, roles in DECIDERS.items():
        items.append(
            _item(
                f"Deciders for {required} cards",
                tuple(sorted(roles)),
                f"{SRC}/service/threads.py#DECIDERS",
                "Controls console decisions. A requester can decide their own cards.",
                "8.5",
            )
        )
        items.append(
            _item(
                f"Token issuer roles for {required} approval",
                tuple(
                    role
                    for role in approvals.ROLE_RANK
                    if approvals.may_approve(role, cast(approvals.Requirement, required))
                ),
                f"{jobs}/approvals.py#ROLE_RANK",
                "Controls which roles can sign the required approvals.",
                "8.5",
            )
        )
    effects = {
        "may_submit": "Allows the role to submit jobs.",
        "may_approve": "Marks the role as an approver in the compute limits.",
        "requester_policies": "Policy count above which reviewer approval is required.",
        "max_policies": "Maximum policies in an on-demand projection.",
        "max_projections": "Maximum deterministic projections per job, counting cases.",
        "max_paths": "Maximum stochastic paths per projection.",
        "light_policies": "Maximum policies for the light compute class.",
        "light_projections": "Maximum projections for the light compute class.",
        "diagnostics_policies": "Maximum policies when diagnostics are enabled.",
        "policy_month_policies": "Maximum policies for policy-month output.",
        "soft_factor": "Multiplier on the estimated seconds for the warning budget.",
        "hard_factor": "Multiplier on the estimated seconds for the cancellation timeout.",
        "cold_allowance_seconds": "Seconds added to the calculated hard timeout.",
        "hard_timeout_seconds": "Timeout in seconds. Null uses the estimate and allowance.",
        "max_active_jobs_per_user": "Maximum queued or running jobs for the requester.",
        "allow_cold_compile": "Allows a cold compile in business hours.",
    }
    for role, role_limits in compute_limits.by_role.items():
        items.extend(
            _item(f"{role}.{key}", value, f"{jobs}/limits.py#DEFAULT_LIMITS", effects[key], "6.1")
            for key, value in role_limits
        )
    sql = f"{SRC}/mcp_servers/actuarial_data/sql_guard.py"
    guard = f"{SRC}/agents/gateway.py"
    items.extend(
        (
            _item(
                "Tool result character limit",
                gateway.MODEL_VIEW_CHARS,
                f"{guard}#MODEL_VIEW_CHARS",
                "Caps tool result text sent to the model.",
                "8.3",
            ),
            _item(
                "Tool result item limit",
                gateway.MODEL_VIEW_ITEMS,
                f"{guard}#MODEL_VIEW_ITEMS",
                "Caps list items sent to the model.",
                "8.3",
            ),
            _item(
                "SQL row limit",
                sql_guard.MAX_ROWS,
                f"{sql}#MAX_ROWS",
                "Caps query result size.",
                "15",
            ),
            _item(
                "SQL preview rows",
                sql_guard.PREVIEW_ROWS,
                f"{sql}#PREVIEW_ROWS",
                "Caps rows in a result preview.",
                "15",
            ),
            _item(
                "SQL timeout (seconds)",
                sql_guard.TIMEOUT_S,
                f"{sql}#TIMEOUT_S",
                "Limits execution time for aggregate SQL.",
                "15",
            ),
        )
    )
    sandbox = f"{SRC}/mcp_servers/sandbox/runner.py"
    sandbox_limits = runner.SandboxLimits()
    items.extend(
        _item(
            f"Sandbox {field.name}",
            getattr(sandbox_limits, field.name),
            f"{sandbox}#SandboxLimits.{field.name}",
            "Limits resources available to a sandboxed script.",
            "7",
        )
        for field in fields(sandbox_limits)
    )
    items.extend(
        (
            _item(
                "Sandbox output count",
                runner.MAX_OUTPUTS,
                f"{sandbox}#MAX_OUTPUTS",
                "Caps named outputs.",
                "7",
            ),
            _item(
                "Sandbox vector length",
                runner.MAX_VECTOR,
                f"{sandbox}#MAX_VECTOR",
                "Caps vector input and output length.",
                "7",
            ),
            _item(
                "Sandbox script length",
                runner.MAX_SCRIPT,
                f"{sandbox}#MAX_SCRIPT",
                "Caps the script at this many characters.",
                "7",
            ),
            _item(
                "Sandbox tool timeout (seconds)",
                signature(run_sandbox_process).parameters["timeout"].default,
                f"{SRC}/mcp_servers/valuation_engine/service.py#run_sandbox_process",
                "Limits elapsed time for the outer sandbox process.",
                "7",
            ),
        )
    )
    return tuple(items)


def _registries(current: runtime.AgentRuntime) -> tuple[TuningItem, ...]:
    semantic = current.semantic
    bridge = mapping_registry()
    aoc = aoc_config()
    registry = f"{SRC}/semantic"
    return (
        _item(
            "Measures",
            len(semantic.measures),
            f"{registry}/measures.yaml",
            "Semantic measures and their output definitions.",
            "6.2",
        ),
        _item(
            "Sign conventions",
            len(semantic.signs),
            f"{registry}/sign_conventions.yaml",
            "Sign and aggregation definitions.",
            "6.2",
        ),
        _item(
            "Column classes",
            sum(map(len, exact_columns())),
            f"{registry}/column_classes.yaml",
            "Explicit identifier and text column entries used in parity checks.",
            "8.6",
        ),
        _item(
            "Cross-basis map",
            len(bridge.mechanisms) + len(bridge.products) + len(bridge.bridge),
            f"{registry}/crossbasis_map.yaml",
            "Count of mechanism entries, product maps and bridge lines.",
            "6.2",
        ),
        _item(
            "AoC groups",
            sum(len(p.groups) for p in aoc.products.values()),
            f"{registry}/aoc_groups.yaml",
            "Input groups counted across products in the chained AoC.",
            "6.1",
        ),
        _item(
            "Ladder column maps",
            len(aoc.ladder),
            f"{registry}/aoc_groups.yaml",
            "Product-level shock ladder column maps.",
            "6.1",
        ),
        _item(
            "Capabilities",
            len(current.capabilities.products),
            f"{registry}/product_capabilities.yaml",
            "Products with declared run types, shocks and reporting capabilities.",
            "6.1",
        ),
    )


def _evaluation(settings: Settings) -> tuple[TuningItem, ...]:
    threshold_path = "evals/thresholds.yaml"
    items = [
        _item(name, value, threshold_path, "Threshold for the named release metric.", "14")
        for name, value in (datasets.thresholds().items() if datasets.THRESHOLDS.is_file() else ())
    ]
    if not items:
        items.append(
            _item(
                "Thresholds",
                None,
                threshold_path,
                "Release thresholds are unavailable without the evaluation files.",
                "14",
            )
        )
    for path in sorted(datasets.DATASETS.glob("*.yaml")):
        # Book datasets list books, not examples; each has its own loader (plan 14, datasets
        # 2 and 3).
        count: int
        if path.stem == "planted_books":
            count, effect = len(datasets.planted_books().books), "Number of planted-driver books."
        elif path.stem == "asymmetry_books":
            count = len(datasets.asymmetry_books(path).books)
            effect = "Number of asymmetry books, each labelled with the mechanisms to name."
        else:
            count, effect = len(datasets.examples(path.stem)), "Number of evaluation examples."
        items.append(
            _item(
                path.stem.replace("_", " ").capitalize(),
                count,
                f"evals/datasets/{path.name}",
                effect,
                "14",
            )
        )
    items.extend(
        (
            _item(
                "Online score sample rate",
                settings.online_sample_rate,
                "AVK_AGENTS_ONLINE_SAMPLE_RATE",
                "Share of answers scored online; 0.1 in production.",
                "14",
            ),
            _item(
                "Online review sample rate",
                settings.online_review_sample_rate,
                "AVK_AGENTS_ONLINE_REVIEW_SAMPLE_RATE",
                "Share of answers sent to the annotation queue for review, drawn independently.",
                "14",
            ),
        )
    )
    return tuple(items)


def tuning_view(
    current: runtime.AgentRuntime,
    compute_limits: limits.Limits,
    *,
    nodes: tuple[str, ...] | None = None,
) -> TuningView:
    """Read the console's runtime without calling any tools, models or engine jobs (plan 12)."""
    return TuningView(
        groups=(
            TuningGroup(name="Models", items=_models(current.models)),
            TuningGroup(name="Prompts", items=_prompts()),
            TuningGroup(
                name="Graph", items=_graph(current, nodes if nodes is not None else _graph_nodes())
            ),
            TuningGroup(name="Audit gate", items=_audit(current.models)),
            TuningGroup(name="Guardrails", items=_guardrails(current.settings, compute_limits)),
            TuningGroup(name="Data and semantics", items=_registries(current)),
            TuningGroup(name="Evaluation", items=_evaluation(current.settings)),
        )
    )
