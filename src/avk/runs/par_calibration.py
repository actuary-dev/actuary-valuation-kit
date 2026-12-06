"""One-policy calibration of participating bonus rates using the valuation kernel."""

import math
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl

from avk.assumptions.lowering import lower
from avk.model.data import ModelPoints, ScenarioSet
from avk.model.executor import KernelInputs, OutputRequest, project
from avk.products.participating.bindings import (
    BONUS_RATES_TABLE,
    CODE,
    SPOT_RATES_TABLE,
    VARIANTS_TABLE,
)
from avk.products.participating.formulas import Participating
from avk.products.participating.validation import keyed_frame
from avk.runs.cases import case_parameters
from avk.runs.check import CheckReport, check
from avk.runs.compile import product_kernel
from avk.runs.config import RunConfig
from avk.runtime.errors import InputError, OutputError


def select_policy(report: CheckReport, policy: str | None) -> pl.DataFrame:
    points = report.points
    if report.config.products_to_run != (CODE,) or points is None:
        raise InputError("Select a single PARTICIPATING product in the run file")
    if policy is None:
        selected = points.frame.filter(
            (pl.col("Duration_in_Months") == 0) & (pl.col("Is_Paid_Up") == 0)
        ).head(1)
        if selected.is_empty():
            raise InputError("No new-business policy is available. Specify a policy number")
    else:
        selected = points.frame.filter(pl.col("Policy_Number").cast(pl.String) == policy)
        if selected.height != 1:
            raise InputError(f"Policy {policy!r} was not found in the participating book")
    return selected


def _brent(objective: Callable[[float], float], *, label: str, tolerance: float = 1e-13) -> float:
    """Brent-Dekker on [0, 0.2], with a sign-changing bracket and bisection fallback."""
    left, right = 0.0, 0.2
    f_left, f_right = objective(left), objective(right)
    if f_left == 0:
        return left
    if f_right == 0:
        return right
    if not (math.isfinite(f_left) and math.isfinite(f_right)) or (f_left > 0) == (f_right > 0):
        raise InputError(f"{label}: payout target is not bracketed on [0, 0.2]")
    if abs(f_left) < abs(f_right):
        left, right, f_left, f_right = right, left, f_right, f_left
    previous, f_previous = left, f_left
    earlier = previous
    bisected = True
    for _ in range(100):
        if f_right == 0 or abs(right - left) <= tolerance:
            return right
        if f_previous not in (f_left, f_right):
            # Inverse quadratic interpolation of the last three distinct residuals.
            estimate = (
                left * f_right * f_previous / ((f_left - f_right) * (f_left - f_previous))
                + right * f_left * f_previous / ((f_right - f_left) * (f_right - f_previous))
                + previous * f_left * f_right / ((f_previous - f_left) * (f_previous - f_right))
            )
        else:
            estimate = right - f_right * (right - left) / (f_right - f_left)
        limit = (3 * left + right) / 4
        distance = abs(right - previous) if bisected else abs(previous - earlier)
        bisected = (
            not min(limit, right) < estimate < max(limit, right)
            or abs(estimate - right) >= distance / 2
            or distance < tolerance
        )
        if bisected:
            estimate = (left + right) / 2
        f_estimate = objective(estimate)
        if not math.isfinite(f_estimate):
            raise InputError(f"{label}: projection returned a nonfinite payout residual")
        earlier, previous, f_previous = previous, right, f_right
        if (f_left > 0) != (f_estimate > 0):
            right, f_right = estimate, f_estimate
        else:
            left, f_left = estimate, f_estimate
        if abs(f_left) < abs(f_right):
            left, right, f_left, f_right = right, left, f_right, f_left
    raise InputError(f"{label}: bonus calibration did not converge")


def _write_rates(report: CheckReport, variant: str, rates: dict[str, float], path: Path) -> None:
    original = report.inputs.read(BONUS_RATES_TABLE)
    derived = "rate_be_derived"
    if derived not in set(original["field"]):
        other_variants = original.filter(pl.col("field") == "rate_be").with_columns(
            pl.lit(derived).alias("field")
        )
        original = pl.concat([original, other_variants])
    updates = {derived: rates["be"], "rate_reserving": rates["reserving"], "rate_mc": rates["mc"]}
    updated = original.with_columns(
        pl.when(pl.col("key") == variant)
        .then(pl.col("field").replace_strict(updates, default=pl.col("value")))
        .otherwise(pl.col("value"))
        .alias("value")
    )
    try:
        updated.write_csv(path)
    except OSError as exc:
        raise OutputError(f"Cannot write calibrated bonus rates to {path}: {exc}") from exc


def par_calibrate(
    config: str | Path | RunConfig,
    *,
    policy: str | None = None,
    bonus_rates_output: Path | None = None,
) -> pl.DataFrame:
    """Solve the payout-target rate on each basis using a flat path and BE formulas."""
    report = check(config)
    selected = select_policy(report, policy)
    assert report.points is not None and report.scenarios is not None
    row = selected.row(0, named=True)
    number = str(row["Policy_Number"])
    term = row["Policy_Term_Months"]
    horizon = report.config.projection_term * 12
    if term - row["Duration_in_Months"] >= horizon:
        raise InputError(f"{number}: bonus calibration requires projection through maturity")
    if row["Is_Paid_Up"]:
        raise InputError(f"{number}: bonus calibration requires a policy that can vest bonuses")
    variant = (
        keyed_frame(report.tables[VARIANTS_TABLE])
        .filter(pl.col("variant_id") == row["Variant_Id"])["key"]
        .item()
    )
    params = report.contexts["be"].params
    flat_paths = {
        "be": row["F_expected_return"] - params["investment_expense"],
        "reserving": report.contexts["reserving"].params["valuation_rate"],
        "mc": float(report.contexts["mc"].curves[SPOT_RATES_TABLE].schedule(term + 1)[term]),
    }
    target = float(row["B_payout_target"])
    normalizer = max(1.0, float(row["Sum_Assured"] + row["Vested_Bonus"]))
    points = ModelPoints(
        selected.with_columns(
            pl.lit(0.0).alias(field)
            for field in ("B_bonus_mode", "B_dynamic_bonus", "B_dynamic_lapses")
        ),
        report.points.fields,
    )
    kernel = product_kernel(Participating, device=report.config.device)
    run_params = case_parameters(None, horizon)
    request = OutputRequest(slices=(("payout_at_maturity@be", 0), ("as_claim_at_maturity@be", 0)))
    base_variables = {name: values[:1] for name, values in report.scenarios.variables.items()}
    rates = {}
    rows = []
    for basis, annual in flat_paths.items():
        flat = np.full((1, horizon), (1 + annual) ** (1 / 12) - 1)
        flat[0, 0] = 0
        scenarios = ScenarioSet(
            {
                **base_variables,
                "par_fund_return": flat,
                "expense_inflation_add": np.zeros_like(flat),
            },
            ("deterministic",),
            np.ones(1),
            "deterministic",
            {},
        )
        inputs = lower(report.contexts, points, scenarios, kernel, run_params)

        def maturity(rate: float, inputs: KernelInputs = inputs) -> tuple[float, float]:
            priced = replace(inputs, fields={**inputs.fields, "B_rate_be": np.array([rate])})
            values = project(kernel, priced, request).slices
            return float(values[0, 0, 0]), float(values[0, 1, 0])

        def residual(rate: float) -> float:
            payout, share = maturity(rate)
            # Cross multiply to preserve the sign when a trial asset share is nonpositive.
            return (payout - target * share) / normalizer

        rate = _brent(residual, label=f"{number} / {basis}")
        payout, share = maturity(rate)
        if share <= 0 or payout <= 0:
            raise InputError(f"{number} / {basis}: calibration requires positive maturity values")
        rates[basis] = rate
        rows.append(
            {
                "policy_number": number,
                "variant": variant,
                "basis": basis,
                "rate": rate,
                "payout_ratio": payout / share,
                "payout_target": target,
            }
        )
    if bonus_rates_output is not None:
        _write_rates(report, variant, rates, bonus_rates_output)
    return pl.DataFrame(rows)
