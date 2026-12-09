"""Stress capital I: one compiled product, checked cases, bounded batch measures."""

import time
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType

import numba
import numpy as np
import polars as pl

from avk.assumptions.lowering import lower
from avk.model.data import ModelPoints
from avk.model.emit.common import BLOCK
from avk.model.executor import Batch, KernelInputs, OutputRequest, project
from avk.model.kernel import Kernel
from avk.model.measures.stress import (
    Array,
    combine,
    cost_and_pv,
    operational,
    stress_modules,
)
from avk.outputs.names import file_name
from avk.outputs.sinks import CsvSink
from avk.products.diagnostics import ProjectionRecorder
from avk.products.registry import ProductFactory
from avk.runs.capital_settings import CapitalSettings, discount_curve
from avk.runs.cases import case_parameters
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.compile import product_ir, product_kernel
from avk.runs.context import RunContext, RunResult
from avk.runs.measurement import declare_run, risk_capital
from avk.runs.registry import RunType
from avk.runs.stages import clocked, projected, stage
from avk.runs.valuation import _write_dumps
from avk.runs.valuation import kernel_label as _label
from avk.runtime.errors import ConfigError, OutputError

# Policy grids held at once by a capital run (base sources plus each revaluation's BEL).
CHUNK_BYTES = 512 * 1024 * 1024
METRICS = {
    "diversified": "diversified_capital",
    "combined": "combined_capital",
    "operational": "operational_risk",
    "total": "total_capital",
    "cost_of_capital": "cost_of_capital",
    "pv_cost_of_capital": "pv_cost_of_capital",
}
SCOPE_METRICS = ("undiversified", "diversified", "diversification_benefit")


def _scope_measures(
    settings: CapitalSettings, modules: dict[str, Array], full: Array
) -> dict[str, Array]:
    output = {}
    for scope, indices in settings.scopes:
        stack = np.stack([modules[settings.labels[i]] for i in indices], axis=-1)
        undiversified = stack.sum(axis=-1)
        diversified = (
            full
            if scope == "full"
            else combine(stack, settings.correlation[np.ix_(indices, indices)], 0)["diversified"]
        )
        output[f"undiversified_{scope}"] = undiversified
        output[f"diversified_{scope}"] = diversified
        output[f"diversification_benefit_{scope}"] = undiversified - diversified
    return output


@dataclass
class _CapitalTotals:
    risks: dict[str, Array]
    measures: dict[str, Array]
    premiums: Array
    bel: Array
    rates: Array | None = None  # the validated monthly discount curve, resolved once per product


def _capital_frame(totals: dict[str, Array], measures: dict[str, Array]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "Projection_Step": np.arange(len(next(iter(totals.values())))),
            **{f"capital_{r}": v for r, v in totals.items()},
            **{METRICS[m]: v for m, v in measures.items()},
        }
    )


def _diagnostic(
    path: Path, columns: dict[str, Array], ids: Array, months: int, append: bool
) -> None:
    """One wide row per policy-month, one column per grid, appended block by block."""
    if not columns:
        return
    frame = pl.DataFrame(
        {
            "Policy_Number": np.repeat(ids, months),
            "Projection_Step": np.tile(np.arange(months), len(ids)),
            **{name: grid.reshape(-1) for name, grid in columns.items()},
        }
    )
    with path.open("ab" if append else "wb") as stream:
        frame.write_csv(stream, include_header=not append)


def _lower_batch(
    report: CheckReport, kernel: Kernel, parameters: Mapping[str, float | Array], lo: int, hi: int
) -> KernelInputs:
    assert report.points is not None and report.scenarios is not None
    with stage("lowering"):
        points = ModelPoints(report.points.frame.slice(lo, hi - lo), report.points.fields)
        return lower(report.contexts, points, report.scenarios, kernel, parameters)


def _columns(kernel: Kernel, factory: ProductFactory, combined: bool) -> dict[str, str]:
    return {
        name: _label(kernel, column, basis)
        for name, (column, basis) in factory.capital_sources().items()
        if (combined or name not in {"bel", "premium_income"})
        and (
            name not in {"claim_stock", "sv"}
            or (column, basis) in kernel.layout.keys
            or (column, None) in kernel.layout.keys
        )
    }


def _blocks_per_call(grids: int, months: int) -> int:
    """Logical blocks projected per call: enough for the drivers to use every thread (they
    run one block per thread), bounded by `CHUNK_BYTES` of policy grids. Never changes a
    number: grids are per policy and every measure is still reduced block by block."""
    per_block = max(1, grids) * BLOCK * months * 8
    threads = int(numba.get_num_threads())  # type: ignore[no-untyped-call]
    return max(1, min(threads, CHUNK_BYTES // per_block))


def _capital_kernel(factory: ProductFactory, device: str, restricted: bool) -> Kernel:
    """One product's kernel for this run. Without diagnostics the run reads only the capital
    sources, so the kernel computes just those and what they read, which agree bit for bit
    with the whole kernel's columns (base and stressed projections alike). Diagnostic dumps
    hold every column, so they use the whole kernel."""
    definition = factory.definition()
    if not restricted:
        return product_kernel(definition, device=device)
    computed = {q.key for q in product_ir(definition).quantities if q.kind != "binding"}
    roots = set()
    for column, basis in factory.capital_sources().values():
        # The source's own basis, else the shared column, as `_label` resolves it.
        for key in ((column, basis), (column, None)):
            if key in computed:
                roots.add(key)
                break
    return product_kernel(definition, device=device, outputs=roots)


def _grids(
    kernel: Kernel,
    inputs: KernelInputs,
    names: dict[str, str],
    *,
    batch_size: int,
    recorder: ProjectionRecorder | None = None,
    offset: int = 0,
) -> dict[str, Array]:
    grids = {name: np.empty((inputs.policies, inputs.months)) for name in names}

    def receive(batch: Batch) -> None:
        for name, label in names.items():
            grids[name][batch.start : batch.stop] = batch.grids[0, batch.columns.index(label)]
        if recorder is not None:
            recorder.add(replace(batch, start=batch.start + offset, stop=batch.stop + offset))

    with stage("projection"):
        projected(kernel.identity, inputs.policies)
        project(
            kernel,
            inputs,
            OutputRequest(
                grids=tuple(names.values()), batch_size=batch_size, diagnostics=recorder is not None
            ),
            on_batch=receive,
        )
    return grids


class StressCapital(RunType):
    name = "StressCapital"
    parameters = MappingProxyType({"mask_step0_reserve": 0.0})

    def execute(self, ctx: RunContext) -> RunResult:
        with clocked() as clock:
            result = self._execute(ctx)
        return replace(result, timings={**result.timings, **clock.timings()})

    def _execute(self, ctx: RunContext) -> RunResult:
        begun = time.perf_counter()
        with stage("validation"):
            report = check(ctx.config, root=ctx.root, dump_inputs=ctx.diagnostics)
        declare_run("Stress capital", report, ("Product",))
        products = report.products or {ctx.config.products_to_run[0]: report}
        if ctx.write_policy_capital and (
            len(products) != 1
            or run_factory(next(iter(products.values())).config).policy_capital_output is None
            or report.capital_settings is None
            or not {"nonfinancial", "nonhedgeable"} <= dict(report.capital_settings.scopes).keys()
        ):
            raise ConfigError(
                "Policy capital export requires a single supported product and nonfinancial "
                "and nonhedgeable scopes"
            )
        kernels = {
            code: _capital_kernel(
                run_factory(child.config), child.config.device, ctx.diagnostics is None
            )
            for code, child in products.items()
        }
        files: list[Path] = []
        months = ctx.config.projection_term * 12
        portfolio = _CapitalTotals({}, {}, np.zeros(months), np.zeros(months))
        rows = []
        try:
            for code, child in products.items():
                output, totals = self._product(ctx, report, child, code, kernels[code])
                files.extend(output)
                if report.capital_settings is not None:
                    for target, source in (
                        (portfolio.risks, totals.risks),
                        (portfolio.measures, totals.measures),
                    ):
                        for key, value in source.items():
                            target[key] = target.get(key, np.zeros_like(value)) + value
                    portfolio.premiums = portfolio.premiums + totals.premiums
                    portfolio.bel = portfolio.bel + totals.bel
                    portfolio.rates = totals.rates
                    step = run_factory(child.config).capital_step
                    rows.append(self._impact(code, totals.measures, step))
            settings = report.capital_settings
            if settings is not None:
                if len(products) > 1:
                    if settings.aggregation == "portfolio":
                        portfolio.measures.update(
                            combine(
                                np.stack([portfolio.risks[r] for r in settings.labels], axis=-1),
                                settings.correlation,
                                settings.floor,
                            )
                        )
                        portfolio.measures["operational"] = operational(
                            portfolio.premiums,
                            portfolio.bel,
                            settings.premium_charge,
                            settings.bel_charge,
                        )
                        portfolio.measures["total"] = (
                            portfolio.measures["combined"] + portfolio.measures["operational"]
                        )
                        assert portfolio.rates is not None  # check proved the curves identical
                        portfolio.measures.update(
                            cost_and_pv(
                                portfolio.measures["total"],
                                portfolio.rates,
                                settings.rate,
                                settings.loading,
                            )
                        )
                    files.append(
                        CsvSink(ctx.output).write_table(
                            file_name("Portfolio", self.name, "aggregate_output"),
                            _capital_frame(portfolio.risks, portfolio.measures),
                        )
                    )
                    rows.append(self._impact("Portfolio", portfolio.measures))
                base_rows = [
                    {
                        "Product": row["Product"],
                        "Case": "Base",
                        **{k: 0.0 for k in row if k not in ("Product", "Case")},
                    }
                    for row in rows
                ]
                impact = []
                for row in base_rows + rows:
                    changes = {
                        f"{k}_change": v for k, v in row.items() if k not in ("Product", "Case")
                    }
                    percentages = {
                        f"{k}_change_pct": 0.0 if v == 0 else None
                        for k, v in row.items()
                        if k not in ("Product", "Case")
                    }
                    impact.append({**row, **changes, **percentages})
                files.append(CsvSink(ctx.output).write_table("cases_impact", pl.DataFrame(impact)))
        except OSError as exc:
            raise OutputError(f"Cannot write stress-capital outputs: {exc}") from exc
        return RunResult(
            self.name,
            tuple(files),
            {c: k.identity for c, k in kernels.items()},
            {"total": time.perf_counter() - begun},
            tuple(report.notes),
            ctx.diagnostics,
            cache_hits={c: k.cache_hit for c, k in kernels.items()},
        )

    @staticmethod
    def _impact(code: str, totals: dict[str, Array], step: int = 1) -> dict[str, str | float]:
        metrics = {
            METRICS[r]: float(totals[r][step])
            for r in ("combined", "operational", "total", "cost_of_capital", "pv_cost_of_capital")
        }
        return {"Product": code, "Case": "StressCapital", **metrics}

    def _product(
        self,
        ctx: RunContext,
        report: CheckReport,
        base: CheckReport,
        code: str,
        kernel: Kernel,
    ) -> tuple[list[Path], _CapitalTotals]:
        assert base.points is not None and base.scenarios is not None
        months, policies = base.config.projection_term * 12, base.points.frame.height
        settings = report.capital_settings
        factory = run_factory(base.config)
        step = factory.capital_step
        names = _columns(kernel, factory, settings is not None)
        rates = None
        if settings is not None:
            rates = discount_curve(base, settings.curve)  # one curve for every block
        prepared = {"Base": base}
        run_parameters = {"Base": {**self.parameters, **case_parameters(None, months)}}
        recorders = {}
        if ctx.diagnostics is not None:
            for name in ("Base", *(s.name for s in report.stresses if s.method == "revaluation")):
                recorders[name] = factory.diagnostics().projection_recorder(
                    base.points.frame["Policy_Number"].cast(pl.String), base.config.batch_size
                )
        for stress, case in zip(report.stresses, report.cases, strict=True):
            child = report.case_reports[case.name]
            child = child.products[code] if child.products else child
            assert child.points is not None and child.scenarios is not None
            if stress.method == "revaluation":
                parameters = {**self.parameters, **case_parameters(case, months)}
                prepared[case.name] = child
                run_parameters[case.name] = parameters
                if ctx.diagnostics is not None:
                    _write_dumps(
                        ctx.diagnostics / case.name / code,
                        {
                            **child.dumps,
                            "case_parameters": pl.DataFrame(
                                {
                                    "Projection_Step": np.arange(months),
                                    **{
                                        k: np.broadcast_to(np.asarray(v, np.float64), (months,))
                                        for k, v in parameters.items()
                                    },
                                }
                            ),
                            "scenarios": pl.DataFrame(
                                {k: v[0] for k, v in child.scenarios.variables.items()}
                            ),
                        },
                    )
        risks = list(dict.fromkeys(stress.risk for stress in report.stresses))
        modules = settings.modules if settings else ()
        lapse_risks = (
            []
            if modules
            else [r for r in risks if r.casefold() in ("lapse up", "lapse down", "mass lapse")]
        )
        if lapse_risks:
            risks.append("lapse")
        risks.extend(f"module_{name}" for name, _, _ in modules)
        if settings is not None:
            risks.extend(
                f"{metric}_{scope}" for scope, _ in settings.scopes for metric in SCOPE_METRICS
            )
        totals = {risk: np.zeros(months) for risk in risks}
        slices: dict[str, list[Array]] = {risk: [] for risk in risks}
        revaluations = [
            case.name
            for stress, case in zip(report.stresses, report.cases, strict=True)
            if stress.method == "revaluation"
        ]
        liabilities: dict[str, list[Array]] = (
            {name: [] for name in ("Base", *revaluations)} if modules else {}
        )
        measures: dict[str, Array] = {}
        measure_slices: dict[str, list[Array]] = {}
        if settings is not None:
            for metric in (
                "diversified",
                "combined",
                "operational",
                "total",
                "cost_of_capital",
                "pv_cost_of_capital",
            ):
                measures[metric] = np.zeros(months)
                if settings.aggregation == "policy":
                    measure_slices[metric] = []
        portfolio_premiums, portfolio_bel = np.zeros(months), np.zeros(months)
        ctx.output.mkdir(parents=True, exist_ok=True)
        diagnostic = None
        if ctx.diagnostics is not None:
            folder = ctx.diagnostics / code
            folder.mkdir(parents=True, exist_ok=True)
            diagnostic = folder / "stress_capital.csv"
        # Diagnostic batches carry every kernel column, so they keep one block per call.
        chunk = BLOCK * (
            1 if recorders else _blocks_per_call(len(names) + len(revaluations), months)
        )
        start = stop = 0
        chunk_grid: dict[str, Array] = {}
        chunk_shocked: dict[str, Array] = {}
        # A logical block is invariant to physical Batch_Size. Never keep whole-book grids:
        # each projection call covers a bounded chunk of whole logical blocks (so the drivers
        # can run its blocks in parallel), and every measure is still reduced block by block.
        for lo in range(0, policies, BLOCK):
            hi = min(lo + BLOCK, policies)
            if lo >= stop:
                start, stop = lo, min(lo + chunk, policies)
                chunk_grid = _grids(
                    kernel,
                    _lower_batch(base, kernel, run_parameters["Base"], start, stop),
                    names,
                    batch_size=base.config.batch_size,
                    recorder=recorders.get("Base"),
                    offset=start,
                )
                chunk_shocked = {
                    name: _grids(
                        kernel,
                        _lower_batch(prepared[name], kernel, run_parameters[name], start, stop),
                        {"bel_pp": names["bel_pp"]},
                        batch_size=base.config.batch_size,
                        recorder=recorders.get(name),
                        offset=start,
                    )["bel_pp"]
                    for name in revaluations
                }
            rows = slice(lo - start, hi - start)
            grid = {name: values[rows] for name, values in chunk_grid.items()}
            inforce = grid["lives_end"]
            if code.endswith("_RIDER"):
                inforce = inforce + grid["maturities"] + grid.get("claim_stock", 0.0)
            with stage("measurement"):
                capital = risk_capital(
                    report.stresses,
                    report.cases,
                    grid,
                    grid["bel_pp"],
                    inforce,
                    {name: chunk_shocked[name][rows] for name in revaluations},
                    lapse=bool(lapse_risks),
                )
                by_module = stress_modules(capital, modules)
                capital.update({f"module_{name}": value for name, value in by_module.items()})
                measured: dict[str, Array] = {}
                if settings is not None:
                    bel = -grid["bel"] if factory.capital_bel_sign == -1 else grid["bel"]
                    if settings.aggregation == "policy":
                        combined = by_module if modules else capital
                        measured.update(
                            combine(
                                np.stack([combined[r] for r in settings.labels], axis=-1),
                                settings.correlation,
                                settings.floor,
                            )
                        )
                        capital.update(
                            _scope_measures(settings, by_module, measured["diversified"])
                        )
                        measured["operational"] = operational(
                            grid["premium_income"],
                            bel,
                            settings.premium_charge,
                            settings.bel_charge,
                        )
                        measured["total"] = measured["combined"] + measured["operational"]
                        assert rates is not None
                        measured.update(
                            cost_and_pv(measured["total"], rates, settings.rate, settings.loading)
                        )
                    else:
                        portfolio_premiums = portfolio_premiums + np.nansum(
                            grid["premium_income"], axis=0
                        )
                        portfolio_bel = portfolio_bel + np.nansum(bel, axis=0)
            ids = base.points.frame["Policy_Number"][lo:hi].cast(pl.String).to_numpy()
            # Undefined (0/0) expired-policy tails stay NaN in the policy grids, as in the old
            # model, and every reduction skips them. Those months carry no in-force, so the
            # skipped cells hold no capital under either aggregation method.
            for risk, values in capital.items():
                totals[risk] = totals[risk] + np.nansum(values, axis=0)
                slices[risk].append(values[:, step].copy())
            for metric, values in measured.items():
                measures[metric] = measures[metric] + np.nansum(values, axis=0)
                measure_slices[metric].append(values[:, step].copy())
            if liabilities:
                liabilities["Base"].append(grid["bel_pp"][:, step].copy())
                for name in revaluations:
                    liabilities[name].append(chunk_shocked[name][rows, step].copy())
            if diagnostic is not None:
                _diagnostic(
                    diagnostic, {f"capital_{r}": v for r, v in capital.items()}, ids, months, lo > 0
                )
                _diagnostic(
                    diagnostic.with_name("stress_measures.csv"),
                    {METRICS[m]: v for m, v in measured.items()},
                    ids,
                    months,
                    lo > 0,
                )
        if settings is not None and settings.aggregation == "portfolio":
            measures.update(
                combine(
                    np.stack([totals[r] for r in settings.labels], axis=-1),
                    settings.correlation,
                    settings.floor,
                )
            )
            measures["operational"] = operational(
                portfolio_premiums, portfolio_bel, settings.premium_charge, settings.bel_charge
            )
            measures["total"] = measures["combined"] + measures["operational"]
            assert rates is not None
            measures.update(cost_and_pv(measures["total"], rates, settings.rate, settings.loading))
        with stage("writing"):
            sink = CsvSink(ctx.output)
            aggregate = sink.write_table(
                file_name(code, "StressCapital", "aggregate_output"),
                _capital_frame(totals, measures),
            )
            policy = pl.DataFrame(
                {
                    "Policy_Number": base.points.frame["Policy_Number"],
                    **{f"capital_{r}": np.concatenate(v) for r, v in slices.items()},
                    **{METRICS[m]: np.concatenate(v) for m, v in measure_slices.items()},
                    **{f"liability_{name}": np.concatenate(v) for name, v in liabilities.items()},
                }
            )
            seriatim = sink.write_table(file_name(code, "StressCapital", "seriatim_output"), policy)
            files = [aggregate, seriatim]
            if ctx.write_policy_capital:
                assert factory.policy_capital_output is not None
                files.append(
                    sink.write_table(
                        factory.policy_capital_output,
                        policy.select(
                            "Policy_Number",
                            pl.col("capital_diversified_nonfinancial").alias(
                                "Nonfinancial_Capital"
                            ),
                            pl.col("capital_diversified_nonhedgeable").alias(
                                "Nonhedgeable_Capital"
                            ),
                        ),
                    )
                )
            if ctx.diagnostics is not None:
                for name, recorder in recorders.items():
                    _write_dumps(ctx.diagnostics / name / code, recorder.dumps())
        return files, _CapitalTotals(totals, measures, portfolio_premiums, portfolio_bel, rates)
