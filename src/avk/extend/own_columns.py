"""Policy columns that a product declares for itself, beside those of its starting product.

The declaration gives the import, the chat and the product page what they show. The run checks
every row of the book against it, and the formulas read the value as `self.policy.<Name>`.
"""

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, get_args

import polars as pl

from avk.inputs.policies import ModelPointAdapter, PreparationConfig, numeric
from avk.inputs.validation import Issue, PolicyValidator, Stage
from avk.model.data import ModelPoints, Table
from avk.products.authoring import ROW_COUNT, PolicyChecks, blank_text
from avk.products.registry import ProductFactory
from avk.runtime.errors import ConfigError, Severity

type ColumnType = Literal[
    "amount", "number", "whole number", "fraction", "years", "months", "choice"
]
TYPES: tuple[str, ...] = get_args(ColumnType.__value__)
NAME = re.compile(r"[A-Z][A-Za-z0-9]*( [A-Z0-9][A-Za-z0-9]*)*")
WHOLE = ("whole number", "years", "months", "choice")
UNITS = {
    "amount": "money, in the currency of the book",
    "fraction": "a fraction: 0.25 means 25%",
    "years": "whole years",
    "months": "whole months",
}


@dataclass(frozen=True)
class PolicyColumn:
    """One column of the policy file. The formulas read "Waiting Months" as
    `self.policy.Waiting_Months`. Without a default every policy needs a value."""

    name: str
    type: ColumnType
    description: str
    values: Mapping[int, str] = field(default_factory=dict)  # of a choice: number and meaning
    minimum: float | None = None  # 0 when nothing is said, except for a number
    maximum: float | None = None  # 1 for a fraction when nothing is said
    default: float | None = None

    def __post_init__(self) -> None:
        def refuse(told: str) -> ConfigError:
            return ConfigError(f"Policy column {self.name!r}: {told}")

        if not isinstance(self.name, str) or not NAME.fullmatch(self.name):
            raise refuse("write the name as words that start with a capital, like Waiting Months")
        if self.type not in TYPES:
            raise refuse(f"the type is one of {', '.join(TYPES)}")
        if not isinstance(self.description, str) or not self.description.strip():
            raise refuse("say in one sentence what it is")
        if (self.type == "choice") != bool(self.values):
            raise refuse("a choice needs its values, and only a choice has them")
        if any(type(key) is not int or not str(told).strip() for key, told in self.values.items()):
            raise refuse("each value of a choice is a whole number with its meaning")
        numbers = (self.minimum, self.maximum, self.default)
        if any(
            isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v)
            for v in numbers
            if v is not None
        ):
            raise refuse("the minimum, maximum and default are numbers")
        if self.values and (self.minimum, self.maximum) != (None, None):
            raise refuse("a choice has values, not a minimum or maximum")
        low, high = self.bounds
        if low is not None and high is not None and low > high:
            raise refuse("the minimum is above the maximum")
        if self.default is not None and not self._accepts(self.default):
            raise refuse(f"the default {self.default:g} is not {self.allowed}")

    @property
    def field(self) -> str:
        """The name in the formulas, after `self.policy.`."""
        return self.name.replace(" ", "_")

    @property
    def bounds(self) -> tuple[float | None, float | None]:
        if self.type in ("number", "choice"):
            return self.minimum, self.maximum
        low = 0.0 if self.minimum is None else self.minimum
        return low, 1.0 if self.type == "fraction" and self.maximum is None else self.maximum

    @property
    def allowed(self) -> str:
        """What a policy may hold, in words."""
        if self.values:
            return " or ".join(f"{key} ({told})" for key, told in self.values.items())
        low, high = self.bounds
        kind = "a whole number" if self.type in WHOLE else "a number"
        if low is not None and high is not None:
            return f"{kind} from {low:g} to {high:g}"
        if low is not None:
            return f"{kind} of {low:g} or more"
        return kind if high is None else f"{kind} of {high:g} or less"

    @property
    def unit(self) -> str:
        return UNITS.get(self.type, "")

    def _accepts(self, value: float) -> bool:
        low, high = self.bounds
        if self.values:
            return value in self.values
        whole = self.type not in WHOLE or value == math.floor(value)
        return whole and (low is None or value >= low) and (high is None or value <= high)


def column_issues(
    frame: pl.DataFrame, columns: Sequence[PolicyColumn], code: str, identifier: str
) -> list[Issue]:
    """What the rows of a book break in the declared columns. A default that is used is told."""
    checks = PolicyChecks(code)
    for column in columns:
        name, optional = column.name, column.default is not None

        def told(
            rule: str,
            message: str,
            rows: pl.Series,
            *,
            severity: Severity = "error",
            stage: Stage = Stage.ROW,
            column: PolicyColumn = column,
        ) -> None:
            checks.rows(
                severity,
                rule,
                message,
                frame,
                rows,
                column=column.name,
                accepted=column.allowed,
                action=f"Correct {column.name} in the policy file. {column.description}",
                stage=stage,
                identifier=identifier,
            )

        needs = f"column '{name}' must hold {column.allowed}"
        used = f"{column.default:g} is used" if column.default is not None else ""
        blank_level: Severity = "warning" if optional else "error"
        if name not in frame.columns:
            every = pl.repeat(True, frame.height, dtype=pl.Boolean, eager=True)
            message = f"missing column '{name}'. "
            message += f"{used} for every policy" if optional else needs
            told("policy.missing_column", message, every,
                 severity=blank_level, stage=Stage.STRUCTURE)  # fmt: skip
            continue
        blank = blank_text(frame[name])
        message = f"{used} for {{count}} blank row(s) of column '{name}'"
        if not optional:
            message = (
                f"{needs}; {{count}} row(s) are blank, first at data row {{row}}, policies {{ids}}"
            )
        rule = "value.defaulted" if optional else "value.missing"
        told(rule, message, blank, severity=blank_level)
        grouping = checks.grouping(frame, name, identifier)
        rest = ~blank if grouping is None else ~blank & ~grouping
        values = frame.select(numeric(name)).to_series()
        finite = values.is_finite().fill_null(False)
        wrong = f"{needs}; {ROW_COUNT}, policies {{ids}}"
        told("value.not_numeric", wrong, rest & ~finite)
        rest = rest & finite
        if column.values:
            told(
                "value.not_accepted", wrong, rest & ~values.is_in([float(k) for k in column.values])
            )
            continue
        low, high = column.bounds
        outside = pl.repeat(False, frame.height, dtype=pl.Boolean, eager=True)
        if low is not None:
            outside = outside | (values < low)
        if high is not None:
            outside = outside | (values > high)
        told("value.out_of_range", wrong, rest & outside)
        if column.type in WHOLE:
            told("value.not_whole", wrong, rest & ~outside & (values != values.floor()))
    return checks.issues


class _Adapter(ModelPointAdapter):
    """Adds the declared columns as numbers under their formula names, then prepares as usual."""

    def __init__(self, adapter: ModelPointAdapter, columns: Sequence[PolicyColumn]) -> None:
        self.adapter, self.columns = adapter, columns
        self.code, self.table = adapter.code, adapter.table

    def product_codes(self, frame: pl.DataFrame) -> pl.Series:
        return self.adapter.product_codes(frame)

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        added = []
        for column in self.columns:
            value = pl.lit(None, dtype=pl.Float64)
            if column.name in frame.columns:
                value = numeric(column.name).cast(pl.Float64)
            usual = pl.lit(column.default, dtype=pl.Float64)
            added.append(pl.coalesce(value, usual).alias(column.field))
        return self.adapter.prepare(frame.with_columns(added), config)


class WithOwnColumns(ProductFactory):
    """Put before the product's own factory: `class F(WithOwnColumns, TermFactory)`. The product
    class names the columns too: `FIELDS = (*Term.FIELDS, "Waiting_Months")`."""

    own_columns: tuple[PolicyColumn, ...]

    def __init_subclass__(cls, **given: Any) -> None:
        super().__init_subclass__(**given)
        definition = getattr(cls, "definition_class", None)
        if "own_columns" not in vars(cls) or definition is None:
            return
        fields = [column.field for column in cls.own_columns]
        usual = next(kind.FIELDS for kind in definition.__mro__[1:] if hasattr(kind, "FIELDS"))
        for name in fields:
            if name in usual or fields.count(name) > 1:
                raise ConfigError(f"{cls.code}: the policy column {name} exists already")
            if name not in definition.FIELDS:
                raise ConfigError(
                    f"{cls.code}: add {name} to FIELDS of {definition.__name__}, so that its "
                    "formulas can read it"
                )

    def _checked(self, validator: PolicyValidator) -> PolicyValidator:
        usual = validator.validate_at

        def validate_at(frame: pl.DataFrame, valuation_date: date) -> list[Issue]:
            own = column_issues(frame, self.own_columns, self.code, validator.identifier)
            return usual(frame, valuation_date) + own

        validator.validate_at = validate_at  # type: ignore[method-assign]
        return validator

    def validator(self) -> PolicyValidator:
        return self._checked(super().validator())  # type: ignore[safe-super]

    def recognition_validator(self) -> PolicyValidator:
        usual = super().recognition_validator()
        # The default asks `validator`, whose rows are checked already.
        return usual if "validate_at" in vars(usual) else self._checked(usual)

    def model_point_adapter(self, tables: Mapping[str, Table]) -> ModelPointAdapter:
        usual = super().model_point_adapter(tables)  # type: ignore[safe-super]
        return _Adapter(usual, self.own_columns)

    def companion_adapter(
        self, tables: Mapping[str, Table], companions: Mapping[str, pl.DataFrame]
    ) -> ModelPointAdapter:
        return _Adapter(super().companion_adapter(tables, companions), self.own_columns)
