"""Compare paired evaluations using the existing release gates (plan section 14)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Literal

from avk_agents.schemas.experiments import (
    ExampleComparison,
    ExperimentTarget,
    MetricComparison,
    MetricUnit,
    Observation,
    PairwiseReport,
)

from .release_evidence import ReleaseSnapshot


def _metrics(
    metrics: dict[str, Any],
) -> Iterator[tuple[str, MetricUnit, Literal[">=", "<=", "<"], float | None, float | None]]:
    for name, row in metrics.items():
        if name == "cost_latency_by_class":
            for key, group in row["classes"].items():
                yield (
                    f"{key}.median_seconds",
                    "seconds",
                    "<=",
                    (group["median_seconds"]),
                    group["budget_seconds"],
                )
                yield (
                    f"{key}.median_model_tokens",
                    "tokens",
                    "<=",
                    (group["median_model_tokens"]),
                    group["budget_model_tokens"],
                )
        elif name == "median_read_only_seconds":
            yield name, "seconds", "<", row["median"], row["threshold"]
        elif name == "cold_compiles":
            value = row["in_business_hours"] if row["met"] is not None else None
            yield name, "count", "<=", value, 0
        else:
            yield name, "rate", ">=", row["rate"], row["threshold"]


def _comparison(
    baseline: float | None,
    variant: float | None,
    threshold: float | None,
    rule: Literal[">=", "<=", "<"],
) -> bool | None:
    if variant is None:
        return False if baseline is not None else None
    if rule == ">=":
        return (threshold is None or variant >= threshold) and (
            baseline is None or variant >= baseline
        )
    # Duration and cost are judged against the class budget in §14. Wall-clock
    # measurements can vary even on identical code.
    if threshold is None:
        return None
    return variant < threshold if rule == "<" else variant <= threshold


def _observations(report: dict[str, Any]) -> dict[tuple[ExperimentTarget, str], Observation]:
    found = {}
    for row in report["examples"]:
        key = row["target"]
        if row["id"].startswith("planted-"):
            key = "planted_books"
        elif row["id"].startswith("asymmetry-"):
            key = "asymmetry_books"
        found[key, row["id"]] = Observation(
            status=row["status"],
            expectation_met=not row["problems"],
            audit_verdict=row["audit_verdict"],
            seconds=row["seconds"],
            tokens=row["tokens"],
            problems=tuple(row["problems"]),
        )
    return found


def compare(
    baseline: dict[str, Any],
    variant: dict[str, Any],
    *,
    commit: str,
    dataset_digest: str,
    targets: tuple[ExperimentTarget, ...],
    live_model: bool,
    inactive_settings: tuple[str, ...],
    release: ReleaseSnapshot | None = None,
) -> PairwiseReport:
    """Compare aggregate scores and pair example observations where recorded (plan §14)."""
    baseline_metrics = release.metrics if release is not None else baseline["metrics"]
    before = {name: value for name, _, _, value, _ in _metrics(baseline_metrics)}
    metrics = tuple(
        MetricComparison(
            name=name,
            baseline=before.get(name) if release is not None else before[name],
            variant=value,
            threshold=threshold,
            unit=unit,
            rule=rule,
            no_regression=_comparison(before.get(name), value, threshold, rule),
        )
        for name, unit, rule, value, threshold in _metrics(variant["metrics"])
    )
    old, new = (
        ({}, {}) if release is not None else (_observations(baseline), _observations(variant))
    )
    if old.keys() != new.keys():
        raise ValueError("Baseline and variant did not run identical examples")
    examples = tuple(
        ExampleComparison(id=key[1], target=key[0], baseline=before, variant=new[key])
        for key, before in old.items()
    )
    return PairwiseReport(
        commit=commit,
        dataset_digest=dataset_digest,
        targets=targets,
        metrics=metrics,
        examples=examples,
        narrative_quality="not judged" if live_model else "not judged offline",
        inactive_settings=inactive_settings,
        baseline_release=release.version if release is not None else None,
        baseline_commit=release.commit if release is not None else None,
        no_regression=(
            all(metric.no_regression is not False for metric in metrics)
            and all(
                not row.baseline.expectation_met or row.variant.expectation_met for row in examples
            )
        ),
    )
