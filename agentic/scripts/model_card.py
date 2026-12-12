"""Generate or check the agent-layer model card (plan §§11, 14, 15 and 16)."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import get_args

from yaml import YAMLError

from avk_agents.agents.graph import build_graph
from avk_agents.evals.datasets import class_budgets
from avk_agents.evals.release_evidence import (
    APPROVALS,
    CARD,
    GOVERNANCE_LABEL,
    RELEASES,
    THRESHOLDS,
    git_bytes,
    read_snapshot,
    release_files,
)
from avk_agents.schemas.plan import CheckId
from avk_agents.schemas.tools import Role
from avk_agents.semantic.registry import capabilities, load

ROOT = Path(__file__).resolve().parents[1]
EVIDENCE = Path("docs/m1-m3-evidence.md")

AUDIT_SUMMARIES = {
    "A1": "Require evidence placeholders for numerals outside the permitted exceptions.",
    "A2": "Resolve each placeholder to evidence in the thread's scope.",
    "A3": "Verify run provenance, source digests and refetched values under the parity policy.",
    "A4": "Recompute derived evidence from its recorded parents.",
    "A5": "Check units, direction, sign and primary-driver rank against evidence.",
    "A6": "Reproduce the official endpoints of the cited chain or ladder.",
    "A7": "Check waterfall and identity closure and require disclosure of unexplained residuals.",
    "A8": "Verify run comparability or an explicit model change or reconciled cross-basis pair.",
    "A9": "Enforce entitlements, aggregate privacy and minimum cell size.",
    "A10": "Resolve methodology citations at the engine commit of the cited runs.",
}


def _products(root: Path) -> str:
    coverage = (root / "docs/measure-coverage.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| ([A-Z][A-Z_]+) \|", coverage, flags=re.MULTILINE))
    measures = load().measures.values()
    registered = {
        product
        for product in capabilities().products
        if any(m.applies_to(product) for m in measures)
    }
    if registered != documented:
        raise ValueError(
            "Product coverage differs between the measure registry and measure-coverage.md"
        )
    return ", ".join(f"`{product}`" for product in sorted(registered))


def _validation(root: Path) -> str:
    counts: dict[str, list[int]] = {}
    section = ""
    for line in (root / EVIDENCE).read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section = line.split()[1]
        elif line.startswith("| ") and line.endswith(" |"):
            criterion = line.split("|", 2)[1].strip()
            if criterion == GOVERNANCE_LABEL:
                continue
            result = line.rsplit("|", 2)[-2].strip()
            if result == "Pass" or result.startswith("Fail"):
                counts.setdefault(section, [0, 0])[int(result != "Pass")] += 1
    if set(counts) != {"M1", "M2", "M3", "§14"}:
        raise ValueError("Expected M1, M2, M3 and §14 rows in the milestone evidence")
    rows = ["| Evidence | Pass | Fail |", "|---|---:|---:|"]
    rows += [f"| {key} | {passed} | {failed} |" for key, (passed, failed) in counts.items()]
    return "\n".join(rows)


def _changes(root: Path) -> str:
    # The log ends at the latest snapshot, not HEAD, so the card stays current between
    # releases and only a recorded snapshot changes it.
    snapshots = release_files(root)
    if not snapshots:
        return (
            "No release snapshot is recorded yet. The change log lists the agent-layer commits "
            "up to the latest snapshot, from the one before it."
        )
    last = read_snapshot(snapshots[-1])
    previous = read_snapshot(snapshots[-2]) if len(snapshots) > 1 else None
    since = (
        f"From release snapshot `{previous.version}` to `{last.version}`."
        if previous
        else f"Up to release snapshot `{last.version}`."
    )
    revision = f"{previous.commit}..{last.commit}" if previous else last.commit
    history = git_bytes(
        root,
        "log",
        "--full-history",
        "--no-merges",
        "--format=%H %s",
        revision,
        "--",
        ".",
        *(f":(exclude){path.as_posix()}" for path in (CARD, EVIDENCE, APPROVALS, RELEASES)),
    )
    rows = [
        f"- `{line[:12]}` {line.split(' ', 1)[1]}" for line in history.decode("utf-8").splitlines()
    ]
    return since + "\n\n" + ("\n".join(rows) or "No agent-layer changes in this range.")


def render(root: Path) -> str:
    """Build the model card from the deployed contracts and recorded evidence (plan §11, R12)."""
    nodes = ", ".join(
        f"`{node}`"
        for node in build_graph().get_graph().nodes
        if node not in {"__start__", "__end__"}
    )
    roles = ", ".join(f"`{role}`" for role in get_args(Role))
    audit = "\n".join(
        f"- **{check}** {AUDIT_SUMMARIES[check]}"
        for check in get_args(CheckId)
        if check != "critic"
    )
    budgets = ["| Question class | Median seconds | Median model tokens |", "|---|---:|---:|"]
    for name, budget in class_budgets(root / THRESHOLDS).items():
        tokens = (
            f"{budget.median_model_tokens:,}" if budget.median_model_tokens is not None else "—"
        )
        budgets.append(f"| {name.replace('_', ' ')} | {budget.median_seconds:g} | {tokens} |")
    budget_table = "\n".join(budgets)
    return f"""# AVK agent-layer model card

Generated by `scripts/model_card.py`. See the [agent layer README](../README.md)
and [plan §§11–16](../../AGENTIC_ECOSYSTEM_PLAN.md#11-phased-rollout).

## Purpose and intended use

The AVK agent layer helps actuaries analyse movement in reserves and other reported measures,
compare IFRS 17 and solvency results, and explain sensitivity asymmetry. Actuaries can explore
stored runs, request scoped follow-up valuations and inspect the evidence behind each answer.
The valuation engine and deterministic analytics compute figures. The renderer fills
evidence placeholders after the audit gate checks the draft.

The console supports {roles}. Viewers inspect evidence within their entitlements.
Requesters can request analyses and approve their own standard jobs. Reviewers handle
heavy jobs, overrides and answer release for qualified or external use. Admins support
workspace operations. See the [identity and review workflow](operations.md#review-and-resume-work).

Autonomous actuarial sign-off, official reporting decisions, policy-level disclosures and
unapproved valuations are out of scope. The deployment's model provider, data residency
and tracing host require an information security decision before moving beyond demo data.
See [plan §16, D6–D8](../../AGENTIC_ECOSYSTEM_PLAN.md#16-decisions-requested-from-maintainers).

## Scope

Products with registered measures are {_products(root)}.
The [measure coverage](measure-coverage.md) describes available bases and run types per product.

Question classes include read-only analysis of stored evidence, on-demand compute with
approval, cross-basis reconciliation, and clarification or refusal when scope, permissions
or evidence preclude an answer.

## Architecture and guardrails

- `actuarial-data` reads the catalogue and runs guarded queries and deterministic analytics.
- `valuation-engine` validates and queues work, verifies approvals and stores completed runs.
- `methodology-docs` retrieves commit-pinned methodology and formula lineage.

The [LangGraph supervisor](../src/avk_agents/agents/graph.py) uses these nodes in its
scope, specialist, approval, audit and rendering paths.

{nodes}

The [audit gate](../src/avk_agents/governance/audit.py) checks each draft before release.

{audit}

Tool calls use scoped entitlements, fenced document text and bounded outputs. Compute uses
registered artefacts, job-bound signed approvals, shock and volume limits, and time and
concurrency limits. Human release applies to qualified answers and external use. The
[interface contracts](interfaces.md#5-graph-runtime-wp6) cover tool, audit and approval boundaries.
See [plan §6.1](../../AGENTIC_ECOSYSTEM_PLAN.md#61-valuation-engine-mcp) for G-1 to G-11.

## Data

Repository books, saved demo outputs and evaluation examples use invented demo data.
Keep real policy and assumption data out of the repository and issue reports.
Language models receive permitted aggregates. The tool boundary enforces minimum cell sizes
and redacts policy identifiers and personal fields. See [CLAUDE.md](../../CLAUDE.md).

## Validation evidence

Counts come from the [M1–M3 evidence](m1-m3-evidence.md), including unverified rows as failures.
The model inventory decision is recorded separately in the evidence report's
[M3 table](m1-m3-evidence.md#m3--cross-basis-tracing-and-evaluation).

{_validation(root)}

Source records include the [evaluation report](../evals/reports/latest.json) and
[test evidence](../evals/reports/test_evidence.json).

## Known limitations

- A6 audits one cited chain or shock ladder per answer.
- A10 fails when an answer cites runs from mixed engine commits.
- A cross-basis bridge preserves unmapped amounts as an unexplained residual on each basis.
- Offline evaluation leaves narrative quality unjudged. The plan calls for a calibrated
  judge and a pairwise comparison with the preceding release.

See the [interface contracts](interfaces.md#55-audit-facts) and
[evaluation plan](../../AGENTIC_ECOSYSTEM_PLAN.md#14-evaluation-suite).

## Monitoring

The [evaluation suite](../evals/run_evals.py) checks fidelity, traceability, approvals, privacy,
driver and mechanism accuracy, false premises, citations and performance. The
[operations guide](operations.md#inspect-traces) describes console and OpenTelemetry exports
and redaction before export. The engine worker logs warm and cold kernel starts.

Question-class budgets come from [thresholds.yaml](../evals/thresholds.yaml). The
evaluator uses workspace observations when available and checks model tokens when recorded.

{budget_table}

## Change log

{_changes(root)}

## Model governance sign-off

Record approvals in [model-approvals.yaml](model-approvals.yaml) using the
[operations guide](operations.md#recording-model-approval).

| Approver role | Date | Inventory ID | Approved commit | Model card SHA-256 |
|---|---|---|---|---|
| | | | | |
"""


def main(argv: list[str] | None = None) -> int:
    """Write or check the generated model card (plan §11, R12)."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail if the model card is stale")
    args = parser.parse_args(argv)
    document = ROOT / CARD
    try:
        text = render(ROOT)
        if args.check:
            if not document.is_file() or document.read_text(encoding="utf-8") != text:
                print(
                    f"{document} is stale. Regenerate it with scripts/model_card.py.",
                    file=sys.stderr,
                )
                return 1
        else:
            document.write_text(text, encoding="utf-8", newline="\n")
    except (OSError, ValueError, YAMLError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
