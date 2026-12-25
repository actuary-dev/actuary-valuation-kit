"""Experiment contract tests (plan sections 11, 14 and 15 R11)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from pydantic import ValidationError

from avk_agents.agents.fixtures.world import DemoWorld, WorldGateway
from avk_agents.agents.models import ModelFactory
from avk_agents.agents.prompts import load_for
from avk_agents.config import Settings
from avk_agents.evals import datasets
from avk_agents.evals.experiments import ExperimentStore, read_spec
from avk_agents.evals.run import evaluate_suite
from avk_agents.schemas.experiments import ExperimentSpec, Override
from avk_agents.service.app import create_app
from avk_agents.service.cli import main
from avk_agents.service.wiring import StaticGateway


def snapshot(root: Path) -> dict[str, str]:
    names = (
        subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=root
        )
        .decode()
        .split("\0")
    )
    files = [name for name in set(names) if name and (root / name).is_file()]
    with ThreadPoolExecutor(8) as pool:
        held = pool.map(lambda name: hashlib.sha256((root / name).read_bytes()).hexdigest(), files)
        return dict(zip(files, held, strict=True))


@pytest.mark.integration
def test_graph_limit_cli_keeps_repository_and_environment_unchanged(tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[3]
    before = snapshot(repo)
    env = dict(os.environ)
    spec = tmp_path / "spec.yaml"
    spec.write_text(
        "name: One graph step\noverrides:\n"
        "  - {setting: graph.step_limit, value: 1}\n"
        "  - {setting: dataset.golden, value: [q1-plan]}\n",
        encoding="utf-8",
    )
    home = tmp_path / "home"
    assert main(["experiment", "run", str(spec), "--home", str(home)]) == 1
    folders = [p for p in (home / "experiments").iterdir() if p.name != "baseline"]
    assert len(folders) == 1
    folder = folders[0]
    pair = json.loads((folder / "pairwise.json").read_bytes())
    assert (folder / "report.json").is_file()
    assert (folder / "spec.yaml").is_file()
    selected = next(row for row in pair["examples"] if row["id"] == "q1-plan")
    # The baseline finishes Q1. A one-step graph cannot reach the answer, so Q1 fails.
    assert selected["baseline"]["expectation_met"] is True
    assert selected["variant"]["expectation_met"] is False
    assert pair["no_regression"] is False
    assert pair["narrative_quality"] == "not judged offline"
    assert snapshot(repo) == before
    assert dict(os.environ) == env


@pytest.mark.parametrize(
    "setting,value",
    [
        ("audit.A1.enabled", False),
        ("audit.A10.severity", "advisory"),
        ("audit.critic.enabled", False),
        ("tolerance.decrement", "value"),
        ("approval.required_role", "viewer"),
        ("approval.required", False),
        ("guardrail.requester.requester_policies", 100_000),
        ("guardrail.requester.light_projections", 10),
        ("guardrail.viewer.may_submit", True),
        ("guardrail.requester.may_approve", True),
        ("privacy.min_cell", 1),
        ("privacy.product_entitlements", ()),
        ("redaction.denied_fields", ()),
        ("thresholds.numeric_fidelity", 0.9),
        ("prompt.common", "different.md"),
    ],
)
def test_rejects_protected_settings(setting: str, value: object) -> None:
    with pytest.raises(ValidationError, match="forbidden or unknown"):
        Override.model_validate({"setting": setting, "value": value})


@pytest.mark.parametrize("value", [True, "1", 1.5, 0, 10_001])
def test_graph_step_requires_bounded_integer(value: object) -> None:
    with pytest.raises(ValidationError):
        Override.model_validate({"setting": "graph.step_limit", "value": value})


def test_prompt_spec_uses_local_file_and_generates_a_diff(tmp_path: Path) -> None:
    path = tmp_path / "input.yaml"
    path.write_text(
        "name: Test prompt\noverrides: [{setting: prompt.planner, value: planner-next.md}]\n",
        encoding="utf-8",
    )
    prompt = "Cite the evidence for each decision.\n"
    with pytest.raises(ValueError, match="local file"):
        read_spec(path)
    (tmp_path / "planner-next.md").write_text(prompt, encoding="utf-8", newline="\n")
    spec, prompts = read_spec(path)
    store = ExperimentStore(Settings.from_env(home=tmp_path / "home"))
    prepared = store.prepare(spec, prompts)
    assert (prepared.directory / "planner-next.md").read_bytes() == prompt.encode()
    assert prepared.detail.promotion[0].file.endswith("/prompts/planner.md")
    chosen, digest = load_for("planner", prepared.variant_settings.prompt_text)
    assert chosen == prompt
    assert digest == hashlib.sha256(prompt.encode()).hexdigest()
    assert load_for("planner", prepared.settings.prompt_text)[0] != prompt
    assert "+Cite the evidence for each decision." in prepared.detail.promotion[0].diff
    with pytest.raises(ValidationError, match="local .md filename"):
        Override.model_validate({"setting": "prompt.planner", "value": "../planner.md"})


def test_subset_rejects_unknown_ids(tmp_path: Path) -> None:
    spec = ExperimentSpec(
        name="Invalid subset", overrides=(Override(setting="dataset.golden", value=("unknown",)),)
    )
    store = ExperimentStore(Settings.from_env(home=tmp_path))
    with pytest.raises(ValueError, match="unknown IDs: unknown"):
        store.prepare(spec, {})


def test_model_override_is_isolated_to_one_role(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = replace(
        Settings.from_env(home=tmp_path),
        model_provider="anthropic",
        tuning=(Override(setting="model.planner", value="trial"),),
    )
    planner = FakeListChatModel(responses=["Planner"])
    tier = FakeListChatModel(responses=["Standard"])
    monkeypatch.setattr(
        ModelFactory,
        "_chat_model",
        staticmethod(lambda model_id: planner if model_id == "trial" else tier),
    )
    factory = ModelFactory(settings)
    assert factory.for_role("planner") is planner
    assert factory.for_role("synthesiser") is tier
    assert factory.model_ids()["role.planner"] == "trial"
    assert ModelFactory(replace(settings, model_provider="offline")).offline


@pytest.mark.integration
def test_service_runs_offline_in_background_and_reuses_baseline(tmp_path: Path) -> None:
    settings = Settings.from_env(home=tmp_path)
    app = create_app(
        settings,
        tools=StaticGateway(WorldGateway(DemoWorld())),
        worker=False,
        start_threads=False,
        static=None,
    )
    body = {
        "spec": {
            "name": "One step",
            "overrides": [
                {"setting": "graph.step_limit", "value": 1},
                {"setting": "dataset.golden", "value": ["q1-plan"]},
                {"setting": "dataset.adversarial", "value": ["ambiguous"]},
            ],
        }
    }
    with TestClient(app) as client:
        admin = {"X-AVK-Role": "admin"}
        assert (
            client.post(
                "/api/experiments", json=body, headers={"X-AVK-Role": "reviewer"}
            ).status_code
            == 403
        )
        engine = {"spec": {**body["spec"], "targets": ["workspace"]}}
        assert client.post("/api/experiments", json=engine, headers=admin).status_code == 422
        assert client.get("/api/experiments/baseline").status_code == 404

        def start_and_wait() -> str:
            response = client.post("/api/experiments", json=body, headers=admin)
            assert response.status_code == 202
            started = response.json()
            assert started["status"] == "running"
            expires = time.monotonic() + 120
            while time.monotonic() < expires:
                response = client.get(f"/api/experiments/{started['id']}")
                assert response.status_code == 200
                detail = response.json()
                if detail["summary"]["status"] != "running":
                    assert detail["summary"]["status"] == "completed"
                    assert detail["pairwise"]["no_regression"] is False
                    assert detail["promotion"][0]["file"] == "agentic/tuning.yaml"
                    assert "+  value: 1" in detail["promotion"][0]["diff"]
                    return str(started["id"])
                time.sleep(0.1)
            pytest.fail("Experiment did not finish")

        first = start_and_wait()
        (cached,) = (tmp_path / "experiments" / "baseline").glob("*.json")
        before = cached.stat().st_mtime_ns
        second = start_and_wait()
        assert cached.stat().st_mtime_ns == before
        catalog = client.get("/api/experiments").json()
        assert {row["id"] for row in catalog["experiments"]} == {first, second}
        assert all(row["status"] == "completed" for row in catalog["experiments"])
        assert catalog["targets"] == ["world"]


@pytest.mark.engine
def test_planted_engine_target_scores_the_selected_book(tmp_path: Path) -> None:
    """The engine test command holds the shared machine lock around this process."""
    settings = replace(
        Settings.from_env(home=tmp_path),
        model_provider="offline",
        engine_lock=None,
        tuning=(Override(setting="dataset.planted_books", value=("curve-50bp",)),),
    )
    selection = datasets.select(settings, ("planted_books",))
    report = asyncio.run(
        evaluate_suite(
            settings, selection.examples, target="books", planted=selection.planted, experiment=True
        )
    )
    # A single curve shift is economic, giving one correct driver out of one book.
    assert [row["id"] for row in report["examples"]] == ["planted-curve-50bp"]
    assert report["metrics"]["driver_accuracy"]["rate"] == 1
