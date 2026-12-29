"""United States annuity reserves under the valuation law and VM-22."""

import math
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NamedTuple

import numpy as np
import polars as pl

from avk.assumptions.lowering import lower
from avk.inputs.policies import dates
from avk.model.data import ScenarioSet
from avk.model.executor import OutputRequest, Projection, project
from avk.model.kernel import Kernel
from avk.outputs.sinks import CsvSink
from avk.products.registry import ProductFactory
from avk.products.us_annuity.bindings import FIXED, FUTURE_IMPROVEMENT, INCOME
from avk.products.us_annuity.formulas import IncomeBenefits
from avk.products.us_annuity.validation import START, VM22_ONLY
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.compile import product_kernel, read_columns
from avk.runs.context import RunContext, RunResult
from avk.runs.estimates import record_workload
from avk.runs.stages import projected, stage
from avk.runs.us_annuity_settings import AnnuitySettings
from avk.runs.us_reserve_math import Array, discounts, growth, worst_average
from avk.runs.us_scenarios import BASELINE, DETERMINISTIC, Scenarios, read_scenarios, test_paths
from avk.runs.us_tables import scenario_table, write_tables
from avk.runs.valuation import Valuation, kernel_label, valuation_run_parameters
from avk.runtime.errors import ConfigError, InputError, OutputError

NOTICE = (
    "AVK leaves out the standard projection of section 6. If it is higher, your company must "
    "strengthen its assumptions or justify them. "
    "AVK also leaves out the demonstration and certification methods for exclusion, hedging, "
    "reinsurance and the small company exemption."
)
FORMULA = "FORMULA_RESERVE"
STOCHASTIC = "STOCHASTIC_RESERVE"
DETERMINISTIC_RULE = "DETERMINISTIC_RESERVE"


def check_annuity_reserves(report: CheckReport, root: Path) -> None:
    """Keep the exact paths checked for approval and mark each contract's rule."""
    cfg = report.config
    settings = cfg.us_annuity_reserves
    assert settings is not None
    codes = cfg.products_to_run
    unknown = (
        set(settings.interest_maintenance_reserve) | set(settings.single_scenario_products)
    ) - set(codes)
    if unknown:
        raise ConfigError(f"Remove {', '.join(sorted(unknown))} from US_Annuity_Reserves")
    for code, child in (report.products or {codes[0]: report}).items():
        if code not in (FIXED, INCOME):
            raise ConfigError(
                "Use USAnnuityReserves for US_FIXED_ANNUITY and US_INCOME_ANNUITY only"
            )
        assert child.points is not None
        frame = child.points.frame
        issued = frame.select(dates(START, frame.schema[START])).to_series()
        if settings.principle_based_from is None and issued.dt.year().is_between(2026, 2028).any():
            raise ConfigError(
                "Set Principle_Based_From to the first issue date that your company values under "
                "VM-22. Contracts issued in 2026 to 2028 need it. Only your company knows which "
                "ones it moved: 2026-01-01 when all did, 2029-01-01 when none did."
            )
        vm = issued >= (settings.principle_based_from or VM22_ONLY)
        missing = frame["Valuation_Rate"].is_nan()
        if (missing & ~vm).any():
            raise InputError(f"Add the missing valuation rate by year of issue for {code}")
        if settings.exclusion_test and vm.any():
            if missing.any():
                raise InputError(
                    f"The exclusion test needs a valuation rate for every {code} contract. "
                    "Supply the missing rates or turn off Exclusion_Test: a product that passes "
                    "keeps the reserve of the valuation law."
                )
            change = settings.improvement_change
            assert change is not None
            if abs(child.contexts["reserving"].params[FUTURE_IMPROVEMENT]) + change >= 1:
                raise ConfigError(
                    "Keep future_mortality_improvement between -1 and 1 after both "
                    "shifts by Improvement_Change"
                )
        child.points = replace(child.points, frame=frame.with_columns(vm.alias("VM22")))
    base = cfg._path.parent if cfg._path else root
    months = 12 * cfg.projection_term
    if settings.exclusion_scenarios is not None:
        report.reserve_paths["test"] = test_paths(
            base / settings.exclusion_scenarios, settings.asset_term, months
        )
    if settings.scenarios is not None:
        report.reserve_paths["stochastic"] = read_scenarios(
            base / settings.scenarios, settings.asset_term, months
        )
    for paths in report.reserve_paths.values():
        for spread in (settings.spread, settings.alternative_spread):
            if spread is not None and np.min(paths.term[:, :-1]) + spread <= -1:
                raise InputError(
                    "Check yields and spreads. New investments must earn more than -100%."
                )


def portfolio(settings: AnnuitySettings, paths: Scenarios, spread: float) -> Array:
    return growth(paths.term[:, :-1], settings.starting_yield, settings.asset_term, spread)


def present_values(start: Array, end: Array, grown: Array) -> Array:
    """P(0) and P(n) at each year end. Rows broadcast across market paths."""
    opening, closing = discounts(grown)
    cumulative = np.cumsum(start * opening + end * closing, axis=1)
    return np.pad(cumulative[:, 11::12], ((0, 0), (1, 0)))


def allocate(total: float, apv: Array, mav: Array, income: np.ndarray) -> Array:
    """Share an excess, protecting the surrender values even in a shortfall."""
    excess = total - math.fsum(mav)
    weights = np.where(income, mav, 0.0) if excess < 0 else np.maximum(apv - mav, 0.0)
    if not weights.any():
        weights = mav
    if not weights.any():
        weights = np.ones_like(mav)
    result: Array = mav + excess * (weights / math.fsum(weights))
    return result


@dataclass
class Flows:
    start: Array
    end: Array
    advance: Array
    arrears: Array


def scenario_reserves(start: Array, end: Array, grown: Array, floor: float, imr: float) -> Array:
    peak = present_values(start, end, grown).max(axis=1)
    return np.maximum(floor, peak - imr)


AGGREGATES = ("outgo_at_start", "outgo_at_end", "benefits", "surrender_value")


class KernelChoice(NamedTuple):
    definition: type
    device: str
    outputs: frozenset[tuple[str, str | None]]

    def load(self) -> Kernel:
        return product_kernel(self.definition, device=self.device, outputs=self.outputs)


@dataclass
class Mix:
    """The reserve with the investment mix that gives the higher one (section 4.D.3.b)."""

    total: float
    spread: float
    values: Array  # the reserve on each scenario
    name: str


def dearer(
    settings: AnnuitySettings, paths: Scenarios, start: Array, end: Array, floor: float, imr: float
) -> Mix:
    found = []
    for name, spread in (
        ("Reinvestment_Spread", settings.spread),
        ("Alternative_Spread", settings.alternative_spread),
    ):
        if spread is not None:
            values = scenario_reserves(start, end, portfolio(settings, paths, spread), floor, imr)
            total = float(values[0]) if len(values) == 1 else worst_average(values)
            found.append(Mix(total, spread, values, name))
    return max(found, key=lambda mix: mix.total)


def aggregates(code: str) -> tuple[str, ...]:
    return (*AGGREGATES, "benefits_in_advance") if code == INCOME else AGGREGATES


def reserve_kernels(factory: ProductFactory, device: str) -> tuple[KernelChoice, KernelChoice]:
    """The kernel of the valuation law's reserve, and the one that every scenario goes through."""
    definition = IncomeBenefits if factory.made_from == INCOME else factory.definition()

    def reads(*wanted: str) -> KernelChoice:
        columns = read_columns(definition, ((name, "reserving") for name in wanted))
        return KernelChoice(definition, device, columns)

    return reads("formula_reserve"), reads(*aggregates(factory.code), "reserve")


class Book:
    """One product. Project monthly totals or just the requested opening policy values."""

    def __init__(self, report: CheckReport, settings: AnnuitySettings):
        self.settings = settings
        self.report = report
        self.cfg = report.config.model_copy(update={"scope_digest": None})
        self.code = self.cfg.products_to_run[0]
        assert report.points is not None
        self.frame = report.points.frame
        self.vm = self.frame["VM22"].to_numpy()
        self.improvement = report.contexts["reserving"].params[FUTURE_IMPROVEMENT]
        self.imr = settings.interest_maintenance_reserve.get(self.code, 0.0)
        self.amounts = np.full(self.frame.height, np.nan)
        self.rules = np.full(self.frame.height, "", dtype=object)
        self.floor = 0.0
        self.aggregates = aggregates(self.code)
        self.law, chosen = reserve_kernels(run_factory(self.cfg), self.cfg.device)
        self.kernel = chosen.load()
        self.own: Flows | None = None

    def projection(
        self,
        frame: pl.DataFrame,
        paths: Scenarios | None,
        shift: float = 0.0,
        discount: Array | None = None,
        *,
        slices: tuple[str, ...] = (),
    ) -> Projection:
        """Step zero precedes the first investment. Both scenario inputs are monthly rates."""
        count = 1 if paths is None else len(paths.ids)
        months = self.cfg.projection_term * 12
        kernel = self.kernel
        if slices == ("formula_reserve",):
            kernel = self.law.load()
        variables = {name: np.zeros((count, months)) for name in kernel.layout.scen_vars}
        if paths is not None and self.code == FIXED:
            variables["roi"][:, 1:] = (1 + paths.term[:, : months - 1] + self.settings.spread) ** (
                1 / 12
            ) - 1
        if discount is not None:
            variables["vroi"][:, 1:] = discount[:, : months - 1] - 1
        scenarios = ScenarioSet(
            variables, tuple(map(str, range(count))), np.full(count, 1 / count), "real_world", {}
        )
        contexts = self.report.contexts
        if shift:
            contexts = {
                basis: context.model_copy(
                    update={
                        "params": {**context.params, FUTURE_IMPROVEMENT: self.improvement + shift}
                    }
                )
                for basis, context in contexts.items()
            }
        assert self.report.points is not None
        # Restricted kernels keep the full input layout. VM-22 never reads the issue rate.
        if slices != ("formula_reserve",):
            frame = frame.with_columns(pl.lit(0.0).alias("Valuation_Rate"))
        points = replace(self.report.points, frame=frame)
        with stage("lowering"):
            inputs = lower(contexts, points, scenarios, kernel, valuation_run_parameters(self.cfg))

        def label(name: str) -> str:
            return kernel_label(kernel, name, "reserving")

        request = OutputRequest(
            aggregate=() if slices else tuple(map(label, self.aggregates)),
            slices=tuple((label(name), 0) for name in slices),
            batch_size=self.cfg.batch_size,
        )
        with stage("projection"):
            projected(kernel.identity, frame.height)
            return project(kernel, inputs, request)

    def formula(self, mask: np.ndarray) -> None:
        if mask.any():
            self.amounts[mask] = self.projection(
                self.frame.filter(mask), None, slices=("formula_reserve",)
            ).slices[0, 0]
            self.rules[mask] = FORMULA

    def flows(self, paths: Scenarios, shift: float = 0.0) -> Flows:
        if self.code == INCOME and not shift and self.own is not None:
            return self.own
        data = self.projection(
            self.frame.filter(self.vm), paths if self.code == FIXED else None, shift
        ).aggregate
        # The projection grid includes step zero. Runoff was checked before padding the last year.
        values = np.pad(data[:, :, 1:], ((0, 0), (0, 0), (0, 1)))
        self.floor = float(data[0, 3, 0])
        advance = values[:, 4] if self.code == INCOME else np.zeros_like(values[:, 2])
        flows = Flows(values[:, 0], values[:, 1], advance, values[:, 2] - advance)
        if self.code == INCOME and not shift:
            self.own = flows
        return flows

    def test(self, paths: Scenarios, exclusion: bool) -> tuple[bool, float | None, str]:
        baseline = BASELINE if exclusion else DETERMINISTIC
        index = paths.ids.index(baseline)
        grown = portfolio(self.settings, paths, self.settings.spread)
        own = self.flows(paths)
        values = scenario_reserves(own.start, own.end, grown, self.floor, self.imr)
        benefits = present_values(own.advance, own.arrears, grown)[index, -1]
        trials = [(values, 0.0)]
        if exclusion:
            change = self.settings.improvement_change
            assert change is not None
            for shift in (-change, change):
                flows = self.flows(paths, shift)
                trials.append(
                    (scenario_reserves(flows.start, flows.end, grown, self.floor, self.imr), shift)
                )
        worst, delta = max(trials, key=lambda trial: trial[0].max())
        scenario = int(worst.argmax())
        ratio = float((worst[scenario] - values[index]) / benefits) if benefits > 0 else None
        limit = self.settings.exclusion_limit
        assert limit is not None
        passed = ratio is not None and ratio < limit
        verdict = "Passed" if passed else "Failed"
        note = (
            f"{verdict} at a limit of {limit:g}. Largest reserve on scenario "
            f"{paths.ids[scenario]} with mortality improvement {self.improvement + delta:g}."
        )
        if ratio is None:
            note += " No positive benefits to divide by."
        return passed, ratio, note


def share(books: list[Book], paths: Scenarios, grown: Array, total: float, rule: str) -> None:
    """Revalue only the deciding path with the portfolio discount and actual crediting."""
    slices = [
        book.projection(
            book.frame.filter(book.vm), paths, discount=grown, slices=("reserve", "surrender_value")
        ).slices[0]
        for book in books
    ]
    apv, surrender = np.concatenate(slices, axis=1)
    income = np.concatenate(
        [
            np.full(part.shape[1], book.code == INCOME)
            for book, part in zip(books, slices, strict=True)
        ]
    )
    amounts = allocate(total, apv, np.where(income, np.maximum(apv, 0.0), surrender), income)
    offset = 0
    for book, part in zip(books, slices, strict=True):
        book.amounts[book.vm] = amounts[offset : offset + part.shape[1]]
        book.rules[book.vm] = rule
        offset += part.shape[1]


@dataclass
class Results:
    rows: list[tuple[str, str, float | None, str]]
    scenarios: list[pl.DataFrame]
    notes: list[str]

    def stochastic(self, books: list[Book], paths: Scenarios) -> None:
        settings = books[0].settings
        flows = [book.flows(paths) for book in books]
        start = sum((flow.start for flow in flows[1:]), flows[0].start)
        end = sum((flow.end for flow in flows[1:]), flows[0].end)
        floor = sum(book.floor for book in books)
        imr = sum(book.imr for book in books)
        mix = dearer(settings, paths, start, end, floor, imr)
        best, winning = mix.total, mix.values
        code = " + ".join(book.code for book in books)
        # An average of equal values can round just below the minimum.
        index = int(np.argmax(np.where(winning <= max(best, winning.min()), winning, -np.inf)))
        scenario = paths.only(paths.ids[index])
        share(books, scenario, portfolio(settings, scenario, mix.spread), best, STOCHASTIC)
        self.rows.append(
            (
                code,
                STOCHASTIC,
                best,
                f"Worst 30% with {mix.name} of {mix.spread:g}. "
                f"Scenario {scenario.ids[0]} sets the policy shares.",
            )
        )
        self.scenarios.append(scenario_table(code, paths.ids, winning))

    def decide(self, book: Book, paths: Scenarios) -> bool:
        """The first passing test takes this product out of the stochastic group."""
        settings = book.settings
        if settings.exclusion_test:
            passed, ratio, note = book.test(paths, True)
            self.rows.append((book.code, "EXCLUSION_RATIO", ratio, note))
            if passed:
                book.formula(book.vm)
                return True
        if book.code in settings.single_scenario_products:
            passed, ratio, note = book.test(paths, False)
            self.rows.append((book.code, "SINGLE_SCENARIO_RATIO", ratio, note))
            if passed:
                scenario = paths.only(DETERMINISTIC)
                flows = book.flows(paths)
                mix = dearer(settings, scenario, flows.start, flows.end, book.floor, book.imr)
                grown = portfolio(settings, scenario, mix.spread)
                share([book], scenario, grown, mix.total, DETERMINISTIC_RULE)
                self.rows.append(
                    (
                        book.code,
                        DETERMINISTIC_RULE,
                        mix.total,
                        "Your company certified stable cashflows. Scenario 12 decides, with "
                        f"{mix.name} of {mix.spread:g}.",
                    )
                )
                self.scenarios.append(scenario_table(book.code, scenario.ids, mix.values))
                return True
        return False

    def group(self, books: list[Book], paths: dict[str, Scenarios]) -> None:
        settings = books[0].settings
        code = " + ".join(book.code for book in books)
        remaining = []
        for book in books:
            book.formula(~book.vm)
            if not book.vm.any():
                continue
            if settings.exclusion_test or book.code in settings.single_scenario_products:
                if self.decide(book, paths["test"]):
                    continue
            remaining.append(book)
        if remaining and "stochastic" in paths:
            self.stochastic(remaining, paths["stochastic"])
        reasons = []
        formula = 0.0
        for book in books:
            mask = book.rules == FORMULA
            early = (book.frame["Issue_Year"] < 2026).to_numpy()
            for count, why in (
                (early.sum(), "issued before 2026"),
                ((~book.vm & ~early).sum(), "issued before Principle_Based_From"),
                ((mask & book.vm).sum(), "passed the exclusion test"),
            ):
                if count:
                    reasons.append(f"{count} {book.code} contracts {why}")
            formula += math.fsum(book.amounts[mask])
        if reasons:
            self.rows.append((code, FORMULA, formula, ". ".join(reasons)))
        total = None
        if remaining and "stochastic" not in paths:
            note = "Add Scenario_File to calculate the stochastic and minimum reserves."
        else:
            total = math.fsum(value for book in books for value in book.amounts)
            rules = set(rule for book in books for rule in book.rules)
            note = (
                "Contracts hold the "
                + " and ".join(
                    label
                    for rule, label in (
                        (FORMULA, "valuation law reserve"),
                        (DETERMINISTIC_RULE, "deterministic reserve"),
                        (STOCHASTIC, "stochastic reserve"),
                    )
                    if rule in rules
                )
                + "."
            )
        if settings.aggregate:
            note += (
                " Aggregate is on. It states that your company manages the risks of both products "
                "together, in one portfolio or with one asset and liability strategy."
                if books[0].cfg.valuation_date.year == 2026
                else " Aggregate is on. Disclose its effect under VM-31 section 3.F.14.j."
            )
        self.rows.append((code, "MINIMUM_RESERVE", total, note))
        self.notes.append(f"{code}. {note}")

    def write(self, sink: CsvSink, books: list[Book]) -> tuple[Path, ...]:
        files = []
        for book in books:
            if not all(book.rules):
                continue
            policies = book.frame.select("Policy_Number").with_columns(
                pl.Series("Minimum_Reserve", book.amounts), pl.Series("Rule", book.rules.tolist())
            )
            files.append(sink.write_table(f"{book.code}_reserve_by_policy", policies))
        table = pl.DataFrame(self.rows, schema=["Product", "Item", "Amount", "Note"], orient="row")
        return (*files, *write_tables(sink, table, self.scenarios))


class USAnnuityReserves(Valuation):
    name = "USAnnuityReserves"

    def _execute(self, ctx: RunContext) -> RunResult:
        begun = time.perf_counter()
        with stage("validation"):
            report = check(ctx.config, root=ctx.root, dump_inputs=ctx.diagnostics)
        record_workload(report)
        settings = ctx.config.us_annuity_reserves
        assert settings is not None
        products = report.products or {ctx.config.products_to_run[0]: report}
        books = [Book(products[code], settings) for code in (FIXED, INCOME) if code in products]
        result = Results([("", "NOT_COVERED", None, NOTICE)], [], [NOTICE])
        with stage("measurement"):
            for group in [books] if settings.aggregate else [[book] for book in books]:
                result.group(group, report.reserve_paths)
        try:
            with stage("writing"):
                files = result.write(CsvSink(ctx.output), books)
        except OSError as exc:
            raise OutputError(f"Cannot write the reserves. {exc}") from exc
        return RunResult(
            self.name,
            files,
            {book.code: book.kernel.identity for book in books},
            {"reserves_total": time.perf_counter() - begun},
            tuple(result.notes),
            ctx.diagnostics,
            cache_hits={book.code: book.kernel.cache_hit for book in books},
        )
