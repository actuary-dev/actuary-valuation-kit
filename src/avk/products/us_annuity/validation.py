"""United States annuity policy rules that need only the policy rows and the valuation date."""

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
    months_in_force,
    product_labels,
)
from avk.products.immediate_annuity.bindings import GENDER_CODES
from avk.products.immediate_annuity.validation import ImmediateAnnuityPolicyValidator

START, AGE = "Policy Start Date", "Age at Policy Start"
ACCOUNT, CREDITED, MINIMUM = "Account Value", "Credited Rate", "Minimum Rate"
GUARANTEE, CONTRACT = "Guarantee Period (Years)", "Contract Period (Years)"
LARGEST = 2.0**31
RATE = Number(minimum=0, maximum=0.25, maximum_strict=True)
NUMBERS = {
    AGE: Number(integer=True, minimum=0, maximum=LARGEST),
    "Distribution Channel": Number(integer=True, minimum=0, maximum=LARGEST),
    ACCOUNT: Number(minimum=0, strict=True, decimals=2),
    CREDITED: RATE,
    MINIMUM: RATE,
    GUARANTEE: Number(integer=True, minimum=1, maximum=LARGEST),
    CONTRACT: Number(integer=True, minimum=1, maximum=LARGEST),
}


class FixedAnnuityPolicyValidator(ProductPolicyValidator):
    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        return (12 * points["Contract_Years"] - points["Duration_in_Months"]).cast(pl.Int64)

    @property
    def maturity_rule(self) -> MaturityRule:
        """`validate_at` checks the end of the contract instead."""
        raise NotImplementedError("US_FIXED_ANNUITY policies have no maturity date")

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        if not checks.required(frame, ("Policy Number", START, "Gender", *NUMBERS), sample=True):
            return checks.issues
        checks.identifiers(frame, "Policy Number")
        values = checks.numbers(frame, NUMBERS)
        checks.dates(frame, START)
        checks.labels(frame, "Gender", list(GENDER_CODES))
        product_labels(checks, frame, self.code)
        if any(issue.severity == "error" for issue in checks.issues):
            return checks.issues
        checks.stage = Stage.CROSS
        checks.rows(
            "error",
            "fields.guarantee",
            f"'{GUARANTEE}' exceeds '{CONTRACT}'; {ROW_COUNT}",
            frame,
            values[GUARANTEE] > values[CONTRACT],
            column=GUARANTEE,
            accepted="whole years at or below the contract period",
            action="Correct either period",
        )
        checks.rows(
            "error",
            "fields.credited_rate",
            f"'{CREDITED}' is below '{MINIMUM}'; {ROW_COUNT}",
            frame,
            values[CREDITED] < values[MINIMUM],
            column=CREDITED,
            accepted="a yearly rate at or above the guaranteed minimum",
            action="Supply the rate credited at the valuation date",
        )
        return checks.issues

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        issues = self.validate(frame)
        if any(issue.severity == "error" for issue in issues):
            return issues
        checks = PolicyChecks(self.prefix, stage=Stage.DATED)
        start = checks.dates(frame, START)
        state = frame.select(
            months_in_force(pl.lit(start), valuation_date).alias("months"),
            (12 * numeric(CONTRACT)).alias("last"),
        )
        checks.rows(
            "error",
            "fields.dates",
            f"{START} is after the valuation date: the single premium must be received before "
            f"valuation; {ROW_COUNT}",
            frame,
            state["months"] < 1,
            column=START,
            accepted="a start month on or before the valuation month",
            action="Correct the start date or remove the contract",
        )
        checks.rows(
            "error",
            "fields.state",
            f"the contract has ended by the valuation date; {ROW_COUNT}",
            frame,
            state["months"] >= state["last"],
            column=CONTRACT,
            accepted="a contract period longer than the time in force",
            action="Correct the contract period or remove the contract",
        )
        return [*issues, *checks.issues]


class IncomeAnnuityPolicyValidator(ImmediateAnnuityPolicyValidator):
    """The rules of the immediate annuity."""
