"""Rider raw-input checks, option agreement and day-adjusted maturity."""

import polars as pl

from avk.inputs.policies import numeric
from avk.inputs.validation import Issue, MaturityRule, Stage
from avk.products.authoring import PolicyChecks, ambiguous
from avk.products.term.validation import TermPolicyValidator

OPTIONS = {1: "ACCIDENTAL_DEATH_RIDER", 2: "CRITICAL_ILLNESS_RIDER", 3: "DISABILITY_RIDER"}


class RiderPolicyValidator(TermPolicyValidator):
    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)", adjust_day=True)

    def __init__(self, code: str) -> None:
        super().__init__(code, premium_column="Rider Premium")
        self.code = code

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
        expected = next(option for option, code in OPTIONS.items() if code == self.code)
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
