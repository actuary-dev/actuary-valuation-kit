"""Exercise release and model inventory evidence in temporary repos (plan §§11 and 14)."""

from __future__ import annotations

import json
import runpy
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from typing import Any

import pytest

AGENTIC = Path(__file__).resolve().parents[2]


def git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false", *args],
        cwd=root,
        text=True,
    ).strip()


def commit(root: Path, message: str) -> str:
    git(root, "add", ".")
    git(root, "commit", "-qm", message)
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "governance@example.invalid")
    git(tmp_path, "config", "user.name", "Governance Test")
    root = tmp_path / "agentic"
    (root / "evals/reports/local").mkdir(parents=True)
    (root / "evals/datasets").mkdir()
    (root / "docs").mkdir()
    (root / ".gitignore").write_text("evals/reports/local/\n/scripts/\n", encoding="utf-8")
    (root / "evals/datasets/golden.yaml").write_bytes(b"examples: []\n")
    (root / "evals/thresholds.yaml").write_text(
        "numeric_fidelity: 1.0\n"
        "driver_accuracy: 0.95\n"
        "median_read_only_seconds: 60.0\n"
        "class_budgets:\n"
        "  read_only: {median_seconds: 60, median_model_tokens: 30000}\n"
        "cold_compile_business_hours: [9, 18]\n",
        encoding="utf-8",
    )
    (root / "docs/model-card.md").write_bytes(b"# Model card\n")
    (root / "docs/model-approvals.yaml").write_bytes(b"[]\n")
    commit(root, "candidate")
    return root


def report(root: Path, **fields: Any) -> Path:
    saved: dict[str, Any] = {
        "commit": git(root, "rev-parse", "HEAD"),
        "generated_at": "2026-12-13T00:00:00+00:00",
        "target": "all",
        "planted_books": True,
        "asymmetry_books": True,
        "examples": [{"id": "invented", "target": "workspace"}],
        "metrics": {
            "numeric_fidelity": {"passed": 20, "total": 20, "met": True},
            "driver_accuracy": {"passed": 19, "total": 20, "met": True},
            "median_read_only_seconds": {"count": 1, "median": 40},
            "cost_latency_by_class": {
                "classes": {
                    "read_only": {
                        "count": 1,
                        "median_seconds": 40,
                        "budget_seconds": 60,
                        "median_model_tokens": None,
                        "met": True,
                    }
                }
            },
        },
    }
    path = root / "evals/reports/local/candidate.json"
    saved.update(fields)
    path.write_text(json.dumps(saved), encoding="utf-8")
    return path


STARTED: set[Path] = set()  # each test has a project folder of its own


def cli(root: Path, script: str, *args: str) -> subprocess.CompletedProcess[str]:
    path = root / "scripts" / script
    path.parent.mkdir(exist_ok=True)
    if (AGENTIC / "scripts" / script).is_file():
        shutil.copyfile(AGENTIC / "scripts" / script, path)
    if args == ("--check",) and path in STARTED:  # it only reads
        return cli_again(path, *args)
    STARTED.add(path)
    return subprocess.run(
        [sys.executable, str(path), *args], cwd=root, text=True, capture_output=True, check=False
    )


def cli_again(script: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """A command that this project already started once as a process of its own: here without the
    seconds that each new process needs for its imports."""
    out, err, path, code = StringIO(), StringIO(), str(script), 0
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "argv", [path, *args])
        patch.chdir(script.parents[1])
        with redirect_stdout(out), redirect_stderr(err):
            try:
                runpy.run_path(path, run_name="__main__")
            except SystemExit as ended:
                code = ended.code if isinstance(ended.code, int) else int(ended.code is not None)
    return subprocess.CompletedProcess([path, *args], code, out.getvalue(), err.getvalue())


def cut(root: Path, version: str, path: Path) -> subprocess.CompletedProcess[str]:
    return cli(root, "cut_release.py", "--version", version, "--report", str(path))


def test_cut_and_verify_snapshot(project: Path) -> None:
    result = cut(project, "1.2.0", report(project))
    assert result.returncode == 0, result.stderr
    snapshot = json.loads((project / "evals/releases/1.2.0.json").read_bytes())
    assert snapshot["commit"] == git(project, "rev-parse", "HEAD")
    assert snapshot["dataset_digests"] == {"golden.yaml": sha256(b"examples: []\n").hexdigest()}
    assert snapshot["thresholds"]["numeric_fidelity"]["met"] is True  # 20/20
    assert snapshot["thresholds"]["driver_accuracy"]["met"] is True  # 19/20 == 95%.
    assert snapshot["blocked"] is False
    assert cli(project, "cut_release.py", "--check").returncode == 0


def test_blocked_snapshot_breaks_consecutive_releases(project: Path) -> None:
    from avk_agents.evals.release_evidence import release_row

    assert "0 releases recorded" in release_row(project)[2]
    for version in ("1.9.0", "1.10.0"):
        # 40 seconds is within 60 seconds and 20/20 meets 100%.
        result = cut(project, version, report(project))
        assert result.returncode == 0, result.stderr
        commit(project, f"record {version}")
    assert release_row(project)[3] == "Pass"
    path = report(project)
    data: dict[str, Any] = json.loads(path.read_bytes())
    data["metrics"]["numeric_fidelity"]["passed"] = 19  # 19/20 is below 100%.
    path.write_text(json.dumps(data), encoding="utf-8")
    assert cut(project, "1.11.0", path).returncode == 1
    snapshot = project / "evals/releases/1.11.0.json"
    found = json.loads(snapshot.read_bytes())
    assert found["blocked"] is True
    assert found["thresholds"]["numeric_fidelity"]["met"] is False
    assert release_row(project)[3] == "Fail"
    assert cli(project, "cut_release.py", "--check").returncode == 0
    found["blocked"] = False
    snapshot.write_text(json.dumps(found), encoding="utf-8")
    assert cli(project, "cut_release.py", "--check").returncode == 1


@pytest.mark.parametrize("case", ["dirty", "wrong-commit", "outside-reports", "invalid-version"])
def test_refuses_invalid_release_without_recording(project: Path, case: str) -> None:
    version = "1.0.0"
    path = report(project)
    if case == "dirty":
        (project / "docs/model-card.md").write_text("dirty", encoding="utf-8")
    elif case == "wrong-commit":
        path = report(project, commit="a" * 40)
    elif case == "outside-reports":
        path = shutil.copyfile(path, project.parent / "outside.json")
    else:
        version = "../1.0.0"
    assert cut(project, version, path).returncode == 1
    assert not (project / "evals/releases").exists()


def test_refuses_existing_or_older_version(project: Path) -> None:
    first = cut(project, "1.10.0", report(project))
    assert first.returncode == 0, first.stderr
    snapshot = project / "evals/releases/1.10.0.json"
    before = snapshot.read_bytes()
    commit(project, "record first release")
    path = report(project)
    assert cut(project, "1.10.0", path).returncode == 1
    assert cut(project, "1.9.0", path).returncode == 1
    assert snapshot.read_bytes() == before
    assert not (project / "evals/releases/1.9.0.json").exists()


def test_class_budget_uses_unrounded_verdict_at_boundary(project: Path) -> None:
    path = report(project)
    data: dict[str, Any] = json.loads(path.read_bytes())
    read_only = data["metrics"]["cost_latency_by_class"]["classes"]["read_only"]
    # 60.004 > 60 before rounding. The evaluator reports 60.00 and an unmet verdict.
    read_only.update(median_seconds=60.00, budget_seconds=60, met=False)
    path.write_text(json.dumps(data), encoding="utf-8")
    assert cut(project, "1.0.0", path).returncode == 1
    snapshot = json.loads((project / "evals/releases/1.0.0.json").read_bytes())
    assert snapshot["thresholds"]["class_budgets.read_only.median_seconds"]["met"] is False
    assert snapshot["blocked"] is False


def test_concurrent_attempts_cannot_both_cut_from_the_same_checkout(project: Path) -> None:
    from avk_agents.evals.release_evidence import cut_release

    path = report(project)

    def attempt(version: str) -> bool:
        try:
            return cut_release(project, version, path).meets_thresholds
        except ValueError as error:
            assert "dirty" in str(error)
            return False

    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(attempt, ("1.0.0", "1.1.0")))
    assert sum(outcomes) == 1
    assert len(list((project / "evals/releases").glob("*.json"))) == 1


def test_governance_requires_matching_digest_and_ancestor(project: Path) -> None:
    from avk_agents.evals.release_evidence import governance_row

    approvals = project / "docs/model-approvals.yaml"
    assert "0 approvals recorded" in governance_row(project)[2]
    approved = git(project, "rev-parse", "HEAD")
    digest = sha256(b"# Model card\n").hexdigest()
    text = (
        "- approver_role: Model Risk\n"
        "  date: 2026-12-13\n"
        "  inventory_id: AVK-DEMO\n"
        f"  commit: {approved}\n"
        f"  model_card_sha256: {digest}\n"
    )
    approvals.write_text(text, encoding="utf-8")
    commit(project, "record model inventory decision")
    assert governance_row(project)[3] == "Pass"
    approvals.write_text(text.replace(approved, "a" * 40), encoding="utf-8")
    assert governance_row(project)[3] == "Fail"
    approvals.write_text(text, encoding="utf-8")
    (project / "docs/model-card.md").write_text("# Changed card\n", encoding="utf-8")
    assert governance_row(project)[3] == "Fail"


def test_model_card_tracks_source_and_validation_without_approval_feedback(project: Path) -> None:
    for filename in ("interfaces.md", "measure-coverage.md"):
        shutil.copyfile(AGENTIC / "docs" / filename, project / "docs" / filename)
    shutil.copyfile(
        AGENTIC.parent / "AGENTIC_ECOSYSTEM_PLAN.md", project.parent / "AGENTIC_ECOSYSTEM_PLAN.md"
    )
    shutil.copyfile(AGENTIC.parent / "CLAUDE.md", project.parent / "CLAUDE.md")
    (project / "README.md").write_text("AVK agent layer\n", encoding="utf-8")
    evidence = project / "docs/m1-m3-evidence.md"
    evidence.write_text(
        "## M1\n| Fidelity | 100% | 20/20 | Pass |\n"
        "## M2\n| Timing | < 60 s | 40 s | Pass |\n"
        "## M3\n| Model governance | Approval | Pending | Fail (unverified) |\n"
        "| Trace redaction | Tests pass | 1 passed | Pass |\n"
        "## §14\n| Driver accuracy | 95% | 19/20 | Pass |\n"
        "| Narrative quality | 4/5 | Missing | Fail (unverified) |\n",
        encoding="utf-8",
    )
    commit(project, "add scope and validation")
    result = cli(project, "model_card.py")
    assert result.returncode == 0, result.stderr
    card = project / "docs/model-card.md"
    generated = card.read_text(encoding="utf-8")
    assert "UNIT_LINKED" in generated and "A10" in generated
    # Without a release snapshot the change log lists no commits.
    assert "No release snapshot is recorded yet" in generated
    assert "add scope and validation" not in generated
    assert "§14 | 1 | 1 |" in generated  # Driver accuracy passes, narrative quality fails.
    commit(project, "refresh model card")
    assert cli(project, "model_card.py", "--check").returncode == 0

    lines = evidence.read_text(encoding="utf-8").splitlines()
    lines = [
        line.rsplit("|", 2)[0] + "| Pass |" if line.startswith("| Model governance |") else line
        for line in lines
    ]
    evidence.write_text("\n".join(lines) + "\n", encoding="utf-8")
    commit(project, "record model governance evidence")
    assert cli(project, "model_card.py", "--check").returncode == 0

    # A source commit between releases leaves the card current.
    (project / "README.md").write_text("Scope updated\n", encoding="utf-8")
    commit(project, "update scope")
    assert cli(project, "model_card.py", "--check").returncode == 0

    # Driver accuracy now fails: §14 goes from 1 pass and 1 fail to 0 and 2, so the card is stale.
    evidence.write_text(
        evidence.read_text(encoding="utf-8").replace("| 19/20 | Pass |", "| 18/20 | Fail |"),
        encoding="utf-8",
    )
    commit(project, "driver accuracy fails")
    assert cli(project, "model_card.py", "--check").returncode == 1
    assert card.read_text(encoding="utf-8") == generated
