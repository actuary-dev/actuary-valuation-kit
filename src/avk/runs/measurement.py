"""Shared measurement components for IFRS 17, stress capital and technical provisions.

Each framework keeps its own reports and terminology. These pieces are common to them:

- `Declaration`, `declare` and `declare_run`: the scope of one measurement, recorded in the
  run record under `measurements`: its framework, the products it admits, the keys that
  group its policies, its currency, its valuation date and its scenario IDs.
- `curves`: the current and locked-in monthly rates one block of policies is measured on.
- `Snapshot` and `snapshot_fingerprint`: one dated assumption snapshot, and an identity of
  everything a measurement of it reads, so two snapshots are known to give equal results.
- `group_sum`: logical grouping over a whole one-row-per-policy result.
- `MOVEMENT_STEPS` and `movement_residuals`: ordered movement steps and the
  opening + movements = closing reconciliation.
- `risk_capital`: per-policy stress capital by risk from base and stressed liabilities.
"""

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any

import numpy as np
import polars as pl

from avk.model.measures.ifrs17_rollforward import MOVEMENT_STEPS
from avk.model.measures.stress import Array, immediate, revaluation
from avk.runs.capital_settings import LAPSE, discount_curve
from avk.runtime.errors import ConfigError
from avk.runtime.progress import ACTIVE

if TYPE_CHECKING:
    from avk.runs.cases import Case
    from avk.runs.check import CheckReport
    from avk.runs.ifrs17_settings import MeasurementSettings
    from avk.runs.stresses import Stress

__all__ = [
    "MOVEMENT_STEPS",
    "Declaration",
    "Snapshot",
    "curves",
    "declare",
    "declare_run",
    "group_sum",
    "movement_residuals",
    "risk_capital",
    "snapshot_fingerprint",
]


@dataclass(frozen=True)
class Declaration:
    """What one measurement covers. Reports stay specific to their framework."""

    framework: str
    eligible: tuple[str, ...]
    group_keys: tuple[str, ...]
    currency: str
    as_of: date
    scenarios: tuple[str, ...]
    basis_version: str | None = None

    def admit(self, products: Iterable[str]) -> None:
        refused = [code for code in products if code not in self.eligible]
        if refused:
            raise ConfigError(
                f"{self.framework} does not measure {', '.join(refused)}; "
                f"eligible products: {', '.join(self.eligible)}"
            )

    def record(self) -> dict[str, Any]:
        return {
            "framework": self.framework,
            "eligible_products": list(self.eligible),
            "group_keys": list(self.group_keys),
            "currency": self.currency,
            "as_of": self.as_of.isoformat(),
            "scenarios": list(self.scenarios),
            **({"basis_version": self.basis_version} if self.basis_version else {}),
        }


def declare(declaration: Declaration, products: Iterable[str]) -> Declaration:
    """Admit the run's products and record the declaration in the run record."""
    declaration.admit(products)
    audit = ACTIVE.get()
    if audit is not None:
        audit.record.setdefault("measurements", []).append(declaration.record())
    return declaration


def declare_run(
    framework: str, report: "CheckReport", group_keys: Sequence[str]
) -> tuple[Declaration, ...]:
    """Record one declaration per product of a checked run.

    The run's own checks decide eligibility, so each declaration admits its product. The
    currency is the policy data's single `Currency` where the product carries one.
    """
    products = report.products or {report.config.products_to_run[0]: report}
    declarations = []
    for code, child in products.items():
        currency = "not declared"
        if child.points is not None and "Currency" in child.points.frame.columns:
            values = child.points.frame["Currency"].cast(pl.String).unique().to_list()
            currency = ", ".join(sorted(str(v) for v in values))
        scenarios = child.scenarios.ids if child.scenarios is not None else ()
        model = child.measurement.measurement_model if child.measurement is not None else None
        declarations.append(
            declare(
                Declaration(
                    f"{framework} {model}" if model else framework,
                    (code,),
                    tuple(group_keys),
                    currency,
                    child.config.valuation_date,
                    tuple(scenarios),
                ),
                (code,),
            )
        )
    return tuple(declarations)


def curves(
    report: "CheckReport",
    settings: "MeasurementSettings",
    grid: Mapping[str, Array],
    lo: int,
    hi: int,
) -> tuple[Array, Array]:
    """Current and locked-in monthly rates for policies `lo:hi` of `report`.

    The current curve is the product's projected rate where it supplies one, the onerous
    rate grid, or a named curve. Variable-fee measurement locks nothing: its locked rates are
    the current ones. General measurement reads each policy's cohort curve from the valuation
    date.
    """
    if "fcf_rate" in grid:
        current = grid["fcf_rate"]
    elif settings.current_curve == "onerous":
        current = grid["onerous_rate"]
    else:
        current = discount_curve(report, settings.current_curve)
    if settings.measurement_model == "VFA":
        return current, np.broadcast_to(current, grid["premiums"].shape)
    cohorts = settings.groups["cohort"][lo:hi].to_list()
    locked = settings.locked_rates(
        cohorts, report.config.valuation_date, report.config.projection_term * 12
    )
    return current, locked


def period_growth(
    settings: "MeasurementSettings",
    current_report: "CheckReport",
    cohorts: list[str],
    first: date,
    months: int,
) -> Array:
    """Accumulation over `months` from `first`: locked cohort curves, or the current curve
    for variable-fee measurement."""
    if settings.measurement_model == "VFA":
        rates = discount_curve(current_report, settings.current_curve)
        return np.full(len(cohorts), np.prod(1 + rates[1 : months + 1]) - 1)
    growth: Array = np.prod(1 + settings.locked_rates(cohorts, first, months), axis=1) - 1
    return growth


@dataclass(frozen=True)
class Snapshot:
    """One dated assumption snapshot of a run: its case name, checked report and the run
    parameters its projection reads."""

    name: str
    report: "CheckReport"
    parameters: Mapping[str, Any]

    @property
    def as_of(self) -> date:
        return self.report.config.valuation_date


def _update_frame(digest: "hashlib._Hash", frame: pl.DataFrame) -> None:
    digest.update(repr(frame.schema).encode())
    digest.update(frame.hash_rows(seed=0).to_numpy().tobytes())


def snapshot_fingerprint(snapshot: Snapshot, *extra: object) -> str:
    """Identity of everything a measurement of the snapshot reads.

    Covers the dates and settings, every input's content fingerprint, the prepared policy
    data, the assumption parameters, the scenario variables, the measurement settings
    (groups and curves) and the run parameters. `extra` adds the caller's output request.
    Equal fingerprints within one process mean equal inputs to the projection.
    """
    report = snapshot.report
    digest = hashlib.sha256()
    config = report.config.model_dump(mode="json", exclude={"output_path", "cases"})
    digest.update(repr(sorted(config.items(), key=lambda item: item[0])).encode())
    digest.update(repr(sorted(report.inputs.fingerprints.items())).encode())
    if report.points is not None:
        _update_frame(digest, report.points.frame)
    for basis in sorted(report.contexts):
        params = report.contexts[basis].params
        digest.update(basis.encode())
        digest.update(repr(sorted((k, float(v)) for k, v in params.items())).encode())
    if report.scenarios is not None:
        digest.update(repr(report.scenarios.ids).encode())
        for name in sorted(report.scenarios.variables):
            digest.update(name.encode())
            digest.update(np.ascontiguousarray(report.scenarios.variables[name]).tobytes())
    measurement = report.measurement
    if measurement is not None:
        digest.update(
            repr(
                (
                    measurement.reporting_months,
                    measurement.current_curve,
                    measurement.ra_method,
                    measurement.ra_ratio,
                    measurement.ri_ratio,
                    measurement.measurement_model,
                    measurement.stress_set,
                    sorted((c, sorted(v.items())) for c, v in measurement.curves.items()),
                )
            ).encode()
        )
        _update_frame(digest, measurement.groups)
    for key in sorted(snapshot.parameters):
        digest.update(key.encode())
        digest.update(np.ascontiguousarray(snapshot.parameters[key], dtype=np.float64).tobytes())
    digest.update(repr(extra).encode())
    return digest.hexdigest()


def group_sum(
    frame: pl.DataFrame,
    keys: Sequence[str],
    columns: Sequence[str],
    *,
    count: str | None = None,
) -> pl.DataFrame:
    """Sum `columns` by `keys` over a whole one-row-per-policy result, in first-seen key
    order, independent of physical batches; `count` adds the number of rows per group.

    The values of a group are added one after another in row order. Polars adds a long column on
    several threads, and then two equal runs can differ in the last digit."""
    rows = frame.select(keys).with_row_index("_row")
    groups = rows.group_by(list(keys), maintain_order=True).agg("_row")
    sizes = groups["_row"].list.len()
    group = np.empty(frame.height, dtype=np.int64)
    group[groups["_row"].explode().to_numpy()] = np.repeat(np.arange(groups.height), sizes)
    totals = [
        pl.Series(name, np.bincount(group, frame[name].fill_null(0).to_numpy(), groups.height))
        for name in columns
    ]
    if count is not None:
        totals.append(sizes.alias(count))
    return groups.drop("_row").with_columns(totals)


def movement_residuals(
    values: Mapping[str, Array],
    balances: Sequence[str],
    steps: Sequence[str] = MOVEMENT_STEPS,
) -> dict[str, Array]:
    """Opening plus every movement minus closing, by balance (zero when it reconciles).

    `values` holds `<balance>_<step>` arrays; the first step is the opening balance and the
    last the closing balance, and the steps between are movements in their fixed order.
    """
    result = {}
    for balance in balances:
        walked = np.asarray(values[f"{balance}_{steps[0]}"], dtype=np.float64)
        for step in steps[1:-1]:
            walked = walked + values[f"{balance}_{step}"]
        result[balance] = walked - values[f"{balance}_{steps[-1]}"]
    return result


def risk_capital(
    stresses: Sequence["Stress"],
    cases: Sequence["Case"],
    grid: Mapping[str, Array],
    liability: Array,
    covered: Array,
    stressed: Mapping[str, Array],
    *,
    lapse: bool = True,
) -> dict[str, Array]:
    """Per-policy, per-month capital by risk.

    Immediate stresses (mass lapse, catastrophe) value the benefit strain over the base
    liability per policy; revaluation stresses compare the stressed liability per policy
    (`stressed[case.name]`) with the base one. Each is scaled by the covered lives. A risk stressed
    more than once keeps the larger requirement. With `lapse`, the lapse risks also combine
    into one `lapse` requirement, the largest of them.
    """
    capital: dict[str, Array] = {}
    for stress, case in zip(stresses, cases, strict=True):
        if stress.method == "mass_lapse":
            assert stress.factor is not None
            values = immediate(
                grid.get("sv", np.zeros_like(liability)), liability, covered, stress.factor
            )
        elif stress.method == "catastrophe":
            assert stress.factor is not None
            values = immediate(
                grid["sum_assured"] - grid["reins_sum_assured"], liability, covered, stress.factor
            )
            if "policy_month" in grid:
                # Nobody is insured yet, as in the best estimate, until the start is at hand.
                values = np.where(grid["policy_month"] >= 0, values, 0.0)
        else:
            values = revaluation(liability, stressed[case.name], covered)
        capital[stress.risk] = (
            np.maximum(capital[stress.risk], values) if stress.risk in capital else values
        )
    lapse_risks = [risk for risk in capital if risk.casefold() in LAPSE] if lapse else []
    if lapse_risks:
        capital["lapse"] = np.maximum.reduce([capital[risk] for risk in lapse_risks])
    return capital
