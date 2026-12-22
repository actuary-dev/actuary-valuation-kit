"""Definition-layer helpers for adding a product: the declarations every factory, adapter
and validator repeats, written once.

- Output: `POLICY_MONTH_KEYS`, `LAYERS` and `layered` spell the standard keys and the
  `<section>_<name>_<layer>` output names.
- Assumptions: `declare_age_sex` and `declare_interest_curves` declare the common tables.
- Preparation: `product_codes` and `months_in_force` derive the standard fields.
- Validation: `PolicyChecks` collects the usual policy-table issues with one message prefix.

See `docs/developer/adding-a-product.md` for the steps that use them.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import polars as pl

from avk.assumptions.context import AssumptionBinding, declare
from avk.assumptions.models import InterestCurveAssumption, MortalityAssumption
from avk.inputs.policies import dates, numeric
from avk.inputs.validation import Issue, Stage, row_finding
from avk.model.lang import Binding
from avk.outputs.schema import CALENDAR, POLICY, STEP, Entry
from avk.runtime.errors import Severity

# Output layer suffixes are shared across all product families.
LAYERS = {"reserving": "reserving", "be": "BE", "mc": "MC"}
# The keys leading every per-policy-month row; `Policy_Month` reads the `policy_month` column.
POLICY_MONTH_KEYS: tuple[Entry, ...] = (
    ("Policy_Number", POLICY, None),
    ("Policy_Month", "policy_month", None),
    ("Calendar_Month", CALENDAR, None),
    ("Projection_Step", STEP, None),
)
INTEREST_COLUMNS = ("ROI", "VROI", "Reference Forward Rates")
# Comma thousands groups only. "1,5" or "12,00" may be decimals.
GROUPED = r"^\s*[+-]?\d{1,3}(,\d{3})+(\.\d*)?\s*$"
ROW_COUNT = "{count} row(s), first at data row {row}"
DUPLICATE_ID = "duplicate value(s) in identifier column '{column}'"


def layered(
    section: str, columns: Iterable[tuple[str, str]], bases: Sequence[str]
) -> tuple[Entry, ...]:
    """Output entries `<section>_<name>_<layer>` for each basis, in basis order, reading
    `(name, column)` pairs."""
    pairs = tuple(columns)
    return tuple(
        (f"{section}_{name}_{LAYERS[basis]}", column, basis)
        for basis in bases
        for name, column in pairs
    )


def declare_age_sex(
    declared: Mapping[str, Binding],
    name: str,
    columns: tuple[str, ...],
    *,
    units: str = "probability",
) -> AssumptionBinding:
    """An age-by-sex rate table (`avk_mortality_v1`): the formulas declare its age rules."""
    assert units in ("probability", "fraction")
    return declare(
        declared,
        name,
        MortalityAssumption,
        "age_sex",
        "probability" if units == "probability" else "fraction",
        columns=columns,
        format_name="avk_mortality_v1",
    )


def declare_interest_curves(
    declared: Mapping[str, Binding], name: str = "interest_rates"
) -> AssumptionBinding:
    """The annual interest curve the scenario generator reads (`ROI`, `VROI`, reference)."""
    return declare(
        declared,
        name,
        InterestCurveAssumption,
        "annual_curve",
        "annual_effective",
        columns=INTEREST_COLUMNS,
        below="error",
        above="error",
    )


def product_codes(frame: pl.DataFrame, code: str) -> pl.Series:
    """The policy rows' product codes: the `Product_Code` or `Product Code` column, else the
    factory's own code on every row."""
    for name in ("Product_Code", "Product Code"):
        if name in frame.columns:
            return frame[name].cast(pl.String).rename("Product_Code")
    return pl.repeat(code, frame.height, dtype=pl.String, eager=True).alias("Product_Code")


def months_in_force(start: pl.Expr, valuation_date: date) -> pl.Expr:
    """Inclusive calendar months from the start month to the valuation month: 1 for a policy
    that started in the valuation month (no day adjustment)."""
    return (
        (valuation_date.year - start.dt.year()) * 12 + valuation_date.month - start.dt.month() + 1
    )


@dataclass(frozen=True)
class Number:
    """The bounds and precision of a numeric policy column."""

    integer: bool = False
    minimum: float | None = None
    strict: bool = False  # True: values must exceed `minimum`
    decimals: int | None = None  # at most this many decimal places
    maximum: float | None = None
    maximum_strict: bool = False


def ambiguous(frame: pl.DataFrame, column: str) -> pl.Series | None:
    """Text values whose commas are not thousands groups."""
    if frame.schema[column] not in (pl.String, pl.Categorical, pl.Enum):
        return None
    text = frame[column].cast(pl.String)
    return (text.str.contains(",", literal=True) & ~text.str.contains(GROUPED)).fill_null(False)


def blank_text(values: pl.Series) -> pl.Series:
    return values.cast(pl.String).str.strip_chars().eq("").fill_null(True)


class PolicyChecks:
    """Issues for one policy table, each message led by `prefix`."""

    def __init__(self, prefix: str, *, stage: int = Stage.ROW) -> None:
        self.prefix = prefix
        self.stage = stage
        self.issues: list[Issue] = []

    def error(self, message: str, *, code: str = "unclassified") -> None:
        self.issues.append(Issue("error", f"{self.prefix}: {message}", code, stage=self.stage))

    def warning(self, message: str, *, code: str = "unclassified") -> None:
        self.issues.append(Issue("warning", f"{self.prefix}: {message}", code, stage=self.stage))

    def rows(
        self,
        severity: Severity,
        code: str,
        template: str,
        frame: pl.DataFrame,
        mask: pl.Series,
        *,
        column: str,
        accepted: str,
        action: str,
        stage: int | None = None,
        identifier: str = "Policy Number",
    ) -> None:
        if mask.any():
            self.issues.append(
                row_finding(
                    severity,
                    code,
                    f"{self.prefix}: {template}",
                    frame,
                    mask,
                    column=column,
                    accepted=accepted,
                    action=action,
                    stage=self.stage if stage is None else stage,
                    identifier=identifier,
                )
            )

    def missing_columns(self, frame: pl.DataFrame, missing: list[str], message: str) -> None:
        self.issues.append(
            Issue(
                "error",
                f"{self.prefix}: {message}",
                "policy.missing_column",
                column=", ".join(missing),
                accepted="all required columns",
                action="Add the missing columns to the extract",
                count=frame.height,
                total=frame.height,
                stage=Stage.STRUCTURE,
            )
        )

    def required(self, frame: pl.DataFrame, columns: Sequence[str]) -> bool:
        """False (with an error) when the table is empty or a required column is missing."""
        if frame.is_empty():
            self.issues.append(
                Issue(
                    "error",
                    f"{self.prefix} has no policies",
                    "policy.empty",
                    accepted="at least one policy row",
                    action="Supply a policy extract with rows",
                    count=0,
                    total=0,
                    stage=Stage.STRUCTURE,
                )
            )
            return False
        missing = sorted(set(columns) - set(frame.columns))
        if missing:
            self.missing_columns(frame, missing, f"missing required column(s): {missing}")
            return False
        return True

    def identifiers(self, frame: pl.DataFrame, column: str) -> None:
        blank = blank_text(frame[column])
        self.rows(
            "error",
            "policy.duplicate_id",
            DUPLICATE_ID.format(column=column),
            frame,
            ~blank & ~frame[column].is_first_distinct(),
            column=column,
            identifier=column,
            accepted="a policy number used once in the book",
            action="Remove the repeated rows, or correct their policy numbers",
        )
        self.rows(
            "error",
            "policy.missing_id",
            f"missing identifier in '{column}'",
            frame,
            blank,
            column=column,
            identifier=column,
            accepted="a nonblank policy number",
            action="Supply a policy number for each blank identifier",
        )

    def numeric_format(
        self, frame: pl.DataFrame, column: str, values: pl.Series, template: str
    ) -> pl.Series:
        """Report unreadable values and return the mask for domain checks."""
        grouping = ambiguous(frame, column)
        finite = values.is_finite().fill_null(False)
        if grouping is not None:
            self.rows(
                "error",
                "value.ambiguous_grouping",
                f"column '{column}' has ambiguous digit grouping; {ROW_COUNT}. Write numbers "
                "without separators or with comma thousands groups such as 1,200.50",
                frame,
                grouping,
                column=column,
                accepted="unambiguous thousands groups",
                action="Write numbers without separators or with comma thousands groups",
            )
        self.rows(
            "error",
            "value.not_numeric",
            template,
            frame,
            ~finite if grouping is None else ~finite & ~grouping,
            column=column,
            accepted="a finite number",
            action="Supply a finite numeric value in the extract",
        )
        return finite if grouping is None else finite & ~grouping

    def numbers(self, frame: pl.DataFrame, rules: Mapping[str, Number]) -> pl.DataFrame:
        """Check each column's rule; return the converted columns (null where invalid)."""
        converted = frame.select(numeric(column) for column in rules)
        parsed = []
        for column, rule in rules.items():
            series = converted[column]
            readable = self.numeric_format(
                frame, column, series, f"column '{column}' has non-numeric or non-finite value(s)"
            )
            parsed.append(series.zip_with(readable, pl.Series(column, [None], dtype=pl.Float64)))
            if rule.minimum is not None:
                low = series <= rule.minimum if rule.strict else series < rule.minimum
                relation = "above" if rule.strict else "at least"
                self.rows(
                    "error",
                    "value.out_of_range",
                    f"column '{column}' must be {relation} {rule.minimum:g}; {ROW_COUNT}",
                    frame,
                    readable & low,
                    column=column,
                    accepted=f"numbers {relation} {rule.minimum:g}",
                    action=f"Supply a value {relation} {rule.minimum:g}",
                )
                readable = readable & ~low
            if rule.maximum is not None:
                high = series >= rule.maximum if rule.maximum_strict else series > rule.maximum
                relation = "below" if rule.maximum_strict else "at most"
                self.rows(
                    "error",
                    "value.out_of_range",
                    f"column '{column}' must be {relation} {rule.maximum:g}; {ROW_COUNT}",
                    frame,
                    readable & high,
                    column=column,
                    accepted=f"numbers {relation} {rule.maximum:g}",
                    action=f"Supply a value {relation} {rule.maximum:g}",
                )
                readable = readable & ~high
            if rule.integer:
                fractional = series != series.floor()
                self.rows(
                    "error",
                    "value.not_whole",
                    f"column '{column}' must hold whole numbers; {ROW_COUNT}",
                    frame,
                    readable & fractional,
                    column=column,
                    accepted="whole numbers",
                    action="Supply a whole number",
                )
                readable = readable & ~fractional
            if rule.decimals is not None:
                scaled = series * 10**rule.decimals
                fractional = (scaled - scaled.round(0)).abs() > 1e-6 * scaled.abs().clip(1, None)
                self.rows(
                    "error",
                    "value.too_many_decimals",
                    f"column '{column}' has more than {rule.decimals} decimal places; {ROW_COUNT}",
                    frame,
                    readable & fractional,
                    column=column,
                    accepted=f"at most {rule.decimals} decimal places",
                    action=f"Supply an amount with at most {rule.decimals} decimal places",
                )
        return pl.DataFrame(parsed)

    def labels(self, frame: pl.DataFrame, column: str, allowed: Sequence[str]) -> None:
        """Every value is one of `allowed` exactly (no trimming or case folding)."""
        values = frame[column].cast(pl.String)
        self.rows(
            "error",
            "value.not_accepted",
            f"unrecognised {column} value(s); expected {list(allowed)}",
            frame,
            ~values.is_in(list(allowed)).fill_null(False),
            column=column,
            accepted=f"one of {list(allowed)}",
            action="Use one of the accepted labels exactly",
        )

    def dates(self, frame: pl.DataFrame, column: str) -> pl.Series:
        parsed = frame.select(dates(column, frame.schema[column])).to_series()
        self.rows(
            "error",
            "value.unparseable_date",
            f"date column '{column}' has unparseable value(s)",
            frame,
            parsed.is_null(),
            column=column,
            accepted="a readable date",
            action="Supply a valid date, for example YYYY-MM-DD",
        )
        return parsed

    @staticmethod
    def _rows(mask: pl.Series) -> str:
        return f"{mask.sum()} row(s), first at data row {int(mask.arg_max() or 0) + 1}"
