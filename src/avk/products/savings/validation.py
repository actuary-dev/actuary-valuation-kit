"""Savings policy validation: raw rows are checked before any field is prepared."""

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
    ambiguous,
    ignored_policy_status,
    months_in_force,
    parameter,
    product_labels,
)
from avk.products.horizon import maturity
from avk.products.immediate_annuity.bindings import TIMING_CODES
from avk.products.savings.bindings import DEFERRED_STATUS
from avk.products.term.validation import GENDERS

ENDOWMENT_REQUIRED = (
    "Policy Number",
    "Policy Start Date",
    "Policy Term (Years)",
    "Premium Payment Term",
    "Age at Policy Start",
    "Gender",
    "Distribution Channel",
    "Premium Amount",
    "Premium Frequency",
    "Maturity Sum Assured",
    "Death Sum Assured",
    "Premiums Paid to Date",
)
WHOLE_YEARS = ("Policy Term (Years)", "Premium Payment Term")
NONNEGATIVE = (
    "Age at Policy Start",
    "Premium Amount",
    "Maturity Sum Assured",
    "Death Sum Assured",
    "Premiums Paid to Date",
)


class EndowmentPolicyValidator(PolicyValidator):
    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        # maturity_benefits pays the remaining account on the term month.
        return maturity(points)

    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)")

    def __init__(self, code: str) -> None:
        self.code = code
        self.prefix = f"[{code}] policy data"

    def duplicate_template(self) -> str:
        return f"{self.prefix}: {DUPLICATE_ID.format(column=self.identifier)}"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        if not checks.required(frame, ENDOWMENT_REQUIRED, sample=True):
            return checks.issues
        checks.identifiers(frame, self.identifier)
        checks.dates(frame, "Policy Start Date")
        checks.labels(frame, "Gender", GENDERS)
        product_labels(checks, frame, self.code)
        ignored_policy_status(checks, frame)

        columns = (*WHOLE_YEARS, *NONNEGATIVE, "Premium Frequency", "Distribution Channel")
        converted = frame.select(numeric(column) for column in columns)
        for column in columns:
            values = converted[column]
            readable = checks.numeric_format(
                frame,
                column,
                values,
                f"column '{column}' has non-numeric value(s) or non-finite value(s)",
            )
            whole_years = column in WHOLE_YEARS
            if whole_years or column in NONNEGATIVE:
                negative = values <= 0 if whole_years else values < 0
                sign = "non-positive" if whole_years else "negative"
                accepted = "numbers above 0" if whole_years else "numbers at or above 0"
                checks.rows(
                    "error",
                    "value.out_of_range",
                    f"column '{column}' has {sign} value(s)",
                    frame,
                    readable & negative,
                    column=column,
                    accepted=accepted,
                    action=f"Supply {accepted}",
                )
                readable = readable & ~negative
            if whole_years or column in (
                "Age at Policy Start",
                "Premium Frequency",
                "Distribution Channel",
            ):
                domain = "whole years above 0" if whole_years else "whole numbers"
                message = (
                    f"column '{column}' must be a whole number of years; "
                    "{count} row(s) are not, first at data row {row}"
                    if whole_years
                    else f"column '{column}' must hold whole numbers; {ROW_COUNT}"
                )
                checks.rows(
                    "error",
                    "value.not_whole",
                    message,
                    frame,
                    readable & (values != values.floor()),
                    column=column,
                    accepted=domain,
                    action="Supply a whole number",
                )
                checks.rows(
                    "error",
                    "value.out_of_range",
                    f"column '{column}' exceeds the integer range; {ROW_COUNT}",
                    frame,
                    readable & ((values >= 2.0**63) | (values < -(2.0**63))),
                    column=column,
                    accepted="whole numbers in the signed 64-bit range",
                    action="Supply a whole number in range",
                )
        if any(issue.severity == "error" for issue in checks.issues):
            return checks.issues
        checks.stage = Stage.CROSS
        checks.rows(
            "error",
            "fields.payment_term",
            "'Premium Payment Term' exceeds 'Policy Term (Years)' in {count} row(s)",
            frame,
            converted["Premium Payment Term"] > converted["Policy Term (Years)"],
            column="Premium Payment Term",
            accepted="whole years at or below the policy term",
            action="Correct either term so premiums end by the end of cover",
        )
        checks.rows(
            "warning",
            "value.zero",
            "column 'Maturity Sum Assured' has row(s) with no maturity benefit",
            frame,
            converted["Maturity Sum Assured"] == 0,
            column="Maturity Sum Assured",
            accepted="a nonnegative maturity benefit",
            action="Confirm the zero maturity benefit",
        )
        return checks.issues


DEFERRED_REQUIRED = (
    "Policy Number",
    "Policy Start Date",
    "Age at Policy Start",
    "Gender",
    "Distribution Channel",
    "Deferral Period (Years)",
    "Premium Amount",
    "Premium Frequency",
    "Premium Payment Term",
    "Guaranteed Crediting Rate",
    "Account Value",
    "Premiums Paid to Date",
    "Guarantee Period (Months)",
    "Payment Timing",
    "Policy Status",
    "Monthly Income",
)
DEFERRED_NUMBERS = {
    "Age at Policy Start": Number(integer=True, minimum=0, maximum=2.0**63, maximum_strict=True),
    "Distribution Channel": Number(integer=True, minimum=0, maximum=2.0**63, maximum_strict=True),
    "Deferral Period (Years)": Number(
        integer=True, minimum=0, strict=True, maximum=2.0**63 / 12, maximum_strict=True
    ),
    "Premium Amount": Number(minimum=0),
    "Premium Frequency": Number(
        integer=True, minimum=0, strict=True, maximum=2.0**63, maximum_strict=True
    ),
    "Premium Payment Term": Number(integer=True, minimum=0, maximum=2.0**63, maximum_strict=True),
    "Guaranteed Crediting Rate": Number(minimum=-1, strict=True),
    "Account Value": Number(minimum=0),
    "Premiums Paid to Date": Number(minimum=0),
    "Guarantee Period (Months)": Number(
        integer=True, minimum=0, maximum=2.0**63, maximum_strict=True
    ),
    "Monthly Income": Number(minimum=0, decimals=2),
}


class DeferredAnnuityPolicyValidator(PolicyValidator):
    """The deferred annuity's raw policy rules. Rules that need the basis tables (ages,
    the terminal age, factor and channel keys, premiums paid within the
    schedule) are checked when the policies are prepared."""

    def final_steps(self, points: pl.DataFrame, tables: Mapping[str, Table]) -> pl.Series:
        # guarantee_end_month counts from vesting. Certain-only payouts stop there.
        guarantee = points["Deferral_Months"] + points["Guarantee_Months"]
        terminal = (parameter(tables, "annuity_terminal_age") - points["Age_at_Entry"]) * 12
        last = points.select(
            pl.when(pl.col("Payout_Certain") == 1)
            .then(guarantee)
            .otherwise(pl.max_horizontal(terminal, guarantee))
        ).to_series()
        return (last - points["Duration_in_Months"]).cast(pl.Int64)

    def __init__(self, code: str) -> None:
        self.code = code
        self.prefix = f"[{code}] policy data"

    @property
    def maturity_rule(self) -> MaturityRule:
        """A deferred annuity has no maturity; `validate_at` checks its state instead."""
        raise NotImplementedError("DEFERRED_ANNUITY policies have no maturity date")

    def duplicate_template(self) -> str:
        return f"{self.prefix}: {DUPLICATE_ID.format(column=self.identifier)}"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        if not checks.required(frame, DEFERRED_REQUIRED, sample=True):
            return checks.issues
        checks.identifiers(frame, "Policy Number")
        converted = checks.numbers(frame, DEFERRED_NUMBERS)
        checks.dates(frame, "Policy Start Date")
        checks.labels(frame, "Gender", GENDERS)
        checks.labels(frame, "Payment Timing", list(TIMING_CODES))
        checks.labels(frame, "Policy Status", list(DEFERRED_STATUS))
        product_labels(checks, frame, self.code)
        rate = "Guaranteed Crediting Rate"
        grouping = ambiguous(frame, rate)
        high = converted[rate].is_finite() & (converted[rate] >= 0.25)
        checks.rows(
            "warning",
            "value.out_of_range",
            f"column '{rate}' is an annual rate as a fraction; {{count}} row(s) at or above 0.25",
            frame,
            high if grouping is None else high & ~grouping,
            column=rate,
            accepted="an annual rate as a fraction below 0.25",
            action="Confirm the fraction, for example 0.025 for 2.5%",
        )
        if not any(issue.severity == "error" for issue in checks.issues):
            checks.rows(
                "error",
                "fields.payment_term",
                f"'Premium Payment Term' exceeds 'Deferral Period (Years)'; {ROW_COUNT}",
                frame,
                converted["Premium Payment Term"] > converted["Deferral Period (Years)"],
                column="Premium Payment Term",
                accepted="whole years at or below the deferral period",
                action="Correct either period so premiums end by vesting",
                stage=Stage.CROSS,
            )
        return checks.issues

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        issues = self.validate(frame)
        if any(issue.severity == "error" for issue in issues):
            return issues
        checks = PolicyChecks(self.prefix, stage=Stage.DATED)
        start = checks.dates(frame, "Policy Start Date")
        state = frame.select(
            months_in_force(pl.lit(start), valuation_date).alias("months"),
            (numeric("Deferral Period (Years)") * 12).alias("vesting"),
            numeric("Guarantee Period (Months)").alias("guarantee"),
            numeric("Monthly Income").alias("income"),
            numeric("Account Value").alias("account"),
            pl.col("Policy Status").cast(pl.String).alias("status"),
        )
        deferred = state["status"] == "Deferred"
        status = "Policy Status"
        checks.rows(
            "error",
            "fields.state",
            "a policy in payment must have passed its vesting month (months in force "
            f"above Deferral Period x 12); {ROW_COUNT}",
            frame,
            ~deferred & (state["months"] <= state["vesting"]),
            column=status,
            accepted="Deferred through the vesting month",
            action="Correct the policy status, start date or deferral period",
        )
        checks.rows(
            "error",
            "fields.state",
            "Policy Status Deferred after the vesting month: the policy is in payment "
            f"(status In Payment or Guarantee Only); {ROW_COUNT}",
            frame,
            deferred & (state["months"] > state["vesting"]),
            column=status,
            accepted="In Payment or Guarantee Only after the vesting month",
            action="Correct the policy status, start date or deferral period",
        )
        checks.rows(
            "error",
            "fields.state",
            "a policy that starts after the valuation date has no account yet: "
            f"'Account Value' must be 0; {ROW_COUNT}",
            frame,
            deferred & (state["months"] < 1) & (state["account"] != 0),
            column="Account Value",
            accepted="a start month on or before valuation, or 0",
            action="Correct the start date or set the account to zero",
        )
        checks.rows(
            "error",
            "fields.state",
            "Policy Status Guarantee Only needs a guaranteed payment after the valuation "
            f"date; {ROW_COUNT}",
            frame,
            (state["status"] == "Guarantee Only")
            & (state["months"] >= state["vesting"] + state["guarantee"]),
            column="Guarantee Period (Months)",
            accepted="a guarantee period that extends beyond valuation for Guarantee Only",
            action="Correct the guarantee period or remove annuities with no remaining payments",
        )
        checks.rows(
            "error",
            "fields.state",
            f"a policy in payment needs a positive Monthly Income; {ROW_COUNT}",
            frame,
            ~deferred & (state["income"] <= 0),
            column="Monthly Income",
            accepted="positive monthly income once in payment",
            action="Supply the monthly income for each policy in payment",
        )
        checks.rows(
            "warning",
            "fields.ignored",
            "Monthly Income of a policy in deferral is ignored: the income is set at vesting",
            frame,
            deferred & (state["income"] != 0),
            column="Monthly Income",
            accepted="0 in deferral",
            action="Set Monthly Income to zero for deferred policies",
        )
        checks.rows(
            "warning",
            "fields.ignored",
            "Account Value of a policy in payment is ignored: the account was converted",
            frame,
            ~deferred & (state["account"] != 0),
            column="Account Value",
            accepted="0 in payment",
            action="Set Account Value to zero for policies in payment",
        )
        return [*issues, *checks.issues]
