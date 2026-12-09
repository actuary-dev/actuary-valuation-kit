"""UNIVERSAL_LIFE model points: vectorized preparation from the run's validated tables.

Preparation proves, before projection, that every keyed lookup lands on a table row, that
every age lies in the mortality and cost-of-insurance tables, that the premium patterns are
nonnegative, that the floor switch and grace period are valid, that no policy is already
beyond its grace period, and that the projection horizon reaches every policy's maturity.
"""

import math
from collections.abc import Mapping

import numpy as np
import polars as pl

from avk.inputs.policies import ModelPointAdapter, PreparationConfig, dates, numeric
from avk.model.data import ModelPoints, Table
from avk.products.authoring import months_in_force, product_codes
from avk.products.term.bindings import RENEWAL
from avk.products.term.validation import GENDER_CODES
from avk.products.universal_life.bindings import (
    COI_RATES,
    COMMISSIONS,
    EXPENSES,
    FLOOR_SWITCH,
    GRACE_PERIOD,
    OPTION_CODES,
    PREMIUM_PATTERNS,
    SURRENDER_CHARGES,
    SURRENDER_RATES,
)
from avk.runtime.errors import InputError

# Policy keys that index a table directly: (column, table, table axis, error fragment).
KEYED_LOOKUPS = (
    ("Premium Frequency", "premium_frequency_factors", 0, "premium frequency not in"),
    ("Distribution Channel", SURRENDER_RATES, 1, "channel not in"),
    ("Distribution Channel", SURRENDER_CHARGES, 1, "channel not in"),
    ("Distribution Channel", COMMISSIONS, 1, "channel not in"),
    ("Premium Pattern", PREMIUM_PATTERNS, 1, "premium pattern not in"),
)
# Integer model-point fields; every other field is float64.
INTEGER_FIELDS = frozenset(
    {
        "Premium_Payment_Term",
        "Premium_Frequency",
        "Premium_Pattern",
        "Distribution_Channel",
        "Age_at_Entry",
        "Gender_Code",
        "Duration_in_Months",
        "Death_Benefit_Option",
    }
)


def parameter(tables: Mapping[str, Table], name: str) -> float:
    """One product parameter from the run's loaded `product_parameters` table."""
    loaded = tables["product_parameters"]
    keys = loaded.axes[0].keys
    if name not in keys:
        raise InputError(f"product_parameters: missing parameter {name}")
    return float(loaded.values[keys.index(name)].ravel()[0])


class UniversalLifeModelPointAdapter(ModelPointAdapter):
    def __init__(
        self, code: str, table: str, tables: Mapping[str, Table], fields: tuple[str, ...]
    ) -> None:
        self.code = code
        self.table = table
        self.tables = tables
        self.fields = fields

    def product_codes(self, frame: pl.DataFrame) -> pl.Series:
        return product_codes(frame, self.code)

    def check_keys(self, frame: pl.DataFrame) -> None:
        """Prove every keyed lookup lands on a table row before any field is derived."""
        for column, name, axis, fragment in KEYED_LOOKUPS:
            keys = self.tables[name].axes[axis].keys
            values = frame[column].cast(pl.String).str.replace_all(",", "").cast(pl.Float64)
            if values.is_null().any() or (~values.is_in([float(k) for k in keys])).any():
                raise InputError(f"{self.table}: {fragment} {name}")

    def check_parameters(self) -> float:
        """The floor switch is 0 or 1 and the grace period a whole number of months from 1;
        return the grace period."""
        switch = parameter(self.tables, FLOOR_SWITCH)
        if switch not in (0.0, 1.0):
            raise InputError(f"product_parameters: {FLOOR_SWITCH} must be 0 (off) or 1 (on)")
        grace = parameter(self.tables, GRACE_PERIOD)
        if grace < 1 or grace != math.floor(grace):
            raise InputError(f"product_parameters: {GRACE_PERIOD} must be a whole number from 1")
        patterns = self.tables[PREMIUM_PATTERNS].values
        if (patterns < 0).any():
            raise InputError(f"{PREMIUM_PATTERNS}: a premium fraction may not be negative")
        return grace

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        self.check_keys(frame)
        grace = self.check_parameters()
        codes = self.dispatched_codes(frame, config)
        start = dates("Policy Start Date", frame.schema["Policy Start Date"])
        prepared = frame.with_columns(
            start.alias("Policy Start Date"),
            numeric("Policy Term (Years)").alias("Policy_Term"),
            numeric("Premium Payment Term").cast(pl.Int64).alias("Premium_Payment_Term"),
            numeric("Age at Policy Start").cast(pl.Int64).alias("Age_at_Entry"),
            pl.col("Gender").replace_strict(GENDER_CODES).cast(pl.Int64).alias("Gender_Code"),
            numeric("Distribution Channel").cast(pl.Int64).alias("Distribution_Channel"),
            numeric("Face Amount").alias("Face_Amount"),
            pl.col("Death Benefit Option")
            .replace_strict(OPTION_CODES)
            .cast(pl.Int64)
            .alias("Death_Benefit_Option"),
            numeric("Planned Premium").alias("Planned_Premium"),
            numeric("Premium Frequency").cast(pl.Int64).alias("Premium_Frequency"),
            numeric("Premium Pattern").cast(pl.Int64).alias("Premium_Pattern"),
            numeric("Account Value").alias("Account_Value"),
            numeric("Minimum Credited Rate").alias("Minimum_Credited_Rate"),
            numeric("Grace Months Elapsed").alias("Grace_Months"),
            months_in_force(start, config.valuation_date)
            .cast(pl.Int64)
            .alias("Duration_in_Months"),
            pl.col("Policy Number").cast(pl.String).alias("Policy_Number"),
            codes,
        )
        frequency = prepared["Premium_Frequency"].to_numpy()
        if ((frequency <= 0) | (12 % np.maximum(frequency, 1) != 0)).any():
            raise InputError(f"{self.table}: premium frequency must be 1, 2, 3, 4, 6 or 12")
        spent = prepared["Grace_Months"].to_numpy() >= grace
        if spent.any():
            raise InputError(
                f"{self.table}: 'Grace Months Elapsed' must be below the grace period "
                f"({grace:g} months, {GRACE_PERIOD}): such a policy has already lapsed; "
                f"{int(spent.sum())} row(s), first at data row {int(np.argmax(spent)) + 1}"
            )
        self.check_ages(prepared)
        self.check_horizon(prepared, config)
        additions: list[pl.Series | pl.Expr] = []
        face = prepared["Face_Amount"].to_numpy()
        knots = self.tables[EXPENSES].values
        for index, field in ((1, "percent_prem"), (2, "fixed"), (3, "percent_sa")):
            additions.append(
                pl.Series(
                    f"initial_{field}_expense_rate", np.interp(face, knots[:, 0], knots[:, index])
                )
            )
        renewal = self.tables[f"{EXPENSES}/renewal"].values
        for category, field in (
            ("Fixed expenses", "renewal_fixed_expense"),
            ("% of Prem", "renewal_percent_prem_expense_rate"),
            ("Claim expenses", "claim_expense_rate"),
        ):
            value = float(renewal[RENEWAL.index(category)])
            additions.append(pl.lit(value, dtype=pl.Float64).alias(field))
        prepared = prepared.with_columns(additions)
        prepared = prepared.with_columns(
            pl.col(name).cast(pl.Int64 if name in INTEGER_FIELDS else pl.Float64)
            for name in self.fields
        )
        return ModelPoints(prepared, self.fields)

    def check_ages(self, prepared: pl.DataFrame) -> None:
        """Every age at entry and at the valuation date lies in the mortality and
        cost-of-insurance tables."""
        entry = prepared["Age_at_Entry"]
        attained = entry + (prepared["Duration_in_Months"] - 1).clip(lower_bound=0) // 12
        for name in ("mortality", COI_RATES):
            first = self.tables[name].axes[0].start
            assert first is not None
            if (entry < first).any() or (attained < first).any():
                raise InputError(f"Policy age is below the first age of {name} ({first})")

    def check_horizon(self, prepared: pl.DataFrame, config: PreparationConfig) -> None:
        """The projection reaches every policy's maturity month, so no account is cut off."""
        steps = prepared["Policy_Term"].to_numpy() * 12 - prepared["Duration_in_Months"].to_numpy()
        available = config.projection_term * 12
        short = steps + 1 > available
        if short.any():
            raise InputError(
                f"Projection_Term {config.projection_term} years ends before the maturity of "
                f"{int(short.sum())} {self.code} policies; set it to at least "
                f"{math.ceil((int(steps.max()) + 1) / 12)} years"
            )
