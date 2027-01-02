"""The Solvency II run: the best estimate and the capital of any built-in product.

docs/solvency-ii.md is the method, with the article behind each step. AVK is not an approved
regulatory tool.
"""

import time
from calendar import monthrange
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from types import MappingProxyType

import numpy as np
import polars as pl

from avk.model.emit.common import BLOCK
from avk.model.kernel import Kernel
from avk.model.lang import Product
from avk.model.measures.stress import Array
from avk.outputs.names import SOLVENCY_BALANCE, SOLVENCY_MOVEMENT, with_column_names
from avk.outputs.sinks import CsvSink
from avk.products.participating.bindings import BONUS_RATES_TABLE
from avk.products.participating.validation import keyed_frame
from avk.products.registry import ProductFactory, made_from
from avk.runs.cases import Case, Shock, case_parameters
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.compile import product_kernel, read_columns
from avk.runs.config import RunConfig, load_run_config
from avk.runs.context import RunContext, RunResult
from avk.runs.estimates import record_workload
from avk.runs.registry import RunType
from avk.runs.scope import book_currency
from avk.runs.solvency_ii_assets import Asset, held, read_assets
from avk.runs.solvency_ii_balance import Liabilities, Steps, balance_sheet, movement
from avk.runs.solvency_ii_capital import EQUITY_TYPE_1, MCR_FLOOR_EUR, symmetric_adjustment
from avk.runs.solvency_ii_cashflows import (
    CASHFLOWS,
    default_adjustment,
    on_rates,
    present_values,
)
from avk.runs.solvency_ii_curve import (
    TWO_SMOOTHING_POINTS,
    Curve,
    monthly_forwards,
    run_curve,
)
from avk.runs.solvency_ii_files import read_curve
from avk.runs.solvency_ii_formulas import ADDED, with_added_deaths
from avk.runs.solvency_ii_health import ACCIDENT, health_capital
from avk.runs.solvency_ii_life import (
    MASS_LAPSE,
    MASS_LAPSE_GROUP,
    RunOff,
    life_capital,
    run_off,
)
from avk.runs.solvency_ii_paths import ON_PATHS, SOURCE, Paths, PathValues, factors, project_paths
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
from avk.runs.solvency_ii_tables import (
    ALL,
    AS_LIFE,
    REMARKS,
    Provision,
    curve_table,
    item_table,
    paths_table,
    provision_table,
)
from avk.runs.stages import clocked, stage
from avk.runs.stress_capital import _blocks_per_call, _grids, _lower_batch
from avk.runs.valuation import kernel_label
from avk.runtime.errors import ConfigError, InputError, OutputError

NAME = "SolvencyII"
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
    "PATHS",
    "MEAN",
    "STANDARD_ERROR",
    "solvency_ii_paths",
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
HEALTH = (
    "Solvency II: the capital leaves out property, currency and concentration risk, and non-life "
    "business. The health module leaves out medical expenses, accident concentration in one "
    "building and insured persons in a second country, and gives critical illness no catastrophe."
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
OWN_PATHS = (
    "Solvency II: the paths are the user's choice, and AVK supplies no market data. Check their "
    "volatility against market prices."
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


@dataclass(frozen=True)
class Basis:
    """What one run file asks for: its settings, rule version and curves."""

    settings: SolvencySettings
    version: RuleVersion
    curve: Curve
    capital: Array | None  # at the end of years 0, 1, 2, ..., for the risk margin
    assets: tuple[Asset, ...]
    notes: tuple[str, ...]
    paths: Paths | None = None


@dataclass(kw_only=True)
class Checked(CheckReport):
    opening: tuple[CheckReport, Basis]


OPENING = "Solvency_II.Balance_Sheet.Opening_Run"
BALANCE_NOT_COVERED = (
    "Solvency II: the balance sheet leaves out ancillary own funds, surplus funds, preference "
    "shares and share capital shown separately, holdings in banks, and ring-fenced funds. "
    "Expected profit in future premiums stays in the excess and is not shown separately."
)


@dataclass
class Measured:
    """One valuation date: what the tables and the balance sheet are made of."""

    config: RunConfig
    found: Basis
    children: Mapping[str, CheckReport]
    kernels: dict[str, Kernel] = field(default_factory=dict)
    provisions: dict[str, Provision] = field(default_factory=dict)
    own: dict[str, pl.DataFrame] = field(default_factory=dict)  # each policy's part of a step
    tables: dict[str, pl.DataFrame] = field(default_factory=dict)
    whole: dict[str, float] = field(default_factory=dict)  # the capital of all products together
    margin: float | None = None
    notes: list[str] = field(default_factory=list)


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
    notes = [NOT_APPROVED]
    paths = None
    if settings.guarantees is None:
        notes.append(ONE_PATH)
    else:
        products = {made_from(code) for code in config.products_to_run}
        shares = settings.guarantees.participating_shares
        if shares and PARTICIPATING not in products:
            raise ConfigError("Guarantees.Participating_Shares needs PARTICIPATING in the run")
        if not products & ON_PATHS:
            raise ConfigError(
                "Guarantees needs UNIVERSAL_LIFE, UNIT_LINKED, PARTICIPATING "
                "or a product made from one of them"
            )
        paths = factors(
            settings.guarantees,
            monthly_forwards(curve.best_estimate, config.projection_term * 12),
            folder,
        )
        if products & {LINKED, PARTICIPATING} and not paths.assets:
            product = PARTICIPATING if PARTICIPATING in products else LINKED
            raise ConfigError(
                f"{product} needs Guarantees.Assets and Correlations or a File with ret_* columns"
            )
        if PARTICIPATING in products and not shares:
            raise ConfigError(
                "For PARTICIPATING set Guarantees.Participating_Shares to a ret_* class"
            )
        if shares and shares not in paths.assets:
            raise ConfigError(
                f"Guarantees.Participating_Shares: give {shares} a volatility in Assets "
                "or a column in File"
            )
        notes.append(OWN_PATHS)
        count = settings.guarantees.paths_for_capital or settings.guarantees.paths
        notes.extend(paths.notes(count if settings.capital else 0))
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
        if settings.capital.health is not None:
            riders = [code for code in config.products_to_run if made_from(code) in ACCIDENT]
            _named(settings.capital.health.products, "Health.Products", riders)
        if settings.capital.assets is not None:
            file = (folder / settings.capital.assets).resolve()
            assets = read_assets(file, config.valuation_date, len(curve.basic))
        notes += _capital_notes(config, settings, settings.capital, version, assets)
    return Basis(settings, version, curve, capital, assets, tuple(notes), paths)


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
    health = asked.health.products if asked.health else ()
    shares = held(assets, "equity_type_1") + held(assets, "equity_type_2")
    notes = {
        NOT_COVERED: not health,
        PRESCRIBED_RATE: "CREDIT_LIFE" in products,
        RIDERS: any(
            REMARKS.get(made_from(code)) == AS_LIFE and code not in health
            for code in config.products_to_run
        ),
        HEALTH: bool(health),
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
        if found.paths and made_from(code) == PARTICIPATING:
            assert child.points is not None
            held = set(child.points.frame["Product Variant"])
            fixed = []
            for row in keyed_frame(child.tables[BONUS_RATES_TABLE]).iter_rows(named=True):
                variant = row["key"]
                if variant not in held:
                    continue
                if not row["dynamic_bonus"]:
                    fixed.append(variant)
                    continue
                rate, low, high = row["rate_mc"], row["rule_rate_floor"], row["rule_rate_cap"]
                if not low <= rate <= high:
                    raise ConfigError(
                        f"{code} variant {variant}: rate_mc {rate} must be between "
                        f"rule_rate_floor {low} and rule_rate_cap {high} for Guarantees"
                    )
            if fixed:
                report.notes.append(
                    f"{code}: dynamic_bonus = 0 for {', '.join(sorted(fixed))}. "
                    "These variants keep rate_mc. Only surrender values respond to fund returns."
                )
        if found.paths and made_from(code) == LINKED:
            if child.contexts["mc"].params[SOURCE] != 0:
                raise ConfigError(f"{code}: set {SOURCE} to 0 for Guarantees")
            assert child.points is not None
            frame = child.points.frame
            missing = sorted(
                {
                    "ret_" + name.split("_W_")[1]
                    for name in frame.columns
                    if name.startswith(("Fund_", "DPF_"))
                    and "_W_" in name
                    and (frame[name] != 0).any()
                }
                - found.paths.assets.keys()
            )
            if missing:
                report.notes.append(
                    f"{code}: no volatility for {', '.join(missing)}. "
                    "These assets earn the interest rate of each path."
                )
        book_currency(child)
        _stated_default(code, child, found.settings)
        for finding in child.findings:
            if finding.code == "horizon.truncated":
                raise ConfigError(f"{finding.message}. {NAME} needs every cashflow")
    report.config = config
    opening = opening_config(config, root)
    if opening is not None:
        months = months_between(opening.valuation_date, config.valuation_date)
        term = opening.projection_term * 12
        if months >= term:
            raise ConfigError(
                f"{OPENING} {opening._path}: Projection_Term is {term} months and the dates "
                f"are {months} months apart. Extend the opening projection past the later date"
            )
        available = 12 * len(found.curve.best_estimate)
        if available < term - months - 1:
            raise ConfigError(
                f"{OPENING} {opening._path}: Solvency_II.Curve.Path {found.settings.curve.path} "
                f"provides {available} months of forwards and joining the curves needs "
                f"{term - months - 1}. Supply more maturities in the later curve"
            )
        try:
            earlier = check_inputs(opening, Path(opening.root_folder or root).resolve())
        except (InputError, ConfigError) as exc:
            raise ConfigError(f"{OPENING} {opening._path}: {exc}") from exc
        report = Checked(**vars(report), opening=earlier)
    return report, found


def opening_config(config: RunConfig, root: Path) -> RunConfig | None:
    """The opening run's own settings, with any further movement switched off."""
    today = config.solvency_ii
    if today is None or today.balance is None or today.balance.opening_run is None:
        return None
    value = today.balance.opening_run
    folder = config._path.parent if config._path else root
    file = (folder / value).resolve()
    if not file.is_file():
        raise ConfigError(f"{OPENING} {value!r} is missing. Supply an existing run file")
    try:
        earlier = load_run_config(file)
    except (InputError, ConfigError) as exc:
        raise ConfigError(
            f"{OPENING} {value!r}: {exc}. Supply a valid SolvencyII run file"
        ) from exc
    asked = earlier.solvency_ii
    if asked is None:
        raise ConfigError(
            f"{OPENING} {value!r} has Run_Type {earlier.run_type}. Supply a SolvencyII run file"
        )
    if asked.balance is None or asked.capital is None:
        raise ConfigError(
            f"{OPENING} {value!r} has "
            f"Capital {'missing' if asked.capital is None else 'set'} and Balance_Sheet missing. "
            "Supply both blocks in the opening run"
        )
    if (asked.guarantees is None) != (today.guarantees is None):
        raise ConfigError(f"{OPENING}: supply Guarantees at both dates or leave it out at both")
    if asked.currency != today.currency:
        raise ConfigError(
            f"{OPENING} {value!r} has Currency {asked.currency}. "
            f"Supply an opening run in {today.currency}"
        )
    return earlier.model_copy(
        update={
            "solvency_ii": asked.model_copy(
                update={"balance": asked.balance.model_copy(update={"opening_run": None})}
            )
        }
    )


def months_between(earlier: date, later: date) -> int:
    """The same day of the month, or two month ends."""
    months = 12 * (later.year - earlier.year) + later.month - earlier.month
    month_ends = all(d.day == monthrange(d.year, d.month)[1] for d in (earlier, later))
    if months < 1 or (earlier.day != later.day and not month_ends):
        raise ConfigError(
            f"{OPENING}: Valuation_Date {earlier.isoformat()} and {later.isoformat()}. "
            "Supply an earlier date a whole number of months before the later one"
        )
    return months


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
        opening = report.opening if isinstance(report, Checked) else None
        now = _measure(report, found, self.parameters, keep_own=opening is not None)
        balance = found.settings.balance
        if balance is not None:
            sheet = _balance(now)
            now.tables[SOLVENCY_BALANCE] = _items(ctx.config, found, {ALL: sheet}, sheet=True)
            now.notes.append(BALANCE_NOT_COVERED)
            if opening is not None:
                before = _measure(*opening, self.parameters, keep_own=True, write_tables=False)
                now.tables[SOLVENCY_MOVEMENT] = _items(
                    ctx.config, found, _movement(before, now, sheet, self.parameters)
                )
                now.notes += [
                    f"At the earlier date: {note}" for note in before.notes if note not in now.notes
                ]
                now.kernels.update({f"Opening_Run/{code}": k for code, k in before.kernels.items()})
        with stage("writing"):
            sink = CsvSink(ctx.output)
            files = tuple(
                sink.write_table(stem, with_column_names(frame))
                for stem, frame in now.tables.items()
            )
        return RunResult(
            self.name,
            files,
            {code: kernel.identity for code, kernel in now.kernels.items()},
            {"total": time.perf_counter() - begun},
            tuple(now.notes),
            ctx.diagnostics,
            cache_hits={code: kernel.cache_hit for code, kernel in now.kernels.items()},
        )


def _run_parameters(
    config: RunConfig, fixed: Mapping[str, float | Array]
) -> dict[str, float | Array]:
    months = config.projection_term * 12
    unmoved = case_parameters(None, months, dynamic_lapse=config.dynamic_lapse)
    return {**fixed, ADDED: np.zeros(months), **unmoved}


def _measure(
    report: CheckReport,
    found: Basis,
    fixed: Mapping[str, float | Array],
    *,
    keep_own: bool = False,
    write_tables: bool = True,
) -> Measured:
    """Everything the run calculates for one valuation date."""
    config = report.config
    parameters = _run_parameters(config, fixed)
    result = Measured(config, found, _products(report))
    kernels, provisions = result.kernels, result.provisions
    policies = []
    rates = monthly_forwards(found.curve.best_estimate, config.projection_term * 12)
    plain = (
        monthly_forwards(found.curve.basic, len(rates))
        if found.curve.adjusted is not None
        else None
    )
    parts: dict[str, RunOff] = {}  # for today's requirement
    margins: dict[str, RunOff] = {}  # for the risk margin
    changes: dict[str, dict[str, float]] = {}
    asked = found.settings.capital
    samples: dict[str, PathValues] = {}
    settings = found.settings.guarantees
    children = result.children
    if settings is not None:  # in one order, so that the sums over products are always the same
        children = dict(sorted(children.items()))
    for code, child in children.items():
        factory = run_factory(child.config)
        kernel = kernels[code] = _kernel(factory, child.config.device, capital=asked is not None)
        values = _policy_values(
            child, factory, kernel, parameters, rates, keep_units=found.settings.balance is not None
        )
        assert child.points is not None
        numbers = child.points.frame["Policy_Number"]
        central = values
        sample = basic_sample = None
        if settings and factory.made_from in ON_PATHS:
            assert found.paths is not None
            count = (settings.paths_for_capital or settings.paths) if asked else 0
            share = MASS_LAPSE_GROUP if asked and code in asked.group_business else MASS_LAPSE
            sample = samples[code] = project_paths(
                child, factory, kernel, parameters, rates, found.paths, count, share
            )
            values = sample.means
            if plain is not None:
                basic_sample = project_paths(
                    child,
                    factory,
                    kernel,
                    parameters,
                    plain,
                    found.paths,
                    count if found.capital is None else 0,
                    share,
                )
        provision = provisions[code] = Provision(
            policies=len(numbers),
            gross=_policy_sum(values["gross"]),
            recoverable=_policy_sum(values["recoverable"]),
            duration=_policy_sum(values["duration"]),
            units=_policy_sum(central["units"]) if "units" in central else 0.0,
        )
        if sample is not None:
            provision.time_value = provision.gross - _policy_sum(central["gross"])
            provision.net_time_value = (
                provision.time_value - provision.recoverable + _policy_sum(central["recoverable"])
            )
        probability = found.settings.reinsurer_default_probability
        if provision.duration and probability is None:
            raise ConfigError(NO_PROBABILITY.format(code))
        provision.adjustment = default_adjustment(provision.duration, probability)
        if plain is not None:
            base = (
                basic_sample.means
                if basic_sample
                else _policy_values(child, factory, kernel, parameters, plain)
            )
            provision.effect = (provision.gross - provision.recoverable) - (
                _policy_sum(base["gross"]) - _policy_sum(base["recoverable"])
            )
        if keep_own:
            result.own[code] = pl.DataFrame({"Policy_Number": numbers, "value": _net(central)})
        if write_tables and config.output_seriatim_cf_flag:
            policies.append(
                pl.DataFrame(
                    {
                        "Policy_Number": numbers,
                        "Product": [code] * len(numbers),
                        "gross_best_estimate": values["gross"],
                        "recoverables_before_default": values["recoverable"],
                    }
                )
            )
        if asked is not None:
            parts[code], margins[code] = _run_offs(
                child, factory, kernels[code], parameters, found, asked, sample, basic_sample
            )
            changes[code] = _market_changes(
                child, factory, kernels[code], parameters, found, asked, sample
            )
    # In one order, so that the order in the run file never decides between two equal losses.
    parts, margins = dict(sorted(parts.items())), dict(sorted(margins.items()))
    changes = dict(sorted(changes.items()))
    result.notes = [*report.notes, *found.notes]
    reinsured = any(provision.duration for provision in provisions.values())
    if reinsured and not found.settings.reinsurer_default_probability:
        result.notes.append(NO_DEFAULT)
    tables = result.tables
    if write_tables:
        tables["solvency_ii_curve"] = curve_table(config, found.curve)
    shares: dict[str, float] = {}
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
        result.margin = float(years["Cost_of_Capital"].sum())
        if write_tables:
            tables["solvency_ii_risk_margin"] = years
    if write_tables:
        tables["solvency_ii_technical_provisions"] = provision_table(
            config,
            found.version,
            found.settings.currency,
            provisions,
            result.margin,
            shares,
            samples,
        )
        if samples:
            tables["solvency_ii_paths"] = paths_table(config, found.version, samples)
    if asked is not None:
        items = _capital_items(config, found, asked, provisions, parts, changes)
        result.whole = items[ALL]
        if write_tables:
            tables["solvency_ii_capital"] = _items(config, found, items)
    if policies:
        tables["solvency_ii_policies"] = pl.concat(policies)
    return result


def _balance(measured: Measured) -> dict[str, float]:
    """The lines of the balance sheet of one date."""
    settings = measured.found.settings
    assert settings.capital is not None and settings.balance is not None
    kinds = dict.fromkeys(("participating", "unit_linked", "other"), 0.0)
    total = Provision()
    for code, provision in sorted(measured.provisions.items()):
        kind = {PARTICIPATING: "participating", LINKED: "unit_linked"}.get(made_from(code), "other")
        kinds[kind] += provision.gross
        total.add(provision)
    assert measured.margin is not None
    liabilities = Liabilities(
        best_estimates=kinds,
        units=total.units,
        recoverables=total.recoverable - total.adjustment,
        risk_margin=measured.margin,
        required=measured.whole["solvency_capital_requirement"],
        minimum=measured.whole["minimum_capital_requirement"],
    )
    return balance_sheet(liabilities, measured.found.assets, settings.balance, settings.capital)


def _movement(
    before: Measured,
    now: Measured,
    sheet: Mapping[str, float],
    fixed: Mapping[str, float | Array],
) -> dict[str, dict[str, float]]:
    """How own funds moved from the earlier date to this one: each product's steps, and all."""
    months = months_between(before.config.valuation_date, now.config.valuation_date)
    parameters = _run_parameters(before.config, fixed)
    term = before.config.projection_term * 12
    was = monthly_forwards(before.found.curve.best_estimate, term)
    becomes = monthly_forwards(now.found.curve.best_estimate, term - months)
    joined = np.concatenate([was[: months + 1], becomes[1:]])
    same = np.array_equal(was, joined)
    growth = float(np.prod(1 + was[1 : months + 1]))
    steps: dict[str, dict[str, float]] = {}
    for code in sorted({*before.provisions, *now.provisions}):
        opening = expected = recurved = 0.0
        numbers = pl.Series(dtype=pl.String)
        if code in before.provisions:
            child, own = before.children[code], before.own[code]
            numbers = own["Policy_Number"]
            opening = _policy_sum(own["value"].to_numpy())
            factory = run_factory(child.config)
            amounts = [
                _policy_sum(
                    _net(
                        _policy_values(
                            child,
                            factory,
                            before.kernels[code],
                            parameters,
                            rates,
                            month=months,
                            keep_units=True,
                        )
                    )
                )
                for rates in ((was,) if same else (was, joined))
            ]
            expected, recurved = amounts[0], amounts[-1]
        new = known = 0.0
        if code in now.provisions:
            own = now.own[code]
            old = own["Policy_Number"].is_in(numbers.cast(own["Policy_Number"].dtype).implode())
            value = own["value"].to_numpy()
            new = _policy_sum(np.where(old.to_numpy(), 0.0, value))
            known = _policy_sum(np.where(old.to_numpy(), value, 0.0))
        steps[code] = Steps(opening, expected, recurved, new, known).items(growth)
        if now.found.paths is not None:
            steps[code]["time_value_of_guarantees"] = (
                before.provisions.get(code, Provision()).net_time_value
                - now.provisions.get(code, Provision()).net_time_value
            )
    total = {name: sum(own[name] for own in steps.values()) for name in next(iter(steps.values()))}
    first, last = (
        sum(own.adjustment for _, own in sorted(date.provisions.items())) for date in (before, now)
    )
    return {**steps, ALL: movement(_balance(before), sheet, (first, last), total)}


def kernel_spec(
    factory: ProductFactory, *, capital: bool
) -> tuple[type[Product], frozenset[tuple[str, str | None]]]:
    """The projection and its cashflows, shared with readiness."""
    definition = factory.definition()
    if capital:
        definition = with_added_deaths(definition, factory.made_from)
    wanted = CASHFLOWS[factory.made_from].columns(capital=capital)
    return definition, read_columns(definition, wanted)


def _kernel(factory: ProductFactory, device: str, *, capital: bool = False) -> Kernel:
    definition, outputs = kernel_spec(factory, capital=capital)
    return product_kernel(definition, device=device, outputs=outputs)


def _run_offs(
    child: CheckReport,
    factory: ProductFactory,
    kernel: Kernel,
    parameters: Mapping[str, float | Array],
    found: Basis,
    asked: CapitalSettings,
    sample: PathValues | None = None,
    basic_sample: PathValues | None = None,
) -> tuple[RunOff, RunOff]:
    """One product today on the best-estimate curve, and year by year on the basic curve. The
    risk margin has no volatility adjustment, and needs no run-off if its capital is supplied."""
    code = child.config.products_to_run[0]
    # Health business has one share for every kind of contract (DR 159(6)).
    group = set(asked.group_business) - set(asked.health.products if asked.health else ())

    def on(spots: Array, years: int, paths: PathValues | None) -> RunOff:
        return run_off(
            child,
            factory,
            kernel,
            spots,
            parameters,
            years=years,
            mass_lapse=MASS_LAPSE_GROUP if code in group else MASS_LAPSE,
            revision=code in asked.revision,
            paths=paths,
        )

    years = child.config.projection_term if found.capital is None else 1
    if found.curve.adjusted is None:
        whole = on(found.curve.basic, years, sample)
        return whole.today(), whole
    today = on(found.curve.best_estimate, 1, sample)
    return today, today if found.capital is not None else on(found.curve.basic, years, basic_sample)


def _market_changes(
    child: CheckReport,
    factory: ProductFactory,
    kernel: Kernel,
    parameters: Mapping[str, float | Array],
    found: Basis,
    asked: CapitalSettings,
    sample: PathValues | None = None,
) -> dict[str, float]:
    """The rise in one product's net best estimate under each market change (DR 165 to 169)."""
    curve = found.curve
    assert curve.up is not None and curve.down is not None

    def net(name: str, spots: Array, case: Case | None = None) -> float:
        months = child.config.projection_term * 12
        moved = case_parameters(case, months, dynamic_lapse=child.config.dynamic_lapse)
        rates = monthly_forwards(spots, months)
        if sample is not None:
            paths, count = sample.factors, sample.capital
            after = project_paths(
                child, factory, kernel, {**parameters, **moved}, rates, paths, limit=count
            )
            sample.losses[name] = after.net - sample.net[:count]
            return float(paths.weights(count) @ sample.losses[name])
        values = _policy_values(child, factory, kernel, {**parameters, **moved}, rates)
        return _policy_sum(values["gross"]) - _policy_sum(values["recoverable"])

    base = 0.0 if sample else net("base", curve.best_estimate)
    up, down = (
        net(name, curve.scenario(rates)) - base
        for name, rates in zip(MARKET[:2], (curve.up, curve.down), strict=True)
    )
    changes = dict(zip(MARKET, (up, down, 0.0), strict=True))
    if factory.made_from == LINKED:
        fall = EQUITY_TYPE_1 + (asked.symmetric_adjustment or 0.0)
        case = Case("equity", {"equity": Shock(fall, 1.0)})
        changes["equity_type_1"] = net("equity_type_1", curve.best_estimate, case) - base
    return changes


def _policy_values(
    child: CheckReport,
    factory: ProductFactory,
    kernel: Kernel,
    parameters: Mapping[str, float | Array],
    rates: Array,
    *,
    month: int = 0,
    keep_units: bool = False,
) -> dict[str, Array]:
    """Each policy's present values at one month end, at the monthly `rates`. `own` is what is left
    after reinsurance without the units, which the assets behind them always match."""
    assert child.points is not None
    report = on_rates(child, rates)
    units = CASHFLOWS[factory.made_from].units
    names = {
        name: kernel_label(kernel, *source)
        for name, source in CASHFLOWS[factory.made_from].sources().items()
    }
    policies = child.points.frame.height
    chunk = BLOCK * _blocks_per_call(len(names) + 3, len(rates))
    kept = ("gross", "recoverable", "duration") + (("units",) if units and keep_units else ())
    parts: dict[str, list[Array]] = {name: [] for name in kept}
    for lo in range(0, policies, chunk):
        hi = min(lo + chunk, policies)
        inputs = _lower_batch(report, kernel, parameters, lo, hi)
        grid = _grids(kernel, inputs, names, batch_size=child.config.batch_size)
        with stage("measurement"):
            value = present_values(factory, grid, rates)
        parts["gross"].append(value.gross[:, month])
        parts["recoverable"].append(value.recoverable[:, month])
        parts["duration"].append(value.duration)
        if units and keep_units:
            parts["units"].append(grid[units][:, month])
    return {name: np.concatenate(arrays) for name, arrays in parts.items()}


def _policy_sum(values: Array) -> float:
    """The sum over policies in fixed blocks, so that batches and threads never change it."""
    return float(sum(float(values[lo : lo + BLOCK].sum()) for lo in range(0, len(values), BLOCK)))


def _net(values: Mapping[str, Array]) -> Array:
    return values["gross"] - values["recoverable"] - values.get("units", 0.0)


def _items(
    config: RunConfig,
    found: Basis,
    items: Mapping[str, Mapping[str, float]],
    *,
    sheet: bool = False,
) -> pl.DataFrame:
    return item_table(config, found.version, found.settings.currency, items, sheet=sheet)


def _capital_items(
    config: RunConfig,
    found: Basis,
    asked: CapitalSettings,
    provisions: Mapping[str, Provision],
    parts: Mapping[str, RunOff],
    changes: Mapping[str, Mapping[str, float]],
) -> dict[str, dict[str, float]]:
    """The risks of each product's liabilities alone, and the requirements of all of them as one
    insurer with its assets: the products do not add up."""
    items = {
        code: {
            **{
                name: float(amount[0])
                for name, amount in (
                    health_capital({code: part}, asked.health) or life_capital(part.net)
                ).items()
            },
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
    return {**items, ALL: whole}
