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
from avk.inputs.validation import Issue
from avk.model.lang import Binding
from avk.outputs.schema import CALENDAR, POLICY, STEP, Entry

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
    """A numeric policy column's rule: whole numbers only, and the smallest value allowed."""

    integer: bool = False
    minimum: float | None = None
    strict: bool = False  # True: values must exceed `minimum`
    decimals: int | None = None  # at most this many decimal places


class PolicyChecks:
    """Issues for one policy table, each message led by `prefix`."""

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix
        self.issues: list[Issue] = []

    def error(self, message: str) -> None:
        self.issues.append(Issue("error", f"{self.prefix}: {message}"))

    def warning(self, message: str) -> None:
        self.issues.append(Issue("warning", f"{self.prefix}: {message}"))

    def required(self, frame: pl.DataFrame, columns: Sequence[str]) -> bool:
        """False (with an error) when the table is empty or a required column is missing."""
        if frame.is_empty():
            self.issues.append(Issue("error", f"{self.prefix} has no policies"))
            return False
        missing = sorted(set(columns) - set(frame.columns))
        if missing:
            self.error(f"missing required column(s): {missing}")
            return False
        return True

    def identifiers(self, frame: pl.DataFrame, column: str) -> None:
        if frame[column].is_null().any():
            self.error(f"missing identifier in '{column}'")
        if frame[column].is_duplicated().any():
            self.error(f"duplicate value(s) in identifier column '{column}'")

    def numbers(self, frame: pl.DataFrame, rules: Mapping[str, Number]) -> pl.DataFrame:
        """Check each column's rule; return the converted columns (null where invalid)."""
        converted = frame.select(numeric(column) for column in rules)
        for column, rule in rules.items():
            series = converted[column]
            if series.is_null().any() or (~series.is_finite()).any():
                self.error(f"column '{column}' has non-numeric or non-finite value(s)")
                continue
            fractional = series != series.floor()
            if rule.integer and fractional.any():
                self.error(f"column '{column}' must hold whole numbers; {self._rows(fractional)}")
            if rule.minimum is not None:
                low = series <= rule.minimum if rule.strict else series < rule.minimum
                if low.any():
                    relation = "above" if rule.strict else "at least"
                    self.error(
                        f"column '{column}' must be {relation} {rule.minimum:g}; {self._rows(low)}"
                    )
            if rule.decimals is not None:
                scaled = series * 10**rule.decimals
                fractional = (scaled - scaled.round(0)).abs() > 1e-6 * scaled.abs().clip(1, None)
                if fractional.any():
                    self.error(
                        f"column '{column}' has more than {rule.decimals} decimal places; "
                        f"{self._rows(fractional)}"
                    )
        return converted

    def labels(self, frame: pl.DataFrame, column: str, allowed: Sequence[str]) -> None:
        """Every value is one of `allowed` exactly (no trimming or case folding)."""
        values = frame[column].cast(pl.String)
        if values.is_null().any() or (~values.is_in(list(allowed))).any():
            self.error(f"unrecognised {column} value(s); expected {list(allowed)}")

    def dates(self, frame: pl.DataFrame, column: str) -> pl.Series:
        parsed = frame.select(dates(column, frame.schema[column])).to_series()
        if parsed.is_null().any():
            self.error(f"date column '{column}' has unparseable value(s)")
        return parsed

    @staticmethod
    def _rows(mask: pl.Series) -> str:
        return f"{mask.sum()} row(s), first at data row {int(mask.arg_max() or 0) + 1}"
