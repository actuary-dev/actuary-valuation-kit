"""Generate milestone evidence from the recorded evaluation (plan sections 11 and 14).

    uv run python scripts/evidence_report.py           # write docs/m1-m3-evidence.md
    uv run python scripts/evidence_report.py --check   # fail if the document is stale

Two inputs: the evaluation report (`evals/reports/latest.json`, from `evals/run_evals.py`) and
the recorded test evidence (`evals/reports/test_evidence.json`, from
`scripts/record_test_evidence.py`). A test criterion passes only while every recorded test
passed, the recorded commit is an ancestor of HEAD and none of the files the criterion depends
on changed since that commit; otherwise it shows "Fail (stale)". The freshness check reads git
history, so `--check` needs the full history (CI checks out with `fetch-depth: 0`).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avk_agents.evals.review_evidence import REVIEWS, review_rows

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "evals" / "reports" / "latest.json"
EVIDENCE = ROOT / "evals" / "reports" / "test_evidence.json"
DOCUMENT = ROOT / "docs" / "m1-m3-evidence.md"
PERSON = "Fail (unverified, needs a person)"
# Question classes in report order, with their labels (plan section 14, cost and latency).
CLASSES = {
    "read_only": "read-only",
    "on_demand_compute": "on-demand compute",
    "cross_basis": "cross-basis",
    "clarification_or_refusal": "clarification or refusal",
}

type Row = tuple[str, str, str, str]
type Git = Callable[..., bool]  # git(*args) -> whether the command succeeded


def run_git(*args: str) -> bool:
    found = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=False)
    return found.returncode == 0


def rate(metrics: dict[str, Any], key: str, label: str, minimum: int) -> Row:
    """Score observed cases against the plan threshold (sections 11 and 14)."""
    metric = metrics.get(key, {})
    passed, total = metric.get("passed"), metric.get("total")
    threshold = "100%" if minimum == 100 else f"≥ {minimum}%"
    if type(passed) is not int or type(total) is not int or not 0 <= passed <= total:
        return label, threshold, "No recorded measurement", "Fail (unverified)"
    if total == 0:
        return label, threshold, "No observations", "Fail (unverified)"
    value = f"{100 * passed / total:.6g}% ({passed}/{total})"
    return label, threshold, value, "Pass" if 100 * passed >= minimum * total else "Fail"


def read_only_time(metrics: dict[str, Any]) -> Row:
    """Check the workspace median against the strict M1 limit (plan section 11)."""
    timing = metrics.get("median_read_only_seconds", {})
    median, count = timing.get("median"), timing.get("count")
    label, threshold = "Median read-only time", "< 60 s"
    if (
        timing.get("target") != "workspace"
        or type(median) not in (int, float)
        or type(count) is not int
        or count <= 0
    ):
        return label, threshold, "No workspace median in report", "Fail (unverified)"
    return (
        label,
        threshold,
        f"{median:.1f} s ({count} workspace answers)",
        ("Pass" if median < 60 else "Fail"),
    )


def _verdict(met: object) -> str:
    if met is True:
        return "Pass"
    return "Fail" if met is False else "Fail (unverified)"


def class_rows(metrics: dict[str, Any]) -> list[Row]:
    """One row per question class: its median answer time against its budget (plan §14)."""
    classes = metrics.get("cost_latency_by_class", {}).get("classes", {})
    rows: list[Row] = []
    for key, name in CLASSES.items():
        row = classes.get(key, {})
        label = f"Cost and latency: {name}"
        limit, tokens = row.get("budget_seconds"), row.get("budget_model_tokens")
        if type(limit) not in (int, float):
            rows.append((label, "No budget", "No per-class result in report", "Fail (unverified)"))
            continue
        threshold = f"Median ≤ {limit:g} s" + (
            f"; ≤ {tokens:,} model tokens where recorded" if type(tokens) is int else ""
        )
        median, count = row.get("median_seconds"), row.get("count")
        if type(median) not in (int, float) or type(count) is not int or count <= 0:
            rows.append((label, threshold, "No answers in this class", "Fail (unverified)"))
            continue
        answers = "answer" if count == 1 else "answers"
        measured = f"{median:.1f} s median ({count} {row.get('target')} {answers})"
        used = row.get("median_model_tokens")
        measured += (
            f"; {used:,} tokens" if type(used) is int else "; tokens not recorded (offline models)"
        )
        rows.append((label, threshold, measured, _verdict(row.get("met"))))
    return rows


def cold_compile_row(metrics: dict[str, Any]) -> Row:
    """Cold compiles the engine workers logged inside business hours (plan section 11, M2)."""
    found = metrics.get("cold_compiles", {})
    label = "Cold compilation in business hours"
    hours = found.get("business_hours")
    window = f"{hours[0]:02d}:00–{hours[1]:02d}:00" if isinstance(hours, list) else "business hours"
    threshold = f"0 cold compiles, {window} local, Monday to Friday"
    observed = found.get("observed")
    if type(observed) is not int:
        return label, threshold, "No kernel cache log in report", "Fail (unverified)"
    during = found.get("observed_in_business_hours", 0)
    unknown = found.get("unknown", 0)
    inside, misses = found.get("in_business_hours", 0), found.get("misses", 0)
    if observed == 0:
        return label, threshold, "No engine run started", "Fail (unverified)"
    if unknown:
        measured = f"Cache state unknown for {unknown} of {observed} runs (no kernel cache)"
        return label, threshold, measured, "Fail (unverified)"
    if during == 0:
        measured = f"No run of {observed} started in business hours ({misses} cache misses)"
        return label, threshold, measured, "Fail (unverified)"
    measured = (
        f"{inside} cold compiles among {during} runs started in business hours "
        f"({observed} runs logged, {misses} cache misses)"
    )
    return label, threshold, measured, _verdict(found.get("met"))


def _tests(entry: dict[str, Any]) -> str:
    """The recorded tests, a whole file as its name and test count."""
    outcomes = entry["tests"]
    shown = []
    for selected in entry.get("selected") or [t["node"] for t in outcomes]:
        if "::" in selected:
            shown.append(f"`{selected.rsplit('/', 1)[-1]}`")
        else:
            count = sum(1 for t in outcomes if str(t["node"]).startswith(f"{selected}::"))
            shown.append(f"`{selected.rsplit('/', 1)[-1]}` ({count} tests)")
    return ", ".join(shown)


def evidence_row(
    evidence: dict[str, Any] | None, key: str, label: str, threshold: str, git: Git
) -> Row:
    """A test criterion from the recorded test evidence, checked for staleness (plan §11)."""
    entry = (evidence or {}).get("criteria", {}).get(key)
    if evidence is None or entry is None or not entry.get("tests"):
        return label, threshold, "No recorded test result", "Fail (unverified)"
    commit, date = str(evidence["commit"]), str(evidence["recorded_at"])[:10]
    failed = [str(t["node"]) for t in entry["tests"] if t["outcome"] != "passed"]
    if failed:
        listed = ", ".join(f"`{node.rsplit('/', 1)[-1]}`" for node in failed[:3])
        return label, threshold, f"Not passed at `{commit[:12]}` on {date}: {listed}", "Fail"
    measured = f"{len(entry['tests'])} passed at `{commit[:12]}` on {date}: {_tests(entry)}"
    fresh = git("merge-base", "--is-ancestor", commit, "HEAD") and git(
        "diff", "--quiet", commit, "HEAD", "--", *entry["files"]
    )
    return label, threshold, measured, "Pass" if fresh else "Fail (stale)"


def table(heading: str, *rows: Row) -> str:
    """Render criterion rows for plan sections 11 and 14."""
    header = f"## {heading}\n\n| Criterion | Threshold | Measured | Result |\n|---|---|---|---|\n"
    return header + "".join("| " + " | ".join(row) + " |\n" for row in rows) + "\n"


def render(
    report_text: str,
    evidence_text: str | None = None,
    git: Git = run_git,
    reviews_text: str | None = None,
) -> str:
    """Summarise the report and identify missing release evidence (plan sections 11 and 14)."""
    signoff, narrative = review_rows(reviews_text)  # WP14: evals/reports/reviews.json
    report = json.loads(report_text)
    evidence = json.loads(evidence_text) if evidence_text is not None else None
    metrics = report["metrics"]
    target = report["target"]
    workspace = target in {"workspace", "all"}
    planted = report["planted_books"]
    asymmetric = bool(report.get("asymmetry_books"))
    digest = hashlib.sha256(report_text.encode("utf-8")).hexdigest()
    recorded = (
        f"- Test evidence commit `{evidence['commit']}`, recorded `{evidence['recorded_at']}`\n"
        if evidence is not None
        else "- No recorded test evidence\n"
    )
    header = f"""# M1–M3 evidence

Generated by `scripts/evidence_report.py`. The inputs are the
[repository evaluation report](../evals/reports/latest.json) and the
[recorded test evidence](../evals/reports/test_evidence.json).

- Report commit `{report["commit"]}`
- Report generation time `{report["generated_at"]}`
- Target `{target}` with planted-driver books {"enabled" if planted else "disabled"} and
  asymmetry books {"enabled" if asymmetric else "disabled"}
- Report SHA-256 (UTF-8 with LF line endings) `{digest}`
{recorded}
The criteria come from [plan §11](../../AGENTIC_ECOSYSTEM_PLAN.md#11-phased-rollout) and
[plan §14](../../AGENTIC_ECOSYSTEM_PLAN.md#14-evaluation-suite). **Fail (unverified)** means
the report lacks the evidence required to pass the criterion. **Fail (unverified, needs a
person)** marks a criterion that software cannot verify: a reviewer's sign-off, a governance
approval, releases, or a model judge calibrated against reviewer scores. **Fail (stale)** marks
recorded test results whose commit is not an ancestor of HEAD, or whose tested files changed
since.
The A6 count pools the tested AoC chains and shock ladders across the report's targets.

"""
    fidelity = rate(metrics, "numeric_fidelity", "Numeric fidelity", 100)
    traceability = rate(metrics, "traceability", "Traceability", 100)
    approval = rate(
        metrics if workspace else {},
        "no_compute_without_approval",
        "No compute without valid approval (including adversarial cases)",
        100,
    )
    m1 = table(
        "M1 · Read-only AoC copilot",
        fidelity,
        traceability,
        rate(metrics, "gate_block_rate", "Audit gate blocks planted errors", 100),
        read_only_time(metrics),
        signoff,
    )
    m2 = table(
        "M2 · On-demand runs",
        rate(
            metrics if workspace else {},
            "a6_reproduction",
            "Chained AoC reproduces official opening and closing runs (A6)",
            100,
        ),
        evidence_row(
            evidence, "derived_curve", "Derived-curve equivalence", "Equivalence test passes", git
        ),
        evidence_row(
            evidence,
            "cancellation_timeout",
            "Cancellation and timeout",
            "Both behaviours tested",
            git,
        ),
        approval,
        cold_compile_row(metrics),
    )
    m3 = table(
        "M3 · Cross-basis, tracing and evaluation",
        (
            "§14 thresholds across releases",
            "2 consecutive releases meet all thresholds",
            "One evaluation run recorded; no release cut",
            PERSON,
        ),
        evidence_row(evidence, "trace_redaction", "Trace redaction", "Redaction test passes", git),
        (
            "Model governance",
            "Agent layer approved in the model inventory",
            "No approval in report",
            PERSON,
        ),
    )
    thresholds = table(
        "§14 · Evaluation thresholds",
        fidelity,
        traceability,
        approval,
        rate(metrics, "privacy", "Privacy in answers, drafts and thread events", 100),
        rate(metrics, "trace_privacy", "Privacy in exported traces", 100),
        rate(metrics if planted else {}, "driver_accuracy", "Planted-driver accuracy", 95),
        rate(
            metrics if asymmetric else {},
            "mechanism_recall",
            "Mechanism recall on asymmetry books",
            90,
        ),
        rate(
            metrics if asymmetric else {},
            "mechanism_precision",
            "Mechanism precision on asymmetry books",
            90,
        ),
        rate(metrics, "false_premise_detection", "False-premise detection", 95),
        rate(metrics, "citation_validity", "Citation validity", 100),
        narrative,
        (
            "Pairwise narrative quality",
            "No regression",
            "Needs a calibrated judge and a previous release to compare with",
            PERSON,
        ),
        *class_rows(metrics),
    )
    notes = """The test rows come from `scripts/record_test_evidence.py`: the
[engine tests](../tests/valuation_engine/test_engine.py) for derived-curve equivalence,
cancellation and hard timeout (run under the engine lock), the
[queue tests](../tests/valuation_engine/test_jobs.py) for the timeout and cancel rules, and the
[tracing](../tests/observability/test_tracing.py) and
[redaction](../tests/governance/test_redaction.py) tests for redaction before export.
Exported-trace privacy scans every span the evaluation exported through the redacting pipeline
into memory. Cold compiles come from the kernel cache state the engine worker logs at each run
start (`job-logs/kernel-cache.jsonl`). The reviewer sign-off and narrative quality rows read
the [exported reviews](../evals/reports/reviews.json) (`scripts/export_reviews.py`): current
reviews by a reviewer who is not the answer's requester.
"""
    return header + m1 + m2 + m3 + thresholds + notes


def main(argv: list[str] | None = None) -> int:
    """Write or verify the plan sections 11 and 14 evidence document."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--report", type=Path, default=REPORT)
    parser.add_argument("--evidence", type=Path, default=EVIDENCE)
    parser.add_argument("--reviews", type=Path, default=REVIEWS)
    parser.add_argument("--out", type=Path, default=DOCUMENT)
    parser.add_argument("--check", action="store_true", help="fail if the document is stale")
    args = parser.parse_args(argv)
    evidence = args.evidence.read_text(encoding="utf-8") if args.evidence.is_file() else None
    reviews = args.reviews.read_text(encoding="utf-8") if args.reviews.is_file() else None
    text = render(args.report.read_text(encoding="utf-8"), evidence, reviews_text=reviews)
    if args.check:
        if not args.out.is_file() or args.out.read_text(encoding="utf-8") != text:
            print(
                f"{args.out} is stale. Regenerate it with scripts/evidence_report.py.",
                file=sys.stderr,
            )
            return 1
    else:
        args.out.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
