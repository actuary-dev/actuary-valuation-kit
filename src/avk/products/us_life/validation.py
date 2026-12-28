"""Checks of the United States life policy files that need no assumption table."""

from collections.abc import Mapping
from datetime import date

import polars as pl

from avk.inputs.policies import numeric
from avk.inputs.validation import Issue, MaturityRule, Stage
from avk.model.data import Table
from avk.products.authoring import (
    ROW_COUNT,
    Number,
    PolicyChecks,
    ProductPolicyValidator,
    ignored_policy_status,
    product_labels,
)
from avk.products.horizon import maturity
from avk.products.term.validation import FREQUENCIES, GENDERS, SMOKING
from avk.products.us_life.bindings import WHOLE_LIFE_AGE

AGE, START = "Age at Policy Start", "Policy Start Date"
TERM, PAYMENT, LEVEL = "Policy Term (Years)", "Premium Payment Term", "Level Period (Years)"
FEE, RATING = "Policy Fee", "Mortality Rating"
YEARS = Number(integer=True, minimum=1, maximum=WHOLE_LIFE_AGE)
POSITIVE = Number(minimum=0, strict=True)
NUMBERS = {
    TERM: YEARS,
    PAYMENT: YEARS,
    "Sum Assured": POSITIVE,
    "Premium Amount": POSITIVE,
    "Premium Frequency": Number(integer=True),
    "Distribution Channel": Number(integer=True, maximum=2.0**63, maximum_strict=True),
    AGE: Number(integer=True, minimum=0, maximum=WHOLE_LIFE_AGE - 2),
}
# A file without one of these columns has a rating of 1 and no policy fee.
OPTIONAL = {RATING: POSITIVE, FEE: Number(minimum=0)}
REQUIRED = ("Policy Number", START, *NUMBERS, "Gender", "Smoking Status")
# The net premium reserve of VM-20 is required for policies issued from this date.
FIRST_ISSUE = date(2020, 1, 1)


class UsLifePolicyValidator(ProductPolicyValidator):
    """The rules of both products; a product adds its own numbers and its own cross checks."""

    maturity_rule = MaturityRule(START, TERM)
    numbers: Mapping[str, Number] = {}

    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        return maturity(points)

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        if not checks.required(frame, (*REQUIRED, *self.numbers), sample=True):
            return checks.issues
        checks.identifiers(frame, self.identifier)
        start = checks.dates(frame, START)
        checks.labels(frame, "Gender", GENDERS)
        checks.labels(frame, "Smoking Status", SMOKING)
        product_labels(checks, frame, self.code)
        ignored_policy_status(checks, frame)
        optional = {name: rule for name, rule in OPTIONAL.items() if name in frame.columns}
        values = checks.numbers(frame, {**NUMBERS, **self.numbers, **optional})
        checks.rows(
            "error",
            "value.not_accepted",
            f"column 'Premium Frequency' must be one of {list(FREQUENCIES)} instalments a year; "
            f"{ROW_COUNT}",
            frame,
            ~values["Premium Frequency"].is_in(list(FREQUENCIES)).fill_null(True),
            column="Premium Frequency",
            accepted="1, 2, 3, 4, 6 or 12 instalments a year",
            action="Use a permitted frequency",
        )
        if any(issue.severity == "error" for issue in checks.issues):
            return checks.issues
        checks.stage = Stage.CROSS
        checks.rows(
            "error",
            "fields.eligibility",
            "the net premium reserve covers policies issued on or after "
            f"{FIRST_ISSUE.isoformat()}; {ROW_COUNT}",
            frame,
            start.cast(pl.Date) < FIRST_ISSUE,
            column=START,
            accepted=f"a start date on or after {FIRST_ISSUE.isoformat()}",
            action="Value earlier policies with the method of their issue year",
        )
        self.cross_checks(checks, frame, values)
        return checks.issues

    def cross_checks(self, checks: PolicyChecks, frame: pl.DataFrame, values: pl.DataFrame) -> None:
        raise NotImplementedError


class LevelTermPolicyValidator(UsLifePolicyValidator):
    # The first five years carry a smaller net premium, so the level period must be longer.
    numbers: Mapping[str, Number] = {LEVEL: Number(integer=True, minimum=6)}

    def cross_checks(self, checks: PolicyChecks, frame: pl.DataFrame, values: pl.DataFrame) -> None:
        checks.rows(
            "error",
            "fields.level_period",
            f"'{LEVEL}' exceeds '{TERM}'; {ROW_COUNT}",
            frame,
            values[LEVEL] > values[TERM],
            column=LEVEL,
            accepted="whole years at or below the policy term",
            action="Correct either term: the policy term counts every year of cover, also after "
            "the level period",
        )
        checks.rows(
            "error",
            "fields.payment_term",
            f"'{PAYMENT}' must equal '{TERM}'; {ROW_COUNT}. Premiums continue after the level "
            "period, at the renewal rates",
            frame,
            values[PAYMENT] != values[TERM],
            column=PAYMENT,
            accepted="the policy term",
            action="Supply the policy term as the premium payment term",
        )


class WholeLifePolicyValidator(UsLifePolicyValidator):
    def cross_checks(self, checks: PolicyChecks, frame: pl.DataFrame, values: pl.DataFrame) -> None:
        checks.rows(
            "error",
            "fields.policy_term",
            f"whole life cover ends at age {WHOLE_LIFE_AGE}: '{TERM}' must be {WHOLE_LIFE_AGE} "
            f"less the age at the start; {ROW_COUNT}",
            frame,
            values[TERM] != WHOLE_LIFE_AGE - values[AGE],
            column=TERM,
            accepted=f"{WHOLE_LIFE_AGE} less the age at the start",
            action="Correct the policy term or the age",
        )
        checks.rows(
            "error",
            "fields.payment_term",
            f"'{PAYMENT}' exceeds '{TERM}'; {ROW_COUNT}",
            frame,
            values[PAYMENT] > values[TERM],
            column=PAYMENT,
            accepted="whole years at or below the policy term",
            action="Correct the premium payment term",
        )


def optional(frame: pl.DataFrame, column: str, default: float) -> pl.Expr:
    """The column's numbers, or `default` when the file does not have it."""
    return numeric(column) if column in frame.columns else pl.lit(default, pl.Float64)
