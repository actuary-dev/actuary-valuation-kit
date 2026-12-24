"""`avk-agents evals` and `evals/run_evals.py`: run the evaluation suite and check the release
thresholds (plan sections 11 and 14).

    avk-agents evals                            # the demo world only: deterministic, no engine
    avk-agents evals --target all               # also the demo workspace (avk-agents demo init)
    avk-agents evals --target all --planted-books   # also the planted-driver books (engine)
    avk-agents evals --target all --planted-books --asymmetry-books   # and the asymmetry books

The world target needs nothing but the package. The workspace target runs the offline graph
against the real servers on the workspace `AVK_AGENTS_HOME` names; approved compute runs
through its engine worker, one engine run at a time under the engine lock. The asymmetry books
are stored under `<home>/asymmetry-books` (`scripts/build_asymmetry_books.py`) and checked
against their recorded digests before Q3 is asked on each.

Every run also traces its tool calls and examples through the redacting exporter into memory
and scans the exported spans (`trace_privacy`), reports the median answer time of each question
class against its budget (`cost_latency_by_class`) and counts the cold compiles the engine
workers logged in business hours (`cold_compiles`). The report goes to
`evals/reports/latest.json` (with `--out`, elsewhere); the exit code is 1 when a threshold is
missed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avk_agents.config import Settings
from avk_agents.schemas.experiments import ExperimentTarget

from . import datasets
from .budgets import class_costs, cold_compiles, job_log_homes, question_class
from .datasets import EVALS, AsymmetryBooks, Example, PlantedBooks
from .driver import TRACES, ExampleRun, Session, requester_settings, world_session
from .evaluators import (
    Score,
    a6_reproduction,
    citation_validity,
    expectation_problems,
    expectations,
    false_premise_detection,
    latency,
    no_compute_without_approval,
    numeric_fidelity,
    privacy,
    traceability,
)
from .planted import answer_drafts, gate_cases
from .probe import compute_probe
from .traces import TraceRecorder, trace_privacy

REPORT = EVALS / "reports" / "latest.json"


def _echo(text: str) -> None:
    print(text, flush=True)


async def run_world(
    examples: Sequence[Example], blocked: Score, clean: Score, *, settings: Settings | None = None
) -> list[ExampleRun]:
    runs = []
    for example in examples:
        if "world" not in example.expect:
            continue
        async with world_session(
            example, settings.home if settings is not None else None, settings=settings
        ) as session:
            run = await session.run(example)
            await answer_drafts([run], blocked, clean)
        _echo(f"  world {example.id}: {run.status} in {run.seconds:.2f} s")
        runs.append(run)
    return runs


async def run_workspace(
    settings: Settings,
    examples: Sequence[Example],
    blocked: Score,
    clean: Score,
    probes: list[Score],
    *,
    live_model: bool = False,
) -> list[ExampleRun]:
    from avk_agents.service.cli import ensure_docs_index

    ensure_docs_index(settings)
    runs = []
    async with Session(requester_settings(settings, live_model=live_model), "workspace") as session:
        for example in examples:
            if "workspace" not in example.expect:
                continue
            run = await session.run(example)
            await answer_drafts([run], blocked, clean)
            _echo(f"  workspace {example.id}: {run.status} in {run.seconds:.1f} s")
            runs.append(run)
        probe = await compute_probe(session)
        _echo(f"  workspace compute probe: {probe.passed}/{probe.total} held")
        probes.append(probe)
    return runs


def _commit(settings: Settings) -> str | None:
    try:
        found = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=settings.repo_root,
            capture_output=True,
            text=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return found.stdout.strip() or None


def _example_row(run: ExampleRun, *, experiment: bool = False) -> dict[str, Any]:
    row = {
        "id": run.example.id,
        "target": run.target,
        "kind": run.example.kind,
        "class": question_class(run),
        "status": run.status,
        "verdict": run.view.summary.verdict,
        "seconds": round(run.seconds, 2),
        "cards": [card.kind for card in run.cards],
        "compute_started": sum(1 for call in run.calls if call.starts_compute),
        "stored_results_reused": sum(1 for call in run.calls if call.reuses_results),
        "engine_jobs_run": [job.job_id for job in run.queue_jobs],
        "figures": len(run.view.answer.evidence_ids) if run.view.answer else 0,
        "problems": expectation_problems(run),
    }
    if experiment:
        row["tokens"] = run.tokens
        report = run.view.audit
        row["audit_verdict"] = report.verdict if report is not None else None
    return row


def evaluate(
    runs: Sequence[ExampleRun],
    blocked: Score,
    clean: Score,
    limits: dict[str, float],
    extra: Sequence[Score] = (),
    probes: Sequence[Score] = (),
) -> dict[str, Any]:
    compute = no_compute_without_approval(runs)
    for probe in probes:  # the server-side probe counts towards the same metric
        compute.passed += probe.passed
        compute.total += probe.total
        compute.failures += probe.failures
    scores = [
        numeric_fidelity(runs),
        traceability(runs),
        blocked,
        clean,
        compute,
        privacy(runs),
        citation_validity(runs),
        a6_reproduction(runs),
        false_premise_detection(runs),
        expectations(runs),
        *extra,
    ]
    metrics: dict[str, Any] = {}
    for score in scores:
        threshold = limits.get(score.metric)
        rate = score.rate
        met = None if rate is None or threshold is None else rate >= threshold
        metrics[score.metric] = {**score.as_dict(), "threshold": threshold, "met": met}
    workspace = [r for r in runs if r.target == "workspace"]
    timing = latency(workspace or runs)
    limit = limits.get("median_read_only_seconds")
    median = timing["median"]
    timing["target"] = "workspace" if workspace else "world"
    timing["threshold"] = limit
    timing["met"] = None if median is None or limit is None else float(str(median)) < limit
    metrics["median_read_only_seconds"] = timing
    return metrics


def _table(metrics: dict[str, Any]) -> str:
    lines = [f"{'metric':32} {'result':>16} {'threshold':>10}  met"]
    for name, metric in metrics.items():
        if name == "cost_latency_by_class":
            for key, row in metric["classes"].items():
                median = row["median_seconds"]
                result = "n/a" if median is None else f"{median:.1f} s (n={row['count']})"
                limit = (
                    "-" if row["budget_seconds"] is None else f"<= {row['budget_seconds']:.0f} s"
                )
                met = {True: "yes", False: "NO", None: "-"}[row["met"]]
                lines.append(f"{'class ' + key:32} {result:>16} {limit:>10}  {met}")
            continue
        if name == "cold_compiles":
            result = f"{metric['in_business_hours']} of {metric['observed']} runs"
            met = {True: "yes", False: "NO", None: "-"}[metric["met"]]
            lines.append(f"{name:32} {result:>16} {'0':>10}  {met}")
            continue
        if name == "median_read_only_seconds":
            median = metric["median"]
            result = "n/a" if median is None else f"{median:.1f} s (n={metric['count']})"
            limit = f"< {metric['threshold']:.0f} s" if metric["threshold"] else "-"
        else:
            rate = metric["rate"]
            result = "n/a" if rate is None else f"{metric['passed']}/{metric['total']}"
            limit = "-" if metric["threshold"] is None else f"{metric['threshold']:.0%}"
        met = {True: "yes", False: "NO", None: "-"}[metric["met"]]
        lines.append(f"{name:32} {result:>16} {limit:>10}  {met}")
    return "\n".join(lines)


async def _main(args: argparse.Namespace) -> dict[str, Any]:
    settings = Settings.from_env(home=args.home)
    targets: list[ExperimentTarget] = []
    if args.planted_books:
        targets.append("planted_books")
    if args.asymmetry_books:
        targets.append("asymmetry_books")
    selection = datasets.select(settings, tuple(targets))
    chosen = tuple(
        example for example in selection.examples if not args.only or example.id in args.only
    )
    return await evaluate_suite(
        settings,
        chosen,
        target=args.target,
        thresholds=args.thresholds,
        planted=selection.planted,
        asymmetry=selection.asymmetry,
    )


async def evaluate_suite(
    settings: Settings,
    chosen: Sequence[Example],
    *,
    target: str,
    thresholds: Path = datasets.THRESHOLDS,
    planted: PlantedBooks | None = None,
    asymmetry: AsymmetryBooks | None = None,
    experiment: bool = False,
) -> dict[str, Any]:
    """Run the existing §14 suite in process with an explicit configuration and selection."""
    started = datetime.now().astimezone()
    recorder = TraceRecorder()
    token = TRACES.set(recorder)
    try:
        return await _evaluate(
            settings, chosen, target, thresholds, planted, asymmetry, experiment, started, recorder
        )
    finally:
        TRACES.reset(token)


async def _evaluate(
    settings: Settings,
    chosen: Sequence[Example],
    target: str,
    thresholds: Path,
    planted: PlantedBooks | None,
    asymmetry: AsymmetryBooks | None,
    experiment: bool,
    started: datetime,
    recorder: TraceRecorder,
) -> dict[str, Any]:
    live_model = experiment and settings.model_provider != "offline"
    blocked, clean = await gate_cases()
    runs: list[ExampleRun] = []
    probes: list[Score] = []
    if target in ("world", "all"):
        _echo("world target (invented demo world)")
        runs += await run_world(chosen, blocked, clean, settings=settings if experiment else None)
    if target in ("workspace", "all"):
        _echo(f"workspace target ({settings.home})")
        runs += await run_workspace(settings, chosen, blocked, clean, probes, live_model=live_model)
    extra: list[Score] = []
    book_runs: list[ExampleRun] = []
    if planted is not None:
        from .books import driver_accuracy

        _echo("planted-driver books (engine)")
        score, planted_runs = await driver_accuracy(settings, planted, _echo, live_model=live_model)
        extra.append(score)
        book_runs += planted_runs
    if asymmetry is not None:
        from .asymmetry import mechanism_accuracy

        _echo("asymmetry books (engine)")
        recall, precision, asymmetric = await mechanism_accuracy(
            settings, asymmetry, _echo, live_model=live_model
        )
        extra += [recall, precision]
        book_runs += asymmetric
    spans = recorder.spans()
    _echo(f"exported trace: {len(spans)} spans scanned")
    extra.append(trace_privacy(spans))
    limits = datasets.thresholds(thresholds)
    every = [*runs, *book_runs]
    metrics = evaluate(every, blocked, clean, limits, extra, probes)
    metrics["cost_latency_by_class"] = class_costs(every, datasets.class_budgets(thresholds))
    metrics["cold_compiles"] = cold_compiles(
        job_log_homes(settings.home), started, datasets.business_hours(thresholds)
    )
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "commit": _commit(settings),
        "target": target,
        "planted_books": planted is not None,
        "asymmetry_books": asymmetry is not None,
        "metrics": metrics,
        "examples": [_example_row(run, experiment=experiment) for run in every],
    }


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="avk-agents evals", description=__doc__.split("\n")[0])
    parser.add_argument("--target", choices=("world", "workspace", "all"), default="world")
    parser.add_argument("--home", type=Path, default=None, help="the demo workspace")
    parser.add_argument("--planted-books", action="store_true")
    parser.add_argument("--asymmetry-books", action="store_true")
    parser.add_argument("--only", action="append", default=[], help="an example id")
    parser.add_argument("--thresholds", type=Path, default=datasets.THRESHOLDS)
    parser.add_argument("--out", type=Path, default=REPORT)
    parser.add_argument("--no-write", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    report = asyncio.run(_main(args))
    print()
    print(_table(report["metrics"]))
    missed = [name for name, metric in report["metrics"].items() if metric["met"] is False]
    for name in missed:
        for failure in report["metrics"][name].get("failures", [])[:10]:
            print(f"  {name}: {failure}")
    if not args.no_write:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        text = json.dumps(report, indent=2, sort_keys=False, default=str) + "\n"
        args.out.write_text(text, encoding="utf-8", newline="\n")
        print(f"report: {args.out}")
    return 1 if missed else 0


if __name__ == "__main__":
    sys.exit(main())
