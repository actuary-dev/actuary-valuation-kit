"""IMMEDIATE_ANNUITY policy validation: every rule that needs only the policy rows and the
valuation date. Preparation checks mortality ages against the loaded tables."""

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
    months_in_force,
    parameter,
    product_labels,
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


class ImmediateAnnuityPolicyValidator(PolicyValidator):
    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        # Payout releases living annuitants at terminal age and certain lives at guarantee end.
        terminal = (parameter(tables, "annuity_terminal_age") - points["Age_at_Entry"]) * 12
        last = points.select(
            pl.when(pl.col("Annuitant_Alive") == 1)
            .then(pl.max_horizontal(terminal, "Guarantee_Months"))
            .otherwise("Guarantee_Months")
        ).to_series()
        return (last - points["Duration_in_Months"]).cast(pl.Int64)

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
        if not checks.required(frame, REQUIRED, sample=True):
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
