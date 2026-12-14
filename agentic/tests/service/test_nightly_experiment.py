"""Nightly runner coverage on the offline demo world (plan §14)."""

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


@pytest.fixture
def nightly_experiment() -> ModuleType:
    script = Path(__file__).resolve().parents[2] / "scripts" / "nightly_experiment.py"
    spec = importlib.util.spec_from_file_location("nightly_experiment", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_skips_without_credentials(
    nightly_experiment: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert nightly_experiment.main(["--model-provider", "anthropic", "--home", str(tmp_path)]) == 0
    assert capsys.readouterr().out == "skipped: model provider credentials not set\n"
    assert not (tmp_path / "experiments").exists()


def test_offline_nightly_uses_current_baseline(
    nightly_experiment: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(nightly_experiment, "ROOT", tmp_path)
    monkeypatch.setenv("AVK_AGENTS_MODEL_PROVIDER", "anthropic")
    assert (
        nightly_experiment.main(
            ["--model-provider", "offline", "--target", "world", "--home", str(tmp_path)]
        )
        == 0
    )
    (path,) = (tmp_path / "experiments").glob("*/pairwise.json")
    pair = json.loads(path.read_bytes())
    assert pair["narrative_quality"] == "not judged offline"
    assert pair["baseline_release"] is None
    assert pair["examples"]
    assert all(row["baseline"]["expectation_met"] for row in pair["examples"])


def test_offline_nightly_uses_latest_release(
    nightly_experiment: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "evals/releases"
    directory.mkdir(parents=True)
    for version, passed in (("1.9", 0), ("1.10", 1)):
        snapshot = ReleaseSnapshot(
            version=version,
            commit="a" * 40,
            date=datetime.now(UTC),
            dataset_digests={},
            report_sha256="b" * 64,
            metrics={"expectations": {"rate": passed, "threshold": 1.0}},
            thresholds={},
            blocked=False,
        )
        (directory / f"{version}.json").write_text(snapshot.model_dump_json(), encoding="utf-8")
    monkeypatch.setattr(nightly_experiment, "ROOT", tmp_path)
    original = ExperimentStore._evaluate

    def evaluate(
        self: ExperimentStore, experiment: Experiment, *, baseline: bool
    ) -> dict[str, Any]:
        assert not baseline
        return original(self, experiment, baseline=False)

    monkeypatch.setattr(ExperimentStore, "_evaluate", evaluate)
    assert (
        nightly_experiment.main(
            ["--model-provider", "offline", "--target", "world", "--home", str(tmp_path)]
        )
        == 0
    )
    (path,) = (tmp_path / "experiments").glob("*/pairwise.json")
    pair = json.loads(path.read_bytes())
    assert pair["baseline_release"] == "1.10"
    assert pair["baseline_commit"] == "a" * 40
    assert pair["examples"] == []
    # The latest release recorded one pass out of one, so its expectation rate is 1.
    assert next(row for row in pair["metrics"] if row["name"] == "expectations")["baseline"] == 1


def test_provider_failure_output_excludes_credentials(
    nightly_experiment: ModuleType,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake_credential = "invented-provider-key"
    monkeypatch.setenv("ANTHROPIC_API_KEY", fake_credential)

    def fail(*args: Any, **kwargs: Any) -> None:
        print(fake_credential)
        logging.error(fake_credential)
        raise RuntimeError(fake_credential)

    monkeypatch.setattr(ExperimentStore, "prepare", fail)
    assert nightly_experiment.main(["--model-provider", "anthropic", "--home", str(tmp_path)]) == 2
    output = capsys.readouterr()
    assert fake_credential not in output.out + output.err
    assert "nightly experiment failed" in output.err
