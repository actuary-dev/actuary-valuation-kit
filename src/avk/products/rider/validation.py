"""Rider raw-input checks, option agreement, day-adjusted maturity and decrement probabilities."""

import math
from collections.abc import Mapping

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext
from avk.inputs.policies import numeric
from avk.inputs.validation import Issue, MaturityRule, Stage
from avk.model.lang import Product
from avk.products.authoring import PolicyChecks, ambiguous
from avk.products.term.validation import (
    CEDED_SHARE,
    GENDER_CODES,
    TermPolicyValidator,
    basis_margin,
    ceded_share,
    lapse_issues,
    lapse_shocks,
    parameter_issues,
    probability_issues,
    rows_by_key,
    schedule,
)
from avk.runtime.errors import Occurrence

OPTIONS = {1: "ACCIDENTAL_DEATH_RIDER", 2: "CRITICAL_ILLNESS_RIDER", 3: "DISABILITY_RIDER"}


class RiderPolicyValidator(TermPolicyValidator):
    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)", adjust_day=True)

    def __init__(self, code: str, rider: str | None = None) -> None:
        """`rider` is the built-in rider that a product of another code is made from."""
        super().__init__(code, premium_column="Rider Premium")
        self.code, self.rider = code, rider or code

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        missing = sorted({self.premium_column, "Base Premium", "Rider Option"} - set(frame.columns))
        if missing:
            checks.missing_columns(frame, missing, f"missing required columns {missing}")
            return checks.issues
        checks.issues.extend(super().validate(frame))
        if any(issue.stage == Stage.STRUCTURE for issue in checks.issues):
            return checks.issues
        values = frame.select(numeric("Base Premium"), numeric("Rider Option"))
        expected = next(option for option, code in OPTIONS.items() if code == self.rider)
        for column, message, rule, accepted, action, wrong in (
            (
                "Base Premium",
                "Base Premium must be finite and nonnegative",
                "value.out_of_range",
                "numbers at or above 0",
                "Supply a nonnegative base premium",
                values["Base Premium"] < 0,
            ),
            (
                "Rider Option",
                f"Rider_Option does not match product {self.code}",
                "policy.product_mismatch",
                f"rider option {expected}",
                "Use the rider option for the product being valued",
                values["Rider Option"] != expected,
            ),
        ):
            unreadable = ~values[column].is_finite().fill_null(False)
            grouping = ambiguous(frame, column)
            if grouping is not None:
                unreadable = unreadable | grouping
            checks.rows(
                "error",
                "value.not_numeric",
                message,
                frame,
                unreadable,
                column=column,
                accepted="a finite number",
                action="Supply a finite number without ambiguous commas",
            )
            checks.rows(
                "error",
                rule,
                message,
                frame,
                ~unreadable & wrong,
                column=column,
                accepted=accepted,
                action=action,
            )
        for name in ("Product_Code", "Product Code"):
            if name not in frame.columns:
                continue
            labels = (
                frame[name]
                .cast(pl.String)
                .replace(
                    {
                        "Accidental Death": "ACCIDENTAL_DEATH_RIDER",
                        "Critical Illness": "CRITICAL_ILLNESS_RIDER",
                        "Disability Rider": "DISABILITY_RIDER",
                    }
                )
            )
            checks.rows(
                "error",
                "policy.product_mismatch",
                "Rider_Option does not match product",
                frame,
                (labels != self.code).fill_null(True),
                column=name,
                accepted=f"the product label for {self.code}",
                action="Use the label for the rider product being valued",
            )
        return checks.issues


PROPORTION = "Qx Mortality Proportion"
PARAMETERS = {
    CEDED_SHARE: (ceded_share, "a share between 0 and 1"),
    # At -1 or below, the present value of the waived premiums has no meaning.
    "Int rate to calculate PV of WOP": (
        lambda value: -1 < value < math.inf,
        "an annual rate above -1 (-100%)",
    ),
}


def decrement_domain(
    code: str,
    definition: type[Product],
    contexts: Mapping[str, AssumptionContext],
    points: pl.DataFrame,
    parameters: Mapping[str, float | npt.NDArray[np.float64]],
    months: int,
    *,
    claim_stock: bool,
) -> list[Issue]:
    """Final annual mortality, lapse and morbidity probabilities on every basis, after the
    margins and shocks of one projection, must lie in [0, 1]; nothing is capped here. The
    parameters of the waiver and the cession are checked with them.

    Mortality: the formula caps it at 1, so only a negative proportion or a margin below -1
    leaves [0, 1]. Lapse: as for Term, from policy month 2. Morbidity: clip((rate + add) x
    mult, 0, 1) x (1 + MAD), with no cap after the margin. The reinsurance rate has no margin
    and is clipped, so it needs no rule. Death, incidence and lapse each take from the
    survivors of the one before, so probabilities in [0, 1] keep every stock nonnegative.

    A rate above 1 has no monthly equivalent, and an undefined rate spreads to every amount of
    the policy, also from a month with no life. The morbidity rate, and the lapse rate of a
    rider with a claim stock, are therefore checked in every projected month: the valuation
    instant, months before issue and months after the term included.
    """
    issues = parameter_issues(code, contexts, PARAMETERS)
    shocks = lapse_shocks(parameters, months)
    for basis, context in contexts.items():
        issues.extend(_mortality(code, definition, basis, context))
        issues.extend(
            lapse_issues(
                code,
                definition,
                basis,
                context,
                points,
                shocks,
                months,
                first_lapse=2,
                every_step=claim_stock,
            )
        )
        issues.extend(_morbidity(code, definition, basis, context, points, parameters, months))
    return issues


def _mortality(
    code: str, definition: type[Product], basis: str, context: AssumptionContext
) -> list[Issue]:
    margin, mad = basis_margin(definition, "mad_mortality", basis, context.params)
    proportion = float(context.params[PROPORTION])
    faults = []
    if not math.isfinite(proportion) or proportion < 0:
        faults.append((f"{PROPORTION} {proportion:.6g}", "Use a proportion of at least 0"))
    if not math.isfinite(mad) or 1 + mad < 0:
        faults.append((f"1 + {margin} {mad:.6g} = {1 + mad:.6g}", "Use a margin of at least -1"))
    reference = float(context.tables["mortality"].table.values.max())
    return [
        Issue(
            "error",
            f"{code}: {basis} mortality probability is below 0 after margins ({cause}). {action}",
            "decrement.below_zero",
            table="mortality",
            accepted="between 0 and 1",
            action=action,
            count=1,
            total=1,
            sample=(Occurrence(observed=str(reference * proportion * (1 + mad))),),
            stage=Stage.BASIS,
        )
        for cause, action in faults
    ]


def _morbidity(
    code: str,
    definition: type[Product],
    basis: str,
    context: AssumptionContext,
    points: pl.DataFrame,
    parameters: Mapping[str, float | npt.NDArray[np.float64]],
    months: int,
) -> list[Issue]:
    table = context.tables["morbidity"].table
    ages, genders = table.axes
    assert ages.start is not None
    # The rate at the attained age of each projected month. An age below the table reads
    # zero (row 0 here), one above it reads the last row.
    duration = pl.col("Duration_in_Months").cast(pl.Int64)
    entry = pl.col("Age_at_Entry").cast(pl.Int64)
    ranges = points.select(
        pl.col("Gender_Code").cast(pl.Int64).alias("gender"),
        *(
            (entry + (month - 1).floordiv(12) - ages.start + 1).clip(0, ages.size).alias(name)
            for name, month in (("low", duration), ("high", duration + (months - 1)))
        ),
    ).unique()
    labels = {number: label for label, number in GENDER_CODES.items()}
    cells = [
        (
            labels[gender],
            ages.start + int(row) - 1,
            float(table.values[row - 1, genders.keys.index(gender)]) if row else 0.0,
        )
        for gender, rows in rows_by_key(ranges, "gender", ages.size + 1).items()
        for row in np.flatnonzero(rows)
    ]
    shocks = np.unique(
        np.stack(
            [
                schedule(parameters, "morbidity_add", 0.0, months),
                schedule(parameters, "morbidity_mult", 1.0, months),
            ],
            axis=1,
        ),
        axis=0,
    )
    margin, mad = basis_margin(definition, "mad_morbidity", basis, context.params)
    rate = np.array([cell[2] for cell in cells])[:, None]
    final = np.clip((rate + shocks[:, 0]) * shocks[:, 1], 0.0, 1.0) * (1 + mad)

    def describe_cell(cell: int, column: int) -> str:
        gender, age, value = cells[cell]
        add, mult = shocks[column]
        shock = (
            f", morbidity addition {add:.6g}, morbidity multiplier {mult:.6g}"
            if add != 0 or mult != 1
            else ""
        )
        return f"gender {gender}, age {age}: morbidity {value:.6g}{shock}"

    return probability_issues(
        code, basis, "morbidity", "morbidity", final, margin, mad, describe_cell
    )
