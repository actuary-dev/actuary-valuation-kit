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
from avk.products.registry import ProductFactory, made_from
from avk.runs.cases import Case, Shock, case_parameters
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.compile import product_kernel, read_columns
from avk.runs.config import RunConfig
from avk.runs.context import RunContext, RunResult
from avk.runs.estimates import record_workload
from avk.runs.registry import RunType
from avk.runs.scope import book_currency
from avk.runs.solvency_ii_assets import Asset, held, read_assets
from avk.runs.solvency_ii_capital import EQUITY_TYPE_1, MCR_FLOOR_EUR, symmetric_adjustment
from avk.runs.solvency_ii_cashflows import (
    CASHFLOWS,
    default_adjustment,
    on_curve,
    present_values,
)
from avk.runs.solvency_ii_curve import (
    TWO_SMOOTHING_POINTS,
    Curve,
    discount_factors,
    run_curve,
    yearly_forwards,
)
from avk.runs.solvency_ii_files import read_curve
from avk.runs.solvency_ii_formulas import ADDED, with_added_deaths
from avk.runs.solvency_ii_life import (
    MASS_LAPSE,
    MASS_LAPSE_GROUP,
    RunOff,
    life_capital,
    run_off,
)
from avk.runs.solvency_ii_requirement import (
    LINKED,
    MARKET,
    PARTICIPATING,
    Market,
    minimum,
    requirement,
    shared_margin,
)
from avk.runs.solvency_ii_risk_margin import margin_table, read_capital
from avk.runs.solvency_ii_settings import (
    CapitalSettings,
    RuleVersion,
    SolvencySettings,
    VolatilityAdjustment,
)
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
    "Remark",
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
NOT_COVERED = (
    "Solvency II: the capital leaves out property, currency and concentration risk, and health and "
    "non-life business."
)
RIDERS = (
    "Solvency II: the capital of the riders is calculated with the life risks. The health module, "
    "which covers accident, illness and disability, is not calculated."
)
NO_ASSETS = (
    "Solvency II: no Assets are given, so falls in the value of assets and defaults of banks are "
    "not counted."
)
NO_PAST = (
    "Solvency II: no Past_Years are given, so operational risk uses the premiums and expenses "
    "projected for the next 12 months."
)
NO_SYMMETRIC = "Solvency II: no Symmetric_Adjustment is given, so it is taken as 0."
PRESCRIBED_RATE = (
    "Solvency II: the flat mortality rate of CREDIT_LIFE is prescribed, so the mortality, "
    "longevity and catastrophe changes do not move it."
)
ONE_PATH = (
    "Solvency II: the best estimate uses one path, so the time value of options and guarantees "
    "is not included."
)
NO_MARGIN = (
    "Solvency II: neither Capital nor Risk_Margin_Capital is given, so no risk margin is added and "
    "the best estimate is not the whole of the technical provisions."
)
NO_DEFAULT = (
    "Solvency II: Reinsurer_Default_Probability is 0, so the recoverables are not reduced for the "
    "reinsurer's default, and its default needs no capital."
)
NO_PROBABILITY = (
    "Solvency_II.Reinsurer_Default_Probability is missing, and the basis of {} reinsures part of "
    "the cover. Give the probability that the reinsurer defaults within a year, or 0 for no "
    "adjustment"
)
CEDED_SHARE = "Reinsurance Retention Limit proportion"
# What a figure of these products leaves out or counts elsewhere, written beside it.
TIME_VALUE = "without the time value of options and guarantees"
AS_LIFE = "health cover, counted with the life risks"
REMARKS = {
    "UNIT_LINKED": TIME_VALUE,
    "UNIVERSAL_LIFE": TIME_VALUE,
    "PARTICIPATING": TIME_VALUE,
    "ACCIDENTAL_DEATH_RIDER": AS_LIFE,
    "CRITICAL_ILLNESS_RIDER": AS_LIFE,
    "DISABILITY_RIDER": AS_LIFE,
}


@dataclass(frozen=True)
class Basis:
    """What one run file asks for: its settings, rule version and curves."""

    settings: SolvencySettings
    version: RuleVersion
    curve: Curve
    capital: Array | None  # at the end of years 0, 1, 2, ..., for the risk margin
    assets: tuple[Asset, ...]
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
        currency=settings.currency,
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
    if isinstance(settings.volatility_adjustment, VolatilityAdjustment):
        points = TWO_SMOOTHING_POINTS.get(settings.currency)
        if version == "from_2027" and points is not None:
            notes.append(
                f"Solvency II: for {settings.currency}, EIOPA's parameter file of November 2026 "
                f"states a first smoothing point of {points[0]} years, and its curve of that month "
                f"was built with {points[1]}. The adjusted curve of this run depends on the point "
                "given. Check it for the curve's own date."
            )
    capital = None
    assets: tuple[Asset, ...] = ()
    if settings.risk_margin_capital is None:
        if settings.capital is None:
            notes.append(NO_MARGIN)
    else:
        file = (folder / settings.risk_margin_capital).resolve()
        capital = read_capital(file, len(curve.basic))
    if settings.capital is not None:
        annuities = [code for code in config.products_to_run if made_from(code) in ANNUITIES]
        _named(settings.capital.revision, "Annuities_Open_To_Revision", annuities)
        _named(settings.capital.group_business, "Group_Business", config.products_to_run)
        if settings.capital.assets is not None:
            file = (folder / settings.capital.assets).resolve()
            assets = read_assets(file, config.valuation_date, len(curve.basic))
        notes += _capital_notes(config, settings, settings.capital, version, assets)
    return Basis(settings, version, curve, capital, assets, tuple(notes))


def _capital_notes(
    config: RunConfig,
    settings: SolvencySettings,
    asked: CapitalSettings,
    version: RuleVersion,
    assets: Sequence[Asset],
) -> list[str]:
    """What the capital of this run rests on, after the checks of its settings."""
    products = {made_from(code) for code in config.products_to_run}
    if asked.bonus_cut and PARTICIPATING not in products:
        raise ConfigError(f"Solvency_II.Capital.Bonus_Cut needs {PARTICIPATING} in the run")
    try:
        symmetric_adjustment(asked.symmetric_adjustment or 0.0, version)
    except ValueError as exc:
        raise ConfigError(f"Solvency_II.Capital.{exc}") from exc
    floor = asked.mcr_floor
    if settings.currency == "EUR" and floor is not None and floor < MCR_FLOOR_EUR:
        raise ConfigError(
            f"Solvency_II.Capital.Minimum_Capital_Floor is at least {MCR_FLOOR_EUR:,.0f} euro for "
            "a life insurer (Directive 2009/138/EC, article 129(1)(d))"
        )
    shares = held(assets, "equity_type_1") + held(assets, "equity_type_2")
    notes = {
        NOT_COVERED: True,
        PRESCRIBED_RATE: "CREDIT_LIFE" in products,
        RIDERS: any(REMARKS.get(code) == AS_LIFE for code in products),
        NO_ASSETS: not assets,
        NO_PAST: asked.past is None,
        NO_SYMMETRIC: asked.symmetric_adjustment is None and (shares > 0 or LINKED in products),
        f"Solvency II: no Minimum_Capital_Floor in {settings.currency} is given, so the Minimum "
        "Capital Requirement has no absolute floor.": floor is None and settings.currency != "EUR",
    }
    return [note for note, applies in notes.items() if applies]


def _named(products: Sequence[str], field: str, allowed: Sequence[str]) -> None:
    for product in products:
        if product not in allowed:
            raise ConfigError(
                f"Solvency_II.Capital.{field}: {product} is not one of the products of this run "
                f"that it can name ({', '.join(allowed) or 'none'})"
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
        _stated_default(code, child, found.settings)
        for finding in child.findings:
            if finding.code == "horizon.truncated":
                raise ConfigError(f"{finding.message}. {NAME} needs every cashflow")
    report.config = config
    return report, found


def _stated_default(code: str, child: CheckReport, settings: SolvencySettings) -> None:
    """A treaty needs the reinsurer's probability of default: leaving it out is never silent."""
    if CASHFLOWS[run_factory(child.config).made_from].ceded is None:
        return
    reinsured = any(context.params.get(CEDED_SHARE, 0.0) > 0 for context in child.contexts.values())
    if reinsured and settings.reinsurer_default_probability is None:
        raise ConfigError(NO_PROBABILITY.format(code))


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
            ADDED: np.zeros(ctx.config.projection_term * 12),
            **case_parameters(
                None, ctx.config.projection_term * 12, dynamic_lapse=ctx.config.dynamic_lapse
            ),
        }
        kernels: dict[str, Kernel] = {}
        provisions: dict[str, Provision] = {}
        policies: list[pl.DataFrame] = []
        parts: dict[str, RunOff] = {}  # for today's requirement
        margins: dict[str, RunOff] = {}  # for the risk margin
        changes: dict[str, dict[str, float]] = {}
        asked = found.settings.capital
        for code, child in _products(report).items():
            factory = run_factory(child.config)
            kernels[code] = _kernel(factory, child.config.device, capital=asked is not None)
            provisions[code], frame = _provision(child, factory, kernels[code], parameters, found)
            policies.append(frame)
            if provisions[code].duration and found.settings.reinsurer_default_probability is None:
                raise ConfigError(NO_PROBABILITY.format(code))  # a treaty of the user's own product
            if asked is not None:
                parts[code], margins[code] = _run_offs(
                    child, factory, kernels[code], parameters, found, asked
                )
                changes[code] = _market_changes(
                    child, factory, kernels[code], parameters, found, asked
                )
        # In one order, so that the order in the run file never decides between two equal losses.
        parts, margins = dict(sorted(parts.items())), dict(sorted(margins.items()))
        changes = dict(sorted(changes.items()))
        notes = [*report.notes, *found.notes]
        reinsured = any(provision.duration for provision in provisions.values())
        if reinsured and not found.settings.reinsurer_default_probability:
            notes.append(NO_DEFAULT)
        tables = {"solvency_ii_curve": _curve_table(ctx.config, found.curve)}
        margin, shares = None, dict[str, float]()
        capital = found.capital
        if capital is None and asked is not None:
            capital, shares = shared_margin(
                margins,
                asked,
                found.version,
                found.settings.reinsurer_default_probability,
                found.curve.basic,
            )
        if capital is not None:
            years = margin_table(capital, found.curve.basic, found.version)
            margin = float(years["Cost_of_Capital"].sum())
            tables["solvency_ii_risk_margin"] = years
        tables["solvency_ii_technical_provisions"] = _provision_table(
            ctx.config, found, provisions, margin, shares
        )
        if asked is not None:
            tables["solvency_ii_capital"] = _capital_table(
                ctx.config, found, asked, provisions, parts, changes
            )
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
    if capital:
        definition = with_added_deaths(definition, factory.made_from)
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


def _run_offs(
    child: CheckReport,
    factory: ProductFactory,
    kernel: Kernel,
    parameters: Mapping[str, float | Array],
    found: Basis,
    asked: CapitalSettings,
) -> tuple[RunOff, RunOff]:
    """One product today on the best-estimate curve, and year by year on the basic curve. The
    risk margin has no volatility adjustment, and needs no run-off if its capital is supplied."""
    code = child.config.products_to_run[0]

    def on(spots: Array, years: int) -> RunOff:
        return run_off(
            child,
            factory,
            kernel,
            spots,
            parameters,
            years=years,
            mass_lapse=MASS_LAPSE_GROUP if code in asked.group_business else MASS_LAPSE,
            revision=code in asked.revision,
        )

    years = child.config.projection_term if found.capital is None else 1
    if found.curve.adjusted is None:
        whole = on(found.curve.basic, years)
        return whole.today(), whole
    today = on(found.curve.best_estimate, 1)
    return today, today if found.capital is not None else on(found.curve.basic, years)


def _market_changes(
    child: CheckReport,
    factory: ProductFactory,
    kernel: Kernel,
    parameters: Mapping[str, float | Array],
    found: Basis,
    asked: CapitalSettings,
) -> dict[str, float]:
    """The rise in one product's net best estimate under each market change (DR 165 to 169)."""
    curve = found.curve
    assert curve.up is not None and curve.down is not None

    def net(spots: Array, case: Case | None = None) -> float:
        months = child.config.projection_term * 12
        moved = case_parameters(case, months, dynamic_lapse=child.config.dynamic_lapse)
        values = _policy_values(child, factory, kernel, {**parameters, **moved}, spots)
        return _policy_sum(values["gross"]) - _policy_sum(values["recoverable"])

    base = net(curve.best_estimate)
    up, down = (net(curve.scenario(rates)) - base for rates in (curve.up, curve.down))
    changes = dict(zip(MARKET, (up, down, 0.0), strict=True))
    if factory.made_from == LINKED:
        fall = EQUITY_TYPE_1 + (asked.symmetric_adjustment or 0.0)
        case = Case("equity", {"equity": Shock(fall, 1.0)})
        changes["equity_type_1"] = net(curve.best_estimate, case) - base
    return changes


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
    config: RunConfig,
    found: Basis,
    provisions: Mapping[str, Provision],
    margin: float | None,
    shares: Mapping[str, float],
) -> pl.DataFrame:
    """One amount per product and item. Capital that the user supplies for the whole run gives one
    margin, in `All`, without `shares`."""
    total = Provision()
    for provision in provisions.values():
        total.add(provision)

    def items(provision: Provision, margin: float | None) -> dict[str, float]:
        if margin is None:
            return provision.items()
        return {
            **provision.items(),
            "risk_margin": margin,
            "technical_provisions": provision.gross + margin,
            "net_technical_provisions": provision.net + margin,
        }

    parts = {code: items(part, shares.get(code)) for code, part in provisions.items()}
    table = _items(config, found, {**parts, ALL: items(total, margin)})
    policies = {**{code: item.policies for code, item in provisions.items()}, ALL: total.policies}
    return table.insert_column(
        table.columns.index("Item"),
        table["Product"].replace_strict(policies, return_dtype=pl.Int64).alias("Policies"),
    )


def _items(
    config: RunConfig, found: Basis, items: Mapping[str, Mapping[str, float]]
) -> pl.DataFrame:
    """One amount for each product and item, with what it leaves out."""
    remarks = {code: REMARKS.get(made_from(code), "") for code in items}
    named = {
        text: [c for c, own in remarks.items() if own == text] for text in (TIME_VALUE, AS_LIFE)
    }
    remarks[ALL] = "; ".join(
        f"{', '.join(codes)}: {text}" for text, codes in named.items() if codes
    )
    rows: list[dict[str, Any]] = [
        {
            "Rule_Version": found.version,
            "Currency": found.settings.currency,
            "As_Of": config.valuation_date.isoformat(),
            "Product": code,
            "Item": item,
            "Amount": amount,
            "Remark": remarks[code],
        }
        for code, amounts in items.items()
        for item, amount in amounts.items()
    ]
    return pl.DataFrame(rows)


def _capital_table(
    config: RunConfig,
    found: Basis,
    asked: CapitalSettings,
    provisions: Mapping[str, Provision],
    parts: Mapping[str, RunOff],
    changes: Mapping[str, Mapping[str, float]],
) -> pl.DataFrame:
    """The risks of each product's liabilities alone, and the requirements of all of them as one
    insurer with its assets: the products do not add up."""
    items = {
        code: {
            **{name: float(amount[0]) for name, amount in life_capital(part.net).items()},
            **{name: max(loss, 0.0) for name, loss in changes[code].items()},
        }
        for code, part in parts.items()
    }
    whole = {
        name: float(amount[0])
        for name, amount in requirement(
            parts,
            asked,
            found.version,
            found.settings.reinsurer_default_probability,
            curve=found.curve,
            today=Market(changes, found.assets),
        ).items()
    }
    net = {code: provision.net for code, provision in provisions.items()}
    required = whole.pop("requirement")
    whole["solvency_capital_requirement"] = required
    whole |= minimum(parts, net, asked, found.settings.currency, required)
    return _items(config, found, {**items, ALL: whole})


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
