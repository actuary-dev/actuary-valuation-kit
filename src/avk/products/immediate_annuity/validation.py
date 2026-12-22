"""IMMEDIATE_ANNUITY policy validation: every rule that needs only the policy rows and the
valuation date. Rules that need the loaded tables (terminal age, mortality ages and the
projection horizon) run in preparation."""

from datetime import date

import polars as pl

from avk.inputs.policies import numeric
from avk.inputs.validation import Issue, MaturityRule, PolicyValidator, Stage, row_finding
from avk.products.authoring import (
    DUPLICATE_ID,
    ROW_COUNT,
    Number,
    PolicyChecks,
    ambiguous,
    blank_text,
    months_in_force,
)
from avk.products.immediate_annuity.bindings import (
    CODE,
    GENDER_CODES,
    STATUS_CODES,
    TIMING_CODES,
)

REQUIRED = (
    "Policy Number",
    "Policy Start Date",
    "Age at Policy Start",
    "Gender",
    "Monthly Income",
    "Guarantee Period (Months)",
    "Payment Timing",
    "Annuitant Status",
)
NUMBERS = {
    "Age at Policy Start": Number(integer=True, minimum=0, maximum=2.0**63, maximum_strict=True),
    "Monthly Income": Number(minimum=0, strict=True, decimals=2),
    "Guarantee Period (Months)": Number(
        integer=True, minimum=0, maximum=2.0**63, maximum_strict=True
    ),
}


def require_columns(
    checks: PolicyChecks,
    frame: pl.DataFrame,
    columns: tuple[str, ...],
    *,
    identifier: str = "Policy Number",
    missing_message: str | None = None,
) -> bool:
    if frame.is_empty():
        return checks.required(frame, columns)
    missing = sorted(set(columns) - set(frame.columns))
    if not missing:
        return True
    template = missing_message or f"{checks.prefix}: missing required column(s): {{missing}}"
    checks.issues.append(
        row_finding(
            "error",
            "policy.missing_column",
            template.format(missing=missing),
            frame,
            pl.repeat(True, frame.height, dtype=pl.Boolean, eager=True),
            column=", ".join(missing),
            identifier=identifier,
            accepted="all required columns",
            action="Add the missing columns to the extract",
            stage=Stage.STRUCTURE,
        )
    )
    return False


def product_labels(
    checks: PolicyChecks, frame: pl.DataFrame, code: str, *, identifier: str = "Policy Number"
) -> None:
    for column in ("Product Code", "Product_Code"):
        if column in frame.columns:
            checks.rows(
                "error",
                "policy.product_mismatch",
                f"column '{column}' must be {code}",
                frame,
                (frame[column].cast(pl.String) != code).fill_null(True),
                column=column,
                identifier=identifier,
                accepted=code,
                action=f"Use the product label {code} for these policies",
            )


def ignored_policy_status(
    checks: PolicyChecks, frame: pl.DataFrame, *, identifier: str = "Policy Number"
) -> None:
    for column in ("Policy Status", "Policy_Status"):
        if column not in frame.columns:
            continue
        valid = (frame.select(numeric(column)).to_series() == 1).fill_null(False)
        grouping = ambiguous(frame, column)
        if grouping is not None:
            valid = valid & ~grouping
        checks.rows(
            "warning",
            "fields.ignored",
            f"Policy Status is not read: every row is projected as in force; {ROW_COUNT}",
            frame,
            ~blank_text(frame[column]) & ~valid,
            column=column,
            identifier=identifier,
            accepted="1 or blank",
            action="Confirm the extract should be projected in force, or consult the model owner",
        )


class ImmediateAnnuityPolicyValidator(PolicyValidator):
    def __init__(self, code: str = CODE) -> None:
        self.code = code
        self.prefix = f"[{code}] policy data"

    @property
    def maturity_rule(self) -> MaturityRule:
        """An annuity in payment has no maturity; `validate_at` checks its end instead."""
        raise NotImplementedError("IMMEDIATE_ANNUITY policies have no maturity date")

    def duplicate_template(self) -> str:
        return f"{self.prefix}: {DUPLICATE_ID.format(column=self.identifier)}"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        if not require_columns(checks, frame, REQUIRED):
            return checks.issues
        checks.identifiers(frame, "Policy Number")
        checks.numbers(frame, NUMBERS)
        checks.dates(frame, "Policy Start Date")
        checks.labels(frame, "Gender", list(GENDER_CODES))
        checks.labels(frame, "Payment Timing", list(TIMING_CODES))
        checks.labels(frame, "Annuitant Status", list(STATUS_CODES))
        product_labels(checks, frame, self.code)
        return checks.issues

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        issues = self.validate(frame)
        if any(issue.severity == "error" for issue in issues):
            return issues
        checks = PolicyChecks(self.prefix, stage=Stage.DATED)
        start = checks.dates(frame, "Policy Start Date")
        months = frame.select(
            months_in_force(pl.lit(start), valuation_date).alias("months"),
            numeric("Guarantee Period (Months)").alias("guarantee"),
            (pl.col("Annuitant Status").cast(pl.String) == "Deceased").alias("deceased"),
        )
        checks.rows(
            "error",
            "fields.dates",
            "Policy Start Date is after the valuation date: the single premium must be "
            f"received before valuation; {ROW_COUNT}",
            frame,
            months["months"] < 1,
            column="Policy Start Date",
            accepted="a start month on or before the valuation month",
            action="Correct the start date or use an extract of annuities already in payment",
        )
        checks.rows(
            "error",
            "fields.state",
            "Annuitant Status Deceased needs a guaranteed payment after the valuation date "
            f"(Guarantee Period beyond the months in force); {ROW_COUNT}",
            frame,
            months["deceased"] & (months["months"] >= months["guarantee"]),
            column="Guarantee Period (Months)",
            accepted="a guarantee period longer than the months in force for a deceased annuitant",
            action="Correct the guarantee period or remove annuities with no remaining payments",
        )
        return [*issues, *checks.issues]
