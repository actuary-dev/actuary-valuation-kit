"""Sampling precision and the scenario set behind a finished stochastic valuation."""

import hashlib
import json
import math
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from statistics import NormalDist
from typing import Any

import numpy as np
import polars as pl

from avk.analysis.output_paths import protect_inputs, run_input_paths
from avk.model.data import ScenarioSet
from avk.outputs.names import column_name, file_name, with_column_names
from avk.outputs.scenario_statistics import (
    TOLERANCE,
    FloatArray,
    Tail,
    _cumulative_mass,
    path_weights,
    summarize,
)
from avk.outputs.schema import SCENARIO
from avk.outputs.sinks import CsvSink
from avk.runs.check import check, run_factory
from avk.runs.config import RunConfig, ScenarioSummary
from avk.runs.scenario_statistics import mean_estimate
from avk.runs.valuation import BASE
from avk.runtime.errors import ConfigError, InputError, OutputError

NO_VARIATION = "The units show no variation around this quantile, so they give no interval."
EMPTY_TAIL = "Fewer than two units lie beyond the quantile of this tail, so there is no error."
_PANEL_SCHEMA = {
    "Product": pl.String,
    "Scenario_Set": pl.String,
    "Measure": pl.String,
    "Step": pl.Int64,
    "Units": pl.Int64,
    "Paths": pl.Int64,
    "Statistic": pl.String,
    "Level": pl.Float64,
    "Estimate": pl.Float64,
    "Standard_Error": pl.Float64,
    "Lower": pl.Float64,
    "Upper": pl.Float64,
    "Reason": pl.String,
}
_EFFICIENCY_SCHEMA = {
    "Product": pl.String,
    "Scenario_Set": pl.String,
    "Measure": pl.String,
    "Step": pl.Int64,
    "Paths": pl.Int64,
    "Units": pl.Int64,
    "Paths_Per_Unit": pl.Int64,
    "Path_Standard_Deviation": pl.Float64,
    "Standard_Error": pl.Float64,
    "Effective_Independent_Paths": pl.Float64,
}


@dataclass(frozen=True)
class Convergence:
    """Estimates and sampling intervals by prefix, full-set efficiency and scenario identity."""

    panel: pl.DataFrame
    efficiency: pl.DataFrame
    identity: dict[str, Any]
    files: tuple[Path, ...]


@dataclass(frozen=True)
class _Statistic:
    name: str
    level: float | None
    estimate: float | None
    standard_error: float | None = None
    lower: float | None = None
    upper: float | None = None
    reason: str | None = None


def _identity(scenarios: ScenarioSet, units: int | None) -> dict[str, Any]:
    header = {
        "ids": scenarios.ids,
        "weights": [float(weight).hex() for weight in scenarios.weights],
        "units": scenarios.units,
        "seeds": scenarios.seeds,
    }
    canonical = json.dumps(header, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    provenance = dict(scenarios.provenance)
    settings = json.loads(provenance.pop("settings", "{}"))
    generator = provenance.pop("generator", None)
    source = provenance.pop("source", "generator" if generator else None)
    version = provenance.pop("version", None)
    if "path" in provenance:
        provenance["path"] = PureWindowsPath(provenance["path"]).name
    for name in ("Assets", "Correlations"):
        if name in settings:
            settings[name] = PureWindowsPath(settings[name]).name
    return {
        "source": source,
        "generator": generator,
        "version": version,
        "settings": settings,
        "provenance": provenance,
        "measure": scenarios.measure,
        "paths": len(scenarios.ids),
        "units": units,
        "root_seed": settings.get("Seed"),
        "path_own_stream": units == len(scenarios.ids) if generator and units else None,
        "first_id": scenarios.ids[0],
        "last_id": scenarios.ids[-1],
        "sha256": hashlib.sha256(canonical.encode("ascii")).hexdigest(),
    }


def _read_values(
    path: Path, step_column: str, step: int, measures: Sequence[str], ids: tuple[str, ...]
) -> pl.DataFrame:
    columns = {SCENARIO: pl.String, step_column: pl.Int64}
    try:
        frame = (
            with_column_names(pl.scan_csv(path, schema_overrides=columns, infer_schema=False))
            .filter(pl.col(step_column) == step)
            .select(SCENARIO, pl.col(*measures).cast(pl.Float64))
            .collect(engine="streaming")
        )
    except (OSError, pl.exceptions.PolarsError) as exc:
        raise InputError(f"{path}: cannot read aggregate output: {exc}") from exc
    expected = set(ids)
    positions = {}
    for index, id_ in enumerate(frame[SCENARIO]):
        if id_ not in expected:
            raise InputError(f"{path}: extra scenario id {id_!r} at step {step}")
        if id_ in positions:
            raise InputError(f"{path}: repeated scenario id {id_!r} at step {step}")
        positions[id_] = index
    for id_ in ids:
        if id_ not in positions:
            raise InputError(f"{path}: missing scenario id {id_!r} at step {step}")
    return frame[[positions[id_] for id_ in ids]]


def _prefixes(scenarios: ScenarioSet, unequal: bool) -> Iterator[tuple[int | None, list[int]]]:
    units = tuple(dict.fromkeys(scenarios.units))
    count = 2
    if not unequal:
        rank = {unit: i for i, unit in enumerate(units)}
        while count < len(units):
            yield count, [i for i, unit in enumerate(scenarios.units) if rank[unit] < count]
            count *= 2
    yield len(units) or None, list(range(len(scenarios.ids)))


def _summaries(
    values: FloatArray,
    weights: FloatArray,
    percentiles: Sequence[float],
    cte_levels: Sequence[float],
    tail: Tail,
) -> FloatArray:
    # Scenario_Summary reduces along the path axis of a multi-step array. A single
    # contiguous column can use NumPy's pairwise summation and round differently.
    columns = np.repeat(values[:, None], 2, axis=1)
    return summarize(columns, weights, percentiles, cte_levels, tail)[:, 0]


def _normal_interval(
    name: str, level: float | None, estimate: float, standard_error: float, z: float
) -> _Statistic:
    width = z * standard_error
    return _Statistic(name, level, estimate, standard_error, estimate - width, estimate + width)


def _quantile_interval(
    name: str,
    level: float,
    estimate: float,
    values: FloatArray,
    weights: FloatArray,
    units: tuple[int, ...],
    z: float,
) -> _Statistic:
    se = mean_estimate(values <= estimate, weights, units).standard_error
    assert se is not None
    if se == 0:  # a zero error would report a percentile of a few paths as exact
        return _Statistic(name, level, estimate, reason=NO_VARIATION)
    lo, hi = level - z * se, level + z * se
    levels = ([lo] if lo > 0 else []) + ([hi] if hi < 1 else [])
    quantiles = iter(_summaries(values, weights, levels, (), "upper")[1:])
    lower = float(next(quantiles)) if lo > 0 else None
    upper = float(next(quantiles)) if hi < 1 else None
    reason = (
        "The sample is too small for a bound at this quantile level."
        if lower is None or upper is None
        else None
    )
    return _Statistic(name, level, estimate, lower=lower, upper=upper, reason=reason)


def _statistics(
    values: FloatArray,
    weights: FloatArray,
    units: tuple[int, ...],
    percentiles: Sequence[float],
    cte_levels: Sequence[float],
    tail: Tail,
    z: float,
    *,
    nonfinite_reason: str | None = None,
) -> list[_Statistic]:
    names = (
        ("Mean", None),
        *((f"P_{level}", level) for level in percentiles),
        *((f"CTE_{level}", level) for level in cte_levels),
    )
    estimates = _summaries(values, weights, percentiles, cte_levels, tail)
    if nonfinite_reason is not None:
        return [_Statistic(name, level, None, reason=nonfinite_reason) for name, level in names]
    sampling = mean_estimate(np.where(weights > 0, values, 0), weights, units)
    if sampling.standard_error is None:
        return [
            _Statistic(name, level, float(estimate), reason=sampling.reason)
            for (name, level), estimate in zip(names, estimates, strict=True)
        ]
    rows = [_normal_interval("Mean", None, float(estimates[0]), sampling.standard_error, z)]
    for i, level in enumerate(percentiles, start=1):
        rows.append(
            _quantile_interval(f"P_{level}", level, float(estimates[i]), values, weights, units, z)
        )
    # Mirroring the values lets both tails use the same inverse CDF and influence formula.
    sign = 1 if tail == "upper" else -1
    mirrored = sign * values
    cutoffs = _summaries(mirrored, weights, cte_levels, (), tail)[1:]
    for level, estimate, cutoff in zip(
        cte_levels, estimates[1 + len(percentiles) :], cutoffs, strict=True
    ):
        se = sampling.standard_error
        beyond = {unit for unit, value in zip(units, mirrored, strict=True) if value > cutoff}
        if level and len(beyond) < 2:  # one draw says nothing on the spread of the tail
            rows.append(_Statistic(f"CTE_{level}", level, float(estimate), reason=EMPTY_TAIL))
            continue
        if level:
            influence = cutoff + np.maximum(mirrored - cutoff, 0) / (1 - level)
            error = mean_estimate(influence, weights, units).standard_error
            assert error is not None
            se = error
        rows.append(_normal_interval(f"CTE_{level}", level, float(estimate), se, z))
    return rows


def _tail_efficiency(
    values: FloatArray,
    weights: FloatArray,
    units: tuple[int, ...],
    levels: Sequence[float],
    tail: Tail,
) -> dict[str, int | float | None]:
    if not levels:
        return {}
    positive = np.flatnonzero(weights > 0)
    finite = np.isfinite(values[positive]).all()
    order = positive[np.lexsort((weights[positive], values[positive]))]
    if tail == "upper":
        order = order[::-1]
    probabilities = weights[order] / math.fsum(weights)
    previous = np.concatenate(([0.0], _cumulative_mass(probabilities[:-1, None])[:, 0]))
    result: dict[str, int | float | None] = {}
    for level in levels:
        mass = 1 - level
        taken = (
            probabilities
            if level == 0
            else np.minimum(probabilities, np.maximum(mass - previous, 0))
        )
        if level:
            # At a tail boundary, 1 - level can round just above the accumulated mass.
            boundary = np.isclose(previous, mass, rtol=TOLERANCE, atol=0)
            taken[boundary] = 0
        result[f"Tail_Units_{level}"] = (
            len({units[i] for i in order[taken > 0]}) if units and finite else None
        )
        result[f"Largest_Path_Share_Of_Tail_{level}"] = (
            float(taken.max() / math.fsum(taken)) if finite else None
        )
    return result


def _efficiency(
    values: FloatArray,
    scenarios: ScenarioSet,
    se: float | None,
    cte_levels: Sequence[float],
    tail: Tail,
    unequal: bool,
) -> dict[str, Any]:
    groups = Counter(scenarios.units)
    sizes = set(groups.values())
    positive = values[scenarios.weights > 0]
    variance = (
        float(positive.var(ddof=1)) if len(positive) > 1 and np.isfinite(positive).all() else None
    )
    row = {
        "Paths": len(values),
        "Units": len(groups) or None,
        "Paths_Per_Unit": next(iter(sizes)) if len(sizes) == 1 else None,
        "Path_Standard_Deviation": math.sqrt(variance) if variance is not None else None,
        "Standard_Error": se,
        "Effective_Independent_Paths": variance / se**2 if se and variance is not None else None,
        **_tail_efficiency(values, scenarios.weights, scenarios.units, cte_levels, tail),
    }
    if unequal:
        row["Weight_Effective_Paths"] = 1 / math.fsum(scenarios.weights**2)
    return row


def convergence(
    config: str | Path | RunConfig,
    results: str | Path,
    *,
    measures: Sequence[str],
    step: int | None = None,
    percentiles: Sequence[float] = (0.05, 0.5, 0.95),
    cte_levels: Sequence[float] = (0.95,),
    tail: Tail = "upper",
    confidence: float = 0.95,
    output: str | Path | None = None,
    root: str | Path | None = None,
) -> Convergence:
    """Report how precisely a finished valuation estimates its path distribution.

    Select aggregate columns at one projection step (the product's headline step by default).
    The intervals are large-sample approximations for sampling error across independent units.
    Reports go to `output` or the `convergence` subfolder of `results`.
    """
    if not isinstance(measures, str):
        measures = [column_name(name) for name in measures]
    if isinstance(measures, str) or not measures or len(set(measures)) != len(measures):
        raise ConfigError("Convergence needs one or more distinct aggregate measures")
    if not 0 < confidence < 1:
        raise ConfigError("Convergence confidence must be between zero and one")
    try:
        summary = ScenarioSummary.model_validate(
            {"Percentiles": percentiles, "CTE_Levels": cte_levels, "Tail": tail}
        )
    except ValueError as exc:
        raise ConfigError(f"Convergence: {exc}") from exc
    percentiles, cte_levels = summary.percentiles, summary.cte_levels
    report = check(config, root=root)
    scenarios = report.scenarios
    if report.config.run_type != "Valuation" or len(report.config.products_to_run) != 1:
        raise ConfigError("Convergence needs a single-product Valuation run file")
    if scenarios is None or len(scenarios.ids) < 2:
        raise ConfigError("Convergence needs multiple scenario paths")
    factory = run_factory(report.config)
    selected_step = factory.case_impact_step if step is None else step
    step_column = factory.output_schema(report.config.run_type).step
    if SCENARIO in measures or step_column in measures:
        raise ConfigError("Convergence measures must be aggregate values")
    source = Path(results) / f"{file_name(factory.code, BASE, 'aggregate_output')}.csv"
    folder = Path(output) if output is not None else Path(results) / "convergence"
    sink = CsvSink(folder.resolve())
    identity_path = sink.folder / "scenario_identity.json"
    inputs = run_input_paths(report, root) | {source}
    if not isinstance(config, RunConfig):
        inputs.add(Path(config))
    protect_inputs((sink.path("convergence"), sink.path("efficiency"), identity_path), inputs)
    frame = _read_values(source, step_column, selected_step, measures, scenarios.ids)
    try:
        path_weights(scenarios.weights, len(scenarios.ids))
    except ValueError as exc:
        raise ConfigError(f"Convergence: {exc}") from exc
    unequal = not bool(np.all(scenarios.weights == scenarios.weights[0]))
    identity = _identity(scenarios, len(set(scenarios.units)) or None)
    z = -NormalDist().inv_cdf((1 - confidence) / 2)
    panel_rows: list[dict[str, Any]] = []
    efficiency_rows: list[dict[str, Any]] = []
    for measure in measures:
        values = frame[measure].to_numpy()
        context = {
            "Product": factory.code,
            "Scenario_Set": identity["sha256"],
            "Measure": measure,
            "Step": selected_step,
        }
        for count, indices in _prefixes(scenarios, unequal):
            full = len(indices) == len(values)
            weights = scenarios.weights if full else np.full(len(indices), 1 / len(indices))
            units = tuple(scenarios.units[i] for i in indices) if scenarios.units else ()
            sample = values[indices]
            invalid = np.flatnonzero((weights > 0) & ~np.isfinite(sample))
            reason = (
                f"Scenario id {scenarios.ids[indices[invalid[0]]]!r} has a non-finite value."
                if len(invalid)
                else None
            )
            rows = _statistics(
                sample, weights, units, percentiles, cte_levels, tail, z, nonfinite_reason=reason
            )
            panel_rows.extend(
                {
                    **context,
                    "Units": count,
                    "Paths": len(sample),
                    "Statistic": row.name,
                    "Level": row.level,
                    "Estimate": row.estimate,
                    "Standard_Error": row.standard_error,
                    "Lower": row.lower,
                    "Upper": row.upper,
                    "Reason": row.reason,
                }
                for row in rows
            )
            if full:
                efficiency_rows.append(
                    {
                        **context,
                        **_efficiency(
                            sample, scenarios, rows[0].standard_error, cte_levels, tail, unequal
                        ),
                    }
                )
    panel = pl.DataFrame(panel_rows, schema=_PANEL_SCHEMA)
    efficiency_schema = dict(_EFFICIENCY_SCHEMA)
    for level in cte_levels:
        efficiency_schema[f"Tail_Units_{level}"] = pl.Int64
        efficiency_schema[f"Largest_Path_Share_Of_Tail_{level}"] = pl.Float64
    if unequal:
        efficiency_schema["Weight_Effective_Paths"] = pl.Float64
    efficiency = pl.DataFrame(efficiency_rows, schema=efficiency_schema)
    files = (sink.write_table("convergence", panel), sink.write_table("efficiency", efficiency))
    try:
        identity_path.write_text(
            json.dumps(identity, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
    except OSError as exc:
        raise OutputError(f"Cannot write {identity_path}: {exc}") from exc
    return Convergence(panel, efficiency, identity, (*files, identity_path))
