"""IMMEDIATE_ANNUITY policy validation: every rule that needs only the policy rows and the
valuation date. Rules that need the loaded tables (terminal age, mortality ages and the
projection horizon) run in preparation."""

from datetime import date

import polars as pl

from avk.inputs.policies import numeric
from avk.inputs.validation import Issue, MaturityRule, PolicyValidator
from avk.products.authoring import Number, PolicyChecks, months_in_force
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
    "Age at Policy Start": Number(integer=True, minimum=0),
    "Monthly Income": Number(minimum=0, strict=True, decimals=2),
    "Guarantee Period (Months)": Number(integer=True, minimum=0),
}


class ImmediateAnnuityPolicyValidator(PolicyValidator):
    def __init__(self, code: str = CODE) -> None:
        self.code = code
        self.prefix = f"[{code}] policy data"

    @property
    def maturity_rule(self) -> MaturityRule:
        """An annuity in payment has no maturity; `validate_at` checks its end instead."""
        raise NotImplementedError("IMMEDIATE_ANNUITY policies have no maturity date")

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        if not checks.required(frame, REQUIRED):
            return checks.issues
        checks.identifiers(frame, "Policy Number")
        checks.numbers(frame, NUMBERS)
        checks.dates(frame, "Policy Start Date")
        checks.labels(frame, "Gender", list(GENDER_CODES))
        checks.labels(frame, "Payment Timing", list(TIMING_CODES))
        checks.labels(frame, "Annuitant Status", list(STATUS_CODES))
        for name in ("Product Code", "Product_Code"):
            if name in frame.columns and (frame[name].cast(pl.String) != self.code).any():
                checks.error(f"column '{name}' must be {self.code}")
        return checks.issues

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        issues = self.validate(frame)
        if any(issue.severity == "error" for issue in issues):
            return issues
        checks = PolicyChecks(self.prefix)
        start = checks.dates(frame, "Policy Start Date")
        months = frame.select(
            months_in_force(pl.lit(start), valuation_date).alias("months"),
            numeric("Guarantee Period (Months)").alias("guarantee"),
            (pl.col("Annuitant Status").cast(pl.String) == "Deceased").alias("deceased"),
        )
        future = months["months"] < 1
        if future.any():
            checks.error(
                "Policy Start Date is after the valuation date: the single premium must be "
                f"received before valuation; {checks._rows(future)}"
            )
        spent = months["deceased"] & (months["months"] >= months["guarantee"])
        if spent.any():
            checks.error(
                "Annuitant Status Deceased needs a guaranteed payment after the valuation date "
                f"(Guarantee Period beyond the months in force); {checks._rows(spent)}"
            )
        return [*issues, *checks.issues]
