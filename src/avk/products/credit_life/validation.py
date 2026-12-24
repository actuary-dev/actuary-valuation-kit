"""Raw policy domains for credit life."""

from collections.abc import Mapping

import polars as pl

from avk.inputs.policies import dates, numeric
from avk.inputs.validation import Issue, MaturityRule, PolicyValidator, row_finding
from avk.model.data import Table
from avk.products.authoring import (
    ROW_COUNT,
    PolicyChecks,
    ambiguous,
    blank_text,
    ignored_policy_status,
    product_labels,
)
from avk.products.horizon import maturity
from avk.products.term.validation import GENDER_CODES, SMOKING_CODES

NUMERIC = (
    "Premium",
    "Loan Amount",
    "EMI amount",
    "Interest Rate",
    "Mode",
    "Age at Policy Start",
    "Policy Term (Years)",
    "Moratorium Period (months)",
    "Interest Accrue",
    "Reducing SA",
    "Mortality Table Loading Flag",
    "Distribution Channel",
)
REQUIRED = (*NUMERIC, "Policy ID", "Policy start date", "Gender", "Smoker")
DEFAULTS = {"Mode": 1, "Interest Accrue": 0, "Mortality Table Loading Flag": 0}
FLAGS = ("Interest Accrue", "Reducing SA", "Mortality Table Loading Flag")
WHOLE = ("Age at Policy Start", "Moratorium Period (months)", "Distribution Channel")
TERM = "Policy Term (Years)"
START = "Policy start date"
CODE = "CREDIT_LIFE"


class CreditLifePolicyValidator(PolicyValidator):
    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        # term_months takes whole months of the loan term.
        return maturity(points)

    identifier = "Policy ID"
    day_first_dates = (START,)
    maturity_rule = MaturityRule(START, TERM)

    def duplicate_template(self) -> str:
        return "[CREDIT_LIFE] missing or duplicate Policy ID"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks("[CREDIT_LIFE] policy data")
        if not checks.required(
            frame,
            REQUIRED,
            identifier=self.identifier,
            missing_message="[CREDIT_LIFE] missing required columns {missing}",
        ):
            return checks.issues
        blank = blank_text(frame[self.identifier])
        for mask, code, accepted, action in (
            (blank, "policy.missing_id", "a nonblank policy number", "Supply a Policy ID"),
            (
                ~blank & ~frame[self.identifier].is_first_distinct(),
                "policy.duplicate_id",
                "a policy number used once in the book",
                "Remove repeated rows or correct their Policy IDs",
            ),
        ):
            if mask.any():
                checks.issues.append(
                    row_finding(
                        "error",
                        code,
                        self.duplicate_template(),
                        frame,
                        mask,
                        column=self.identifier,
                        identifier=self.identifier,
                        accepted=accepted,
                        action=action,
                    )
                )

        converted = frame.select(numeric(column) for column in NUMERIC)
        for column in NUMERIC:
            values = converted[column]
            grouping = ambiguous(frame, column)
            if grouping is not None:
                checks.rows(
                    "error",
                    "value.ambiguous_grouping",
                    f"column '{column}' has ambiguous digit grouping; {ROW_COUNT}. Write numbers "
                    "without separators or with comma thousands groups such as 1,200.50",
                    frame,
                    grouping,
                    column=column,
                    identifier=self.identifier,
                    accepted="unambiguous thousands groups",
                    action="Write numbers without separators or with comma thousands groups",
                )
            blank = (
                blank_text(frame[column])
                if column in DEFAULTS
                else pl.repeat(False, frame.height, dtype=pl.Boolean, eager=True)
            )
            if column in DEFAULTS:
                default = DEFAULTS[column]
                checks.rows(
                    "warning",
                    "value.defaulted",
                    f"column '{column}' used the documented default {default}; {ROW_COUNT}",
                    frame,
                    blank,
                    column=column,
                    identifier=self.identifier,
                    accepted="1 or blank" if column == "Mode" else "0, 1 or blank",
                    action=f"Supply {default} explicitly to confirm the default",
                )
            finite = values.is_finite().fill_null(False)
            invalid = ~finite & ~blank
            readable = finite & ~blank
            if grouping is not None:
                invalid = invalid & ~grouping
                readable = readable & ~grouping
            if invalid.any():
                checks.issues.append(
                    row_finding(
                        "error",
                        "value.not_numeric",
                        f"[CREDIT_LIFE] {column} must contain finite numeric values",
                        frame,
                        invalid,
                        column=column,
                        identifier=self.identifier,
                        accepted="a finite number",
                        action="Supply a finite numeric value in the extract",
                    )
                )
            self.check_number(checks, frame, column, values, readable)

        bad_date = frame.select(dates(START, frame.schema[START])).to_series().is_null()
        if bad_date.any():
            checks.issues.append(
                row_finding(
                    "error",
                    "value.unparseable_date",
                    "[CREDIT_LIFE] unparseable Policy start date",
                    frame,
                    bad_date,
                    column=START,
                    identifier=self.identifier,
                    accepted="a readable date",
                    action="Supply a valid date, for example YYYY-MM-DD",
                )
            )
        for column, labels in (("Gender", GENDER_CODES), ("Smoker", SMOKING_CODES)):
            checks.rows(
                "error",
                "value.not_accepted",
                f"unrecognised {column} value(s); expected {list(labels)}",
                frame,
                ~frame[column].cast(pl.String).is_in(list(labels)).fill_null(False),
                column=column,
                identifier=self.identifier,
                accepted=f"one of {list(labels)}",
                action="Use one of the accepted labels exactly",
            )
        product_labels(checks, frame, CODE, identifier=self.identifier)
        ignored_policy_status(checks, frame, identifier=self.identifier)
        return checks.issues

    def check_number(
        self,
        checks: PolicyChecks,
        frame: pl.DataFrame,
        column: str,
        values: pl.Series,
        readable: pl.Series,
    ) -> None:
        if column == "Mode":
            for mask, message in (
                (values == 12, "CREDIT_LIFE Mode 12 is not supported"),
                (~values.is_in([1, 12]), "[CREDIT_LIFE] Mode must be 1"),
            ):
                if (bad := readable & mask).any():
                    checks.issues.append(
                        row_finding(
                            "error",
                            "value.not_accepted",
                            message,
                            frame,
                            bad,
                            column=column,
                            identifier=self.identifier,
                            accepted="1 or blank",
                            action="Supply Mode 1 for a single premium",
                        )
                    )
            return

        if column in FLAGS:
            bad = readable & ~values.is_in([0, 1])
            message = f"[CREDIT_LIFE] {column} must be 0 or 1"
            accepted = "0, 1 or blank" if column in DEFAULTS else "0 or 1"
            code = "value.not_accepted"
        elif column in ("Loan Amount", TERM):
            bad = readable & (values <= 0)
            message = f"[CREDIT_LIFE] {column} must be positive"
            accepted = "numbers above 0"
            code = "value.out_of_range"
        else:
            bad = readable & (values < 0)
            message = f"[CREDIT_LIFE] {column} must be nonnegative"
            accepted = "numbers at or above 0"
            code = "value.out_of_range"
        if bad.any():
            checks.issues.append(
                row_finding(
                    "error",
                    code,
                    message,
                    frame,
                    bad,
                    column=column,
                    identifier=self.identifier,
                    accepted=accepted,
                    action=f"Supply {accepted}",
                )
            )

        valid = readable & ~bad
        if column in WHOLE:
            checks.rows(
                "error",
                "value.not_whole",
                f"column '{column}' must hold whole numbers; {ROW_COUNT}",
                frame,
                valid & (values != values.floor()),
                column=column,
                identifier=self.identifier,
                accepted="whole numbers",
                action="Supply a whole number",
            )
            if column != "Distribution Channel":
                checks.rows(
                    "error",
                    "value.out_of_range",
                    f"column '{column}' exceeds the integer range; {ROW_COUNT}",
                    frame,
                    valid & (values >= 2.0**63),
                    column=column,
                    identifier=self.identifier,
                    accepted="whole numbers below 2^63",
                    action="Supply a whole number in range",
                )
        elif column == TERM:
            months = values * 12
            checks.rows(
                "warning",
                "value.rounded",
                f"column '{column}' is rounded down to whole months; {ROW_COUNT}",
                frame,
                valid & (months != months.floor()),
                column=column,
                identifier=self.identifier,
                accepted="years such that term x 12 is a whole number of months",
                action="Express the intended duration in years so it gives whole months",
            )
        elif column == "Interest Rate":
            checks.rows(
                "warning",
                "value.out_of_range",
                f"column '{column}' is an annual rate as a fraction; {ROW_COUNT} at or above 1",
                frame,
                valid & (values >= 1),
                column=column,
                identifier=self.identifier,
                accepted="an annual rate as a fraction below 1",
                action="Confirm the fraction, for example 0.06 for 6%",
            )
