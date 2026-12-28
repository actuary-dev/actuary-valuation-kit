"""IFRS17 GMM: bounded family projections, independent cases and declared groups."""

import shutil
import time
from collections.abc import Collection, Mapping
from contextlib import ExitStack
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from types import MappingProxyType
from typing import Any

import numpy as np
import polars as pl

from avk.model.emit.common import BLOCK
from avk.model.executor import Batch, OutputRequest, project
from avk.model.kernel import Kernel
from avk.model.measures.ifrs17 import measurement, recognition
from avk.model.measures.ifrs17_rollforward import period_service
from avk.model.measures.reductions import add_policies, nansum
from avk.model.measures.stress import Array, combine, cost_and_pv, operational
from avk.outputs.names import file_name, output_name, with_column_names
from avk.outputs.schema import CALENDAR, POLICY, STEP, OutputSchema
from avk.outputs.sinks import CsvSink
from avk.outputs.writers import write_aggregate, write_per_policy_month, write_seriatim
from avk.products.registry import ProductFactory
from avk.runs.blocks import PART, parts, side_by_side
from avk.runs.capital_settings import CapitalSettings, capital_settings, discount_curve
from avk.runs.cases import Case, case_parameters, case_report, currency_note, load_cases
from avk.runs.check import CheckReport, _check_single, check, check_decrements, run_factory
from avk.runs.compile import product_ir, product_kernel, read_columns
from avk.runs.context import RunContext, RunResult
from avk.runs.estimates import record_workload
from avk.runs.ifrs17_rollforward_settings import NB_PERIOD, OPENING, PRIOR
from avk.runs.ifrs17_settings import MeasurementSettings, month_date, serial
from avk.runs.measurement import (
    Snapshot,
    curves,
    declare_run,
    group_sum,
    risk_capital,
    snapshot_fingerprint,
)
from avk.runs.overrides import resolve_overrides
from avk.runs.registry import RunType
from avk.runs.scope import book_currency
from avk.runs.stages import clocked, reused, stage
from avk.runs.stages import projected as counted
from avk.runs.stress_capital import _blocks_per_call, _grids, _lower_batch
from avk.runs.stresses import load_stresses
from avk.runs.valuation import kernel_label as _label
from avk.runtime.errors import ConfigError, InputError, OutputError

GMM_PORTS = {
    "premiums": ("measurement_premiums", None),
    "claims": ("measurement_claims", None),
    "acquisition": ("measurement_acquisition", None),
    "maintenance": ("measurement_maintenance", None),
    "coverage": ("measurement_coverage", None),
    "ri_premiums": ("measurement_ri_premiums", None),
    "ri_recoveries": ("measurement_ri_recoveries", None),
    "claim_expense": ("measurement_claim_expense", None),
    "commissions": ("commissions", "be"),
    "inforce": ("lives_end", "be"),
    "maturities": ("maturities", "be"),
    "onerous_rate": ("fcc_rate", None),
    "ifrs_expense_capital": ("ifrs_expense_capital", None),
}
PORTS = {
    "GMM": GMM_PORTS,
    "VFA": {
        **{
            name: source
            for name, source in GMM_PORTS.items()
            if name not in ("onerous_rate", "ifrs_expense_capital")
        },
        "inforce": ("lives_end", "mc"),
        "maturities": ("maturities", "mc"),
        "commissions": ("commissions", "mc"),
        **{
            name: (f"measurement_{name}", None)
            for name in (
                "claims_start",
                "risk_outflows",
                "underlying_items",
                "charges_start",
                "charges_end",
            )
        },
    },
}
GROUP_KEYS = ["portfolio", "cohort", "profitability"]
# Reuse the results of a snapshot identical to an earlier one in the same run (see
# `snapshot_fingerprint`), and value ratio-adjusted recognition snapshots on the issue month's
# policies only. Tests switch both off to compare every case with a full recompute.
REUSE_SNAPSHOTS = True
ISSUE_MONTH_SNAPSHOTS = True

type _Recognition = tuple[date, CheckReport | None, CheckReport | None]
type _PreparedCase = tuple[Case | None, CheckReport, CheckReport | None, list[_Recognition]]


def _capital_report(
    report: CheckReport,
    root: Path,
    outer_case: Case | None = None,
    scope: tuple[str, ...] | None = None,
    *,
    checked: CheckReport | None = None,
) -> CheckReport | None:
    settings = report.measurement
    assert settings is not None
    if settings.ra_method != "cost_of_capital":
        return None
    if checked is None:
        cfg = report.config.model_copy(
            update={
                "run_type": "StressCapital",
                "ifrs17": None,
                "stress_set": settings.stress_set,
                "cases": None,
                "products_to_run": scope or report.config.products_to_run,
            }
        )
        cfg, stresses = load_stresses(cfg, root)
        cases = load_cases(cfg, root)
        if settings.measurement_model == "VFA" and any(
            {"equity", "interest"} & case.shocks.keys() for case in cases
        ):
            raise ConfigError(
                f"{report.config.products_to_run[0]}: IFRS17 cost-of-capital RA excludes "
                "equity and interest shocks"
            )
        cfg = cfg.model_copy(update={"products_to_run": report.config.products_to_run})
        assert isinstance(cfg.stress_set, dict)
        combined = capital_settings(
            cfg.stress_set, tuple(s.risk for s in stresses), cfg._path.parent if cfg._path else root
        )
        if combined is None:
            raise ConfigError(
                "IFRS17 cost-of-capital RA requires a correlation matrix and Settings"
            )
        if combined.modules:
            raise ConfigError(
                "IFRS17: stress modules are supported through projected policy capital"
            )
        if combined.curve != settings.current_curve:
            raise ConfigError("IFRS17 stress Discount_Curve must equal IFRS17.Current_Curve")
        if settings.current_curve == "onerous" and combined.aggregation == "portfolio":
            raise ConfigError("IFRS17 portfolio RA requires one declared shared current curve")
    else:
        cfg = checked.config.model_copy(update={"valuation_date": report.config.valuation_date})
        stresses, cases, combined = checked.stresses, checked.cases, checked.capital_settings
    capital = replace(
        report,
        config=cfg,
        capital_settings=combined,
        stresses=stresses,
        cases=cases,
        case_reports={},
    )
    # All stress projection inputs need the same measurement manifest as the base.
    for case in capital.cases:
        composed = _stress_parameters(
            case_parameters(outer_case, report.config.projection_term * 12),
            case,
            report.config.projection_term * 12,
        )
        child = report
        if case.overrides:
            if checked is None:
                config, inputs = resolve_overrides(report, case.overrides, root)
            else:
                stress_report = checked.case_reports[case.name]
                when = (
                    stress_report.config.valuation_date
                    if "Valuation_Date" in case.overrides
                    else report.config.valuation_date
                )
                config = stress_report.config.model_copy(update={"valuation_date": when})
                inputs = stress_report.inputs
            assert report.points is not None
            child = _check_single(
                config,
                root=root,
                inputs=inputs,
                recognition=report.recognition_snapshot
                and run_factory(config).recognition_issue_month_only,
            )
            assert child.points is not None
            if not child.points.frame["Policy_Number"].equals(report.points.frame["Policy_Number"]):
                raise ConfigError("IFRS17 risk stress must preserve ordered policy identifiers")
            # Rebuilding changed inputs regenerates scenarios. Apply the outer case's
            # interest shock to those inputs before the additional risk stress.
            if outer_case is not None:
                child = case_report(child, outer_case)
        capital.case_reports[case.name] = case_report(child, case)
        try:
            check_decrements(child, composed)
        except InputError as exc:
            raise ConfigError(f"IFRS17 risk stress {case.name}: {exc}") from exc
        for context in child.contexts.values():
            if "Inflation" in context.params:
                rate = (context.params["Inflation"] + composed["inflation_add"]) * composed[
                    "inflation_mult"
                ]
                if not np.isfinite(rate) or rate <= -1:
                    raise ConfigError("IFRS17 combined inflation must be finite and exceed -1")
    return capital


def _stress_parameters(parameters: dict[str, Any], case: Any, months: int) -> dict[str, Any]:
    """Compose declared case and stress schedules: additions sum, multipliers multiply.

    Both additions apply to the input rate before the product of multipliers. Neutral
    stress schedules therefore preserve every outer-case shock.
    """
    stress = case_parameters(case, months)
    result = dict(parameters)
    for key, value in stress.items():
        if key.endswith("_add"):
            result[key] = parameters[key] + value
        elif key.endswith("_mult"):
            result[key] = parameters[key] * value
        elif key == "lapse_maximum_decrease":
            result[key] = np.minimum(parameters[key], value)
        elif key == "inflation_months":
            inflation = case.shocks.get("inflation")
            if inflation is not None and (inflation.additive != 0 or inflation.multiplicative != 1):
                outer_active = parameters["inflation_add"] != 0 or parameters["inflation_mult"] != 1
                if outer_active and not np.array_equal(
                    np.asarray(parameters[key])[1:], np.asarray(value)[1:]
                ):
                    raise ConfigError("IFRS17 cost RA does not combine differing inflation windows")
                result[key] = value
        elif key in ("case_mass_lapse", "equity_fall"):
            result[key] = 1 - (1 - parameters[key]) * (1 - value)
    if any(not np.isfinite(value).all() for value in result.values()):
        raise ConfigError("IFRS17 combined stress parameters must be finite")
    return result


def _ranges(first: int, stop: int, blocks: int = 1) -> list[tuple[int, int]]:
    """Policies `[first, stop)` in consecutive ranges of `blocks` whole logical blocks."""
    size = blocks * BLOCK
    return [(lo, min(lo + size, stop)) for lo in range(first, stop, size)]


def _window_blocks(names: Mapping[str, str], months: int, capital: CheckReport | None) -> int:
    """Logical blocks projected together: one per thread, within the byte budget of a
    capital run for every grid held at once (the base projection, one stressed projection
    and each stress's liability). Aggregate output columns hold no grid, only a block's sums."""
    held = len(set(names.values()))
    if capital is not None:
        held += len(set(names.values())) + len(capital.stresses)
    return _blocks_per_call(held, months)


def _rows(grids: Mapping[str, Array], first: int, lo: int, hi: int) -> dict[str, Array]:
    """The rows of policies `[lo, hi)` of grids that start at policy `first`."""
    return {name: values[lo - first : hi - first] for name, values in grids.items()}


def _stressed_liabilities(
    report: CheckReport,
    settings: MeasurementSettings,
    capital: CheckReport,
    kernel: Kernel,
    names: dict[str, str],
    lo: int,
    hi: int,
    parameters: dict[str, Any],
) -> dict[str, Array]:
    """Each revaluation stress's liability per policy in force, for policies `[lo, hi)`:
    projected together, measured one logical block at a time."""
    stressed: dict[str, Array] = {}
    for stress, case in zip(capital.stresses, capital.cases, strict=True):
        if stress.method in ("mass_lapse", "catastrophe"):
            continue
        child = capital.case_reports[case.name]
        shocked = _grids(
            kernel,
            _lower_batch(
                child,
                kernel,
                _stress_parameters(parameters, case, report.config.projection_term * 12),
                lo,
                hi,
            ),
            names,
            batch_size=report.config.batch_size,
        )
        if "bel_pp" in shocked:
            stressed[case.name] = shocked["bel_pp"]
            continue
        liability = np.empty_like(shocked["inforce"])
        with stage("measurement"):
            for start, stop in _ranges(lo, hi):
                block = _rows(shocked, lo, start, stop)
                current, locked = curves(child, settings, block, start, stop)
                value = measurement(block, current, locked, 0.0, 0.0)["bel_current"]
                with np.errstate(divide="ignore", invalid="ignore"):
                    liability[start - lo : stop - lo] = value / (
                        block["inforce"] + block["maturities"] + block.get("claim_stock", 0.0)
                    )
        stressed[case.name] = liability
    return stressed


def _risk_grids(
    report: CheckReport,
    capital: CheckReport,
    grid: dict[str, Array],
    current_bel: Array,
    stressed: dict[str, Array],
) -> dict[str, Array]:
    """One logical block's capital by risk, from its base grids and stressed liabilities."""
    covered = grid["inforce"] + grid.get("claim_stock", 0.0)
    assert report.measurement is not None
    if report.measurement.rider:
        covered = covered + grid["maturities"]
    if "bel_pp" in grid:
        pp = grid["bel_pp"]
    else:
        with np.errstate(divide="ignore", invalid="ignore"):
            pp = current_bel / (grid["inforce"] + grid["maturities"] + grid.get("claim_stock", 0.0))
    with stage("measurement"):
        return risk_capital(capital.stresses, capital.cases, grid, pp, covered, stressed)


def _project_window(
    report: CheckReport,
    kernel: Kernel,
    names: dict[str, str],
    lo: int,
    hi: int,
    parameters: dict[str, Any],
    schema: OutputSchema | None = None,
) -> tuple[dict[str, Array], list[Array], Array]:
    """Project policies `[lo, hi)` together: their grids by name, each logical block's
    aggregates `(entries, months)` in ascending order, and the slices `(entries, policies)`."""
    labels = tuple(dict.fromkeys(names.values()))
    grids: dict[str, Array] = {}

    def receive(batch: Batch) -> None:
        # One batch for the window: its grids are all held here anyway.
        grids.update({label: batch.grids[0, batch.columns.index(label)] for label in labels})

    aggregate = tuple(_label(kernel, c, b) for _, c, b in schema.entries) if schema else ()
    sliced = tuple((_label(kernel, c, b), t) for _, c, b, t in schema.seriatim) if schema else ()
    partials: list[Array] = []
    inputs = _lower_batch(report, kernel, parameters, lo, hi)
    with stage("projection"):
        counted(kernel.identity, inputs.policies)
        result = project(
            kernel,
            inputs,
            OutputRequest(
                aggregate=aggregate,
                slices=sliced,
                grids=labels,
            ),
            on_batch=receive,
            on_block=lambda _, partial: partials.append(partial[0].copy()),
        )
    return {key: grids[label] for key, label in names.items()}, partials, result.slices[0]


def _measurement_sources(
    factory: ProductFactory, keys: Collection[tuple[str, str | None]]
) -> dict[str, tuple[str, str | None]]:
    """The measurement grid sources by port, given the column keys a kernel computes."""
    custom = factory.measurement_keys()
    if custom:
        return dict(custom)
    ports = dict(PORTS[factory.measurement_model])
    if ("ifrs_onerous_rate", None) in keys:
        ports["onerous_rate"] = ("ifrs_onerous_rate", None)
    sources = factory.capital_sources()
    for name in ("sum_assured", "reins_sum_assured"):
        ports[name] = sources[name]
    for name in ("claim_stock", "sv", "policy_month"):
        if name in sources:
            column, basis = sources[name]
            if (column, basis) in keys or (name != "claim_stock" and (column, None) in keys):
                ports[name] = sources[name]
    if factory.measurement_model == "VFA":
        for name in ("bel_pp", "bel"):
            ports[name] = sources[name]
    return ports


def _measurement_names(kernel: Kernel, factory: ProductFactory) -> dict[str, str]:
    return {
        name: _label(kernel, column, basis)
        for name, (column, basis) in _measurement_sources(factory, kernel.layout.keys).items()
    }


def _measurement_kernel(factory: ProductFactory, device: str, restricted: bool) -> Kernel:
    """One product's kernel for an IFRS 17 run: restricted to `measurement_outputs`, or whole."""
    definition = factory.definition()
    outputs = measurement_outputs(factory) if restricted else None
    return product_kernel(definition, device=device, outputs=outputs)


def measurement_outputs(factory: ProductFactory) -> frozenset[tuple[str, str | None]]:
    """The columns an IFRS 17 run reads unless it writes monthly detail or diagnostics.

    Without monthly detail or diagnostics the run reads only the measurement grids, the
    aggregate output columns (with each book ratio's numerator and denominator) and the
    seriatim slices, so the kernel computes just those and what they read; those columns
    agree bit for bit with the whole kernel's. Monthly detail writes every output column for
    every policy and month, and diagnostics may need any column: both use the whole kernel.
    """
    definition = factory.definition()
    computed = {q.key for q in product_ir(definition).quantities if q.kind != "binding"}
    schema = factory.output_schema("IFRS17")
    wanted = [
        *_measurement_sources(factory, computed).values(),
        *((column, basis) for _, column, basis in schema.entries),
        *((column, basis) for _, column, basis, _ in schema.seriatim),
        *(
            (column, basis)
            for numerator, denominator, basis, _ in factory.aggregate_ratios(schema).values()
            for column in (numerator, denominator)
        ),
    ]
    return read_columns(definition, wanted)


@dataclass(frozen=True)
class _PortfolioRa:
    capital: Array
    undiversified: Array
    current_pv: Array


def _portfolio_ra(
    items: list[tuple[CheckReport, Kernel, dict[str, Any], CheckReport]],
) -> _PortfolioRa:
    """One bounded risk pass over the whole book at one case/date snapshot."""
    combined_settings = items[0][3].capital_settings
    assert combined_settings is not None
    months = items[0][0].config.projection_term * 12
    total_risks = {label: np.zeros(months) for label in combined_settings.labels}
    premiums, bel = np.zeros(months), np.zeros(months)
    shared_curve = None
    for report, kernel, parameters, capital in items:
        settings, points = report.measurement, report.points
        assert settings is not None and points is not None
        names = _measurement_names(kernel, run_factory(report.config))
        blocks = _window_blocks(names, months, capital)
        for first, last in _ranges(0, points.frame.height, blocks):
            wide, _, _ = _project_window(report, kernel, names, first, last, parameters)
            stressed = _stressed_liabilities(
                report, settings, capital, kernel, names, first, last, parameters
            )
            for lo, hi in _ranges(first, last):
                grid = _rows(wide, first, lo, hi)
                current, locked = curves(report, settings, grid, lo, hi)
                common = current[0] if current.ndim == 2 else current
                if (
                    current.ndim == 2
                    and not np.array_equal(current, np.broadcast_to(common, current.shape))
                ) or (shared_curve is not None and not np.array_equal(common, shared_curve)):
                    raise ConfigError("IFRS17 portfolio RA requires one common current curve")
                shared_curve = common.copy()  # not a view that keeps the window's grids
                base = measurement(grid, current, locked, 0.0, settings.ri_ratio)
                risks = _risk_grids(
                    report, capital, grid, base["bel_current"], _rows(stressed, first, lo, hi)
                )
                active = settings.groups["recognised"][lo:hi].to_numpy()[:, None]
                premiums = premiums + np.nansum(grid["premiums"] * active, axis=0)
                liability = -grid["bel"] if "bel" in grid else base["bel_current"]
                bel = bel + np.nansum(liability * active, axis=0)
                for label in combined_settings.labels:
                    total_risks[label] = total_risks[label] + np.nansum(
                        risks[label] * active, axis=0
                    )
            del wide, stressed, grid, current, common, base, risks, liability
    undiversified = np.stack(list(total_risks.values())).sum(axis=0)
    combined = combine(
        np.stack([total_risks[r] for r in combined_settings.labels], axis=-1),
        combined_settings.correlation,
        combined_settings.floor,
    )["combined"]
    combined = combined + operational(
        premiums, -bel, combined_settings.premium_charge, combined_settings.bel_charge
    )
    assert shared_curve is not None
    value = cost_and_pv(combined, shared_curve, combined_settings.rate, combined_settings.loading)[
        "pv_cost_of_capital"
    ]
    if np.any((undiversified == 0) & (value != 0)):
        raise ConfigError(
            "IFRS17 portfolio RA cannot allocate nonzero RA with zero undiversified capital"
        )
    return _PortfolioRa(combined, undiversified, value)


def _assess(
    report: CheckReport,
    kernel: Kernel,
    parameters: dict[str, Any],
    capital: CheckReport | None,
    *,
    output: Path | None = None,
    diagnostics: Path | None = None,
    portfolio: _PortfolioRa | None = None,
    period_months: int | None = None,
) -> tuple[pl.DataFrame, list[Path]]:
    assert report.measurement is not None and report.points is not None
    settings, cfg, points = report.measurement, report.config, report.points
    count, months = points.frame.height, cfg.projection_term * 12
    factory = run_factory(cfg)
    names = _measurement_names(kernel, factory)
    risk_names = dict(names)
    combined_settings: CapitalSettings | None = capital.capital_settings if capital else None
    if combined_settings is not None and combined_settings.aggregation == "portfolio":
        assert capital is not None
        if portfolio is None:
            portfolio = _portfolio_ra([(report, kernel, parameters, capital)])
    schema = factory.output_schema(cfg.run_type) if output is not None else None
    extra_names: list[str] = []
    if schema and cfg.output_seriatim_cf_flag:
        for out, column, basis in (*schema.entries, *schema.keys):
            if column not in (POLICY, STEP, CALENDAR):
                names[f"output:{out}"] = _label(kernel, column, basis)
    # Per-policy aggregate columns are book ratios, as in ordinary valuation: each block also
    # totals every ratio's numerator and denominator, and the written column divides them.
    ratios = factory.aggregate_ratios(schema) if schema else {}
    totals = (
        replace(
            schema,
            entries=(
                *schema.entries,
                *(
                    (f"{ratio}:{part}", column, basis)
                    for ratio, (numerator, denominator, basis, _) in ratios.items()
                    for part, column in (("NUMERATOR", numerator), ("DENOMINATOR", denominator))
                ),
            ),
        )
        if schema
        else None
    )
    policies: list[pl.DataFrame] = []
    files: list[Path] = []
    aggregate: dict[str, Array] = {}
    ordinary_slices: dict[str, list[Array]] = {}
    sink = CsvSink(output) if output is not None else None
    with ExitStack() as stack:
        stream = None
        diagnostic_stream = None
        if sink and cfg.output_seriatim_cf_flag:
            name = file_name(factory.code, "Base", "output")
            stream = stack.enter_context(sink.open_stream(name))
            files.append(sink.path(name))
        if diagnostics is not None:
            diagnostics.mkdir(parents=True, exist_ok=True)
            diagnostic_stream = stack.enter_context(CsvSink(diagnostics).open_stream("ifrs17"))

        def measure(
            lo: int, hi: int, grid: dict[str, Array], stressed: dict[str, Array]
        ) -> tuple[pl.DataFrame, dict[str, Array], dict[str, Array], dict[str, Array]]:
            """The policy table, measures, capital and rates of policies `[lo, hi)`."""
            current, locked = curves(report, settings, grid, lo, hi)
            measured = measurement(grid, current, locked, settings.ra_ratio, settings.ri_ratio)
            risks = {}
            if combined_settings is not None:
                assert capital is not None
                risks = _risk_grids(report, capital, grid, measured["bel_current"], stressed)
                risk_stack = np.stack([risks[r] for r in combined_settings.labels], axis=-1)
                measured["undiversified_capital"] = nansum(risk_stack, axis=-1)
                if combined_settings.aggregation == "policy":
                    total = combine(
                        risk_stack, combined_settings.correlation, combined_settings.floor
                    )["combined"]
                    total = total + operational(
                        grid["premiums"],
                        grid["bel"] if "bel" in grid else -measured["bel_current"],
                        combined_settings.premium_charge,
                        combined_settings.bel_charge,
                    )
                    for basis, rates in (("current", current), ("locked", locked)):
                        measured[f"ra_{basis}"] = cost_and_pv(
                            total, rates, combined_settings.rate, combined_settings.loading
                        )["pv_cost_of_capital"]
                else:
                    assert portfolio is not None
                    weights = np.divide(
                        measured["undiversified_capital"],
                        portfolio.undiversified,
                        out=np.zeros_like(measured["undiversified_capital"]),
                        where=portfolio.undiversified > 0,
                    )
                    weights = weights * settings.groups["recognised"][lo:hi].to_numpy()[:, None]
                    measured["ra_current"] = weights * portfolio.current_pv
                    locked_total = cost_and_pv(
                        np.broadcast_to(portfolio.capital, locked.shape),
                        locked,
                        combined_settings.rate,
                        combined_settings.loading,
                    )["pv_cost_of_capital"]
                    measured["ra_locked"] = weights * locked_total
                if "variable_fee" in measured:
                    measured["variable_fee"] = (
                        measured["underlying_items"]
                        - measured["bel_current"]
                        - measured["ra_current"]
                    )
            # Policy diagnostics retain every month; policy output keeps the time-0 slice.
            ids = points.frame["Policy_Number"][lo:hi].cast(pl.String)
            policy = {name: value[:, 0] for name, value in measured.items()}
            policy["coverage_units_total"] = nansum(measured["coverage_units"], axis=1)
            if period_months is not None:
                if "csm_accretion_rate" in measured:
                    policy["csm_accretion_growth"] = (
                        np.prod(
                            1 + measured["csm_accretion_rate"][:, 1 : period_months + 1], axis=1
                        )
                        - 1
                    )
                for name in ("bel_locked", "ra_locked", "ri_bel_locked", "ri_ra_locked"):
                    policy[f"expected_{name}"] = measured[name][:, period_months]
                if "underlying_items" in measured:
                    policy["expected_underlying_items"] = measured["underlying_items"][
                        :, period_months
                    ]
                released_start = measured["maintenance"]
                if "claims_start" in measured:
                    released_start = released_start + measured["claims_start"]
                policy.update(
                    period_service(
                        measured["coverage_units"],
                        grid["inforce"],
                        measured["claims"] + measured["claim_expense"],
                        released_start,
                        measured["ra_locked"],
                        locked,
                        period_months,
                    )
                )
            frame = pl.DataFrame({"Policy_Number": ids, **policy})
            return frame, measured, risks, {"current": current, "locked": locked}

        whole = stream is not None or diagnostic_stream is not None

        def evaluate(
            block: tuple[int, int, dict[str, Array], dict[str, Array]],
        ) -> tuple[pl.DataFrame, dict[str, Array], tuple[dict[str, Array], ...]]:
            """One logical block: its policy table, each measure's sum over policies, and,
            only where they are written out, its measures, capital and rates."""
            lo, hi, grid, stressed = block
            frames: list[pl.DataFrame] = []
            sums: dict[str, Array] = {}
            kept: tuple[dict[str, Array], ...] = ()
            for start, stop in parts(lo, hi, BLOCK if whole else PART):
                frame, measured, *rest = measure(
                    start, stop, _rows(grid, lo, start, stop), _rows(stressed, lo, start, stop)
                )
                frames.append(frame)
                if schema:
                    for name, value in measured.items():
                        sums[name] = add_policies(value, sums.get(name))
                if whole:
                    kept = (measured, *rest)
            return pl.concat(frames, rechunk=True), sums, kept

        def record(
            lo: int,
            hi: int,
            grid: dict[str, Array],
            partial: Array,
            slices: Array,
            evaluated: tuple[pl.DataFrame, dict[str, Array], tuple[dict[str, Array], ...]],
        ) -> None:
            """Write and add up one logical block."""
            nonlocal extra_names
            frame, sums, kept = evaluated
            measured, risks, rates = kept or ({}, {}, {})
            ids = frame["Policy_Number"]
            policies.append(frame)
            with stage("writing"):
                if schema and totals:
                    for i, (out, _, _) in enumerate(totals.entries):
                        aggregate[out] = aggregate.get(out, np.zeros(months)) + partial[i]
                    for i, (out, _, _, _) in enumerate(schema.seriatim):
                        ordinary_slices.setdefault(out, []).append(slices[i])
                    extra_names = [output_name("IFRS17", name) for name in sums]
                    extended = replace(
                        schema,
                        entries=(*schema.entries, *((name, name, None) for name in extra_names)),
                    )
                    for name, value in sums.items():
                        key = output_name("IFRS17", name)
                        aggregate[key] = aggregate.get(key, np.zeros(months)) + value
                    if stream is not None:
                        columns = {
                            out: grid[f"output:{out}"]
                            for out, c, _ in (*schema.keys, *schema.entries)
                            if c not in (POLICY, STEP, CALENDAR)
                        }
                        columns.update(
                            {output_name("IFRS17", name): value for name, value in measured.items()}
                        )
                        write_per_policy_month(
                            stream,
                            extended,
                            ids,
                            columns,
                            calendar=(cfg.valuation_date.month - 1 + np.arange(months)) % 12 + 1,
                        )
                if diagnostic_stream is not None:
                    diagnostic_stream.append(
                        pl.DataFrame(
                            {
                                "Policy_Number": np.repeat(ids.to_numpy(), months),
                                "Projection_Step": np.tile(np.arange(months), hi - lo),
                                **{n: v.reshape(-1) for n, v in measured.items()},
                                **{f"capital_{n}": v.reshape(-1) for n, v in risks.items()},
                                "current_rate": np.broadcast_to(
                                    rates["current"], (hi - lo, months)
                                ).reshape(-1),
                                "locked_rate": rates["locked"].reshape(-1),
                                "commissions": grid["commissions"].reshape(-1),
                                "inforce": grid["inforce"].reshape(-1),
                            }
                        )
                    )

        def project_and_measure(first: int, last: int) -> None:
            """One window; its grids are released on return, before the next is allocated."""
            grids, partials, slices = _project_window(
                report, kernel, names, first, last, parameters, totals
            )
            stressed = (
                _stressed_liabilities(
                    report, settings, capital, kernel, risk_names, first, last, parameters
                )
                if capital is not None
                else {}
            )
            work = [
                (lo, hi, _rows(grids, first, lo, hi), _rows(stressed, first, lo, hi))
                for lo, hi in _ranges(first, last)
            ]
            with stage("measurement"):
                for (lo, hi, grid, _), partial, evaluated in zip(
                    work, partials, side_by_side(evaluate, work, workers), strict=True
                ):
                    record(lo, hi, grid, partial, slices[:, lo - first : hi - first], evaluated)

        blocks = _window_blocks(names, months, capital)
        # A block in work holds the measures of the policies measured together: about two grids
        # for each projected source, and three for each stress.
        stresses = len(capital.stresses) if capital is not None else 0
        workers = _blocks_per_call(
            2 * len(risk_names) + 3 * stresses, months, policies=BLOCK if whole else PART
        )
        for first, last in _ranges(0, count, blocks):
            project_and_measure(first, last)
    with stage("writing"):
        if sink and schema:
            for ratio, (_, _, _, sign) in ratios.items():
                numerator = aggregate.pop(f"{ratio}:NUMERATOR")
                denominator = aggregate.pop(f"{ratio}:DENOMINATOR")
                with np.errstate(divide="ignore", invalid="ignore"):
                    aggregate[ratio] = sign * numerator / denominator
            extended = replace(
                schema, entries=(*schema.entries, *((n, n, None) for n in extra_names))
            )
            files.append(
                write_aggregate(
                    sink,
                    file_name(factory.code, "Base", "aggregate_output"),
                    extended,
                    aggregate,
                )
            )
            files.append(
                write_seriatim(
                    sink,
                    file_name(factory.code, "Base", "seriatim_output"),
                    schema,
                    points.frame["Policy_Number"].cast(pl.String),
                    {name: np.concatenate(values) for name, values in ordinary_slices.items()},
                )
            )
    return pl.concat(policies), files


def _prepare(
    report: CheckReport,
    root: Path,
    issues: dict[str, list[date]] | None = None,
    *,
    rolling: bool = False,
) -> list[_PreparedCase]:
    """Prove every case and issue-date input before any product writes output.

    A recognition snapshot values each issue month's new business at the month end before
    it. With a ratio risk adjustment every policy's value is its own, so the snapshot holds
    only the policies issued that month. A cost-of-capital risk adjustment may diversify over
    the whole book, so its snapshot keeps every policy. In a roll-forward the closing case
    reuses the prior-assumptions case's recognition (same date and policy data), so the
    closing case prepares no snapshot of its own.
    """
    prepared = []
    for case in (None, *report.cases):
        child = report if case is None else report.case_reports[case.name]
        assert child.measurement is not None and child.points is not None
        settings = child.measurement
        capital = child._ifrs_capital
        dates = (
            settings.groups.filter(pl.col("recognised_new_business"))["start"]
            .dt.truncate("1mo")
            .unique()
            .sort()
            .to_list()
        )
        if issues is not None:
            dates = issues[case.name if case else "Base"]
        recognitions: list[_Recognition] = []
        issue_only = run_factory(child.config).recognition_issue_month_only
        subset = ISSUE_MONTH_SNAPSHOTS and not issue_only and settings.ra_method == "ratio"
        for issue in dates:
            if settings.ra_method == "projected" or (rolling and case is None):
                recognitions.append((issue, None, None))
                continue
            groups = settings.groups
            raw = child.points.frame
            if issue_only or subset:
                issued = groups["start"].dt.truncate("1mo") == issue
                groups = groups.filter(issued)
                if groups.is_empty():
                    recognitions.append((issue, None, None))
                    continue
                if subset:
                    raw = raw.filter(issued)
            when = month_date(serial(issue) - 1, end=True)
            cfg = child.config.model_copy(update={"valuation_date": when, "cases": None})
            with stage("validation"):
                earlier = _check_single(
                    cfg, root=root, inputs=child.inputs, raw=raw, recognition=True
                )
            earlier.measurement = replace(
                settings,
                groups=groups.with_columns(
                    (pl.col("start") <= month_date(serial(issue), end=True)).alias("recognised")
                ),
            )
            if issue_only or subset:
                assert earlier.points is not None
                if not earlier.points.frame["Policy_Number"].equals(groups["Policy_Number"]):
                    raise ConfigError("IFRS17: recognition snapshot must preserve issue policy IDs")
            if case is not None:
                earlier = case_report(earlier, case)
            recognitions.append(
                (issue, earlier, _capital_report(earlier, root, case, checked=capital))
            )
        prepared.append((case, child, capital, recognitions))
    return prepared


def _prepare_products(report: CheckReport, root: Path) -> dict[str, list[_PreparedCase]]:
    products = report.products or {report.config.products_to_run[0]: replace(report)}
    if report.products:
        products = {
            code: replace(
                child,
                cases=report.cases,
                case_reports={
                    case.name: report.case_reports[case.name].products[code]
                    for case in report.cases
                },
            )
            for code, child in products.items()
        }
    issues = {}
    for case in (None, *report.cases):
        name = case.name if case else "Base"
        dates = set()
        for child in products.values():
            selected = child if case is None else child.case_reports[name]
            assert selected.measurement is not None
            dates.update(
                selected.measurement.groups.filter(pl.col("recognised_new_business"))["start"]
                .dt.truncate("1mo")
                .unique()
                .to_list()
            )
        issues[name] = sorted(dates)
    rolling = report.rollforward_balances is not None
    with stage("case_setup"):
        return {
            code: _prepare(child, root, issues, rolling=rolling) for code, child in products.items()
        }


class IFRS17(RunType):
    name = "IFRS17"
    parameters = MappingProxyType({"mask_step0_reserve": 1.0})

    def execute(self, ctx: RunContext) -> RunResult:
        try:
            with clocked() as clock:
                result = self._execute(ctx)
            return replace(result, timings={**result.timings, **clock.timings()})
        except OSError as exc:
            raise OutputError(f"Cannot write IFRS17 output: {exc}") from exc

    def _execute(self, ctx: RunContext) -> RunResult:
        begun = time.perf_counter()
        with stage("validation"):
            report = check(ctx.config, root=ctx.root, dump_inputs=ctx.diagnostics)
        record_workload(report)
        declare_run("IFRS 17", report, GROUP_KEYS)
        prepared = _prepare_products(report, ctx.root)
        products = {code: entries[0][1] for code, entries in prepared.items()}
        first = next(iter(prepared.values()))
        # Monthly detail and diagnostics read the whole kernel; otherwise only what is written.
        restricted = not ctx.config.output_seriatim_cf_flag and ctx.diagnostics is None
        kernels = {
            code: _measurement_kernel(run_factory(child.config), child.config.device, restricted)
            for code, child in products.items()
        }
        portfolios: dict[tuple[str, date | None], _PortfolioRa] = {}
        for index, case in enumerate((None, *report.cases)):
            name = case.name if case else "Base"
            for snapshot_index, issue in enumerate((None, *(row[0] for row in first[index][3]))):
                items = []
                for code, entries in prepared.items():
                    _, child, capital, recognitions = entries[index]
                    if (
                        capital is None
                        or capital.capital_settings is None
                        or capital.capital_settings.aggregation != "portfolio"
                    ):
                        continue
                    if issue is not None:
                        _, earlier, earlier_capital = recognitions[snapshot_index - 1]
                        if earlier is None or earlier_capital is None:
                            continue
                        child, capital = earlier, earlier_capital
                    params = {
                        **self.parameters,
                        **case_parameters(case, child.config.projection_term * 12),
                    }
                    items.append((child, kernels[code], params, capital))
                if items:
                    portfolios[(name, issue)] = _portfolio_ra(items)
        results = []
        impacts = []
        captured: dict[tuple[str, str], pl.DataFrame] = {}
        period = None
        if report.rollforward_balances is not None:
            first_settings = next(iter(products.values())).measurement
            assert first_settings is not None
            period = first_settings.reporting_months
        for code, child in products.items():
            kernel = kernels[code]
            child_ctx = replace(
                ctx,
                config=child.config,
                diagnostics=(
                    ctx.diagnostics / code
                    if ctx.diagnostics is not None and report.products
                    else ctx.diagnostics
                ),
            )
            result, rows = self._execute_product(
                child_ctx,
                child,
                kernel,
                prepared[code],
                portfolios,
                captured=captured if period is not None else None,
                period_months=period,
            )
            results.append(result)
            impacts.extend(rows)
        with stage("writing"):
            impact_file = CsvSink(ctx.output).write_table(
                "cases_impact", with_column_names(pl.DataFrame(impacts))
            )
        rollforward_files: tuple[Path, ...] = ()
        if report.rollforward_balances is not None:
            from avk.runs.ifrs17_rollforward import build_rollforward

            with stage("grouping"):
                movements = build_rollforward(report, captured)
            with stage("writing"):
                rollforward_files = (
                    CsvSink(ctx.output).write_table(
                        "IFRS17_rollforward", with_column_names(movements)
                    ),
                )
        return RunResult(
            self.name,
            (
                *tuple(path for result in results for path in result.files),
                impact_file,
                *rollforward_files,
            ),
            {code: value for result in results for code, value in result.kernels.items()},
            {"total": time.perf_counter() - begun},
            (*report.notes, *(note for result in results for note in result.notes)),
            ctx.diagnostics,
            cache_hits={
                code: value for result in results for code, value in result.cache_hits.items()
            },
        )

    @staticmethod
    def _recognise(
        kernel: Kernel,
        child: CheckReport,
        recognitions: list[Any],
        params: dict[str, Any],
        portfolios: dict[tuple[str, date | None], _PortfolioRa],
        name: str,
        *,
        period: bool,
    ) -> pl.DataFrame | None:
        """Per-policy new-business balances at each issue month's recognition snapshot."""
        assert child.measurement is not None
        if child.measurement.ra_method == "projected":
            return None
        keys = child.measurement.groups
        issue_only = run_factory(child.config).recognition_issue_month_only
        frames = []
        for issue, earlier, earlier_capital in recognitions:
            mask = keys["start"].dt.truncate("1mo") == issue
            if not mask.any():
                continue
            duration = serial(child.config.valuation_date) - serial(issue) + 1
            old, _ = _assess(
                earlier,
                kernel,
                params,
                earlier_capital,
                portfolio=portfolios.get((name, issue)),
                period_months=duration if period else None,
            )
            if not issue_only and old.height == keys.height:
                old = old.filter(mask)  # a whole-book snapshot (cost-of-capital adjustment)
            selected_keys = keys.filter(mask)
            if child.measurement.measurement_model == "VFA":
                curve = discount_curve(earlier, child.measurement.current_curve)
                locked = np.broadcast_to(curve[1 : duration + 1], (old.height, duration))
            else:
                locked = child.measurement.locked_rates(
                    selected_keys["cohort"].to_list(), issue, duration
                )
            balances = recognition(
                old["bel_locked"].to_numpy(),
                old["ra_locked"].to_numpy(),
                old["ri_bel_locked"].to_numpy(),
                old["ri_ra_locked"].to_numpy(),
                old["pv_claims"].to_numpy(),
                old["pv_recoveries"].to_numpy(),
                np.prod(1 + locked, axis=1),
            )
            if period:
                # New business is in force at closing: its service is the cover actually
                # provided from recognition to closing.
                growth = np.prod(1 + locked, axis=1) - 1.0
                balances["nb_coverage_units"] = old["survivor_coverage_units"].to_numpy()
                balances["nb_released_outflows"] = old["released_outflows"].to_numpy()
                balances["nb_loss_interest"] = balances["loss_component"] * growth
                balances["nb_recovery_interest"] = balances["loss_recovery_component"] * growth
            frames.append(pl.DataFrame({"Policy_Number": old["Policy_Number"], **balances}))
        return pl.concat(frames) if frames else None

    def _execute_product(
        self,
        ctx: RunContext,
        report: CheckReport,
        kernel: Kernel,
        prepared: list[Any],
        portfolios: dict[tuple[str, date | None], _PortfolioRa],
        *,
        captured: dict[tuple[str, str], pl.DataFrame] | None = None,
        period_months: int | None = None,
    ) -> tuple[RunResult, list[Any]]:
        code = report.config.products_to_run[0]
        files: list[Path] = []
        impacts = []
        baseline: dict[str, float] = {}
        notes: list[str] = []
        rolling = period_months is not None
        entries = {(entry[0].name if entry[0] else "Base"): entry for entry in prepared}
        recognised_frames: dict[str, pl.DataFrame | None] = {}

        def recognise(name: str) -> pl.DataFrame | None:
            # Roll-forward new business is recognised once, under opening assumptions; the
            # closing case reuses those balances so every saved report shares one group.
            source = PRIOR if rolling and name == "Base" else name
            if source not in recognised_frames:
                case, child, _, recognitions = entries[source]
                recognised_frames[source] = self._recognise(
                    kernel,
                    child,
                    recognitions,
                    {**self.parameters, **case_parameters(case, child.config.projection_term * 12)},
                    portfolios,
                    source,
                    period=rolling and source == PRIOR,
                )
            return recognised_frames[source]

        assessed: dict[str, tuple[pl.DataFrame, list[Path]]] = {}
        for case, child, capital, _ in prepared:
            name = case.name if case else "Base"
            folder = ctx.output / name if case else ctx.output
            diagnostic = ctx.diagnostics / name if ctx.diagnostics is not None else None
            params = {**self.parameters, **case_parameters(case, child.config.projection_term * 12)}
            period = period_months if rolling and name == OPENING else None
            # A snapshot whose dates, data, assumptions, basis, product, parameters and output
            # request all match an earlier one gives the same results: reuse them (a
            # roll-forward's prior-assumptions case often equals its closing case). Capital-based
            # risk adjustments and diagnostics are always recomputed.
            identity = (
                snapshot_fingerprint(Snapshot(name, child, params), period)
                if REUSE_SNAPSHOTS and capital is None and diagnostic is None
                else None
            )
            if identity is not None and identity in assessed:
                values, earlier_files = assessed[identity]
                with stage("writing"):
                    folder.mkdir(parents=True, exist_ok=True)
                    output = [
                        Path(shutil.copyfile(path, folder / path.name)) for path in earlier_files
                    ]
                reused()
            else:
                values, output = _assess(
                    child,
                    kernel,
                    params,
                    capital,
                    output=folder,
                    diagnostics=diagnostic,
                    portfolio=portfolios.get((name, None)),
                    period_months=period,
                )
                if identity is not None:
                    assessed[identity] = (values, output)
            files.extend(output)
            assert child.measurement is not None
            keys = child.measurement.groups
            frame = recognise(name)
            grouping = stage("grouping")
            grouping.__enter__()
            projected = child.measurement.ra_method == "projected"
            if projected:
                balances = recognition(
                    values["bel_current"].to_numpy(),
                    values["ra_current"].to_numpy(),
                    values["ri_bel_current"].to_numpy(),
                    values["ri_ra_current"].to_numpy(),
                    values["pv_claims"].to_numpy(),
                    values["pv_recoveries"].to_numpy(),
                    np.ones(values.height),
                )
                values = values.with_columns(pl.Series(n, v) for n, v in balances.items())
            elif frame is not None:
                values = values.join(frame, on="Policy_Number", how="left")
            else:
                zero = np.zeros(1)
                for n in recognition(zero, zero, zero, zero, zero, zero, np.ones(1)):
                    values = values.with_columns(pl.lit(0.0).alias(n))
            if rolling and name != OPENING:
                for n in NB_PERIOD:
                    if n not in values.columns:
                        values = values.with_columns(pl.lit(0.0).alias(n))
            numeric = [n for n in values.columns if n != "Policy_Number"]
            profitable = pl.lit("other")
            if child.measurement.measurement_model == "VFA":
                profitable = (
                    pl.when(pl.col("profitability") == "no_significant_possibility")
                    .then(pl.col("profitability"))
                    .otherwise(profitable)
                )
            threshold = run_factory(child.config).nsp_threshold(child.contexts["be"].params)
            if threshold is not None:
                assert child.points is not None
                field, fraction = threshold
                keys = keys.with_columns((child.points.frame[field] * fraction).alias("_nsp_limit"))
                profitable = (
                    pl.when(-pl.col("recognition_fcf") >= pl.col("_nsp_limit"))
                    .then(pl.lit("no_significant_possibility"))
                    .otherwise(pl.lit("other"))
                )
            values = keys.join(values, on="Policy_Number", how="left").with_columns(
                pl.col(numeric).fill_null(0.0),
                pl.when(
                    pl.col("recognised_new_business") & pl.lit(not (rolling and name == OPENING))
                )
                .then(
                    pl.when(pl.col("recognition_fcf").fill_null(0) > 0)
                    .then(pl.lit("onerous"))
                    .otherwise(profitable)
                )
                .otherwise(pl.col("profitability"))
                .alias("profitability"),
            )
            if threshold is not None:
                values = values.drop("_nsp_limit")
            # Logical grouping across the whole policy result (one row/policy), independent
            # of physical batches. Month grids remain bounded within _assess.
            recognised = values.filter(pl.col("recognised"))
            if captured is not None:
                captured[(code, name)] = values
            group = group_sum(recognised, GROUP_KEYS, numeric, count="policies")
            if projected:
                group = group.with_columns(
                    (-pl.col("recognition_fcf")).clip(lower_bound=0).alias("csm_at_recognition"),
                    pl.col("recognition_fcf").clip(lower_bound=0).alias("loss_component"),
                )
            grouping.__exit__(None, None, None)
            with stage("writing"):
                sink = CsvSink(folder)
                for kind, table in (("policy_output", values), ("group_output", group)):
                    name_ = file_name(code, self.name, kind)
                    files.append(sink.write_table(name_, with_column_names(table)))
            metrics = {
                n: float(group[n].sum())
                for n in (
                    "bel_current",
                    "ra_current",
                    "csm_at_recognition",
                    "loss_component",
                    "ri_bel_current",
                    "ri_ra_current",
                    "ri_csm_at_recognition",
                    "loss_recovery_component",
                )
            }
            if case is None:
                baseline = metrics
            row: dict[str, Any] = {
                "Product": code,
                "Case": name,
                **metrics,
                **{f"{n}_change": v - baseline[n] for n, v in metrics.items()},
                **{
                    f"{n}_change_pct": (v - baseline[n]) / baseline[n] * 100
                    if baseline[n]
                    else (0.0 if v == 0 else None)
                    for n, v in metrics.items()
                },
            }
            if note := currency_note(code, name, book_currency(child), book_currency(report)):
                row |= {n: None for n in row if n.endswith(("_change", "_change_pct"))}
                notes.append(note)
            impacts.append(row)
        return RunResult(
            self.name,
            tuple(files),
            {code: kernel.identity},
            {},
            tuple(notes),  # the caller adds those of the report
            ctx.diagnostics,
            cache_hits={code: kernel.cache_hit},
        ), impacts
