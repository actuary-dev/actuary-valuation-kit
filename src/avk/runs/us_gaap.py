"""US GAAP for traditional life and income annuities. See docs/us-gaap.md."""

import math
import time
from typing import Any

import numpy as np
import polars as pl

from avk.model.kernel import Kernel
from avk.outputs.sinks import CsvSink
from avk.products.registry import ProductFactory
from avk.products.us_annuity.bindings import INCOME
from avk.products.us_annuity.formulas import IncomeBenefits
from avk.products.us_life.bindings import WHOLE_LIFE
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.context import RunContext, RunResult
from avk.runs.estimates import record_workload
from avk.runs.solvency_ii_curve import monthly_forwards
from avk.runs.stages import stage
from avk.runs.us_gaap_inputs import LIMITED
from avk.runs.us_gaap_math import Flows, measure, movement, remaining_dac
from avk.runs.us_gaap_settings import CLOSING, KEY, MOVEMENT
from avk.runs.us_projection import KernelChoice, projection, reserve_kernel
from avk.runs.valuation import Valuation
from avk.runtime.errors import OutputError

NOTICE = (
    "USGAAP applies a zero floor on each basis. It leaves out participating contracts, "
    "market risk benefits, reinsurance recoverable, deferred tax, premium deficiency tests "
    "and part 2 contracts (universal life and fixed deferred annuities). No DAC impairment test. "
    "DAC is pooled within each set without separate write-offs for individual exits. "
    "Unreported sales cannot be detected. L0 does not implement transition rules."
)
LIFE = ("premiums", "benefit_outgo", "claim_expenses", "coverage_units")
ANNUITY = ("benefits_in_arrears", "benefits_in_advance")
EXPENSES = ("claim_expense_rate", "renewal_fixed_expense", "renewal_percent_prem_expense_rate")


def gaap_kernel(factory: ProductFactory, device: str) -> KernelChoice:
    income = factory.code == INCOME
    definition = IncomeBenefits if income else factory.definition()
    return reserve_kernel(definition, device, *(ANNUITY if income else LIFE), basis="be")


def _future(child: CheckReport, kernel: Kernel, frame: pl.DataFrame | None) -> Flows:
    result = Flows.zeros(child.config.projection_term * 12 - 1)
    if frame is None or frame.is_empty():
        return result
    code = child.config.products_to_run[0]
    # Restricted kernels keep the full input layout. Only expense rates are
    # read from today's basis. Unused statutory and initial fields need slots.
    assert child.points is not None
    basis = child.points.frame
    frame = frame.with_columns(
        pl.lit(basis[name][0] if name in EXPENSES else 0.0).alias(name)
        for name in kernel.layout.fields
        if name not in frame
    )
    if code == INCOME:
        arrears, advance = projection(child, kernel, frame, 1, ANNUITY, basis="be").aggregate[
            0, :, 1:
        ]
        return result._replace(
            advance=advance, benefits=arrears, units=advance + arrears, start=advance, end=arrears
        )
    parts = [(False, frame)]
    if code == WHOLE_LIFE:
        parts = [(False, frame.filter(~LIMITED)), (True, frame.filter(LIMITED))]
    for short, book in parts:
        if book.is_empty():
            continue
        x, benefits, claims, cover = projection(child, kernel, book, 1, LIFE, basis="be").aggregate[
            0, :, 1:
        ]
        units = np.append(math.fsum(book["Sum_Assured"]), cover[:-1])
        result.premiums[:] += x
        result.benefits[:] += benefits + claims
        result.units[:] += units
        if short:
            result.limited[:] = x
            result.start[:] = units
    return result


class USGAAP(Valuation):
    name = "USGAAP"

    def _execute(self, ctx: RunContext) -> RunResult:
        begun = time.perf_counter()
        with stage("validation"):
            report = check(ctx.config, root=ctx.root, dump_inputs=ctx.diagnostics)
        record_workload(report)
        cfg = ctx.config
        settings = cfg.us_gaap
        assert settings is not None
        products = report.products or {cfg.products_to_run[0]: report}
        current = (
            1 + monthly_forwards(np.asarray(settings.current_curve), 12 * cfg.projection_term)[1:]
        )
        kernels = {
            code: gaap_kernel(run_factory(child.config), cfg.device).load()
            for code, child in products.items()
        }
        rows: list[dict[str, Any]] = []
        changes: list[dict[str, Any]] = []
        policies: dict[str, list[pl.DataFrame]] = {code: [] for code in products}
        with stage("measurement"):
            for group in report.gaap_groups:
                code = group.key[0]
                key = dict(zip(KEY, group.key, strict=True))
                child, kernel = products[code], kernels[code]
                frame = group.policies
                if frame.height:
                    policies[code].append(frame)
                future = _future(child, kernel, frame)
                actual = group.actual.combined(group.new)
                existing = None
                dac = None
                if group.has_sales:
                    new = frame["Duration_in_Months"] <= len(actual.units) if frame.height else None
                    held = frame.filter(~new) if new is not None else None
                    issued = frame.filter(new) if new is not None else None
                    existing = measure(
                        group.history,
                        group.actual,
                        _future(child, kernel, held),
                        group.rate,
                        current,
                    )
                    units = (
                        _future(child, kernel, issued).units
                        if held is not None and held.height
                        else future.units
                    )
                    dac = existing["DAC"] + remaining_dac(0.0, group.new, float(units.sum()))
                closing = measure(group.history, actual, future, group.rate, current, dac)
                rows.append(
                    {
                        **key,
                        "Date": cfg.valuation_date,
                        "Policies": frame.height,
                        **closing,
                        "Note": NOTICE,
                    }
                )
                if settings.opening_folder is None:
                    continue
                expected = _future(child, kernel, group.before)
                revised = measure(
                    group.history,
                    Flows.zeros(0),
                    expected,
                    group.rate,
                    current,
                )
                steps = movement(
                    group.opening,
                    revised,
                    group.actual,
                    expected.units,
                    existing or closing,
                    closing,
                )
                for name, values in zip(("LFPB", "DPL", "DAC"), steps, strict=True):
                    changes.append({**key, "Balance": name, **values})
        try:
            with stage("writing"):
                sink = CsvSink(ctx.output)
                files = [sink.write_table(CLOSING, pl.DataFrame(rows))]
                for code, groups in policies.items():
                    files.append(sink.write_table(f"{code}_us_gaap_policies", pl.concat(groups)))
                if changes:
                    files.append(sink.write_table(MOVEMENT, pl.DataFrame(changes)))
        except OSError as exc:
            raise OutputError(f"Cannot write the US GAAP results. {exc}") from exc
        return RunResult(
            self.name,
            tuple(files),
            {c: k.identity for c, k in kernels.items()},
            {"us_gaap_total": time.perf_counter() - begun},
            (NOTICE,),
            ctx.diagnostics,
            cache_hits={c: k.cache_hit for c, k in kernels.items()},
        )
