"""UNIVERSAL_LIFE policy validation: every rule that needs only the policy rows and the
valuation date. Rules that need the loaded tables (known frequencies, channels and premium
patterns; ages in the rate tables; the grace period) run in
preparation."""

from collections.abc import Mapping
from datetime import date

import polars as pl

from avk.inputs.policies import numeric
from avk.inputs.validation import Issue, MaturityRule, PolicyValidator, Stage
from avk.model.data import Table
from avk.products.authoring import (
    DUPLICATE_ID,
    ROW_COUNT,
    Number,
    PolicyChecks,
    ignored_policy_status,
    months_in_force,
    product_labels,
)
from avk.products.horizon import maturity
from avk.products.term.validation import GENDERS
from avk.products.universal_life.bindings import CODE, OPTION_CODES

REQUIRED = (
    "Policy Number",
    "Policy Start Date",
    "Policy Term (Years)",
    "Premium Payment Term",
    "Age at Policy Start",
    "Gender",
    "Distribution Channel",
    "Face Amount",
    "Death Benefit Option",
    "Planned Premium",
    "Premium Frequency",
    "Premium Pattern",
    "Account Value",
    "Minimum Credited Rate",
    "Grace Months Elapsed",
)
NUMBERS = {
    "Policy Term (Years)": Number(
        integer=True, minimum=0, strict=True, maximum=2.0**63, maximum_strict=True
    ),
    "Premium Payment Term": Number(integer=True, minimum=0, maximum=2.0**63, maximum_strict=True),
    "Age at Policy Start": Number(integer=True, minimum=0, maximum=2.0**63, maximum_strict=True),
    "Distribution Channel": Number(integer=True, minimum=0, maximum=2.0**63, maximum_strict=True),
    "Face Amount": Number(minimum=0, strict=True),
    "Planned Premium": Number(minimum=0),
    "Premium Frequency": Number(
        integer=True, minimum=0, strict=True, maximum=2.0**63, maximum_strict=True
    ),
    "Premium Pattern": Number(integer=True, minimum=0, maximum=2.0**63, maximum_strict=True),
    "Account Value": Number(minimum=0),
    "Minimum Credited Rate": Number(minimum=-0.5, strict=True),
    "Grace Months Elapsed": Number(integer=True, minimum=0, maximum=2.0**63, maximum_strict=True),
}
# The highest minimum credited rate accepted: a guard against a percentage typed as a number.
MAXIMUM_FLOOR = 0.25


class UniversalLifePolicyValidator(PolicyValidator):
    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        # in_term includes the account payment at maturity.
        return maturity(points)

    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)")

    def __init__(self, code: str = CODE) -> None:
        self.code = code
        self.prefix = f"[{code}] policy data"

    def duplicate_template(self) -> str:
        return f"{self.prefix}: {DUPLICATE_ID.format(column=self.identifier)}"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        if not checks.required(frame, REQUIRED, sample=True):
            return checks.issues
        checks.identifiers(frame, "Policy Number")
        converted = checks.numbers(frame, NUMBERS)
        checks.dates(frame, "Policy Start Date")
        checks.labels(frame, "Gender", list(GENDERS))
        checks.labels(frame, "Death Benefit Option", list(OPTION_CODES))
        product_labels(checks, frame, self.code)
        ignored_policy_status(checks, frame)
        if any(issue.severity == "error" for issue in checks.issues):
            return checks.issues
        checks.stage = Stage.CROSS
        checks.rows(
            "error",
            "fields.payment_term",
            f"'Premium Payment Term' exceeds 'Policy Term (Years)'; {ROW_COUNT}",
            frame,
            converted["Premium Payment Term"] > converted["Policy Term (Years)"],
            column="Premium Payment Term",
            accepted="whole years at or below the policy term",
            action="Correct either term so premiums end by the end of cover",
        )
        checks.rows(
            "error",
            "value.out_of_range",
            "column 'Minimum Credited Rate' is an annual rate as a fraction and must be "
            f"below {MAXIMUM_FLOOR:g}; {ROW_COUNT}",
            frame,
            converted["Minimum Credited Rate"] >= MAXIMUM_FLOOR,
            column="Minimum Credited Rate",
            accepted=f"an annual rate as a fraction below {MAXIMUM_FLOOR:g}",
            action="Supply the rate as a fraction, for example 0.03 for 3%",
        )
        checks.rows(
            "error",
            "fields.state",
            "'Grace Months Elapsed' above 0 needs an 'Account Value' of 0 (a policy in "
            f"grace could not pay its charges); {ROW_COUNT}",
            frame,
            (converted["Grace Months Elapsed"] > 0) & (converted["Account Value"] > 0),
            column="Account Value",
            accepted="0 when Grace Months Elapsed is above 0",
            action="Correct the account value or the months in grace",
        )
        return checks.issues

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        issues = super().validate_at(frame, valuation_date)
        if any(issue.severity == "error" for issue in issues):
            return issues
        # Maturity takes precedence over the opening state for the whole book.
        checks = PolicyChecks(self.prefix, stage=Stage.AFTER_DATES)
        start = checks.dates(frame, "Policy Start Date")
        months = frame.select(
            months_in_force(pl.lit(start), valuation_date).alias("months"),
            numeric("Account Value").alias("account"),
            numeric("Grace Months Elapsed").alias("grace"),
        )
        checks.rows(
            "error",
            "fields.state",
            "a policy that starts after the valuation date has no account and no grace "
            f"state: 'Account Value' and 'Grace Months Elapsed' must be 0; {ROW_COUNT}",
            frame,
            (months["months"] < 1) & ((months["account"] > 0) | (months["grace"] > 0)),
            column="Policy Start Date",
            accepted="a start month on or before valuation, or zero account and grace months",
            action="Correct the start date or reset the account and grace months to zero",
        )
        return [*issues, *checks.issues]
