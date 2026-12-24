"""Build the read-only inventory from the runtime and its sources (plan 8, 12, 14, 15)."""

from __future__ import annotations

import csv
import os
from dataclasses import fields
from functools import cache
from importlib.resources import files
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


@cache
def _texts() -> dict[str, dict[str, str]]:
    text = files("avk_agents.service").joinpath("tuning.csv").read_text(encoding="utf-8")
    return {row["name"]: row for row in csv.DictReader(text.splitlines())}


def _listed(name: str, value: TuningValue) -> TuningItem:
    """An item whose source and explanation stand in `tuning.csv`."""
    row = _texts()[name]
    return _item(name, value, row["source"], row["affects"], row["section"])


def _presence(present: bool) -> str:
    return "set" if present else "not set"


def _models(factory: ModelFactory) -> tuple[TuningItem, ...]:
    path = f"{SRC}/agents/models.py"
    ids = factory.model_ids()
    items = [
        _listed("Default provider", factory.provider),
        _listed("Anthropic API key", _presence(bool(os.getenv("ANTHROPIC_API_KEY")))),
        _listed("Anthropic temperature", TEMPERATURE),
        _listed("Anthropic output token limit", MAX_TOKENS),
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
    items = [
        _listed("Nodes", graph_nodes),
        _listed("Specialists", planning.AGENTS),
        _listed("Graph step limit", current.settings.graph_int("step_limit", RECURSION_LIMIT)),
        _listed(
            "Clarifications",
            current.settings.graph_int("max_clarifications", intake.MAX_CLARIFICATIONS),
        ),
        _listed(
            "Plan rejections", current.settings.graph_int("max_rejections", planning.MAX_REJECTIONS)
        ),
        _listed(
            "Compute tasks per plan",
            current.settings.graph_int("max_compute_tasks", planning.MAX_COMPUTE_TASKS),
        ),
        _listed("Audit re-plans", current.max_audit_replans),
        _listed("Tool retries per task", current.budget.max_retries_per_task),
        _listed("Tool calls per question", current.budget.max_tool_calls),
        _listed("Model seconds per question", current.budget.max_model_seconds),
        _listed("Job poll seconds", current.poll_seconds),
        _listed("Long job estimate seconds", current.long_job_seconds),
    ]
    items.extend(_listed(kind, kind) for kind in interrupts.KINDS)
    return tuple(items)


def _audit(factory: ModelFactory) -> tuple[TuningItem, ...]:
    items = [_listed(check, "Blocks release") for check in get_args(CheckId) if check != "critic"]
    items.extend(
        (
            _listed("Critic", "Advisory"),
            _listed("Critic enabled", factory.uses_llm("critic")),
            _listed("Critic tier", ROLE_TIERS["critic"]),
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
            _listed("Monetary absolute floor", VALUE_ABSOLUTE_FLOOR),
            _listed("Percentage change absolute floor", CHANGE_PCT_ABSOLUTE_FLOOR),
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
    items = [
        _listed("Approval token lifetime (seconds)", settings.approval_ttl_seconds),
        _listed("Cold compile business hours", settings.business_hours),
        _listed("Approval signing key", _presence(approvals.key_path(settings).is_file())),
        _listed(
            "Pseudonymisation key", _presence((settings.keys / pseudonymise.KEY_FILE).is_file())
        ),
        _listed("Product entitlements", settings.principal.products),
        _listed("Legal entity entitlements", settings.principal.legal_entities),
        _listed("Minimum audited cell size", audit.AuditScope().min_cell),
        _listed("Redacted fields", tuple(sorted(redaction.DENIED_FIELDS))),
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
    items.extend(
        (
            _listed("Tool result character limit", gateway.MODEL_VIEW_CHARS),
            _listed("Tool result item limit", gateway.MODEL_VIEW_ITEMS),
            _listed("SQL row limit", sql_guard.MAX_ROWS),
            _listed("SQL preview rows", sql_guard.PREVIEW_ROWS),
            _listed("SQL timeout (seconds)", sql_guard.TIMEOUT_S),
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
            _listed("Sandbox output count", runner.MAX_OUTPUTS),
            _listed("Sandbox vector length", runner.MAX_VECTOR),
            _listed("Sandbox script length", runner.MAX_SCRIPT),
            _listed(
                "Sandbox tool timeout (seconds)",
                signature(run_sandbox_process).parameters["timeout"].default,
            ),
        )
    )
    return tuple(items)


def _registries(current: runtime.AgentRuntime) -> tuple[TuningItem, ...]:
    semantic = current.semantic
    bridge = mapping_registry()
    aoc = aoc_config()
    return (
        _listed("Measures", len(semantic.measures)),
        _listed("Sign conventions", len(semantic.signs)),
        _listed("Column classes", sum(map(len, exact_columns()))),
        _listed(
            "Cross-basis map", len(bridge.mechanisms) + len(bridge.products) + len(bridge.bridge)
        ),
        _listed("AoC groups", sum(len(p.groups) for p in aoc.products.values())),
        _listed("Ladder column maps", len(aoc.ladder)),
        _listed("Capabilities", len(current.capabilities.products)),
    )


def _evaluation(settings: Settings) -> tuple[TuningItem, ...]:
    threshold_path = "evals/thresholds.yaml"
    items = [
        _item(name, value, threshold_path, "Threshold for the named release metric.", "14")
        for name, value in (datasets.thresholds().items() if datasets.THRESHOLDS.is_file() else ())
    ]
    if not items:
        items.append(_listed("Thresholds", None))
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
            _listed("Online score sample rate", settings.online_sample_rate),
            _listed("Online review sample rate", settings.online_review_sample_rate),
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
