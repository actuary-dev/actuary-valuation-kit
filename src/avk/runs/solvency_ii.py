"""The Solvency II run: the best estimate and the capital of any built-in product.

docs/solvency-ii.md is the method, with the article behind each step. AVK is not an approved
regulatory tool.
"""

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np
import polars as pl

from avk.model.emit.common import BLOCK
from avk.model.kernel import Kernel
from avk.model.measures.stress import Array
from avk.outputs.names import with_column_names
from avk.outputs.sinks import CsvSink
from avk.products.registry import ProductFactory
from avk.runs.cases import case_parameters
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.compile import product_kernel, read_columns
from avk.runs.config import RunConfig
from avk.runs.context import RunContext, RunResult
from avk.runs.estimates import record_workload
from avk.runs.registry import RunType
from avk.runs.scope import book_currency
from avk.runs.solvency_ii_cashflows import (
    CASHFLOWS,
    default_adjustment,
    on_curve,
    present_values,
)
from avk.runs.solvency_ii_curve import Curve, discount_factors, run_curve, yearly_forwards
from avk.runs.solvency_ii_files import read_curve
from avk.runs.solvency_ii_life import (
    LOSSES,
    MASS_LAPSE,
    MASS_LAPSE_GROUP,
    Losses,
    life_capital,
    life_losses,
)
from avk.runs.solvency_ii_risk_margin import margin_table, read_capital
from avk.runs.solvency_ii_settings import RuleVersion, SolvencySettings
from avk.runs.stages import clocked, stage
from avk.runs.stress_capital import _blocks_per_call, _grids, _lower_batch
from avk.runs.valuation import kernel_label
from avk.runtime.errors import ConfigError, OutputError

NAME = "SolvencyII"
ALL = "All"
ANNUITIES = ("IMMEDIATE_ANNUITY", "DEFERRED_ANNUITY")
# The result columns, for the capability list.
OUTPUTS = (
    "aggregate",
    "seriatim",
    "Rule_Version",
    "Currency",
    "As_Of",
    "Product",
    "POLICIES",
    "Item",
    "AMOUNT",
    "Policy_Number",
    "GROSS_BEST_ESTIMATE",
    "RECOVERABLES_BEFORE_DEFAULT",
    "Projection_Year",
    "CAPITAL",
    "TIME_FACTOR",
    "DISCOUNT_FACTOR",
    "COST_OF_CAPITAL",
)
NOT_APPROVED = "Solvency II: AVK is not an approved regulatory tool. See docs/solvency-ii.md."
LIFE_ONLY = (
    "Solvency II: the capital covers the life underwriting risks alone. It is not a Solvency "
    "Capital Requirement."
)
PRESCRIBED_RATE = (
    "Solvency II: the flat mortality rate of CREDIT_LIFE is prescribed, so the mortality, "
    "longevity and catastrophe changes do not move it."
)
ONE_PATH = (
    "Solvency II: the best estimate uses one path, so the time value of options and guarantees "
    "is not included."
)
NO_MARGIN = (
    "Solvency II: no Risk_Margin_Capital is given, so no risk margin is added and the best "
    "estimate is not the whole of the technical provisions."
)
NO_PROBABILITY = (
    "Solvency II: no Reinsurer_Default_Probability is given, so the recoverables are not reduced "
    "for the reinsurer's default."
)


@dataclass(frozen=True)
class Basis:
    """What one run file asks for: its settings, rule version and curves."""

    settings: SolvencySettings
    version: RuleVersion
    curve: Curve
    capital: Array | None  # at the end of years 0, 1, 2, ..., for the risk margin
    notes: tuple[str, ...]


@dataclass
class Provision:
    """One product's amounts at the valuation date."""

    policies: int = 0
    gross: float = 0.0
    recoverable: float = 0.0  # before the reinsurer's default
    duration: float = 0.0
    adjustment: float = 0.0
    effect: float = 0.0  # of the volatility adjustment, on the net best estimate

    @property
    def net(self) -> float:
        return self.gross - self.recoverable + self.adjustment

    def items(self) -> dict[str, float]:
        return {
            "gross_best_estimate": self.gross,
            "recoverables_before_default": self.recoverable,
            "default_adjustment": -self.adjustment,
            "reinsurance_recoverables": self.recoverable - self.adjustment,
            "net_best_estimate": self.net,
            "effect_of_volatility_adjustment": self.effect,
        }

    def add(self, other: "Provision") -> None:
        for name, value in vars(other).items():
            setattr(self, name, getattr(self, name) + value)


def basis(config: RunConfig, root: Path) -> Basis:
    """The curve file read and the run's own curves built, before any projection."""
    settings = config.solvency_ii
    assert settings is not None  # `RunConfig` requires the block
    folder = config._path.parent if config._path else root
    published = read_curve(
        (folder / settings.curve.path).resolve(),
        settings.curve.column,
        phasing_in=settings.curve.phasing_in,
    )
    version = settings.version(config.valuation_date)
    curve = run_curve(published, settings, version)
    if len(curve.basic) < config.projection_term:
        raise ConfigError(
            f"The curve {curve.name} has {len(curve.basic)} years and the projection needs "
            f"{config.projection_term}. Supply more maturities or shorten Projection_Term"
        )
    notes = [NOT_APPROVED, ONE_PATH]
    if published.as_of is not None and published.as_of != config.valuation_date:
        notes.append(
            f"Solvency II: the curve is of {published.as_of.isoformat()} and the valuation date is "
            f"{config.valuation_date.isoformat()}."
        )
    capital = None
    if settings.risk_margin_capital is None:
        notes.append(NO_MARGIN)
    else:
        file = (folder / settings.risk_margin_capital).resolve()
        capital = read_capital(file, len(curve.basic))
    if settings.capital is not None:
        _named(settings.capital.revision, "Annuities_Open_To_Revision", ANNUITIES)
        _named(settings.capital.group_business, "Group_Business", config.products_to_run)
        notes.append(LIFE_ONLY)
        if "CREDIT_LIFE" in config.products_to_run:
            notes.append(PRESCRIBED_RATE)
    return Basis(settings, version, curve, capital, tuple(notes))


def _named(products: Sequence[str], field: str, allowed: Sequence[str]) -> None:
    for product in products:
        if product not in allowed:
            raise ConfigError(
                f"Solvency_II.Capital.{field}: {product} is not one of {', '.join(allowed)}"
            )


def check_inputs(
    config: RunConfig, root: Path, dump_inputs: str | Path | None = None
) -> tuple[CheckReport, Basis]:
    """The checks of a valuation of the same policies, then those of this run."""
    from avk.runs.capabilities import require_support

    require_support(config)
    found = basis(config, root)
    currency = found.settings.currency
    if config.currency not in (None, currency):
        raise ConfigError(
            f"Currency {config.currency} conflicts with Solvency_II.Currency {currency}"
        )
    plain = config.model_copy(
        update={"run_type": "Valuation", "solvency_ii": None, "currency": currency}
    )
    report = check(plain, root=root, dump_inputs=dump_inputs)
    for code, child in _products(report).items():
        assert child.scenarios is not None
        if len(child.scenarios.ids) > 1:
            raise ConfigError(f"{code}: {NAME} requires a single scenario path")
        book_currency(child)
    report.config = config
    return report, found


def _products(report: CheckReport) -> dict[str, CheckReport]:
    return report.products or {report.config.products_to_run[0]: report}


class SolvencyII(RunType):
    name = NAME
    parameters = MappingProxyType({"mask_step0_reserve": 0.0})

    def execute(self, ctx: RunContext) -> RunResult:
        try:
            with clocked() as clock:
                result = self._execute(ctx)
            return replace(result, timings={**result.timings, **clock.timings()})
        except OSError as exc:
            raise OutputError(f"Cannot write the Solvency II results: {exc}") from exc

    def _execute(self, ctx: RunContext) -> RunResult:
        begun = time.perf_counter()
        with stage("validation"):
            report, found = check_inputs(ctx.config, ctx.root, ctx.diagnostics)
        record_workload(report)
        parameters = {
            **self.parameters,
            **case_parameters(
                None, ctx.config.projection_term * 12, dynamic_lapse=ctx.config.dynamic_lapse
            ),
        }
        kernels: dict[str, Kernel] = {}
        provisions: dict[str, Provision] = {}
        policies: list[pl.DataFrame] = []
        losses: dict[str, Losses] = {}
        asked = found.settings.capital
        ceded = False
        for code, child in _products(report).items():
            factory = run_factory(child.config)
            kernels[code] = _kernel(factory, child.config.device, capital=asked is not None)
            ceded = ceded or CASHFLOWS[factory.made_from].ceded is not None
            provisions[code], frame = _provision(child, factory, kernels[code], parameters, found)
            policies.append(frame)
            if asked is not None:
                losses[code] = life_losses(
                    child,
                    factory,
                    kernels[code],
                    found.curve.best_estimate,
                    parameters,
                    years=1,
                    mass_lapse=MASS_LAPSE_GROUP if code in asked.group_business else MASS_LAPSE,
                    revision=code in asked.revision,
                )
        notes = [*report.notes, *found.notes]
        if ceded and found.settings.reinsurer_default_probability is None:
            notes.append(NO_PROBABILITY)
        tables = {"solvency_ii_curve": _curve_table(ctx.config, found.curve)}
        margin = None
        if found.capital is not None:
            years = margin_table(found.capital, found.curve.basic, found.version)
            margin = float(years["Cost_of_Capital"].sum())
            tables["solvency_ii_risk_margin"] = years
        tables["solvency_ii_technical_provisions"] = _provision_table(
            ctx.config, found, provisions, margin
        )
        if losses:
            tables["solvency_ii_capital"] = _capital_table(ctx.config, found, losses)
        if ctx.config.output_seriatim_cf_flag:
            tables["solvency_ii_policies"] = pl.concat(policies)
        with stage("writing"):
            sink = CsvSink(ctx.output)
            files = tuple(
                sink.write_table(stem, with_column_names(frame)) for stem, frame in tables.items()
            )
        return RunResult(
            self.name,
            files,
            {code: kernel.identity for code, kernel in kernels.items()},
            {"total": time.perf_counter() - begun},
            tuple(notes),
            ctx.diagnostics,
            cache_hits={code: kernel.cache_hit for code, kernel in kernels.items()},
        )


def _kernel(factory: ProductFactory, device: str, *, capital: bool = False) -> Kernel:
    """The product's kernel restricted to its cashflows; its columns keep their numbers."""
    definition = factory.definition()
    wanted = CASHFLOWS[factory.made_from].columns(capital=capital)
    return product_kernel(definition, device=device, outputs=read_columns(definition, wanted))


def _provision(
    child: CheckReport,
    factory: ProductFactory,
    kernel: Kernel,
    parameters: Mapping[str, float | Array],
    found: Basis,
) -> tuple[Provision, pl.DataFrame]:
    """One product's best estimate, and each policy's part of it."""
    assert child.points is not None
    total = Provision(policies=child.points.frame.height)
    values = _policy_values(child, factory, kernel, parameters, found.curve.best_estimate)
    total.gross, total.recoverable, total.duration = (
        _policy_sum(values[name]) for name in ("gross", "recoverable", "duration")
    )
    total.adjustment = default_adjustment(
        total.duration, found.settings.reinsurer_default_probability
    )
    if found.curve.adjusted is not None:
        plain = _policy_values(child, factory, kernel, parameters, found.curve.basic)
        total.effect = (total.gross - total.recoverable) - (
            _policy_sum(plain["gross"]) - _policy_sum(plain["recoverable"])
        )
    frame = pl.DataFrame(
        {
            "Policy_Number": child.points.frame["Policy_Number"],
            "Product": [child.config.products_to_run[0]] * total.policies,
            "gross_best_estimate": values["gross"],
            "recoverables_before_default": values["recoverable"],
        }
    )
    return total, frame


def _policy_values(
    child: CheckReport,
    factory: ProductFactory,
    kernel: Kernel,
    parameters: Mapping[str, float | Array],
    spots: Array,
) -> dict[str, Array]:
    """Each policy's present values at the valuation date on one curve."""
    assert child.points is not None
    report, rates = on_curve(child, spots)
    names = {
        name: kernel_label(kernel, *source)
        for name, source in CASHFLOWS[factory.made_from].sources().items()
    }
    policies = child.points.frame.height
    chunk = BLOCK * _blocks_per_call(len(names) + 3, len(rates))
    parts: dict[str, list[Array]] = {"gross": [], "recoverable": [], "duration": []}
    for lo in range(0, policies, chunk):
        hi = min(lo + chunk, policies)
        inputs = _lower_batch(report, kernel, parameters, lo, hi)
        grid = _grids(kernel, inputs, names, batch_size=child.config.batch_size)
        with stage("measurement"):
            value = present_values(factory, grid, rates)
        parts["gross"].append(value.gross[:, 0])
        parts["recoverable"].append(value.recoverable[:, 0])
        parts["duration"].append(value.duration)
    return {name: np.concatenate(arrays) for name, arrays in parts.items()}


def _policy_sum(values: Array) -> float:
    """The sum over policies in fixed blocks, so that batches and threads never change it."""
    return float(sum(float(values[lo : lo + BLOCK].sum()) for lo in range(0, len(values), BLOCK)))


def _provision_table(
    config: RunConfig, found: Basis, provisions: Mapping[str, Provision], margin: float | None
) -> pl.DataFrame:
    """One amount per product and item. Capital for the whole run gives one margin, in `All`."""
    total = Provision()
    for provision in provisions.values():
        total.add(provision)
    whole = total.items()
    if margin is not None:
        whole["risk_margin"] = margin
        whole["technical_provisions"] = total.gross + margin
        whole["net_technical_provisions"] = total.net + margin
    items = {code: provision.items() for code, provision in provisions.items()}
    table = _items(config, found, {**items, ALL: whole})
    policies = {**{code: item.policies for code, item in provisions.items()}, ALL: total.policies}
    return table.insert_column(
        table.columns.index("Item"),
        table["Product"].replace_strict(policies, return_dtype=pl.Int64).alias("Policies"),
    )


def _items(
    config: RunConfig, found: Basis, items: Mapping[str, Mapping[str, float]]
) -> pl.DataFrame:
    """One amount for each product and item."""
    rows: list[dict[str, Any]] = [
        {
            "Rule_Version": found.version,
            "Currency": found.settings.currency,
            "As_Of": config.valuation_date.isoformat(),
            "Product": code,
            "Item": item,
            "Amount": amount,
        }
        for code, amounts in items.items()
        for item, amount in amounts.items()
    ]
    return pl.DataFrame(rows)


def _capital_table(config: RunConfig, found: Basis, losses: Mapping[str, Losses]) -> pl.DataFrame:
    """Each product alone, and all of them as one insurer: the products do not add up."""
    whole = {name: _total([part.net[name] for part in losses.values()]) for name in LOSSES}
    parts = {**{code: part.net for code, part in losses.items()}, ALL: whole}
    return _items(
        config,
        found,
        {
            code: {name: float(amount[0]) for name, amount in life_capital(part).items()}
            for code, part in parts.items()
        },
    )


def _total(parts: Sequence[Array]) -> Array:
    result: Array = np.sum(parts, axis=0)
    return result


def _curve_table(config: RunConfig, curve: Curve) -> pl.DataFrame:
    """The rates the run used, one row for each year of the projection."""
    years = config.projection_term
    used = curve.best_estimate
    return pl.DataFrame(
        {
            "Curve": [curve.name] * years,
            "Maturity": np.arange(1, years + 1),
            "Basic_Rate": curve.basic[:years],
            "Volatility_Adjustment": [curve.adjustment] * years,
            "Best_Estimate_Rate": used[:years],
            "Forward_Rate": yearly_forwards(used)[:years],
            "Discount_Factor": discount_factors(used)[:years],
        }
    )
