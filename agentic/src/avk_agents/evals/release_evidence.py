"""Record and verify release and model inventory evidence (plan §§11, 14, 15 and 16)."""

from __future__ import annotations

import math
import os
import re
import subprocess
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

import yaml
from pydantic import AwareDatetime, Field, JsonValue, StringConstraints, TypeAdapter

from avk_agents.evals.datasets import ClassBudget
from avk_agents.jobs.lock import engine_lock as file_lock
from avk_agents.schemas.provenance import Frozen, Sha256, sha256_hex

RELEASES = Path("evals/releases")
REPORTS = Path("evals/reports")
THRESHOLDS = Path("evals/thresholds.yaml")
DATASETS = Path("evals/datasets")
CARD = Path("docs/model-card.md")
APPROVALS = Path("docs/model-approvals.yaml")

RELEASE_LABEL = "§14 thresholds across releases"
GOVERNANCE_LABEL = "Model governance"
PERSON = "Fail (unverified, needs a person)"
type Row = tuple[str, str, str, str]
type Metrics = dict[str, dict[str, JsonValue]]
Commit = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class EvalReport(Frozen):
    """Fields emitted when the evaluator finishes (plan §14)."""

    commit: Commit
    generated_at: AwareDatetime
    target: Literal["all", "world", "workspace"]
    planted_books: bool
    asymmetry_books: bool
    metrics: Metrics
    examples: list[dict[str, JsonValue]] = Field(min_length=1)


class ThresholdVerdict(Frozen):
    """A §14 limit and its verdict recomputed from the recorded observation."""

    limit: float
    met: bool | None


class ReleaseSnapshot(Frozen):
    """The immutable record of a release attempt under its commit's §14 policy."""

    version: str
    commit: Commit
    date: AwareDatetime
    dataset_digests: dict[str, Sha256]
    report_sha256: Sha256
    metrics: Metrics
    thresholds: dict[str, ThresholdVerdict]
    blocked: bool

    @property
    def meets_thresholds(self) -> bool:
        return all(verdict.met is True for verdict in self.thresholds.values())


class ModelApproval(Frozen):
    """Model inventory attestation entered by an approver (plan §11, risk R12)."""

    approver_role: NonBlank
    date: date
    inventory_id: NonBlank
    commit: Commit
    model_card_sha256: Sha256


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", "--no-optional-locks", *args], cwd=root, capture_output=True, check=False
    )


def git_bytes(root: Path, *args: str) -> bytes:
    """Read Git evidence with an actionable error if the recorded history is unavailable."""
    found = _git(root, *args)
    if found.returncode:
        error = found.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"git {' '.join(args)} failed: {error}")
    return found.stdout


def _is_ancestor(root: Path, commit: str) -> bool:
    return _git(root, "merge-base", "--is-ancestor", commit, "HEAD").returncode == 0


def _blob(root: Path, commit: str, path: Path) -> bytes:
    return git_bytes(root, "show", f"{commit}:./{path.as_posix()}")


def _dataset_digests(root: Path, commit: str) -> dict[str, str]:
    paths = git_bytes(root, "ls-tree", "-rz", "--name-only", commit, "--", DATASETS.as_posix())
    digests = {}
    for name in paths.decode("utf-8").split("\0"):
        if name:
            path = Path(name)
            digests[path.relative_to(DATASETS).as_posix()] = sha256_hex(_blob(root, commit, path))
    if not digests:
        raise ValueError(f"No evaluation datasets at {commit}")
    return digests


def text_digest(path: Path) -> str:
    """Hash UTF-8 text with LF line endings, consistent across checkouts."""
    return sha256_hex(path.read_text(encoding="utf-8").encode("utf-8"))


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _rate(metric: dict[str, JsonValue], minimum: float) -> bool | None:
    passed, total = metric.get("passed"), metric.get("total")
    if type(passed) is not int or type(total) is not int or not 0 <= passed <= total or total == 0:
        return None
    return passed == total if minimum == 1 else passed / total >= minimum


def _median(
    metric: dict[str, JsonValue], key: str, limit: float, *, strict: bool = False
) -> bool | None:
    value, count = metric.get(key), metric.get("count")
    if type(count) is not int or count <= 0 or not isinstance(value, (int, float)):
        return None
    if not _number(value) or value < 0:
        return None
    return value < limit if strict else value <= limit


def _thresholds(
    root: Path, commit: str, metrics: Metrics
) -> tuple[dict[str, ThresholdVerdict], bool]:
    """Recompute the scalar and question-class limits in the commit's §14 policy."""
    policy = yaml.safe_load(_blob(root, commit, THRESHOLDS))
    if not isinstance(policy, dict):
        raise ValueError("The release policy must be a mapping")
    class_limits = policy.get("class_budgets")
    if not isinstance(class_limits, dict) or not class_limits:
        raise ValueError("The release policy needs question-class budgets")
    verdicts = {}
    blocked = False
    for name, limit in policy.items():
        if name in {"class_budgets", "cold_compile_business_hours"}:
            continue  # Cold compilation is a separate M2 criterion (plan §11).
        metric = metrics.get(name, {})
        if name == "median_read_only_seconds":
            if type(limit) not in (int, float) or not _number(limit) or limit <= 0:
                raise ValueError(f"Invalid latency threshold: {name}")
            met = _median(metric, "median", limit, strict=True)
        else:
            if type(limit) not in (int, float) or not 0 <= limit <= 1:
                raise ValueError(f"Invalid rate threshold: {name}")
            met = _rate(metric, limit)
            blocked |= limit == 1 and met is not True
        verdicts[name] = ThresholdVerdict(limit=limit, met=met)

    classes = metrics.get("cost_latency_by_class", {}).get("classes")
    for name, configured in class_limits.items():
        budget = ClassBudget.model_validate(configured)
        prefix = f"class_budgets.{name}"
        measurement = classes.get(name) if isinstance(classes, dict) else None
        row = measurement if isinstance(measurement, dict) else {}
        seconds = _median(row, "median_seconds", budget.median_seconds)
        if seconds is True and row["median_seconds"] == budget.median_seconds:
            # The evaluator rounds the median for display after checking the exact value.
            actual = row.get("met") if row.get("budget_seconds") == budget.median_seconds else None
            seconds = actual if isinstance(actual, bool) else None
        verdicts[f"{prefix}.median_seconds"] = ThresholdVerdict(
            limit=budget.median_seconds, met=seconds
        )
        tokens = budget.median_model_tokens
        if tokens is not None:
            # The evaluator leaves the token observation null in offline mode.
            met = _median(row, "median_model_tokens", tokens)
            if (
                "median_model_tokens" in row
                and row["median_model_tokens"] is None
                and seconds is not None
            ):
                met = True
            verdicts[f"{prefix}.median_model_tokens"] = ThresholdVerdict(limit=tokens, met=met)
    return verdicts, blocked


def version_key(version: str) -> tuple[int, ...]:
    """Compare decimal release components numerically (1.10 follows 1.9)."""
    if not re.fullmatch(r"v?(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*))*", version):
        raise ValueError(f"Invalid release version {version!r}; use dotted decimal components")
    return tuple(int(part) for part in version.removeprefix("v").split("."))


def release_files(root: Path) -> list[Path]:
    """Snapshot paths in ascending version order, including blocked attempts."""
    paths = sorted((root / RELEASES).glob("*.json"), key=lambda path: version_key(path.stem))
    keys = [version_key(path.stem) for path in paths]
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate release versions")
    return paths


def read_snapshot(path: Path) -> ReleaseSnapshot:
    """Read a snapshot and verify its version against its path (plan §14)."""
    record = ReleaseSnapshot.model_validate_json(path.read_bytes(), strict=True)
    if record.version != path.stem:
        raise ValueError(f"{path.name}: release version does not match the filename")
    return record


def validate_snapshot(root: Path, path: Path) -> ReleaseSnapshot:
    """Verify a snapshot against the datasets and policy at the evaluated commit."""
    record = read_snapshot(path)
    if not _is_ancestor(root, record.commit):
        raise ValueError(f"{path.name}: evaluated commit is outside HEAD history")
    if record.dataset_digests != _dataset_digests(root, record.commit):
        raise ValueError(f"{path.name}: dataset digests differ from the evaluated commit")
    verdicts, blocked = _thresholds(root, record.commit, record.metrics)
    if record.thresholds != verdicts or record.blocked != blocked:
        raise ValueError(f"{path.name}: recorded thresholds or blocked status are inconsistent")
    return record


def cut_release(root: Path, version: str, report_path: Path) -> ReleaseSnapshot:
    """Record an operator's release attempt without running the engine (plan §14)."""
    key = version_key(version)
    # Reuse the cross-platform file lock with a checkout-local path.
    with file_lock(root / REPORTS / "local/.cut-release.lock"):
        return _cut_release(root, version, key, report_path)


def _cut_release(
    root: Path, version: str, key: tuple[int, ...], report_path: Path
) -> ReleaseSnapshot:
    if git_bytes(root, "status", "--porcelain", "--untracked-files=all", "--", "."):
        raise ValueError("The agentic/ tree is dirty")
    head = git_bytes(root, "rev-parse", "HEAD").decode("ascii").strip()
    path = report_path.resolve(strict=True)
    if not path.is_relative_to(root.resolve() / REPORTS) or path.suffix != ".json":
        raise ValueError("Use a finished JSON report from evals/reports/")
    report_text = path.read_text(encoding="utf-8")
    report = EvalReport.model_validate_json(report_text, strict=True)
    if report.commit != head:
        raise ValueError("The report commit must match HEAD")
    releases = release_files(root)
    if any(key == version_key(release.stem) for release in releases):
        raise ValueError(f"Release {version} already exists")
    if releases and key < version_key(releases[-1].stem):
        raise ValueError(f"Release {version} must sort after {releases[-1].stem}")
    verdicts, blocked = _thresholds(root, head, report.metrics)
    record = ReleaseSnapshot(
        version=version,
        commit=head,
        date=datetime.now(UTC),
        dataset_digests=_dataset_digests(root, head),
        report_sha256=sha256_hex(report_text.encode("utf-8")),
        metrics=report.metrics,
        thresholds=verdicts,
        blocked=blocked,
    )
    output = root / RELEASES / f"{version}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    pending = None
    try:
        with NamedTemporaryFile(dir=output.parent, delete=False) as stream:
            pending = Path(stream.name)
            stream.write((record.model_dump_json(indent=2) + "\n").encode("utf-8"))
        os.link(pending, output)  # Publish only a complete record, without replacing a winner.
    finally:
        if pending is not None:
            pending.unlink()
    return record


def release_row(root: Path) -> Row:
    """Verify the two latest consecutive attempts for the M3 exit criterion (plan §11)."""
    criterion = (RELEASE_LABEL, "2 consecutive releases meet all thresholds")
    try:
        paths = release_files(root)
        if len(paths) < 2:
            count = len(paths)
            label = "release" if count == 1 else "releases"
            return *criterion, f"{count} {label} recorded in `evals/releases/`", PERSON
        latest = [validate_snapshot(root, path) for path in paths[-2:]]
    except (OSError, ValueError, yaml.YAMLError):
        return *criterion, "Invalid or out-of-history release evidence in `evals/releases/`", "Fail"
    measured = [
        f"[`{r.version}`](../evals/releases/{r.version}.json) "
        f"({'blocked' if r.blocked else 'met' if r.meets_thresholds else 'thresholds unmet'})"
        for r in latest
    ]
    passed = all(not r.blocked and r.meets_thresholds for r in latest)
    return *criterion, ", ".join(measured), "Pass" if passed else "Fail"


def governance_row(root: Path) -> Row:
    """Verify a human-entered inventory approval against HEAD and the card (plan §11)."""
    criterion = (GOVERNANCE_LABEL, "Agent layer approved in the model inventory")
    source = "[`model-approvals.yaml`](model-approvals.yaml)"
    try:
        path = root / APPROVALS
        approvals = (
            TypeAdapter(list[ModelApproval]).validate_python(yaml.safe_load(path.read_bytes()))
            if path.is_file()
            else []
        )
        if not approvals:
            return *criterion, f"0 approvals recorded in {source}", PERSON
        digest = text_digest(root / CARD)
    except (OSError, ValueError, yaml.YAMLError):
        return *criterion, f"Invalid approval evidence in {source} or missing model card", "Fail"
    for approval in sorted(approvals, key=lambda entry: entry.date, reverse=True):
        if approval.model_card_sha256 == digest and _is_ancestor(root, approval.commit):
            measured = f"Approval dated {approval.date} at `{approval.commit[:12]}` in {source}"
            return *criterion, measured, "Pass"
    return *criterion, f"No approval in {source} matches HEAD history and the model card", "Fail"


def milestone_rows(root: Path, redaction: Row) -> tuple[Row, Row, Row]:
    """Supply the M3 rows in plan §11 order."""
    return release_row(root), redaction, governance_row(root)
