"""Project contracts: dependency pins, the engine baseline policy (plan sections 2.6 and 11)
and the PR #5 fixes M0 relies on.

The baseline fails only when numbers can change: the saved tables, their manifest or the
tolerance policy (src/avk/testing/parity.py) moved, or a product's kernel identity changed.
A different wheel, version, source tree or installed build is a pytest warning.
"""

from __future__ import annotations

import importlib.util
import os
import re
import runpy
import sys
import tomllib
import warnings
from importlib.metadata import requires
from pathlib import Path
from types import ModuleType

import avk.api
import polars as pl
import pytest

from avk_agents.catalog.engine_build import (
    BASELINE,
    Drift,
    EngineBaseline,
    EngineBaselineWarning,
    Observation,
    baseline_drift,
    baseline_from,
    observe,
)
from avk_agents.semantic.registry import capabilities, load
from tests.conftest import REPOSITORY

AGENTIC = REPOSITORY / "agentic"


@pytest.mark.parametrize("tests", [REPOSITORY / "tests", AGENTIC / "tests"], ids=["avk", "agentic"])
def test_a_product_that_a_test_puts_in_use_is_not_written_to_the_repository(
    tests: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AVK_EXTENSIONS_FILE", "")  # given back after the test
    settings = runpy.run_path(str(tests / "conftest.py"))
    listed = Path(os.environ["AVK_EXTENSIONS_FILE"])
    assert settings and listed.parent.is_dir() and not listed.exists()
    assert not listed.resolve().is_relative_to(REPOSITORY)
    assert not list(tests.glob("*extensions*.json"))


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


def _rebaseline_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("rebaseline", AGENTIC / "scripts/rebaseline.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def observation(tmp_path_factory: pytest.TempPathFactory) -> Observation:
    """The checkout and installed engine now: wheel, kernel listing, saved-table digests."""
    return observe(REPOSITORY, tmp_path_factory.mktemp("wheel"))


@pytest.fixture(scope="module")
def drift(observation: Observation) -> list[Drift]:
    return baseline_drift(BASELINE, observation)


def test_baseline_is_recorded() -> None:
    assert re.fullmatch(r"[0-9a-f]{40}", BASELINE.source_commit)
    assert BASELINE.kernel_identities
    for identities in BASELINE.kernel_identities.values():
        assert set(identities) == set(capabilities().products)


def test_baseline_block_is_what_rebaseline_writes() -> None:
    """scripts/rebaseline.py is idempotent: rendering the recorded baseline reproduces the
    generated block of catalog/engine_build.py byte for byte."""
    script = _rebaseline_script()
    source = (AGENTIC / "src/avk_agents/catalog/engine_build.py").read_text(encoding="utf-8")
    match = script.BLOCK.search(source)
    assert match is not None
    assert match.group(0) == match.group(1) + script.render(BASELINE) + match.group(2)


def test_saved_results_and_tolerance_policy_are_the_baseline(drift: list[Drift]) -> None:
    """Hard failure: the numerical reference moved (CLAUDE.md: maintainer approval)."""
    moved = [d for d in drift if d.severity == "hard" and d.item != "kernel_identities"]
    assert moved == [], (
        "the saved tables or src/avk/testing/parity.py differ from the baseline: a change to "
        "saved results needs maintainer approval; then run scripts/rebaseline.py and re-run "
        "the reproduction (scripts/reproduce_demo.py)"
    )


def test_kernel_identities_are_the_baseline(drift: list[Drift]) -> None:
    """Hard failure: the generated arithmetic of a product changed, so its numbers can."""
    changed = [d for d in drift if d.severity == "hard" and d.item == "kernel_identities"]
    assert changed == [], (
        f"{changed[0].detail if changed else ''}: run scripts/rebaseline.py and re-run the "
        "reproduction (scripts/reproduce_demo.py run and verify)"
    )


def test_other_engine_differences_only_warn(drift: list[Drift]) -> None:
    """A wheel, version, source tree or installed build that differs changes no number."""
    for item in drift:
        if item.severity == "soft":
            warnings.warn(EngineBaselineWarning(f"{item.item}: {item.detail}"), stacklevel=1)
    assert all(d.severity in ("hard", "soft") for d in drift)


def _observed(baseline: EngineBaseline = BASELINE, /, **changes: object) -> Observation:
    """Observe the given baseline on its first machine, with changes (plan section 2.6)."""
    machine, identities = next(iter(baseline.kernel_identities.items()))
    base = Observation(
        source_commit=baseline.source_commit,
        source_tree=baseline.source_tree,
        engine_version=baseline.engine_version,
        wheel_sha256=baseline.wheel_sha256,
        wheel_recorded_on=baseline.wheel_recorded_on,
        installed_matches_wheel=None,
        machine=machine,
        kernel_identities=dict(identities),
        saved_manifest_sha256=baseline.saved_manifest_sha256,
        saved_tables_sha256=baseline.saved_tables_sha256,
        parity_sha256=baseline.parity_sha256,
    )
    return base.model_copy(update=changes)


@pytest.mark.parametrize(
    ("flags", "changes", "drift_lines", "code", "notice"),
    [
        (["--check"], {}, [], 0, "baseline unchanged"),
        (["--check"], {"engine_version": "2"}, ["soft  engine_version"], 0, "soft drift only"),
        (
            ["--check"],
            {"installed_matches_wheel": "one file differs"},
            ["soft  installed"],
            0,
            "soft drift only",
        ),
        (
            ["--check"],
            {"parity_sha256": "7" * 64, "engine_version": "2"},
            ["hard  parity_sha256", "soft  engine_version"],
            1,
            "baseline differs: run scripts/rebaseline.py to record it",
        ),
        (["--strict"], {}, [], 0, "baseline unchanged"),
        (
            ["--check", "--strict"],
            {"installed_matches_wheel": "one file differs"},
            ["soft  installed"],
            1,
            "baseline differs: run scripts/rebaseline.py to record it",
        ),
    ],
    ids=["unchanged", "version", "installed", "parity-and-version", "strict-clean", "strict-drift"],
)
def test_rebaseline_check(
    flags: list[str],
    changes: dict[str, object],
    drift_lines: list[str],
    code: int,
    notice: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    """Check the CLI under WP1 (plan sections 2.6 and 11, M0 row).

    Matching fields give no drift. A version or installed-build change leaves the numerical
    reference intact. Changing the parity digest moves that reference even with a soft change
    alongside it. Strict mode fails on an installed-build warning even with no fields to write.
    """
    baseline = EngineBaseline(
        description="test baseline",
        source_commit="1" * 40,
        source_tree="2" * 40,
        engine_version="1",
        wheel_sha256="3" * 64,
        wheel_recorded_on="test machine, lf sources",
        kernel_identities={"test": {"TERM": "4" * 64}},
        saved_manifest_sha256="5" * 64,
        saved_tables_sha256="6" * 64,
        parity_sha256="0" * 64,
    )
    observation = _observed(baseline, **changes)
    script = _rebaseline_script()
    module = tmp_path / "engine_build.py"
    monkeypatch.setattr(sys, "argv", ["rebaseline.py", *flags])
    monkeypatch.setattr(script, "MODULE", module)
    monkeypatch.setattr(script, "BASELINE", baseline)
    monkeypatch.setattr(script, "observe", lambda _repository, _wheels: observation)

    assert script.main() == code
    output = capsys.readouterr().out.splitlines()
    assert [line.split(":", 1)[0] for line in output[:-1]] == drift_lines
    assert output[-1] == notice
    assert not module.exists()


def test_drift_is_hard_only_when_numbers_can_change() -> None:
    assert baseline_drift(BASELINE, _observed()) == []
    severity = {
        "saved_tables_sha256": "hard",
        "saved_manifest_sha256": "hard",
        "parity_sha256": "hard",
        "wheel_sha256": "soft",
        "source_tree": "soft",
        "engine_version": "soft",
    }
    for item, expected in severity.items():
        value = "9.9" if item == "engine_version" else "e" * len(getattr(BASELINE, item))
        (found,) = baseline_drift(BASELINE, _observed(**{item: value}))
        assert (found.item, found.severity) == (item, expected)
    stale = baseline_drift(BASELINE, _observed(installed_matches_wheel="2 files differ"))
    assert [(d.item, d.severity) for d in stale] == [("installed", "soft")]
    machine, identities = next(iter(BASELINE.kernel_identities.items()))
    changed = {**identities, "TERM": "f" * 64}
    (kernels,) = baseline_drift(BASELINE, _observed(kernel_identities=changed))
    assert (kernels.item, kernels.severity) == ("kernel_identities", "hard")
    assert "TERM changed" in kernels.detail and "rebaseline" in kernels.detail
    (elsewhere,) = baseline_drift(BASELINE, _observed(machine="elsewhere"))
    assert (elsewhere.item, elsewhere.severity) == ("kernel_identities", "soft")


def test_rebaseline_keeps_other_machines_only_while_kernels_hold() -> None:
    machine, identities = next(iter(BASELINE.kernel_identities.items()))
    other = BASELINE.model_copy(
        update={
            "kernel_identities": {**BASELINE.kernel_identities, "elsewhere": {"TERM": "a" * 64}}
        }
    )
    same = baseline_from(_observed(), other)
    assert set(same.kernel_identities) == {machine, "elsewhere"}
    moved = baseline_from(_observed(kernel_identities={**identities, "TERM": "f" * 64}), other)
    assert set(moved.kernel_identities) == {machine}
    assert baseline_from(_observed(), BASELINE) == BASELINE


def test_fix_3_policy_numbers_stay_text(tmp_path: Path) -> None:
    """PR #5 fix 3: "0001" and "1" are different policies in a CSV book."""
    import subprocess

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
            assert not (column.startswith("IFRS17_") and column.endswith("_PP")), measure.key
