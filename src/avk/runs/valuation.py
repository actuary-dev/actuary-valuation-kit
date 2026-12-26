"""Project the book and write valuation outputs.

The input gate is `check`'s, so `check` and `run` validate the same declared inputs. The
aggregate is summed in the kernel; the seriatim file (one row per policy) is sliced in the
kernel at the steps the schema names; the per-policy-month file (`Output_seriatim_cf_flag` 1)
is streamed batch by batch; `--diagnostics` writes every column of every policy-month (of the
first scenario), plus the input dumps `check --dump-inputs` writes. A deterministic run
projects a single path; a supplied scenario set projects every path in the
same kernel call and leads each file with a `Scenario` column. Product-generic: names come
from the factory. A Valuation keeps the net reserve at the valuation instant
(`mask_step0_reserve` is 0).
"""

import time
from collections.abc import Mapping
from contextlib import ExitStack
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import gettempdir
from types import MappingProxyType

import numpy as np
import numpy.typing as npt
import polars as pl
from numba import get_num_threads

from avk.assumptions.lowering import lower
from avk.esg.base import DeferredScenarios
from avk.model.data import ModelPoints
from avk.model.emit.common import BLOCK
from avk.model.executor import (
    Batch,
    KernelInputs,
    OutputRequest,
    PathTile,
    Projection,
    path_tiles,
    project,
)
from avk.model.fingerprint import DIGEST_POLICIES, InputDigests
from avk.model.kernel import Kernel
from avk.outputs.names import file_name, with_column_names
from avk.outputs.schema import CALENDAR, POLICY, STEP, OutputSchema
from avk.outputs.sinks import CsvSink, CsvStream, PathFragments
from avk.outputs.typed import typed_for
from avk.outputs.writers import (
    append_aggregate,
    append_seriatim,
    write_per_policy_month,
    write_scenario_summary,
)
from avk.products.registry import ProductFactory
from avk.runs import machine
from avk.runs.batching import batch_size, compute_chunk
from avk.runs.blocks import side_by_side
from avk.runs.cases import (
    Case,
    case_parameters,
    currency_note,
    impact_rows,
    undefined_headlines,
)
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.compile import product_kernel
from avk.runs.config import RunConfig
from avk.runs.context import RunContext, RunResult
from avk.runs.estimates import record_workload
from avk.runs.partition import ACTIVE as PARTITION
from avk.runs.partition import OnBlock, ProductLayout
from avk.runs.registry import RunType
from avk.runs.resources import MIB, SHARDING, Machine, ResourcePlan, ValuationShape, plan_run
from avk.runs.scenario_statistics import summarize
from avk.runs.scope import book_currency
from avk.runs.scratch import ScratchArray
from avk.runs.stages import clocked, stage
from avk.runs.stages import projected as count_projection
from avk.runtime.errors import ConfigError, OutputError
from avk.runtime.progress import ACTIVE

BASE = "Base"
Array = npt.NDArray[np.float64]
# Most memory one batch of a supplemental grid report may hold.
REPORT_GRID_BYTES = 256 * 2**20


def report_batch_size(configured: int, paths: int, columns: int, months: int) -> int:
    """Policies per batch when only a grid report needs grids: at most one logical block,
    and few enough that its float64 path-by-policy-by-month grids fit the budget."""
    per_policy = max(1, paths * columns * months * 8)
    return max(1, min(configured, BLOCK, REPORT_GRID_BYTES // per_policy))


def kernel_label(kernel: Kernel, column: str, basis: str | None) -> str:
    """The kernel column an output entry reads: its basis's own, else the shared one."""
    for key in ((column, basis), (column, None)):
        if key in kernel.layout.keys:
            return kernel.columns[kernel.layout.keys.index(key)]
    raise ConfigError(f"Output column {column} on basis {basis} is not computed by the kernel")


def valuation_run_parameters(
    cfg: RunConfig,
    parameters: Mapping[str, float | npt.NDArray[np.float64]] | None = None,
) -> dict[str, float | npt.NDArray[np.float64]]:
    """The run parameters a Valuation projects with: the run type's own, then the case's
    (`parameters`; None for the base, whose case parameters are neutral)."""
    months = cfg.projection_term * 12
    return {
        **Valuation.parameters,
        **(parameters or case_parameters(None, months, dynamic_lapse=cfg.dynamic_lapse)),
    }


def _write_dumps(folder: Path, dumps: Mapping[str, pl.DataFrame]) -> None:
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for stem, frame in dumps.items():
            frame.write_parquet(folder / f"{stem}.parquet")
    except OSError as exc:
        raise OutputError(f"Cannot write diagnostics to {folder}: {exc}") from exc


@dataclass(frozen=True)
class _Prepared:
    ctx: RunContext
    report: CheckReport
    case: Case | None
    kernel: Kernel
    schema: OutputSchema
    request: OutputRequest
    entries: dict[str, str]
    keyed: dict[str, str]
    sliced: dict[str, tuple[str, int]]
    extra_slices: dict[str, tuple[str, int]]
    report_labels: dict[str, str]
    ratio_labels: dict[str, tuple[str, str, float]]
    shape: ValuationShape
    seconds: float


class Valuation(RunType):
    name = "Valuation"
    parameters = MappingProxyType({"mask_step0_reserve": 0.0})

    def execute(self, ctx: RunContext) -> RunResult:
        """Run the valuation; its timings add exclusive stage seconds (`stage_*`) and work
        counts (`count_*`) to the earlier `gate`, `compile`, `overhead` and `project`."""
        with clocked() as clock:
            try:
                result = self._execute(ctx)
            finally:
                audit = ACTIVE.get()
                if audit is not None and "resources" in audit.record:
                    record = audit.record["resources"]
                    peak = machine.peak_working_set()
                    record["peak_working_set"] = peak
                    record["excess"] = None if peak is None else max(0, peak - record["memory"])
        return replace(result, timings={**result.timings, **clock.timings()})

    def _execute(self, ctx: RunContext) -> RunResult:
        begun = time.perf_counter()
        with stage("validation"):
            report = check(ctx.config, root=ctx.root, dump_inputs=ctx.diagnostics)
        record_workload(report)
        if ctx.config.cases is not None:
            return self._execute_cases(ctx, report, begun)
        gate = time.perf_counter() - begun
        if not report.products:
            item = self._prepare(ctx, report)
            return self._execute_product(item, self._plan(ctx, [item])[0], gate)
        prepared = []
        for code, child in report.products.items():
            product_ctx = replace(
                ctx,
                config=child.config,
                diagnostics=ctx.diagnostics / code if ctx.diagnostics is not None else None,
            )
            prepared.append(self._prepare(product_ctx, child))
        plans = self._plan(ctx, prepared)
        results = [
            self._execute_product(item, plan, 0.0)
            for item, plan in zip(prepared, plans, strict=True)
        ]
        return RunResult(
            self.name,
            tuple(path for result in results for path in result.files),
            {code: identity for result in results for code, identity in result.kernels.items()},
            {
                "gate": gate,
                **{
                    f"{code}.{name}": seconds
                    for code, result in zip(report.products, results, strict=True)
                    for name, seconds in result.timings.items()
                },
            },
            tuple(dict.fromkeys(note for result in results for note in result.notes)),
            ctx.diagnostics,
            cache_hits={code: hit for result in results for code, hit in result.cache_hits.items()},
        )

    def _execute_cases(self, ctx: RunContext, report: CheckReport, begun: float) -> RunResult:
        products = report.products or {ctx.config.products_to_run[0]: report}
        # check has resolved and validated every case before compiling or writing outputs.
        cases = report.cases
        factories = {code: run_factory(child.config) for code, child in products.items()}
        kernels = {
            code: product_kernel(factories[code].definition(), device=child.config.device)
            for code, child in products.items()
        }
        files: list[Path] = []
        rows: list[dict[str, object]] = []
        results: list[RunResult] = []
        baselines: dict[str, dict[str, float | None]] = {}
        currencies: dict[str, str | None] = {}
        undefined: list[str] = []
        prepared = []
        for case in (None, *cases):
            name = case.name if case is not None else BASE
            for code in products:
                checked_case = report.case_reports[name] if case is not None else report
                inputs = checked_case.products[code] if checked_case.products else checked_case
                destination = ctx.output / name if case is not None else ctx.output
                diagnostics = ctx.diagnostics
                if diagnostics is not None:
                    diagnostics = diagnostics / name / code
                product_ctx = replace(
                    ctx, config=inputs.config, output=destination, diagnostics=diagnostics
                )
                prepared.append(self._prepare(product_ctx, inputs, case, kernels[code]))
        plans = self._plan(ctx, prepared)
        for item, plan in zip(prepared, plans, strict=True):
            case = item.case
            name = case.name if case is not None else BASE
            code = item.ctx.config.products_to_run[0]
            result = self._execute_product(item, plan, 0.0)
            results.append(result)
            files.extend(result.files)
            aggregate = next(
                path
                for path in result.files
                if path.name.startswith(f"{code}_{name}_aggregate_output")
            )
            baseline = baselines.get(code)
            currency = book_currency(item.report)
            if baseline is None:
                currencies[code] = currency
            elif note := currency_note(code, name, currency, currencies[code]):
                baseline = dict.fromkeys(baseline)
                undefined.append(note)
            added, values = impact_rows(aggregate, factories[code], name, baseline)
            rows.extend(added)
            undefined += undefined_headlines(factories[code], name, values)
            if case is None:
                baselines[code] = values
        impact = ctx.output / "cases_impact.csv"
        pl.DataFrame(rows, infer_schema_length=None).write_csv(impact)
        files.append(impact)
        return RunResult(
            self.name,
            tuple(files),
            {code: kernel.identity for code, kernel in kernels.items()},
            {"total": time.perf_counter() - begun},
            tuple(dict.fromkeys((*undefined, *(n for result in results for n in result.notes)))),
            ctx.diagnostics,
            cache_hits={code: kernel.cache_hit for code, kernel in kernels.items()},
        )

    def _plan(self, ctx: RunContext, prepared: list[_Prepared]) -> tuple[ResourcePlan, ...]:
        """Plan every product and case together, before any is projected. What the input check
        holds is counted once, however many cases share it."""
        seen: set[int] = set()

        def unique(value: object, size: int | float) -> int:
            if id(value) in seen:
                return 0
            seen.add(id(value))
            return int(size)

        shapes = []
        for item in prepared:
            report = item.report
            assert report.points is not None and report.scenarios is not None
            frame = report.points.frame
            mapping = report.prepared_mapping
            staged = unique(mapping, len(mapping)) if mapping is not None else 0
            book = unique(frame, frame.estimated_size() if mapping is None else 0)
            tables = sum(unique(t.values, t.values.nbytes) for t in report.tables.values())
            tables += sum(
                unique(f, f.estimated_size())
                for f in (*report.companions.values(), *report.dumps.values())
            )
            if not item.shape.generated:
                tables += sum(unique(a, a.nbytes) for a in report.scenarios.variables.values())
            batch = staged * min(frame.height, item.ctx.config.batch_size) // max(1, frame.height)
            shapes.append(
                replace(item.shape, book=book, tables=tables, staged=staged, validation_batch=batch)
            )
        temporary = Path(gettempdir())
        limits = Machine(
            machine.total_memory(),
            machine.available_memory(),
            machine.open_file_limit(),
            machine.free_disk(ctx.output),
            machine.free_disk(temporary),
            machine.same_drive(ctx.output, temporary),
        )
        request = ctx.config.output_request
        sharding = SHARDING.get()
        combine = PARTITION.get() is not None and sharding is None
        plan = plan_run(
            shapes,
            limits,
            sharding=sharding,
            combine=combine,
            memory_budget=request.memory_budget_mib * MIB
            if request and request.memory_budget_mib
            else None,
            disk_budget=request.disk_budget_mib * MIB
            if request and request.disk_budget_mib is not None
            else None,
        )
        audit = ACTIVE.get()
        if audit is not None:
            audit.record["resources"] = {
                **asdict(plan),
                "memory": plan.memory,
                "output": plan.output,
            }
        return plan.workers if sharding is not None else plan.products

    def _prepare(
        self,
        ctx: RunContext,
        report: CheckReport,
        case: Case | None = None,
        kernel: Kernel | None = None,
    ) -> _Prepared:
        begun = time.perf_counter()
        cfg = ctx.config
        factory = run_factory(cfg)
        assert report.points is not None and report.scenarios is not None
        months = cfg.projection_term * 12
        path_count = len(report.scenarios.ids)
        kernel = kernel or product_kernel(factory.definition(), device=cfg.device)
        schema: OutputSchema = factory.valuation_output_schema(cfg.run_type, report.points.frame)
        entries = {
            output: kernel_label(kernel, column, basis) for output, column, basis in schema.entries
        }
        keyed = {
            output: kernel_label(kernel, column, basis)
            for output, column, basis in schema.keys
            if column not in (POLICY, STEP, CALENDAR)
        }
        output_request = cfg.output_request
        aggregate_only = output_request is not None and output_request.aggregate_only
        if aggregate_only and ctx.diagnostics is not None:
            raise ConfigError(
                "Output_Request Aggregate_Only writes no per-policy values; run without "
                "diagnostics or set Aggregate_Only to false"
            )
        sliced = (
            {}
            if aggregate_only
            else {
                output: (kernel_label(kernel, column, basis), step)
                for output, column, basis, step in schema.seriatim
            }
        )
        extra_slices = (
            {}
            if aggregate_only
            else {
                output: (kernel_label(kernel, column, basis), step)
                for output, (column, basis, step) in factory.valuation_extra_slices(
                    report.scenarios
                ).items()
            }
        )
        detail = cfg.output_seriatim_cf_flag == 1
        rows = tuple(dict.fromkeys((*keyed.values(), *entries.values()))) if detail else ()
        grid_report = (
            None
            if aggregate_only
            else factory.valuation_grid_report(
                cfg.run_type, report.scenarios, report.tables, months
            )
        )
        report_labels = (
            {name: kernel_label(kernel, name, basis) for name, basis in grid_report.columns.items()}
            if grid_report is not None
            else {}
        )
        output_batch_size = batch_size(cfg)
        if report_labels and not detail and ctx.diagnostics is None:
            output_batch_size = report_batch_size(
                output_batch_size, path_count, len(report_labels), months
            )
        ratios = factory.aggregate_ratios(schema)
        ratio_labels = {
            output: (kernel_label(kernel, num, basis), kernel_label(kernel, den, basis), sign)
            for output, (num, den, basis, sign) in ratios.items()
        }
        aggregate_labels = tuple(
            dict.fromkeys(
                (
                    *entries.values(),
                    *(label for num, den, _ in ratio_labels.values() for label in (num, den)),
                )
            )
        )
        diagnostics = ctx.diagnostics is not None
        request = OutputRequest(
            aggregate=aggregate_labels,
            slices=(*sliced.values(), *extra_slices.values()),
            grids=rows if diagnostics else tuple(dict.fromkeys((*rows, *report_labels.values()))),
            diagnostics=diagnostics,
            batch_size=output_batch_size,
        )
        policies = report.points.frame.height
        threads = int(get_num_threads())  # type: ignore[no-untyped-call]
        chunk_size = compute_chunk(cfg, policies, threads)
        supplements_read_slices = (
            type(factory).valuation_supplements is not ProductFactory.valuation_supplements
        )
        # Product reports and diagnostics that read every path at once keep one path tile.
        single_tile = (
            diagnostics
            or grid_report is not None
            or bool(extra_slices)
            or (not aggregate_only and supplements_read_slices)
        )
        scenario_column = int(
            path_count > 1
            or report.scenarios.provenance.get("source") == "parquet"
            or report.scenarios.measure != "deterministic"
        )
        summary = cfg.scenario_summary
        shape = ValuationShape(
            product=factory.code,
            case=case.name if case else BASE,
            aggregate_columns=len(entries) + 1 + scenario_column,
            impact_columns=2 + 3 * len(factory.case_impact_metrics) if cfg.cases else 0,
            seriatim_columns=len(sliced) + 1 + scenario_column if sliced else 0,
            typed=typed_for(ctx.output / "output.csv") is not None,
            statistics=(1 + len(summary.percentiles) + len(summary.cte_levels) if summary else 0),
            threads=threads,
            independent=kernel.layout.independent,
            dependent=len(kernel.columns) - kernel.layout.independent,
            paths=path_count,
            policies=policies,
            months=months,
            aggregate=len(aggregate_labels),
            retained=len(entries) if cfg.scenario_summary is not None else 0,
            slices=len(request.slices),
            grids=len(kernel.columns) if diagnostics else len(request.grids),
            detail_columns=len(schema.keys) + len(schema.entries) + scenario_column
            if detail
            else 0,
            batch=output_batch_size,
            chunk=chunk_size if report.streamed_policies else policies,
            fields=len(kernel.layout.fields),
            scenario_variables=len(kernel.layout.scen_vars),
            streamed=report.streamed_policies,
            single_tile=single_tile,
            generated=isinstance(report.scenarios, DeferredScenarios),
        )
        return _Prepared(
            ctx,
            report,
            case,
            kernel,
            schema,
            request,
            entries,
            keyed,
            sliced,
            extra_slices,
            report_labels,
            ratio_labels,
            shape,
            time.perf_counter() - begun,
        )

    def _execute_product(self, item: _Prepared, plan: ResourcePlan, gate: float) -> RunResult:
        begun = time.perf_counter() - item.seconds
        ctx, report, kernel = item.ctx, item.report, item.kernel
        cfg = ctx.config
        factory = run_factory(cfg)
        assert report.points is not None and report.scenarios is not None
        case_name = item.case.name if item.case is not None else BASE
        schema, request = item.schema, item.request
        entries, keyed = item.entries, item.keyed
        sliced, extra_slices = item.sliced, item.extra_slices
        report_labels, ratio_labels = item.report_labels, item.ratio_labels
        aggregate_labels = request.aggregate
        diagnostics = request.diagnostics
        aggregate_only = cfg.output_request is not None and cfg.output_request.aggregate_only
        detail = cfg.output_seriatim_cf_flag == 1
        policies, months = item.shape.policies, item.shape.months
        chunk_size, output_batch_size = plan.chunk, item.shape.batch
        if report.streamed_policies and chunk_size:
            request = replace(request, batch_size=chunk_size)
        timings = {"gate": gate, "compile": kernel.compile_seconds}
        parameters = case_parameters(item.case, months, dynamic_lapse=cfg.dynamic_lapse)
        # A deferred set generates each path tile when it is projected.
        deferred = report.scenarios if isinstance(report.scenarios, DeferredScenarios) else None
        path_count = len(report.scenarios.ids)
        # The run type's own parameters, then the case's (the base's are neutral).
        run_parameters = valuation_run_parameters(cfg, parameters)
        if ctx.diagnostics is not None and case_name != BASE:
            # A case shares the base's input dumps; it adds what it changes.
            _write_dumps(
                ctx.diagnostics,
                {
                    **report.dumps,
                    "case_parameters": pl.DataFrame(
                        {
                            "Projection_Step": np.arange(months),
                            **{
                                name: np.broadcast_to(np.asarray(value, np.float64), (months,))
                                for name, value in sorted(run_parameters.items())
                            },
                        }
                    ),
                    "scenarios": pl.DataFrame(
                        {name: values[0] for name, values in report.scenarios.variables.items()}
                    ),
                },
            )
        partition = PARTITION.get()
        inputs: KernelInputs | None = None
        if partition is None:
            first_points = (
                ModelPoints(report.points.frame.head(BLOCK), report.points.fields)
                if report.streamed_policies
                else report.points
            )
            with stage("lowering"):
                inputs = lower(
                    report.contexts,
                    first_points,
                    report.scenarios if deferred is None else deferred.tile(0, 1),
                    kernel,
                    run_parameters,
                )
        scenarios = (
            tuple(report.scenarios.ids)
            if path_count > 1
            or report.scenarios.provenance.get("source") == "parquet"
            or report.scenarios.measure != "deterministic"
            else None
        )
        month = cfg.valuation_date.month
        calendar = (month - 1 + np.arange(months)) % 12 + 1

        grid_report = (
            factory.valuation_grid_report(cfg.run_type, report.scenarios, report.tables, months)
            if report_labels
            else None
        )
        sink = CsvSink(ctx.output)
        numbers = report.points.frame["Policy_Number"]
        if not report.streamed_policies:
            numbers = numbers.cast(pl.String)
        recorder = (
            factory.diagnostics().projection_recorder(numbers.cast(pl.String), batch_size(cfg))
            if ctx.diagnostics is not None
            else None
        )
        tiles = path_tiles(path_count, plan.path_tile)
        layout: ProductLayout | None = None
        if partition is not None:
            unsupported = (
                "diagnostics"
                if diagnostics
                else "per-policy-month files (Output_seriatim_cf_flag 1)"
                if detail
                else "product grid reports"
                if grid_report is not None
                else "cases"
                if case_name != BASE
                else None
            )
            layout = ProductLayout(
                product=factory.code,
                case=case_name,
                kernel_identity=kernel.identity,
                policies=policies,
                paths=path_count,
                months=months,
                aggregate=aggregate_labels,
                ratios=tuple((out, *labels) for out, labels in ratio_labels.items()),
                slices=request.slices,
                scenarios=tuple(str(item) for item in report.scenarios.ids),
                unsupported=unsupported,
                path_tile=plan.path_tile,
            )

            book, scenario_set = report.points, report.scenarios

            def project_blocks(paths: PathTile, first: int, stop: int, on_block: OnBlock) -> Array:
                """Policies of blocks `[first, stop)`, in the chunks the one-process route
                lowers; block numbers are global."""
                assert book is not None and scenario_set is not None
                lo, hi = first * BLOCK, min(policies, stop * BLOCK)
                values = np.empty((paths.size, len(request.slices), hi - lo))
                step = chunk_size if report.streamed_policies else hi - lo
                # A deferred set generates the shard's paths alone, as for a path tile.
                generated = None if deferred is None else deferred.tile(paths.start, paths.stop)
                for start in range(lo, hi, step):
                    end = min(hi, start + step)
                    points = ModelPoints(book.frame.slice(start, end - start), book.fields)
                    with stage("lowering"):
                        chunk = lower(
                            report.contexts,
                            points,
                            scenario_set if generated is None else generated,
                            kernel,
                            run_parameters,
                        )

                    def numbered(block: int, partial: Array, base: int = start // BLOCK) -> None:
                        on_block(base + block, partial)

                    part = project(
                        kernel,
                        chunk,
                        request,
                        paths=paths if generated is None else None,
                        on_block=numbered,
                    )
                    values[:, :, start - lo : end - lo] = part.slices
                    del chunk, part
                    if report.streamed_policies:
                        report.release_prepared_pages()
                return values

            def digest_inputs(paths: PathTile, first: int, stop: int) -> dict[str, str]:
                """Fixed chunks, so that no memory setting changes a digest."""
                assert book is not None and scenario_set is not None
                digests = InputDigests(kernel, request)
                one_path = scenario_set if deferred is None else deferred.tile(0, 1)
                hi = min(policies, stop * BLOCK)
                for start in range(first * BLOCK, hi, DIGEST_POLICIES):
                    size = min(hi - start, DIGEST_POLICIES)
                    points = ModelPoints(book.frame.slice(start, size), book.fields)
                    digests.add_policies(
                        lower(report.contexts, points, one_path, kernel, run_parameters)
                    )
                    if report.streamed_policies:
                        report.release_prepared_pages()
                if deferred is None:
                    digests.add_paths(scenario_set.variables, range(paths.start, paths.stop))
                else:
                    step = plan.path_tile or paths.size
                    for start in range(paths.start, paths.stop, step):
                        tile = deferred.tile(start, min(paths.stop, start + step))
                        digests.add_paths(tile.variables, range(len(tile.ids)))
                return digests.result()

            if partition.product(layout, project_blocks, digest_inputs):
                return RunResult(
                    self.name,
                    (),
                    {factory.code: kernel.identity},
                    timings,
                    tuple(report.notes),
                    ctx.diagnostics,
                    cache_hits={factory.code: kernel.cache_hit},
                )
        notes: list[str] = []
        if aggregate_only:
            notes.append(
                "Output_Request Aggregate_Only: per-policy files and product supplements "
                "were not written"
            )
        if len(tiles) > 1:
            notes.append(
                f"Projected {path_count} paths in {len(tiles)} path tiles of up to "
                f"{plan.path_tile} paths"
            )
        files: list[Path] = []
        names = {
            kind: file_name(factory.code, case_name, kind)
            for kind in ("output", "aggregate_output", "scenario_summary", "seriatim_output")
        }
        projected = 0.0
        with ExitStack() as stack:
            streams: dict[str, CsvStream] = {}

            def open_stream(name: str) -> CsvStream:
                if name not in streams:
                    streams[name] = stack.enter_context(sink.open_stream(name))
                return streams[name]

            fragments: PathFragments | None = None
            if detail:
                stream = open_stream(names["output"])
                files.append(sink.path(names["output"]))
                if scenarios is not None and path_count > 1:
                    # Rows of later paths wait as ordered fragments: the file is path-major.
                    fragments = PathFragments(stream)
                    stack.callback(fragments.close)
            first = scenarios is None  # the deterministic path has index 0
            current = tiles[0]
            retained = (
                {output: np.empty((path_count, months)) for output in entries}
                if cfg.scenario_summary is not None
                else None
            )

            def on_batch(batch: Batch) -> None:
                if grid_report is not None:
                    grid_report.add(
                        {
                            name: batch.grids[:, batch.columns.index(label)]
                            for name, label in report_labels.items()
                        }
                    )
                if detail:
                    grid = {
                        label: batch.grids[0, g] if first else batch.grids[:, g]
                        for g, label in enumerate(batch.columns)
                    }
                    with stage("writing"):
                        write_per_policy_month(
                            fragments if fragments is not None else streams[names["output"]],
                            schema,
                            numbers[batch.start : batch.stop],
                            {output: grid[label] for output, label in {**keyed, **entries}.items()},
                            calendar=calendar,
                            scenarios=None
                            if scenarios is None
                            else scenarios[current.start : current.stop],
                            first_path=current.start,
                        )
                if recorder is not None:
                    recorder.add(batch)

            timings["overhead"] = time.perf_counter() - begun + gate
            scratch = stack.enter_context(ScratchArray())
            projection: Projection | None = None
            pending: list[npt.NDArray[np.float64]] = []
            pending_start = 0
            for tile in tiles:
                current = tile
                projection = None
                started = time.perf_counter()
                # Generate a deferred set's tile alone; its inputs then hold only the tile.
                # A combine reads stored contributions and generates nothing.
                tile_scenarios = (
                    None
                    if deferred is None or layout is not None
                    else deferred.tile(tile.start, tile.stop)
                )
                selected = tile if tile_scenarios is None else None
                if partition is None:
                    total = np.zeros((tile.size, len(request.aggregate), months))
                if partition is not None:
                    assert layout is not None
                    # A combine: the stored block contributions, in global block order.
                    projection = partition.projection(layout, tile)
                elif report.streamed_policies:
                    # Continue the tile's total in logical block order across physical
                    # batches. Spill per-policy slices; scratch never scales with the book.
                    projection = None
                    slices = scratch.allocate((tile.size, len(request.slices), policies))
                    pending.clear()
                    pending_start = 0
                    for lo in range(0, policies, chunk_size):
                        hi = min(policies, lo + chunk_size)
                        points = ModelPoints(
                            report.points.frame.slice(lo, hi - lo), report.points.fields
                        )
                        with stage("lowering"):
                            block_inputs = lower(
                                report.contexts,
                                points,
                                report.scenarios if tile_scenarios is None else tile_scenarios,
                                kernel,
                                run_parameters,
                            )

                        def on_block(batch: Batch, offset: int = lo) -> None:
                            nonlocal pending_start
                            cursor = 0
                            while cursor < batch.stop - batch.start:
                                start = offset + batch.start + cursor
                                take = min(
                                    batch.stop - batch.start - cursor,
                                    output_batch_size - start % output_batch_size,
                                )
                                pending.append(batch.grids[:, :, cursor : cursor + take])
                                cursor += take
                                stop = start + take
                                if stop == policies or stop % output_batch_size == 0:
                                    on_batch(
                                        Batch(
                                            pending_start,
                                            stop,
                                            batch.columns,
                                            np.concatenate(pending, axis=2),
                                            batch.tile,
                                        )
                                    )
                                    pending.clear()
                                    pending_start = stop

                        with stage("projection"):
                            count_projection(kernel.identity, hi - lo)
                            block = project(
                                kernel,
                                block_inputs,
                                request,
                                on_batch=on_block,
                                aggregate=total,
                                paths=selected,
                            )
                        slices[:, :, lo:hi] = block.slices
                        del block_inputs, block
                        scratch.drop_pages()
                        report.release_prepared_pages()
                    projection = Projection(total, slices, tile=tile)
                    del slices
                else:
                    assert inputs is not None
                    tile_inputs = (
                        inputs
                        if tile_scenarios is None
                        else replace(
                            inputs,
                            scenarios={
                                name: tile_scenarios.variables[name] for name in inputs.scenarios
                            },
                            paths=tile.size,
                        )
                    )
                    with stage("projection"):
                        count_projection(kernel.identity, policies)
                        projection = project(
                            kernel,
                            tile_inputs,
                            request,
                            on_batch=on_batch,
                            aggregate=total,
                            paths=selected,
                        )
                projected += time.perf_counter() - started
                if fragments is not None:
                    fragments.complete(tile.stop)
                labels = None if scenarios is None else scenarios[tile.start : tile.stop]
                values = {
                    output: projection.aggregate[0, aggregate_labels.index(label)]
                    if first
                    else projection.aggregate[:, aggregate_labels.index(label)]
                    for output, label in entries.items()
                }
                for output, (num, den, sign) in ratio_labels.items():
                    numerator = projection.aggregate[:, aggregate_labels.index(num)]
                    denominator = projection.aggregate[:, aggregate_labels.index(den)]
                    with np.errstate(divide="ignore", invalid="ignore"):
                        value = sign * numerator / denominator
                    values[output] = value[0] if first else value
                with stage("writing"):
                    append_aggregate(
                        open_stream(names["aggregate_output"]), schema, values, scenarios=labels
                    )
                if retained is not None:
                    for output, value in values.items():
                        retained[output][tile.start : tile.stop] = value
                if sliced:
                    with stage("writing"):
                        append_seriatim(
                            open_stream(names["seriatim_output"]),
                            schema,
                            numbers,
                            {
                                output: projection.slices[0, k]
                                if first
                                else projection.slices[:, k]
                                for k, output in enumerate(sliced)
                            },
                            scenarios=labels,
                            batch_size=cfg.batch_size if report.streamed_policies else None,
                        )
            timings["project"] = projected
            assert projection is not None
            files.append(sink.path(names["aggregate_output"]))
            if (summary := cfg.scenario_summary) is not None:
                assert retained is not None
                with stage("measurement"):
                    weights = report.scenarios.weights
                    results = side_by_side(
                        lambda values: summarize(
                            values,
                            weights,
                            summary.percentiles,
                            summary.cte_levels,
                            summary.tail,
                        ),
                        list(retained.values()),
                        int(get_num_threads()),  # type: ignore[no-untyped-call]
                    )
                    columns = dict(zip(retained, results, strict=True))
                statistics = (
                    "Mean",
                    *(f"P_{level}" for level in summary.percentiles),
                    *(f"CTE_{level}" for level in summary.cte_levels),
                )
                with stage("writing"):
                    files.append(
                        write_scenario_summary(
                            sink, names["scenario_summary"], schema, columns, statistics
                        )
                    )
            if sliced:
                files.append(sink.path(names["seriatim_output"]))
            with stage("writing"):
                if not aggregate_only:
                    supplements, supplement_notes = factory.valuation_supplements(
                        report.scenarios,
                        numbers,
                        {
                            output: projection.slices[:, k]
                            for k, output in enumerate((*sliced, *extra_slices))
                        }
                        if len(tiles) == 1
                        else {},
                    )
                    notes.extend(supplement_notes)
                    files.extend(
                        sink.write_table(name, with_column_names(frame))
                        for name, frame in supplements.items()
                    )
                if grid_report is not None:
                    files.extend(
                        sink.write_table(name, with_column_names(frame))
                        for name, frame in grid_report.tables().items()
                    )
                if ctx.diagnostics is not None and recorder is not None:
                    _write_dumps(ctx.diagnostics, recorder.dumps())
            projection = None
            return RunResult(
                self.name,
                tuple(files),
                {factory.code: kernel.identity},
                timings,
                (*report.notes, *notes),
                ctx.diagnostics,
                cache_hits={factory.code: kernel.cache_hit},
            )


class Sensitivities(Valuation):
    """Named cases through the same valuation orchestration and product kernels; unlike
    `Valuation`, it requires `Cases` (checked with the cases, before any output)."""

    name = "Sensitivities"
