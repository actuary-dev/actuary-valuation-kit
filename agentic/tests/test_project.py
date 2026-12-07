"""Project contracts: dependency pins, the engine baseline, and the PR #5 fixes M0 relies on."""

from __future__ import annotations

import re
import tomllib
from importlib.metadata import requires
from pathlib import Path

import avk.api
import polars as pl
import pytest

from avk_agents.catalog.engine_build import BASELINE, EngineBuild, source_commit
from avk_agents.semantic.registry import load
from tests.conftest import REPOSITORY

AGENTIC = REPOSITORY / "agentic"


def _pins(requirements: list[str]) -> dict[str, str]:
    pins = {}
    for requirement in requirements:
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)\s*==\s*([^;\s]+)", requirement.strip())
        if match:
            pins[match.group(1).lower()] = match.group(2)
    return pins


def test_shared_dependencies_use_the_engine_pins() -> None:
    engine = _pins([r for r in requires("actuary-valuation-kit") or [] if "extra" not in r])
    project = tomllib.loads((AGENTIC / "pyproject.toml").read_text())["project"]
    ours = _pins(project["dependencies"])
    assert ours["pydantic"] == engine["pydantic"] == "2.13.5"
    assert ours["polars"] == engine["polars"]


def test_engine_is_a_non_editable_path_dependency_outside_any_workspace() -> None:
    config = tomllib.loads((AGENTIC / "pyproject.toml").read_text())
    assert config["tool"]["uv"]["sources"]["actuary-valuation-kit"] == {
        "path": "..",
        "editable": False,
    }
    root = tomllib.loads((REPOSITORY / "pyproject.toml").read_text())
    assert "workspace" not in root.get("tool", {}).get("uv", {})


def test_baseline_is_recorded() -> None:
    assert re.fullmatch(r"[0-9a-f]{40}", BASELINE.commit)
    assert BASELINE.branch == "fix/known-faults" and not BASELINE.merged_into_main


def test_installed_engine_is_the_baseline_wheel(tmp_path: Path) -> None:
    """The engine installed here is byte for byte the wheel of this checkout's source, and
    that wheel is the baseline's (uv_build wheels are reproducible)."""
    build = EngineBuild.from_checkout(REPOSITORY, tmp_path)  # raises if the install differs
    assert build.version == avk.api.version()
    if build.commit is not None and build.commit.endswith("+dirty"):
        pytest.skip("engine sources are modified in this checkout")
    assert build.wheel_sha256 == BASELINE.wheel_sha256, (
        "the engine source differs from the recorded baseline: update BASELINE and re-run the "
        "M0 reproduction (scripts/reproduce_demo.py)"
    )
    assert source_commit(REPOSITORY) is not None


def test_fix_3_policy_numbers_stay_text(tmp_path: Path) -> None:
    """PR #5 fix 3: "0001" and "1" are different policies in a CSV book."""
    import subprocess
    import sys

    book = tmp_path / "TERM"
    subprocess.run(
        [
            str(Path(sys.executable).with_name("avk")),
            "demo",
            "generate",
            str(book),
            "--product",
            "TERM",
            "--count",
            "5",
            "--seed",
            "209",
        ],
        check=True,
        capture_output=True,
    )
    policies = pl.read_csv(book / "policies.csv", infer_schema_length=0)
    numbers = ["0001", "1", "00002", "003", "4"]
    policies.with_columns(pl.Series("Policy Number", numbers)).write_csv(book / "policies.csv")
    report = avk.api.check(book / "valuation.json")
    assert report.points is not None
    assert report.points.frame["Policy_Number"].to_list() == numbers


def test_fix_8_no_measure_reads_an_ifrs17_aggregate_ratio() -> None:
    """PR #5 fix 8 changed IFRS 17 aggregate *_pp columns from sums of ratios to book ratios;
    the semantic layer never reads them, so no evidence depends on which build wrote them."""
    for measure in load().measures.values():
        for column in measure.columns():
            assert not (column.startswith("IFRS17_") and column.endswith("_pp")), measure.key


def test_engine_saved_tables_and_root_lock_are_the_baselines() -> None:
    """M0 changes nothing under src/, tests/ or the root uv.lock (CLAUDE.md)."""
    import shutil
    import subprocess

    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not available")
    known = subprocess.run(
        [git, "-C", str(REPOSITORY), "cat-file", "-e", f"{BASELINE.commit}^{{commit}}"],
        capture_output=True,
    )
    if known.returncode != 0:
        pytest.skip("the baseline commit is not in this clone")
    changed = subprocess.run(
        [
            git,
            "-C",
            str(REPOSITORY),
            "diff",
            "--name-only",
            BASELINE.commit,
            "--",
            "src",
            "tests",
            "uv.lock",
            "pyproject.toml",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert changed.stdout == ""
