"""The minimum reserve of United States life insurance under VM-20: a valuation, then the
deterministic reserve, the exclusion tests, the stochastic reserve and the minimum reserve.

Each product is one group. Its cashflows come from the `reserving` basis of the valuation and are
projected again for universal life on each scenario. See docs/united-states.md.
"""

import time
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from avk.outputs.names import with_column_names
from avk.outputs.sinks import CsvSink
from avk.products.registry import made_from
from avk.products.universal_life.bindings import FLOOR_SWITCH
from avk.products.us_life.bindings import LEVEL_TERM, WHOLE_LIFE
from avk.products.us_life.issue import NetPremiumTest
from avk.products.us_universal_life.bindings import CODE as UNIVERSAL
from avk.runs import us_reserve_math as reserve_math
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.config import RunConfig
from avk.runs.context import RunContext, RunResult
from avk.runs.us_projection import projection, reserve_kernel, whole_years
from avk.runs.us_reserve_math import Array, Cashflows, YearEnds
from avk.runs.us_scenarios import BASELINE, DETERMINISTIC, Scenarios, read_scenarios, test_paths
from avk.runs.us_settings import UsReserveSettings
from avk.runs.us_tables import scenario_table, write_tables
from avk.runs.valuation import Valuation
from avk.runtime.errors import ConfigError, InputError, OutputError
from avk.runtime.progress import fingerprint

CATEGORIES = {
    LEVEL_TERM: "Term",
    WHOLE_LIFE: "All Other",
    UNIVERSAL: "Universal life with secondary guarantees",
}
BLOCK = 1000  # scenarios worked out together
START = ("COMMISSIONS", "INITIAL_EXPENSE", "RENEWAL_EXPENSES")
BENEFITS = ("DEATH_BENEFITS", "SURRENDER_BENEFITS", "MATURITY_BENEFITS")
NOT_COVERED = (
    "Not covered: reinsurance, policyholders who react to interest rates, hedging, policy loans, "
    "separate accounts, the phase-in, groups of several products, and the prescribed spreads and "
    "default costs, which your settings must already allow for"
)
NOTICE = (
    "The assets are one portfolio of equal parts at book value. AVK is not an approved regulatory "
    "tool: an appointed actuary decides whether a result may be used"
)


def _path(config: RunConfig, root: Path, file: Path) -> Path:
    return (config._path.parent if config._path else root) / file


def _settings(config: RunConfig) -> UsReserveSettings:
    settings = config.us_reserves
    assert settings is not None  # the run file requires it for this run type
    return settings


def _months(config: RunConfig) -> int:
    return config.projection_term * 12


def _tested(config: RunConfig, root: Path) -> Scenarios:
    """The 16 scenarios of the exclusion test."""
    settings = _settings(config)
    path = _path(config, root, settings.exclusion_scenarios)
    return test_paths(path, settings.asset_term, _months(config))


def check_reserves(report: CheckReport, root: Path) -> None:
    """Refuse settings and scenario files that the run could not use."""
    config = report.config
    settings = _settings(config)
    codes = config.products_to_run
    if others := [code for code in codes if made_from(code) not in CATEGORIES]:
        raise ConfigError(f"USReserves values {', '.join(CATEGORIES)}, not {', '.join(others)}")
    if unknown := settings.unknown_products(codes):
        raise ConfigError(f"US_Reserves names {', '.join(unknown)}, which this run does not value")
    products = report.products or {codes[0]: report}
    if any(child.scenarios is None or len(child.scenarios.ids) != 1 for child in products.values()):
        raise ConfigError(
            "USReserves needs one interest path in the inputs. Put the scenarios in "
            "US_Reserves Scenario_File"
        )
    for code, child in products.items():
        assert child.points is not None
        if run_factory(child.config).made_from == UNIVERSAL and settings.exclude_deterministic:
            raise ConfigError(
                f"{code} always needs the deterministic reserve (VM-20 section 6.B.1). Set "
                "Exclude_Deterministic_Reserve to false, or value this product in a run of its own"
            )
        months = child.points.frame["Duration_in_Months"]
        outside = (months < 1) | (months >= 12 * child.points.frame["Policy_Term"])
        if outside.any():
            raise InputError(
                f"{code}: {outside.sum()} policies are not in force at the valuation date, first "
                f"at data row {(outside.arg_max() or 0) + 1}. USReserves values the policies in "
                "force: take policies that start later or have ended out of the file"
            )
    _tested(config, root)
    if settings.scenarios is not None:
        path = _path(config, root, settings.scenarios)
        if not path.is_file():
            raise InputError(f"Cannot read the scenario file {path}: it does not exist")
        fingerprint(path)  # the approval of a run covers this file too


class UniversalProjection:
    """Project one block on the primary portfolio, for both investment strategies."""

    columns = ("outgo_at_start", "outgo_at_end", "benefit_outgo")

    def __init__(self, report: CheckReport):
        # A valuation case can turn the floor off. VM-20 always honours the contract.
        self.report = replace(
            report,
            contexts={
                basis: context.model_copy(update={"params": {**context.params, FLOOR_SWITCH: 1.0}})
                if FLOOR_SWITCH in context.params and not context.params[FLOOR_SWITCH]
                else context
                for basis, context in report.contexts.items()
            },
        )
        factory = run_factory(report.config)
        self.kernel = reserve_kernel(
            factory.definition(), report.config.device, *self.columns
        ).load()

    def __call__(self, grown: Array) -> Cashflows:
        assert self.report.points is not None
        data = projection(
            self.report,
            self.kernel,
            self.report.points.frame,
            len(grown),
            self.columns,
            roi=grown - 1,
        ).aggregate
        values = whole_years(data)
        return Cashflows(values[:, 0], values[:, 1], values[:, 2])


@dataclass(frozen=True)
class Group:
    """What the valuation gives for one product."""

    code: str
    flows: Cashflows
    net_premium: float
    deferred: float
    test: NetPremiumTest | None
    project: UniversalProjection | None = None


def _group(
    code: str,
    folder: Path,
    test: NetPremiumTest | None,
    universal: UniversalProjection | None = None,
) -> Group:
    frame = with_column_names(
        pl.read_csv(folder / f"{code}_Base_aggregate_output.csv", infer_schema_length=None)
    ).sort("Projection_Step")

    def column(name: str) -> Array:
        values: Array = frame[f"CASHFLOWS_{name}_RESERVING"].to_numpy().astype(np.float64)
        return values

    benefits = sum((column(name) for name in BENEFITS), np.zeros(frame.height))
    start = sum((column(name) for name in START), -column("PREMIUMS"))
    end = benefits + column("CLAIM_EXPENSES")
    return Group(
        code,
        Cashflows(start[1:], end[1:], benefits[1:]).whole_years(),
        float(column("NET_PREMIUM_RESERVE")[0]),
        0.0 if universal else float(column("DEFERRED_PREMIUM")[0]),
        test,
        universal,
    )


type Row = tuple[str, float | None, str]


class Reserves:
    """The reserves of one group, worked out from its cashflows and the scenarios."""

    def __init__(
        self,
        group: Group,
        settings: UsReserveSettings,
        tested: Scenarios,
        scenarios: Scenarios | None,
    ) -> None:
        self.group, self.settings = group, settings
        self.months = len(group.flows.start)
        self.maintenance = settings.interest_maintenance_reserve.get(group.code, 0.0)
        if group.project:
            self.months = 12 * group.project.report.config.projection_term
        grown = self._growth(tested, settings.spread)
        flows = group.project(grown) if group.project else group.flows
        values, benefits = reserve_math.present_values(flows, grown)
        self.tested = {
            scenario: float(value) - self.maintenance
            for scenario, value in zip(tested.ids, values, strict=True)
        }
        self.baseline_benefits = float(benefits[tested.ids.index(BASELINE)])
        self.deterministic = self.tested[DETERMINISTIC]
        if settings.alternative_spread is not None:
            path = tested.only(DETERMINISTIC)
            if group.project:
                row = tested.ids.index(DETERMINISTIC)
                flows = Cashflows(flows.start[row], flows.end[row], flows.benefits[row])
            other = reserve_math.present_values(
                flows, self._growth(path, settings.alternative_spread)
            )[0]
            self.deterministic = max(self.deterministic, float(other[0]) - self.maintenance)
        self.ratio = reserve_math.exclusion_ratio(self.tested, BASELINE, self.baseline_benefits)
        self.passes = self.ratio is not None and self.ratio < reserve_math.LIMIT
        self.stochastic: float | None = None
        self.assets: float | None = None
        self.by_scenario: pl.DataFrame | None = None
        if scenarios is not None:
            self._stochastic(scenarios)

    def _growth(self, scenarios: Scenarios, spread: float) -> Array:
        return reserve_math.growth(
            scenarios.term[:, : self.months],
            self.settings.starting_yield,
            self.settings.asset_term,
            spread,
        )

    def _stochastic(self, scenarios: Scenarios) -> None:
        code = self.group.code
        chosen = self.settings.starting_assets.get(code)
        extra = self.settings.additional_amount.get(code, 0.0) - self.maintenance
        spreads = [self.settings.spread]
        if (
            self.settings.alternative_spread is not None
            and self.settings.alternative_spread not in spreads
        ):
            spreads.append(self.settings.alternative_spread)
        parts: dict[float, list[YearEnds]] = {spread: [] for spread in spreads}
        size = 16 if self.group.project else BLOCK
        for first in range(0, len(scenarios.ids), size):
            rows = slice(first, first + size)
            block = Scenarios(scenarios.ids[rows], scenarios.one_year[rows], scenarios.term[rows])
            primary = self._growth(block, self.settings.spread)
            flows = self.group.project(primary) if self.group.project else self.group.flows
            for spread in spreads:
                grown = primary if spread == self.settings.spread else self._growth(block, spread)
                parts[spread].append(reserve_math.year_ends(flows, grown, block.one_year))
        for pieces in parts.values():
            ends = YearEnds(
                np.concatenate([part.slope for part in pieces]),
                np.concatenate([part.level for part in pieces]),
            )
            guess = max(self.group.net_premium - self.group.deferred, 0.0)
            assets = reserve_math.solved_assets(ends, guess) if chosen is None else chosen
            reserves = ends.reserves(assets)
            total = reserve_math.worst_average(reserves) + extra
            if self.stochastic is None or total > self.stochastic:
                self.stochastic, self.assets = total, assets
                self.by_scenario = scenario_table(code, scenarios.ids, reserves)

    def minimum(self) -> tuple[float | None, str]:
        """The minimum reserve and what decides it."""
        net, deferred, test = self.group.net_premium, self.group.deferred, self.group.test
        if self.stochastic is None and not self.passes:
            return None, "The group fails the exclusion test: add Scenario_File to value it"
        if self.stochastic is None and self.settings.exclude_deterministic and test is not None:
            if test.passed:
                return net, "The net premium reserve: the group passes both exclusion tests"
        modelled = self.deterministic
        if self.stochastic is not None:
            modelled = max(modelled, self.stochastic)
        total = reserve_math.minimum_reserve(net, deferred, modelled)
        if total == net:
            return total, "The net premium reserve decides"
        name = "stochastic" if modelled == self.stochastic else "deterministic"
        return total, f"The {name} reserve decides"

    def rows(self) -> Iterable[Row]:
        settings, group, test = self.settings, self.group, self.group.test
        yield "NET_PREMIUM_RESERVE", group.net_premium, "Sum over the policies in force"
        yield (
            "DEFERRED_PREMIUM",
            group.deferred,
            "No deferred premium for universal life"
            if group.project
            else "Net premiums still to fall due in the policy year",
        )
        yield (
            "DETERMINISTIC_RESERVE",
            self.deterministic,
            "Scenario 12"
            + (
                ", with your spread only: add Alternative_Spread for the prescribed comparison"
                if settings.alternative_spread is None
                else ", the higher of your spread and the alternative mix"
            ),
        )
        worst = max((v, k) for k, v in self.tested.items() if k != BASELINE)
        yield "EXCLUSION_BASELINE", self.tested[BASELINE], "Deterministic reserve on scenario 9"
        yield "EXCLUSION_LARGEST", worst[0], f"The largest of the others: scenario {worst[1]}"
        yield "EXCLUSION_BENEFITS", self.baseline_benefits, "Value of benefits on scenario 9"
        yield (
            "EXCLUSION_RATIO",
            self.ratio,
            "Passed: below 0.06" if self.passes else "Failed: the stochastic reserve is required",
        )
        if test is None:
            yield (
                "NET_PREMIUM_TEST",
                None,
                ("Universal life" if group.project else "Level term")
                + " may not leave out the deterministic reserve",
            )
        else:
            mortality = "your own" if test.own_mortality else "the prescribed"
            yield "TEST_NET_PREMIUMS", test.net_premiums, f"With {mortality} mortality"
            yield (
                "TEST_GROSS_PREMIUMS",
                test.gross_premiums,
                "Passed: the net premiums are not higher"
                if test.passed
                else "Failed: the net premiums are higher",
            )
        if self.stochastic is not None and self.assets is not None:
            assert self.by_scenario is not None
            inside = reserve_math.inside_range(
                self.assets - self.maintenance, self.stochastic, group.net_premium - group.deferred
            )
            solved = group.code not in settings.starting_assets
            yield (
                "STARTING_ASSETS",
                self.assets,
                ("Set equal to the average of the worst scenarios" if solved else "Your amount")
                + (": inside" if inside else ": OUTSIDE")
                + " the range of VM-20 section 7.D.3",
            )
            yield (
                "STOCHASTIC_RESERVE",
                self.stochastic,
                f"Average of the worst 30% of {self.by_scenario.height} scenarios",
            )
        yield "MINIMUM_RESERVE", *self.minimum()
        tax = group.project.report.config.us_7702 if group.project else None
        yield "NOT_COVERED", None, NOT_COVERED + (". " + tax.note if tax else "")


def _tests(report: CheckReport) -> dict[str, NetPremiumTest]:
    products = report.products or {report.config.products_to_run[0]: report}
    found = {}
    for code, child in products.items():
        if run_factory(child.config).made_from == WHOLE_LIFE:
            assert child.points is not None
            adapter: Any = run_factory(child.config).model_point_adapter(child.tables)
            found[code] = adapter.net_premium_test(child.points.frame)
    return found


class USReserves(Valuation):
    """A valuation followed by the reserves of each group."""

    name = "USReserves"

    def _execute(self, ctx: RunContext) -> RunResult:
        begun = time.perf_counter()
        settings = _settings(ctx.config)
        tested = _tested(ctx.config, ctx.root)
        scenarios = (
            None
            if settings.scenarios is None
            else read_scenarios(
                _path(ctx.config, ctx.root, settings.scenarios),
                settings.asset_term,
                _months(ctx.config),
            )
        )
        tests = {}
        projections = {}
        if any(made_from(code) in (WHOLE_LIFE, UNIVERSAL) for code in ctx.config.products_to_run):
            report = check(ctx.config, root=ctx.root)
            tests = _tests(report)
            for code, child in (report.products or {ctx.config.products_to_run[0]: report}).items():
                if run_factory(child.config).made_from == UNIVERSAL:
                    projections[code] = UniversalProjection(child)
        result = super()._execute(ctx)
        sink = CsvSink(ctx.output)
        files, rows, by_scenario, notes = list(result.files), [], [], []
        try:
            for code in ctx.config.products_to_run:
                reserves = Reserves(
                    _group(code, ctx.output, tests.get(code), projections.get(code)),
                    settings,
                    tested,
                    scenarios,
                )
                rows += [
                    {"Product": code, "Item": item, "Amount": amount, "Note": note}
                    for item, amount, note in reserves.rows()
                ]
                by_scenario += [] if reserves.by_scenario is None else [reserves.by_scenario]
                minimum, reason = reserves.minimum()
                notes.append(f"{code}: {reason}")
                if minimum is not None and reserves.group.net_premium == 0:
                    notes.append(
                        f"{code}: no reserve by policy, because the minimum reserve is shared like "
                        "the net premium reserve and that is zero for every policy"
                    )
                elif minimum is not None:
                    files.append(self._by_policy(sink, code, reserves.group.net_premium, minimum))
            files.extend(write_tables(sink, pl.DataFrame(rows), by_scenario))
        except OSError as exc:
            raise OutputError(f"Cannot write the reserves: {exc}") from exc
        return replace(
            result,
            files=tuple(files),
            notes=(*result.notes, *notes, NOT_COVERED, NOTICE),
            timings={**result.timings, "reserves_total": time.perf_counter() - begun},
        )

    @staticmethod
    def _by_policy(sink: CsvSink, code: str, net_premium: float, minimum: float) -> Path:
        """Share the minimum reserve like the net premium reserve (VM-20 section 2.C)."""
        policies = with_column_names(
            pl.read_csv(
                sink.path(f"{code}_Base_seriatim_output"),
                infer_schema_length=None,
                schema_overrides={"Policy_Number": pl.String},  # 0001 is not 1
            )
        ).select("Policy_Number", "NPR")
        share = minimum / net_premium
        return sink.write_table(
            f"{code}_reserve_by_policy",
            policies.with_columns((pl.col("NPR") * share).alias("Minimum_Reserve")),
        )
