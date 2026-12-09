"""Savings policy validation: raw rows are checked before any field is prepared."""

from datetime import date

import polars as pl

from avk.inputs.policies import dates, numeric
from avk.inputs.validation import Issue, MaturityRule, PolicyValidator
from avk.products.authoring import Number, PolicyChecks, months_in_force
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


def numeric_issues(
    prefix: str, frame: pl.DataFrame, columns: tuple[str, ...], whole_years: tuple[str, ...]
) -> tuple[list[Issue], pl.DataFrame]:
    """Non-numeric, negative, non-positive and fractional values in the named columns."""
    converted = frame.select(numeric(column) for column in columns)
    issues = []
    for column in columns:
        series = converted[column]
        if series.is_null().any() or (~series.is_finite()).any():
            issues.append(
                Issue(
                    "error",
                    f"{prefix}: column '{column}' has non-numeric value(s) or non-finite value(s)",
                )
            )
        elif column in whole_years:
            if (series <= 0).any():
                issues.append(
                    Issue("error", f"{prefix}: column '{column}' has non-positive value(s)")
                )
            elif (series != series.floor()).any():
                fractional = series != series.floor()
                issues.append(
                    Issue(
                        "error",
                        f"{prefix}: column '{column}' must be a whole number of years; "
                        f"{fractional.sum()} row(s) are not, first at data row "
                        f"{int(fractional.arg_max() or 0) + 1}",
                    )
                )
        elif column in NONNEGATIVE and (series < 0).any():
            issues.append(Issue("error", f"{prefix}: column '{column}' has negative value(s)"))
    return issues, converted


def identifier_issues(prefix: str, frame: pl.DataFrame) -> list[Issue]:
    issues = []
    if frame["Policy Number"].is_duplicated().any():
        issues.append(
            Issue("error", f"{prefix}: duplicate value(s) in identifier column 'Policy Number'")
        )
    if frame["Policy Number"].is_null().any():
        issues.append(Issue("error", f"{prefix}: missing identifier in 'Policy Number'"))
    if (
        frame.select(dates("Policy Start Date", frame.schema["Policy Start Date"]))
        .to_series()
        .is_null()
        .any()
    ):
        issues.append(
            Issue("error", f"{prefix}: date column 'Policy Start Date' has unparseable value(s)")
        )
    if frame["Gender"].is_null().any() or (~frame["Gender"].is_in(GENDERS)).any():
        issues.append(Issue("error", f"{prefix}: unrecognised Gender value(s); expected {GENDERS}"))
    return issues


class EndowmentPolicyValidator(PolicyValidator):
    """The endowment's raw policy rules. Rules that need the basis tables (a known premium
    frequency, channel and surrender scale; premiums paid within the schedule) are checked
    when the policies are prepared."""

    maturity_rule = MaturityRule("Policy Start Date", "Policy Term (Years)")

    def __init__(self, code: str) -> None:
        self.prefix = f"[{code}] policy data"

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        prefix = self.prefix
        if frame.is_empty():
            return [Issue("error", f"{prefix} has no policies")]
        missing = sorted(set(ENDOWMENT_REQUIRED) - set(frame.columns))
        if missing:
            return [Issue("error", f"{prefix}: missing required column(s): {missing}")]
        issues = identifier_issues(prefix, frame)
        columns = (
            *WHOLE_YEARS,
            *NONNEGATIVE,
            "Premium Frequency",
            "Distribution Channel",
        )
        found, converted = numeric_issues(prefix, frame, columns, WHOLE_YEARS)
        issues.extend(found)
        if not found:
            beyond = converted["Premium Payment Term"] > converted["Policy Term (Years)"]
            if beyond.any():
                issues.append(
                    Issue(
                        "error",
                        f"{prefix}: 'Premium Payment Term' exceeds 'Policy Term (Years)' in "
                        f"{beyond.sum()} row(s)",
                    )
                )
            if (converted["Maturity Sum Assured"] == 0).any():
                issues.append(
                    Issue(
                        "warning",
                        f"{prefix}: column 'Maturity Sum Assured' has row(s) with no maturity "
                        "benefit",
                    )
                )
        return issues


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
    "Age at Policy Start": Number(integer=True, minimum=0),
    "Distribution Channel": Number(integer=True, minimum=0),
    "Deferral Period (Years)": Number(integer=True, minimum=0, strict=True),
    "Premium Amount": Number(minimum=0),
    "Premium Frequency": Number(integer=True, minimum=0, strict=True),
    "Premium Payment Term": Number(integer=True, minimum=0),
    "Guaranteed Crediting Rate": Number(minimum=-1, strict=True),
    "Account Value": Number(minimum=0),
    "Premiums Paid to Date": Number(minimum=0),
    "Guarantee Period (Months)": Number(integer=True, minimum=0),
    "Monthly Income": Number(minimum=0, decimals=2),
}


class DeferredAnnuityPolicyValidator(PolicyValidator):
    """The deferred annuity's raw policy rules. Rules that need the basis tables (ages,
    the terminal age, factor and channel keys, the horizon, premiums paid within the
    schedule) are checked when the policies are prepared."""

    def __init__(self, code: str) -> None:
        self.code = code
        self.prefix = f"[{code}] policy data"

    @property
    def maturity_rule(self) -> MaturityRule:
        """A deferred annuity has no maturity; `validate_at` checks its state instead."""
        raise NotImplementedError("DEFERRED_ANNUITY policies have no maturity date")

    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        checks = PolicyChecks(self.prefix)
        if not checks.required(frame, DEFERRED_REQUIRED):
            return checks.issues
        checks.identifiers(frame, "Policy Number")
        converted = checks.numbers(frame, DEFERRED_NUMBERS)
        checks.dates(frame, "Policy Start Date")
        checks.labels(frame, "Gender", GENDERS)
        checks.labels(frame, "Payment Timing", list(TIMING_CODES))
        checks.labels(frame, "Policy Status", list(DEFERRED_STATUS))
        for name in ("Product Code", "Product_Code"):
            if name in frame.columns and (frame[name].cast(pl.String) != self.code).any():
                checks.error(f"column '{name}' must be {self.code}")
        if not checks.issues:
            beyond = converted["Premium Payment Term"] > converted["Deferral Period (Years)"]
            if beyond.any():
                checks.error(
                    "'Premium Payment Term' exceeds 'Deferral Period (Years)'; "
                    f"{checks._rows(beyond)}"
                )
        return checks.issues

    def validate_at(self, frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
        issues = self.validate(frame)
        if any(issue.severity == "error" for issue in issues):
            return issues
        checks = PolicyChecks(self.prefix)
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
        vested = (~deferred) & (state["months"] <= state["vesting"])
        if vested.any():
            checks.error(
                "a policy in payment must have passed its vesting month (months in force "
                f"above Deferral Period x 12); {checks._rows(vested)}"
            )
        late = deferred & (state["months"] > state["vesting"])
        if late.any():
            checks.error(
                "Policy Status Deferred after the vesting month: the policy is in payment "
                f"(status In Payment or Guarantee Only); {checks._rows(late)}"
            )
        spent = (state["status"] == "Guarantee Only") & (
            state["months"] >= state["vesting"] + state["guarantee"]
        )
        if spent.any():
            checks.error(
                "Policy Status Guarantee Only needs a guaranteed payment after the valuation "
                f"date; {checks._rows(spent)}"
            )
        unpaid = (~deferred) & (state["income"] <= 0)
        if unpaid.any():
            checks.error(
                f"a policy in payment needs a positive Monthly Income; {checks._rows(unpaid)}"
            )
        if (deferred & (state["income"] != 0)).any():
            checks.warning(
                "Monthly Income of a policy in deferral is ignored: the income is set at vesting"
            )
        if ((~deferred) & (state["account"] != 0)).any():
            checks.warning(
                "Account Value of a policy in payment is ignored: the account was converted"
            )
        return [*issues, *checks.issues]
