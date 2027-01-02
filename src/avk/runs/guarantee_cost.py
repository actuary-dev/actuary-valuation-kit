"""The cost of a universal life minimum crediting guarantee, paired path by path.

The run is projected twice on the same scenario paths: once with the contractual floor
(`crediting_floor_applies` 1) and once without it (0), every other input unchanged. A
generated scenario set depends only on its settings and the curves, so both projections see
identical paths. Both legs verify the input fingerprints before projecting.

For path `k` the liability is the negative of the best-estimate liability output at the
valuation date (`MCEV_BEL_BE` at step 0, the present value of the best-estimate net
cashflows on the reference curve, income positive), and the path's guarantee cost is

    c(k) = liability with the floor (k) - liability without it (k).

With path probabilities `w(k)` summing to one, the guarantee cost is the weighted mean
`m = sum(w(k) * c(k))`. With equal path weights and `G >= 2` independent units of equal
size, let `u(g)` be the mean cost of the paths in unit `g` and `u_bar` the mean of those
unit means. The standard error is

    se = sqrt(sum((u(g) - u_bar)**2) / (G - 1)) / sqrt(G).

An antithetic pair is one unit. The report gives a reason when the sampling design
does not support a standard error. Both projections use the same path, so `c(k)`
isolates the floor's effect on that path. The report gives the two liabilities' means
and standard errors, and their correlation across paths. Each path's contribution
`w(k) * c(k)` ranks the scenarios that drive the cost. Each is described by its average
return on investments over the first ten years
and its lowest twelve-month return, the interest the floor adds to the accounts in force,
and the months in which the floor binds.

Under `risk_neutral` paths the mean is a market-consistent value. Under `real_world` paths
it is a real-world expectation of pathwise-discounted amounts and is labelled as such.
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.esg.base import DeferredScenarios
from avk.inputs.registry import Location
from avk.model.data import ScenarioSet
from avk.outputs.names import column_name, with_column_names
from avk.outputs.schema import SCENARIO
from avk.runs.check import CheckReport, check
from avk.runs.config import OutputRequestSpec, RunConfig
from avk.runs.measurement import group_sum
from avk.runs.registry import run
from avk.runs.scenario_statistics import mean_estimate
from avk.runtime.errors import ConfigError, InputError, OutputError
from avk.runtime.progress import ACTIVE, OBSERVED, InputCollector

SWITCH = "crediting_floor_applies"
LIABILITY = "MCEV_BEL_BE"
FLOOR_CREDIT = "LEDGER_FLOOR_CREDIT_IN_FORCE_BE"
STEP = "Projection_Step"
DETERMINISTIC = "deterministic"
HORIZON_MONTHS = 120  # the window of the average return describing each path
FEATURE_TILE = 256  # paths generated together to describe them
NOTE_BEHAVIOUR = (
    "Policyholder behaviour: surrender rates do not respond to the credited rate (no dynamic "
    "lapse) and premiums follow each policy's premium pattern on every path, so the cost "
    "excludes any selective lapse or premium response to the guarantee's moneyness"
)
NOTE_NEW_BUSINESS = (
    "Policies issued after the valuation date have no present value at step 0 and are not "
    "in the cost"
)

type FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class GuaranteeCost:
    """The paired floor on/off valuation, with liability correlation across paths."""

    product: str
    measure: str
    scenarios: int
    cost: float
    standard_error: float | None
    liability_with_floor: float
    liability_without_floor: float
    standard_error_with_floor: float | None
    standard_error_without_floor: float | None
    correlation: float | None
    paths: pl.DataFrame
    drivers: pl.DataFrame
    notes: tuple[str, ...]
    files: tuple[Path, ...]
    independent_units: int | None = None
    paths_per_unit: int | None = None
    standard_error_reason: str | None = None

    def summary(self) -> dict[str, Any]:
        return {
            "product": self.product,
            "measure": self.measure,
            "scenarios": self.scenarios,
            "liability": LIABILITY,
            "cost": self.cost,
            "standard_error": self.standard_error,
            "liability_with_floor": self.liability_with_floor,
            "liability_without_floor": self.liability_without_floor,
            "standard_error_with_floor": self.standard_error_with_floor,
            "standard_error_without_floor": self.standard_error_without_floor,
            "correlation": self.correlation,
            "notes": list(self.notes),
            "independent_units": self.independent_units,
            "paths_per_unit": self.paths_per_unit,
            "standard_error_reason": self.standard_error_reason,
        }


def _correlation(a: FloatArray, b: FloatArray, weights: FloatArray) -> float | None:
    if len(a) < 2:
        return None
    da = a - math.fsum(weights * a)
    db = b - math.fsum(weights * b)
    denominator = math.sqrt(math.fsum(weights * da**2) * math.fsum(weights * db**2))
    return math.fsum(weights * da * db) / denominator if denominator > 0 else None


def _product(report: CheckReport) -> str:
    config = report.config
    if config.run_type != "Valuation" or config.cases is not None:
        raise ConfigError("A guarantee cost needs a Valuation run file without Cases")
    if len(config.products_to_run) != 1:
        raise ConfigError("A guarantee cost values one product: list one in Products_to_run")
    code = config.products_to_run[0]
    parameters = report.contexts["be"].params if "be" in report.contexts else {}
    if SWITCH not in parameters:
        raise ConfigError(f"{code} has no crediting floor switch ({SWITCH})")
    return code


def _leg(
    report: CheckReport,
    parameters: pl.DataFrame,
    fingerprints: dict[str, Any],
    value: float,
    scratch: Path,
    output: Path,
    root: str | Path | None,
) -> pl.DataFrame:
    """Project the run with the floor switch set to `value`; return the step-0 values and
    the floor's credit by path."""
    code = report.config.products_to_run[0]
    switched = parameters.with_columns(
        pl.when((pl.col("product") == code) & (pl.col("parameter") == SWITCH))
        .then(pl.lit(value))
        .otherwise(pl.col("value"))
        .alias("value")
    )
    path = scratch / f"product_parameters_{int(value)}.csv"
    switched.write_csv(path)
    config = report.config
    assert config.inputs is not None
    inputs = config.inputs.model_copy(
        update={
            "replace": {
                **config.inputs.replace,
                "product_parameters": Location.model_validate(
                    {"Path": str(path), "Format": "avk_parameters_v1"}
                ),
            }
        }
    )
    request = (
        OutputRequestSpec.model_validate({"Aggregate_Only": True})
        if config.output_request is None
        else config.output_request.model_copy(update={"aggregate_only": True})
    )
    leg = config.model_copy(
        update={
            "inputs": inputs,
            "output_seriatim_cf_flag": 0,
            "output_request": request,
            "scenario_summary": None,
            "scope_digest": None,  # the pin covers the run file, not a leg derived from it
        }
    )

    def verify_inputs(event: dict[str, Any]) -> None:
        if event["stage"] == "projecting":
            audit = OBSERVED.get()
            assert audit is not None
            actual = audit.record["inputs"]
            if any(actual.get(path) != entry for path, entry in fingerprints.items()):
                raise InputError("Guarantee cost inputs changed after the initial check.")

    result = run(leg, root=root, output=output, progress=verify_inputs)
    aggregate = next(
        (p for p in result.files if p.name == f"{code}_Base_aggregate_output.csv"), None
    )
    if aggregate is None:
        raise OutputError(f"{code}: the projection wrote no aggregate output")
    # The types are stated: inferring them would read every column of a large file once more.
    needed = {
        SCENARIO: pl.String,
        STEP: pl.Int64,
        LIABILITY: pl.Float64,
        FLOOR_CREDIT: pl.Float64,
    }
    names = pl.read_csv(aggregate, n_rows=0).columns
    types = {name: needed[column_name(name)] for name in names if column_name(name) in needed}
    frame = with_column_names(
        pl.read_csv(aggregate, columns=list(types), schema_overrides=types, infer_schema=False)
    )
    if SCENARIO not in frame.columns:
        frame = frame.with_columns(pl.lit(DETERMINISTIC).alias(SCENARIO))
    credit = group_sum(frame, [SCENARIO], [FLOOR_CREDIT])[FLOOR_CREDIT]
    return (
        frame.group_by(SCENARIO, maintain_order=True)
        .agg(
            pl.col(LIABILITY).filter(pl.col(STEP) == 0).first().alias("bel"),
            (pl.col(FLOOR_CREDIT) > 0).sum().alias("binding_months"),
        )
        .insert_column(2, credit.alias("floor_credit"))
    )


def _roi_features(rates: FloatArray) -> dict[str, FloatArray]:
    """The average annual return over the first ten years and the lowest twelve-month annual
    return of each row of projection-month `roi` rates (month 0 holds none)."""
    rates = rates[:, 1:]
    months = min(HORIZON_MONTHS, rates.shape[1])
    growth = np.log1p(rates)
    average = np.expm1(growth[:, :months].sum(axis=1) * 12 / months)
    window = min(12, rates.shape[1])
    cumulative = np.concatenate([np.zeros((len(rates), 1)), np.cumsum(growth, axis=1)], axis=1)
    rolling = cumulative[:, window:] - cumulative[:, :-window]
    lowest = np.expm1(rolling.min(axis=1) * 12 / window)
    return {"roi_average_10y": average, "roi_lowest_12m": lowest}


def _path_features(scenarios: ScenarioSet) -> dict[str, FloatArray]:
    """Each path's return features, read a tile of paths at a time from a deferred set so
    the paths are never all held at once."""
    if isinstance(scenarios, DeferredScenarios):
        count = len(scenarios.ids)
        parts = []
        for start in range(0, count, FEATURE_TILE):
            tile = scenarios.tile(start, min(start + FEATURE_TILE, count))
            if "roi" not in tile.variables:
                return {}
            parts.append(_roi_features(np.asarray(tile.variables["roi"])))
        return {name: np.concatenate([part[name] for part in parts]) for name in parts[0]}
    if "roi" not in scenarios.variables:
        return {}
    return _roi_features(np.asarray(scenarios.variables["roi"]))


def guarantee_cost(
    config: str | Path | RunConfig,
    *,
    root: str | Path | None = None,
    output: str | Path | None = None,
    top: int = 10,
) -> GuaranteeCost:
    """Value the run's product with and without its crediting floor on identical paths and
    report the paired cost, its standard error and the `top` paths driving it.

    The two projections and the reports are written under `output` (default: the run's
    `Output_path` followed by `guarantee_cost`): `floor_on/` and `floor_off/` hold each
    aggregate output; `guarantee_cost_paths.csv`, `guarantee_cost_drivers.csv` and
    `guarantee_cost_summary.json` hold the results.
    """
    if top < 1:
        raise ConfigError("top must be at least 1")
    collector = InputCollector()
    token = ACTIVE.set(collector)
    try:
        report = check(config, root=root)
    finally:
        ACTIVE.reset(token)
    code = _product(report)
    scenarios = report.scenarios
    assert scenarios is not None
    destination = Path(output) if output is not None else report.config.output_path
    if output is None:
        destination = destination / "guarantee_cost"
    parameters = report.inputs.read("product_parameters")
    fingerprints = collector.record["inputs"]
    original = report.inputs.location("product_parameters").path
    if original is not None:
        fingerprints.pop(str(Path(original).resolve()), None)
    with TemporaryDirectory(prefix="avk-guarantee-") as folder:
        scratch = Path(folder)
        with_floor = _leg(
            report, parameters, fingerprints, 1.0, scratch, destination / "floor_on", root
        )
        without = _leg(
            report, parameters, fingerprints, 0.0, scratch, destination / "floor_off", root
        )
    paired = with_floor.join(without, on=SCENARIO, how="full", suffix="_off", coalesce=True)
    if (
        paired.height != len(scenarios.ids)
        or paired["bel"].is_null().any()
        or paired["bel_off"].is_null().any()
    ):
        raise InputError("The floor on and off projections did not value the same paths")
    order = {name: i for i, name in enumerate(scenarios.ids)}
    paired = paired.sort(pl.col(SCENARIO).replace_strict(order, return_dtype=pl.Int64))
    weights = np.asarray(scenarios.weights, dtype=np.float64)
    on = -paired["bel"].to_numpy().astype(np.float64)
    off = -paired["bel_off"].to_numpy().astype(np.float64)
    if not (np.isfinite(on).all() and np.isfinite(off).all()):
        raise InputError("A path's best-estimate liability is not finite")
    cost = on - off
    estimate = mean_estimate(cost, weights, scenarios.units)
    estimate_on = mean_estimate(on, weights, scenarios.units)
    estimate_off = mean_estimate(off, weights, scenarios.units)
    mean = estimate.mean
    contribution = weights * cost
    paths = pl.DataFrame(
        {
            SCENARIO: paired[SCENARIO],
            "Weight": weights,
            "Liability_With_Floor": on,
            "Liability_Without_Floor": off,
            "Guarantee_Cost": cost,
            "Contribution": contribution,
            "Share_Of_Cost": contribution / mean if mean != 0 else np.full(len(cost), np.nan),
            "Floor_Credit": paired["floor_credit"].to_numpy().astype(np.float64),
            "Floor_Binding_Months": paired["binding_months"].cast(pl.Int64),
            **{name: pl.Series(values) for name, values in _path_features(scenarios).items()},
            "Simulation_Unit": pl.Series(scenarios.units or [None] * len(cost), dtype=pl.Int64),
        }
    )
    drivers = (
        paths.drop("Simulation_Unit")
        .sort("Contribution", descending=True, maintain_order=True)
        .head(top)
        .with_columns(pl.col("Share_Of_Cost").cum_sum().alias("Cumulative_Share"))
    )
    notes = [
        f"Measure {scenarios.measure}: "
        + (
            "a market-consistent value"
            if scenarios.measure == "risk_neutral"
            else "a real-world expectation of pathwise-discounted amounts, not a market price"
            if scenarios.measure == "real_world"
            else "a single deterministic path: the intrinsic value of the floor only"
        ),
        NOTE_BEHAVIOUR,
        NOTE_NEW_BUSINESS,
    ]
    reason = estimate.reason
    if reason:
        if not scenarios.units and scenarios.provenance.get("source") == "parquet":
            reason = (
                reason.removesuffix(".")
                + " (state the sampling design with Paths_Per_Unit or avk.paths_per_unit "
                "Parquet metadata)."
            )
        notes.append(reason)
    files = (
        destination / "guarantee_cost_paths.csv",
        destination / "guarantee_cost_drivers.csv",
        destination / "guarantee_cost_summary.json",
    )
    result = GuaranteeCost(
        code,
        scenarios.measure,
        len(cost),
        mean,
        estimate.standard_error,
        estimate_on.mean,
        estimate_off.mean,
        estimate_on.standard_error,
        estimate_off.standard_error,
        _correlation(on, off, weights),
        paths,
        drivers,
        tuple(notes),
        files,
        estimate.units,
        estimate.paths_per_unit,
        reason,
    )
    try:
        destination.mkdir(parents=True, exist_ok=True)
        paths.write_csv(files[0])
        drivers.write_csv(files[1])
        files[2].write_text(json.dumps(result.summary(), indent=2) + "\n")
    except OSError as exc:
        raise OutputError(f"Cannot write the guarantee cost to {destination}: {exc}") from exc
    return result
