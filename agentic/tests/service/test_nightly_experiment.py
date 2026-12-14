"""The nightly experiment script, with the fake provider only (plan §14 and §15 R11).

No test calls a model API: the live-provider path stubs the evaluation and checks only which
provider each side was configured with.
"""

from __future__ import annotations

import importlib.util
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from avk_agents.evals.experiments import Experiment, ExperimentStore
from avk_agents.evals.release_evidence import ReleaseSnapshot
from avk_agents.schemas.experiments import ExperimentSpec

INVENTED_KEY = "invented-provider-key-0123"


@pytest.fixture
def nightly() -> ModuleType:
    script = Path(__file__).resolve().parents[2] / "scripts" / "nightly_experiment.py"
    spec = importlib.util.spec_from_file_location("nightly_experiment", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_release(root: Path, version: str, rate: float, *, blocked: bool = False) -> None:
    directory = root / "evals" / "releases"
    directory.mkdir(parents=True, exist_ok=True)
    snapshot = ReleaseSnapshot(
        version=version,
        commit="a" * 40,
        date=datetime(2026, 12, 1, tzinfo=UTC),
        dataset_digests={},
        report_sha256="b" * 64,
        metrics={"expectations": {"rate": rate, "threshold": 1.0}},
        thresholds={},
        blocked=blocked,
    )
    (directory / f"{version}.json").write_text(snapshot.model_dump_json(), encoding="utf-8")


def canned_report(rate: float) -> dict[str, Any]:
    """An evaluation report with one rate metric and no examples."""
    return {"metrics": {"expectations": {"rate": rate, "threshold": 1.0}}, "examples": []}


def test_skips_without_credentials(
    nightly: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("AVK_AGENTS_MODEL_PROVIDER", raising=False)
    # Explicitly, and by default: with no credential the configured provider is offline, and
    # the nightly experiment falls back to the real provider, which has no credential.
    for argv in (["--model-provider", "anthropic"], []):
        assert nightly.main([*argv, "--home", str(tmp_path)]) == 0
        assert capsys.readouterr().out == "skipped: model provider credentials not set\n"
    assert not (tmp_path / "experiments").exists()


def test_the_variant_runs_the_real_provider_and_the_baseline_stays_offline(
    nightly: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", INVENTED_KEY)
    monkeypatch.setattr(nightly, "ROOT", tmp_path)  # no release snapshot
    seen: list[tuple[bool, str, str]] = []

    def evaluate(self: ExperimentStore, experiment: Experiment, *, baseline: bool) -> Any:
        side = experiment.settings if baseline else experiment.variant_settings
        seen.append((baseline, side.model_provider, experiment.settings.model_provider))
        # The live variant meets every expectation the offline baseline met: no regression.
        return canned_report(1.0)

    monkeypatch.setattr(ExperimentStore, "_evaluate", evaluate)
    assert nightly.main(["--target", "world", "--home", str(tmp_path)]) == 0
    assert seen == [(True, "offline", "offline"), (False, "anthropic", "offline")]
    (path,) = (tmp_path / "experiments").glob("*/pairwise.json")
    pair = json.loads(path.read_bytes())
    assert pair["narrative_quality"] == "not judged"
    assert pair["baseline_release"] is None
    output = capsys.readouterr()
    assert "anthropic against the current offline baseline" in output.out
    assert INVENTED_KEY not in output.out + output.err


def test_a_regression_against_the_latest_release_exits_1(
    nightly: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", INVENTED_KEY)
    write_release(tmp_path, "1.9", 0.5)
    write_release(tmp_path, "1.10", 1.0)
    write_release(tmp_path, "1.11", 0.0, blocked=True)  # an attempt, never released
    monkeypatch.setattr(nightly, "ROOT", tmp_path)

    def evaluate(self: ExperimentStore, experiment: Experiment, *, baseline: bool) -> Any:
        assert not baseline  # a release snapshot replaces the baseline evaluation
        return canned_report(0.75)

    monkeypatch.setattr(ExperimentStore, "_evaluate", evaluate)
    assert nightly.main(["--target", "world", "--home", str(tmp_path)]) == 1
    (path,) = (tmp_path / "experiments").glob("*/pairwise.json")
    pair = json.loads(path.read_bytes())
    assert (pair["baseline_release"], pair["baseline_commit"]) == ("1.10", "a" * 40)
    assert pair["examples"] == []
    # Release 1.10 met 1.0 of its expectations; the variant meets 0.75 < 1.0: a regression.
    (row,) = pair["metrics"]
    assert (row["baseline"], row["variant"], row["no_regression"]) == (1.0, 0.75, False)


@pytest.mark.integration
def test_offline_nightly_runs_the_world_against_the_current_baseline(
    nightly: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(nightly, "ROOT", tmp_path)
    assert (
        nightly.main(["--model-provider", "offline", "--target", "world", "--home", str(tmp_path)])
        == 0
    )
    (path,) = (tmp_path / "experiments").glob("*/pairwise.json")
    pair = json.loads(path.read_bytes())
    assert pair["narrative_quality"] == "not judged offline"
    assert pair["baseline_release"] is None
    # The fake provider is deterministic, so each example meets its expectation on both sides
    # or on neither (only the measured seconds differ).
    assert pair["examples"] and pair["no_regression"]
    assert all(
        row["baseline"]["expectation_met"] == row["variant"]["expectation_met"]
        for row in pair["examples"]
    )


def test_failure_output_masks_the_credential(
    nightly: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", INVENTED_KEY)

    def fail(*args: Any, **kwargs: Any) -> None:
        print(f"key {INVENTED_KEY}")
        logging.getLogger("avk_agents.evals.experiments").error("key %s", INVENTED_KEY)
        raise RuntimeError(INVENTED_KEY)

    monkeypatch.setattr(ExperimentStore, "prepare", fail)
    assert nightly.main(["--model-provider", "anthropic", "--home", str(tmp_path)]) == 2
    output = capsys.readouterr()
    assert INVENTED_KEY not in output.out + output.err
    assert "key [credential]" in output.out
    assert "RuntimeError: [credential]" in output.err
    assert "nightly experiment failed" in output.err


def test_an_experiment_without_overrides_needs_a_provider_override(tmp_path: Path) -> None:
    from dataclasses import replace

    from avk_agents.config import Settings

    store = ExperimentStore(replace(Settings.from_env(home=tmp_path), model_provider="offline"))
    spec = ExperimentSpec(name="No change", overrides=())
    with pytest.raises(ValueError, match="at least one override"):
        store.prepare(spec, {})
    with pytest.raises(ValueError, match="CLI-only"):
        store.prepare(spec, {}, variant_provider="offline")
