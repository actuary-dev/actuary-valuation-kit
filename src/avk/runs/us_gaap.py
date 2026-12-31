"""US GAAP for the United States products. See docs/us-gaap.md."""

import math
import time
from typing import Any

import numpy as np
import polars as pl

from avk.model.kernel import Kernel
from avk.outputs.sinks import CsvSink
from avk.products.registry import ProductFactory
from avk.products.us_annuity.bindings import FIXED, INCOME
from avk.products.us_annuity.formulas import IncomeBenefits
from avk.products.us_life.bindings import WHOLE_LIFE
from avk.products.us_universal_life.formulas import GaapGuarantee
from avk.runs.check import CheckReport, check, run_factory
from avk.runs.context import RunContext, RunResult
from avk.runs.estimates import record_workload
from avk.runs.solvency_ii_curve import monthly_forwards
from avk.runs.stages import stage
from avk.runs.us_gaap_inputs import LIMITED, Group
from avk.runs.us_gaap_math import (
    AccountFuture,
    Flows,
    measure,
    measure_account,
    movement,
    remaining_dac,
    scheduled_dac,
)
from avk.runs.us_gaap_settings import ACCOUNTS, CLOSING, KEY, MOVEMENT, UL, account_balances
from avk.runs.us_projection import KernelChoice, projection, reserve_kernel
from avk.runs.valuation import Valuation
from avk.runtime.errors import OutputError

NOTICE = (
    "USGAAP applies a zero floor on each basis. It leaves out participating contracts, "
    "market risk benefits, reinsurance recoverable, deferred tax, premium deficiency tests"
    "{excluded}. No DAC impairment test. "
    "DAC is pooled within each set without separate write-offs for individual exits. "
    "Unreported sales cannot be detected. L0 does not implement transition rules."
)
LIFE = ("premiums", "benefit_outgo", "claim_expenses", "coverage_units")
ACCOUNT_NOTICE = (
    "USGAAP leaves out market risk benefits, unearned revenue, the premium deficiency test, "
    "policy loans, partial withdrawals, reinsurance recoverable and deferred tax. "
    "No DAC impairment test. Excess exit write-offs cover opening policies with a snapshot only. "
    "Reconcile sales to your records."
)
GUARANTEE = (
    "insurance_in_force",
    "discounted_excess",
    "discounted_charges",
    "discounted_principal",
    "discounted_credit",
)
CONTRACTS = ("lives_begin",)
ANNUITY = ("benefits_in_arrears", "benefits_in_advance")
EXPENSES = ("claim_expense_rate", "renewal_fixed_expense", "renewal_percent_prem_expense_rate")


def gaap_kernel(factory: ProductFactory, device: str) -> KernelChoice:
    code = factory.made_from
    if code == UL:
        return reserve_kernel(GaapGuarantee, device, *GUARANTEE, basis="be")
    if code == FIXED:
        return reserve_kernel(factory.definition(), device, *CONTRACTS, basis="be")
    income = code == INCOME
    definition = IncomeBenefits if income else factory.definition()
    return reserve_kernel(definition, device, *(ANNUITY if income else LIFE), basis="be")


def _complete(child: CheckReport, kernel: Kernel, frame: pl.DataFrame) -> pl.DataFrame:
    # Restricted kernels keep the full input layout. Only expense rates are
    # read from today's basis. Unused statutory and initial fields need slots.
    assert child.points is not None
    basis = child.points.frame
    return frame.with_columns(
        pl.lit(basis[name][0] if name in EXPENSES else 0.0).alias(name)
        for name in kernel.layout.fields
        if name not in frame
    )


def _future(child: CheckReport, kernel: Kernel, frame: pl.DataFrame | None) -> Flows:
    result = Flows.zeros(child.config.projection_term * 12 - 1)
    if frame is None or frame.is_empty():
        return result
    code = child.config.products_to_run[0]
    frame = _complete(child, kernel, frame)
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


def _account_future(
    child: CheckReport, kernel: Kernel, frame: pl.DataFrame | None
) -> AccountFuture:
    if frame is None or frame.is_empty():
        return AccountFuture(np.zeros(child.config.projection_term * 12 - 1), 0, 0, 0)
    settings, paths = child.config.us_gaap, child.scenarios
    assert settings is not None and paths is not None
    fixed = child.config.products_to_run[0] == FIXED
    values = projection(
        child,
        kernel,
        _complete(child, kernel, frame),
        len(paths.ids),
        CONTRACTS if fixed else GUARANTEE,
        roi=paths.variables["roi"][:, 1:],
        basis="be",
    ).aggregate[:, :, 1:]
    units = values[:, 0].mean(axis=0)
    balance = math.fsum(frame["Account_Value"])
    if fixed:
        return AccountFuture(units, balance, 0, 0)
    assessments = values[:, 2]
    if settings.earned_rate is not None:
        earned = (1 + settings.earned_rate) ** (1 / 12) - 1
        assessments = assessments + earned * values[:, 3] - values[:, 4]
    return AccountFuture(
        units, balance, values[:, 1].sum(axis=1).mean(), assessments.sum(axis=1).mean()
    )


def _account_group(
    child: CheckReport, kernel: Kernel, group: Group
) -> tuple[dict[str, float], list[dict[str, float]]]:
    frame = group.policies
    settings = child.config.us_gaap
    assert settings is not None
    new_dac = 0.0
    if group.has_sales and frame.height:
        new = frame["Duration_in_Months"] <= len(group.actual.units)
        held = _account_future(child, kernel, frame.filter(~new))
        issued = _account_future(child, kernel, frame.filter(new))
        future = AccountFuture(
            held.units + issued.units,
            math.fsum(frame["Account_Value"]),
            held.pve + issued.pve,
            held.pva + issued.pva,
        )
        new_dac = remaining_dac(0.0, group.new, float(issued.units.sum()))
    else:
        held = future = _account_future(child, kernel, frame)
    opening = group.opening
    expected = _account_future(child, kernel, group.before) if settings.opening_folder else None
    elapsed = len(group.actual.units)
    scheduled = scheduled_dac(opening["DAC"], group.actual, expected.units) if expected else 0.0
    write_off = 0.0
    if expected and elapsed < len(expected.units) and held.units[0] < expected.units[elapsed]:
        dac = scheduled * held.units[0] / expected.units[elapsed]
        write_off = scheduled - dac
    else:
        dac = remaining_dac(opening["DAC"], group.actual, float(held.units.sum()))
    closing = measure_account(opening, group.ledger, future, dac + new_dac, group.sales)
    if group.key[0] == UL:
        closing["Margin_Included"] = int(settings.earned_rate is not None)
    if expected is None:
        return closing, []
    existing = measure_account(opening, group.ledger, held, dac) if group.has_sales else closing
    revised = measure_account(opening, [], expected, opening["DAC"])
    return closing, movement(
        opening,
        revised,
        group.actual,
        scheduled,
        existing,
        closing,
        group.ledger,
        account_balances(group.key[0]),
        write_off,
    )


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
            (1 + monthly_forwards(np.asarray(settings.current_curve), 12 * cfg.projection_term)[1:])
            if settings.current_curve
            else np.empty(0)
        )
        kernels = {
            code: gaap_kernel(run_factory(child.config), cfg.device).load()
            for code, child in products.items()
        }
        rows: list[dict[str, Any]] = []
        changes: list[dict[str, Any]] = []
        notes: dict[str, None] = {}
        has_accounts = any(code in ACCOUNTS for code in products)
        traditional = NOTICE.format(
            excluded=""
            if has_accounts
            else " and part 2 contracts (universal life and fixed deferred annuities)"
        )
        policies: dict[str, list[pl.DataFrame]] = {code: [] for code in products}
        with stage("measurement"):
            for group in report.gaap_groups:
                code = group.key[0]
                key = dict(zip(KEY, group.key, strict=True))
                child, kernel = products[code], kernels[code]
                frame = group.policies
                if frame.height:
                    policies[code].append(frame)
                if code in ACCOUNTS:
                    assert child.scenarios is not None
                    paths = len(child.scenarios.ids)
                    note = ACCOUNT_NOTICE
                    if paths == 1:
                        note += " One rate path does not cover a range of outcomes."
                    if code == UL:
                        note += " Only no-lapse protection is valued. Excludes funded benefits."
                        if settings.earned_rate is None:
                            note += (
                                " No earned rate supplied. Assessments omit the interest margin."
                            )
                    notes[note] = None
                    closing, steps = _account_group(child, kernel, group)
                    rows.append(
                        {
                            **key,
                            "Date": cfg.valuation_date,
                            "Policies": frame.height,
                            "Paths": paths,
                            **closing,
                            "Note": note,
                        }
                    )
                    if steps:
                        for name, values in zip(account_balances(code), steps, strict=True):
                            changes.append({**key, "Balance": name, **values})
                    continue
                notes[traditional] = None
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
                        "Note": traditional,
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
                    scheduled_dac(group.opening["DAC"], group.actual, expected.units),
                    existing or closing,
                    closing,
                )
                for name, values in zip(("LFPB", "DPL", "DAC"), steps, strict=True):
                    changes.append({**key, "Balance": name, **values})
        try:
            with stage("writing"):
                sink = CsvSink(ctx.output)
                files = [sink.write_table(CLOSING, pl.DataFrame(rows, infer_schema_length=None))]
                for code, groups in policies.items():
                    files.append(sink.write_table(f"{code}_us_gaap_policies", pl.concat(groups)))
                if changes:
                    table = pl.DataFrame(changes, infer_schema_length=None)
                    if has_accounts:
                        totals = ("Closing_Locked", "Discount_Rate", "Closing_Current")
                        table = table.fill_null(0).select(pl.exclude(*totals), *totals)
                    files.append(sink.write_table(MOVEMENT, table))
        except OSError as exc:
            raise OutputError(f"Cannot write the US GAAP results. {exc}") from exc
        return RunResult(
            self.name,
            tuple(files),
            {c: k.identity for c, k in kernels.items()},
            {"us_gaap_total": time.perf_counter() - begun},
            tuple(notes),
            ctx.diagnostics,
            cache_hits={c: k.cache_hit for c, k in kernels.items()},
        )
