"""The read-only tuning inventory over the in-process demo world (plan 8.1–8.6, 12, 14, 15)."""

from collections.abc import Iterator
from dataclasses import asdict, replace
from inspect import signature
from pathlib import Path
from typing import get_args

import pytest
from avk.testing.parity import CHANGE_PCT_ABSOLUTE_FLOOR, CLASS_RULES, VALUE_ABSOLUTE_FLOOR
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from avk_agents.agents import gateway, interrupts, prompts
from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.agents.graph import build_graph
from avk_agents.agents.models import MAX_TOKENS, ROLE_TIERS, TEMPERATURE, TIERS, ModelFactory
from avk_agents.agents.nodes import intake, planning
from avk_agents.agents.runtime import AgentRuntime, Budget
from avk_agents.analytics.crossbasis import mapping_registry
from avk_agents.analytics.registry import ANALYTICS
from avk_agents.config import Settings
from avk_agents.evals import datasets
from avk_agents.governance import audit, pseudonymise, redaction
from avk_agents.jobs import approvals
from avk_agents.jobs.limits import Limits
from avk_agents.mcp_servers.actuarial_data import sql_guard
from avk_agents.mcp_servers.sandbox import runner
from avk_agents.mcp_servers.valuation_engine.capabilities import aoc_config
from avk_agents.mcp_servers.valuation_engine.service import run_sandbox_process
from avk_agents.schemas.plan import CheckId
from avk_agents.schemas.tools import Principal
from avk_agents.schemas.tuning import TuningValue, TuningView
from avk_agents.semantic.classes import exact_columns
from avk_agents.semantic.registry import capabilities, load
from avk_agents.service.app import create_app
from avk_agents.service.threads import DECIDERS, RECURSION_LIMIT
from avk_agents.service.wiring import StaticGateway

pytestmark = pytest.mark.integration


class ScriptedChat(FakeListChatModel):
    temperature: float = 0.2
    max_tokens: int = 83


class CriticOnlyModelFactory(ModelFactory):
    def uses_llm(self, role: str) -> bool:
        return role == "critic"


@pytest.fixture(autouse=True)
def no_ambient_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return replace(
        Settings.from_env(home=tmp_path),
        principal=Principal(user_id="demo", role="requester", products=("TERM",)),
        model_provider="offline",
        approval_ttl_seconds=123,
    )


@pytest.fixture
def models(settings: Settings) -> ModelFactory:
    return CriticOnlyModelFactory(
        settings,
        chat_models={ROLE_TIERS["critic"]: ScriptedChat(responses=["unused"])},
    )


@pytest.fixture
def client(settings: Settings, models: ModelFactory) -> Iterator[TestClient]:
    with TestClient(
        create_app(
            settings,
            tools=StaticGateway(WorldGateway(DemoWorld())),
            models=models,
            worker=False,
            start_threads=False,
            static=None,
        )
    ) as client:
        yield client


def _values(text: str) -> dict[str, dict[str, TuningValue]]:
    view = TuningView.model_validate_json(text)
    return {group.name: {item.name: item.value for item in group.items} for group in view.groups}


def test_exposes_all_tuning_groups_without_starting_a_thread(client: TestClient) -> None:
    response = client.get("/api/tuning")
    assert response.status_code == 200
    groups = response.json()["groups"]
    assert [group["name"] for group in groups] == [
        "Models",
        "Prompts",
        "Graph",
        "Audit gate",
        "Guardrails",
        "Data and semantics",
        "Evaluation",
    ]
    for group in groups:
        assert group["items"]
        assert len({item["name"] for item in group["items"]}) == len(group["items"])
        assert all(
            item["source"] and item["affects"] and item["plan_section"] for item in group["items"]
        )
    assert client.get("/api/threads").json() == []


def test_reports_secret_presence_only(
    client: TestClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    api_key = "fake-anthropic-key-never-serialized"
    signing_key = "fake-signing-key-never-serialized"
    pseudonym_key = "fake-pseudonym-key-never-serialized"
    key_path = settings.keys / approvals.KEY_FILE
    before = _values(client.get("/api/tuning").text)
    assert not key_path.exists()
    assert not (settings.keys / pseudonymise.KEY_FILE).exists()
    monkeypatch.setenv("ANTHROPIC_API_KEY", api_key)
    key_path.write_text(signing_key, encoding="utf-8")
    (settings.keys / pseudonymise.KEY_FILE).write_text(pseudonym_key, encoding="utf-8")
    after = client.get("/api/tuning")
    assert all(secret not in after.text for secret in (api_key, signing_key, pseudonym_key))
    present = _values(after.text)
    for group, name in (
        ("Models", "Anthropic API key"),
        ("Guardrails", "Approval signing key"),
        ("Guardrails", "Pseudonymisation key"),
    ):
        assert before[group][name] == "not set"
        assert present[group][name] == "set"


def test_model_and_prompt_values(client: TestClient, models: ModelFactory) -> None:
    values = _values(client.get("/api/tuning").text)
    expected: dict[str, TuningValue] = {
        "Default provider": models.provider,
        "Anthropic API key": "not set",
        "Anthropic temperature": TEMPERATURE,
        "Anthropic output token limit": MAX_TOKENS,
    }
    for tier in TIERS:
        expected[f"Configured {tier} model"] = models.configured_id(tier)
    for role in ROLE_TIERS:
        label = role.replace("_", " ").capitalize()
        active = role == "critic"
        expected[f"{label} provider"] = "scripted" if active else "offline"
        expected[f"{label} model"] = ScriptedChat.__name__ if active else "offline"
        if active:
            model = models.for_role(role)
            assert isinstance(model, ScriptedChat)
            expected[f"{label} temperature"] = model.temperature
            expected[f"{label} output token limit"] = model.max_tokens
    assert values["Models"] == expected
    assert values["Prompts"] == prompts.prompt_hashes(prompts.PROMPT_NAMES)


def test_graph_and_audit_values(client: TestClient, models: ModelFactory) -> None:
    values = _values(client.get("/api/tuning").text)
    assert values["Graph"] == {
        "Nodes": tuple(build_graph().builder.nodes),
        "Specialists": planning.AGENTS,
        "Graph step limit": RECURSION_LIMIT,
        "Clarifications": intake.MAX_CLARIFICATIONS,
        "Plan rejections": planning.MAX_REJECTIONS,
        "Compute tasks per plan": planning.MAX_COMPUTE_TASKS,
        "Audit re-plans": AgentRuntime.max_audit_replans,
        "Tool retries per task": Budget().max_retries_per_task,
        "Tool calls per question": Budget().max_tool_calls,
        "Model seconds per question": Budget().max_model_seconds,
        "Job poll seconds": AgentRuntime.poll_seconds,
        "Long job estimate seconds": AgentRuntime.long_job_seconds,
        **dict(zip(interrupts.KINDS, interrupts.KINDS, strict=True)),
    }
    assert values["Audit gate"] == {
        **{check: "Blocks release" for check in get_args(CheckId) if check != "critic"},
        "Critic": "Advisory",
        "Critic enabled": models.uses_llm("critic"),
        "Critic tier": ROLE_TIERS["critic"],
        **{f"{key} parity class": val for key, val in CLASS_RULES.items()},
        "Monetary absolute floor": VALUE_ABSOLUTE_FLOOR,
        "Percentage change absolute floor": CHANGE_PCT_ABSOLUTE_FLOOR,
        **{f"A4 {name}": spec.tolerance for name, spec in ANALYTICS.items()},
    }


def test_guardrail_values(client: TestClient, settings: Settings) -> None:
    values = _values(client.get("/api/tuning").text)
    assert values["Guardrails"] == {
        "Approval token lifetime (seconds)": settings.approval_ttl_seconds,
        "Cold compile business hours": settings.business_hours,
        "Approval signing key": "not set",
        "Pseudonymisation key": "not set",
        "Product entitlements": settings.principal.products,
        "Legal entity entitlements": settings.principal.legal_entities,
        "Minimum audited cell size": audit.AuditScope().min_cell,
        "Redacted fields": tuple(sorted(redaction.DENIED_FIELDS)),
        **{f"Deciders for {key} cards": tuple(sorted(roles)) for key, roles in DECIDERS.items()},
        "Token issuer roles for requester approval": tuple(
            role for role in approvals.ROLE_RANK if approvals.may_approve(role, "requester")
        ),
        "Token issuer roles for reviewer approval": tuple(
            role for role in approvals.ROLE_RANK if approvals.may_approve(role, "reviewer")
        ),
        **{
            f"{role}.{key}": value
            for role, role_limits in Limits().by_role.items()
            for key, value in role_limits.model_dump().items()
        },
        "Tool result character limit": gateway.MODEL_VIEW_CHARS,
        "Tool result item limit": gateway.MODEL_VIEW_ITEMS,
        "SQL row limit": sql_guard.MAX_ROWS,
        "SQL preview rows": sql_guard.PREVIEW_ROWS,
        "SQL timeout (seconds)": sql_guard.TIMEOUT_S,
        **{f"Sandbox {key}": val for key, val in asdict(runner.SandboxLimits()).items()},
        "Sandbox output count": runner.MAX_OUTPUTS,
        "Sandbox vector length": runner.MAX_VECTOR,
        "Sandbox script length": runner.MAX_SCRIPT,
        "Sandbox tool timeout (seconds)": signature(run_sandbox_process)
        .parameters["timeout"]
        .default,
    }


def test_registry_counts_and_evaluation_values(client: TestClient) -> None:
    values = _values(client.get("/api/tuning").text)
    semantic = load()
    identifiers, text = exact_columns()
    cross_basis = mapping_registry()
    aoc = aoc_config()
    # Each exact column counts once per class. Cross-basis adds its three registry sections.
    # AoC counts every configured group once per product.
    cross_basis_count = (
        len(cross_basis.mechanisms) + len(cross_basis.products) + len(cross_basis.bridge)
    )
    assert values["Data and semantics"] == {
        "Measures": len(semantic.measures),
        "Sign conventions": len(semantic.signs),
        "Column classes": len(identifiers) + len(text),
        "Cross-basis map": cross_basis_count,
        "AoC groups": sum(len(product.groups) for product in aoc.products.values()),
        "Ladder column maps": len(aoc.ladder),
        "Capabilities": len(capabilities().products),
    }
    assert values["Evaluation"] == {
        **datasets.thresholds(),
        "Golden": len(datasets.examples("golden")),
        "Adversarial": len(datasets.examples("adversarial")),
        "Planted books": len(datasets.planted_books().books),
        "Asymmetry books": len(datasets.asymmetry_books().books),
        "Online score sample rate": 1.0,
        "Online review sample rate": 0.0,
    }
