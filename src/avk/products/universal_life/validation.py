"""UNIVERSAL_LIFE policy validation: every rule that needs only the policy rows and the
valuation date. Rules that need the loaded tables (known frequencies, channels and premium
patterns; ages in the rate tables; the grace period; the projection horizon) run in
preparation."""

from datetime import date

import polars as pl

from avk.inputs.policies import numeric
from avk.inputs.validation import Issue, MaturityRule, PolicyValidator
from avk.products.authoring import Number, PolicyChecks, months_in_force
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
    "Policy Term (Years)": Number(integer=True, minimum=0, strict=True),
    "Premium Payment Term": Number(integer=True, minimum=0),
    "Age at Policy Start": Number(integer=True, minimum=0),
    "Distribution Channel": Number(integer=True, minimum=0),
    "Face Amount": Number(minimum=0, strict=True),
    "Planned Premium": Number(minimum=0),
    "Premium Frequency": Number(integer=True, minimum=0, strict=True),
    "Premium Pattern": Number(integer=True, minimum=0),
    "Account Value": Number(minimum=0),
    "Minimum Credited Rate": Number(minimum=-0.5, strict=True),
    "Grace Months Elapsed": Number(integer=True, minimum=0),
}
# The highest minimum credited rate accepted: a guard against a percentage typed as a number.
MAXIMUM_FLOOR = 0.25


class UniversalLifePolicyValidator(PolicyValidator):
    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)")

    def __init__(self, code: str = CODE) -> None:
        self.code = code
        self.prefix = f"[{code}] policy data"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        if not checks.required(frame, REQUIRED):
            return checks.issues
        checks.identifiers(frame, "Policy Number")
        converted = checks.numbers(frame, NUMBERS)
        checks.dates(frame, "Policy Start Date")
        checks.labels(frame, "Gender", list(GENDERS))
        checks.labels(frame, "Death Benefit Option", list(OPTION_CODES))
        for name in ("Product Code", "Product_Code"):
            if name in frame.columns and (frame[name].cast(pl.String) != self.code).any():
                checks.error(f"column '{name}' must be {self.code}")
        if any(issue.severity == "error" for issue in checks.issues):
            return checks.issues
        beyond = converted["Premium Payment Term"] > converted["Policy Term (Years)"]
        if beyond.any():
            checks.error(
                f"'Premium Payment Term' exceeds 'Policy Term (Years)'; {checks._rows(beyond)}"
            )
        high = converted["Minimum Credited Rate"] >= MAXIMUM_FLOOR
        if high.any():
            checks.error(
                "column 'Minimum Credited Rate' is an annual rate as a fraction and must be "
                f"below {MAXIMUM_FLOOR:g}; {checks._rows(high)}"
            )
        # A policy in grace has an empty account: it could not pay last month's charges.
        in_grace = (converted["Grace Months Elapsed"] > 0) & (converted["Account Value"] > 0)
        if in_grace.any():
            checks.error(
                "'Grace Months Elapsed' above 0 needs an 'Account Value' of 0 (a policy in "
                f"grace could not pay its charges); {checks._rows(in_grace)}"
            )
        return checks.issues

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        # The shared rule first: no policy may have matured before the valuation date.
        issues = super().validate_at(frame, valuation_date)
        if any(issue.severity == "error" for issue in issues):
            return issues
        checks = PolicyChecks(self.prefix)
        start = checks.dates(frame, "Policy Start Date")
        months = frame.select(
            months_in_force(pl.lit(start), valuation_date).alias("months"),
            numeric("Account Value").alias("account"),
            numeric("Grace Months Elapsed").alias("grace"),
        )
        unissued = (months["months"] < 1) & ((months["account"] > 0) | (months["grace"] > 0))
        if unissued.any():
            checks.error(
                "a policy that starts after the valuation date has no account and no grace "
                f"state: 'Account Value' and 'Grace Months Elapsed' must be 0; "
                f"{checks._rows(unissued)}"
            )
        return [*issues, *checks.issues]
