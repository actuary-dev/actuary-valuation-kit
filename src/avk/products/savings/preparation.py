"""Savings model points: vectorized preparation from the run's validated tables."""

import math
from collections.abc import Mapping

import numpy as np
import polars as pl

from avk.inputs.policies import ModelPointAdapter, PreparationConfig, dates, numeric
from avk.model.data import ModelPoints, Table
from avk.products.immediate_annuity.bindings import GENDER_CODES as ANNUITY_GENDERS
from avk.products.immediate_annuity.bindings import MORTALITY_TABLE as ANNUITANT_MORTALITY
from avk.products.immediate_annuity.bindings import TIMING_CODES
from avk.products.immediate_annuity.preparation import parameter as annuity_parameter
from avk.products.savings.bindings import (
    ANNUITY_FACTORS,
    COMMISSIONS,
    DEFERRED_COMMISSIONS,
    DEFERRED_STATUS,
    DEFERRED_SURRENDER_CHARGES,
    DEFERRED_SURRENDER_RATES,
    EXPENSES,
    SURRENDER_RATES,
    SURRENDER_VALUES,
)
from avk.products.term.bindings import RENEWAL
from avk.products.term.validation import GENDER_CODES
from avk.runtime.errors import InputError

# Policy keys that index a table directly: (column, table, table axis, error fragment).
KEYED_LOOKUPS = (
    ("Premium Frequency", "premium_frequency_factors", 0, "premium frequency not in"),
    ("Distribution Channel", SURRENDER_RATES, 1, "channel not in"),
    ("Distribution Channel", COMMISSIONS, 1, "channel not in"),
    ("Premium Payment Term", SURRENDER_VALUES, 1, "premium payment term not in"),
)
# Integer model-point fields; every other field is float64.
INTEGER_FIELDS = frozenset(
    {
        "Premium_Payment_Term",
        "Premium_Frequency",
        "Distribution_Channel",
        "Age_at_Entry",
        "Gender_Code",
        "Duration_in_Months",
    }
)
# Premiums paid above the schedule by more than this share are rejected (rounding allowance).
PAID_TOLERANCE = 1e-9


def duration_in_months(frame: pl.DataFrame, config: PreparationConfig) -> pl.Expr:
    """Policy months elapsed at the valuation date, counting the valuation month (the
    family-wide convention): a policy issued in the valuation month has duration 1."""
    start = dates("Policy Start Date", frame.schema["Policy Start Date"])
    return (
        (config.valuation_date.year - start.dt.year()) * 12
        + config.valuation_date.month
        - start.dt.month()
        + 1
    )


def instalments_due(
    duration: np.ndarray, frequency: np.ndarray, payment_term: np.ndarray
) -> np.ndarray:
    """Instalments falling due from policy month 1 to the valuation month: one at the start of
    each payment period of 12 / frequency months, within the premium payment term."""
    period = 12 // frequency
    last = np.minimum(duration, payment_term * 12)
    return np.where(last >= 1, (last - 1) // period + 1, 0)


class EndowmentModelPointAdapter(ModelPointAdapter):
    # (policy column, table, axis, message fragment) for each keyed lookup.
    lookups: tuple[tuple[str, str, int, str], ...] = KEYED_LOOKUPS

    def __init__(
        self,
        code: str,
        table: str,
        tables: Mapping[str, Table],
        fields: tuple[str, ...],
    ) -> None:
        self.code = code
        self.table = table
        self.tables = tables
        self.fields = fields

    def product_codes(self, frame: pl.DataFrame) -> pl.Series:
        for name in ("Product_Code", "Product Code"):
            if name in frame.columns:
                return frame[name].cast(pl.String).rename("Product_Code")
        return pl.repeat(self.code, frame.height, dtype=pl.String, eager=True).alias("Product_Code")

    def check_keys(self, frame: pl.DataFrame) -> None:
        """Prove every keyed lookup lands on a table row before any field is derived."""
        for column, name, axis, fragment in self.lookups:
            keys = self.tables[name].axes[axis].keys
            values = frame[column].cast(pl.String).str.replace_all(",", "").cast(pl.Float64)
            if values.is_null().any() or (~values.is_in([float(k) for k in keys])).any():
                raise InputError(f"{self.table}: {fragment} {name}")

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        self.check_keys(frame)
        codes = self.dispatched_codes(frame, config)
        prepared = frame.with_columns(
            dates("Policy Start Date", frame.schema["Policy Start Date"]).alias(
                "Policy Start Date"
            ),
            numeric("Policy Term (Years)").alias("Policy_Term"),
            numeric("Premium Payment Term").cast(pl.Int64).alias("Premium_Payment_Term"),
            numeric("Age at Policy Start").cast(pl.Int64).alias("Age_at_Entry"),
            numeric("Premium Amount").alias("Premium_Amount"),
            numeric("Premium Frequency").cast(pl.Int64).alias("Premium_Frequency"),
            numeric("Distribution Channel").cast(pl.Int64).alias("Distribution_Channel"),
            numeric("Maturity Sum Assured").alias("Maturity_Sum_Assured"),
            numeric("Death Sum Assured").alias("Death_Sum_Assured"),
            numeric("Premiums Paid to Date").alias("Premiums_Paid"),
            pl.col("Gender").replace_strict(GENDER_CODES).cast(pl.Int64).alias("Gender_Code"),
            duration_in_months(frame, config).cast(pl.Int64).alias("Duration_in_Months"),
            pl.col("Policy Number").cast(pl.String).alias("Policy_Number"),
            codes,
        )
        self.check_premiums_paid(prepared)
        additions: list[pl.Series | pl.Expr] = []
        sum_assured = prepared["Maturity_Sum_Assured"].to_numpy()
        knots = self.tables[EXPENSES].values
        for index, field in ((1, "percent_prem"), (2, "fixed"), (3, "percent_sa")):
            additions.append(
                pl.Series(
                    f"initial_{field}_expense_rate",
                    np.interp(sum_assured, knots[:, 0], knots[:, index]),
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
        first = self.tables["mortality"].axes[0].start
        assert first is not None
        minimum_age = prepared["Age_at_Entry"] + (prepared["Duration_in_Months"] - 1) // 12
        if (minimum_age < first).any() or (prepared["Age_at_Entry"] < first).any():
            raise InputError(f"Policy age is below the first age of mortality ({first})")
        prepared = prepared.with_columns(additions)
        prepared = prepared.with_columns(
            pl.col(name).cast(pl.Int64 if name in INTEGER_FIELDS else pl.Float64)
            for name in self.fields
        )
        return ModelPoints(prepared, self.fields)

    def check_premiums_paid(self, prepared: pl.DataFrame) -> None:
        """The opening account may not exceed the instalments scheduled to the valuation
        date; a policy not yet issued has paid nothing."""
        factors = self.tables["premium_frequency_factors"]
        modal = dict(zip((int(k) for k in factors.axes[0].keys), factors.values, strict=True))
        frequency = prepared["Premium_Frequency"].to_numpy()
        if ((frequency <= 0) | (12 % np.maximum(frequency, 1) != 0)).any():
            raise InputError(f"{self.table}: premium frequency must be 1, 2, 3, 4, 6 or 12")
        instalment = (
            prepared["Premium_Amount"].to_numpy()
            * np.array([modal[int(f)] for f in np.unique(frequency)])[
                np.searchsorted(np.unique(frequency), frequency)
            ]
        )
        scheduled = (
            instalments_due(
                prepared["Duration_in_Months"].to_numpy(),
                frequency,
                prepared["Premium_Payment_Term"].to_numpy(),
            )
            * instalment
        )
        paid = prepared["Premiums_Paid"].to_numpy()
        excess = paid > scheduled * (1 + PAID_TOLERANCE) + PAID_TOLERANCE
        if excess.any():
            first = int(np.argmax(excess))
            raise InputError(
                f"{self.table}: 'Premiums Paid to Date' exceeds the instalments scheduled to the "
                f"valuation date in {int(excess.sum())} row(s), first at data row {first + 1} "
                f"({paid[first]:.2f} paid, {scheduled[first]:.2f} scheduled)"
            )


DEFERRED_LOOKUPS = (
    ("Premium Frequency", "premium_frequency_factors", 0, "premium frequency not in"),
    ("Distribution Channel", DEFERRED_SURRENDER_RATES, 1, "channel not in"),
    ("Distribution Channel", DEFERRED_SURRENDER_CHARGES, 1, "channel not in"),
    ("Distribution Channel", DEFERRED_COMMISSIONS, 1, "channel not in"),
    ("Guarantee Period (Months)", ANNUITY_FACTORS, 1, "guarantee period not in"),
)
DEFERRED_INTEGERS = frozenset(
    {
        "Age_at_Entry",
        "Gender_Code",
        "Duration_in_Months",
        "Distribution_Channel",
        "Deferral_Months",
        "Premium_Frequency",
        "Premium_Payment_Term",
        "Guarantee_Months",
        "Payment_Advance",
        "Deferred",
        "Payout_Alive",
        "Payout_Certain",
    }
)


class DeferredAnnuityModelPointAdapter(EndowmentModelPointAdapter):
    """Deferred annuity preparation: the state fields from the policy status, the opening
    account (policies in deferral) or income (policies in payment), and the table, age and
    horizon checks."""

    lookups = DEFERRED_LOOKUPS

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        self.check_keys(frame)
        codes = self.dispatched_codes(frame, config)
        start = dates("Policy Start Date", frame.schema["Policy Start Date"])
        status = pl.col("Policy Status").cast(pl.String)
        deferred = status == "Deferred"
        prepared = frame.with_columns(
            start.alias("Policy Start Date"),
            numeric("Age at Policy Start").cast(pl.Int64).alias("Age_at_Entry"),
            pl.col("Gender").replace_strict(ANNUITY_GENDERS).cast(pl.Int64).alias("Gender_Code"),
            duration_in_months(frame, config).cast(pl.Int64).alias("Duration_in_Months"),
            numeric("Distribution Channel").cast(pl.Int64).alias("Distribution_Channel"),
            (numeric("Deferral Period (Years)") * 12).cast(pl.Int64).alias("Deferral_Months"),
            numeric("Premium Amount").alias("Premium_Amount"),
            numeric("Premium Frequency").cast(pl.Int64).alias("Premium_Frequency"),
            numeric("Premium Payment Term").cast(pl.Int64).alias("Premium_Payment_Term"),
            numeric("Guaranteed Crediting Rate").alias("Crediting_Rate"),
            pl.when(deferred).then(numeric("Account Value")).otherwise(0.0).alias("Account_Value"),
            numeric("Premiums Paid to Date").alias("Premiums_Paid"),
            numeric("Guarantee Period (Months)").cast(pl.Int64).alias("Guarantee_Months"),
            pl.col("Payment Timing")
            .replace_strict(TIMING_CODES)
            .cast(pl.Int64)
            .alias("Payment_Advance"),
            pl.when(deferred)
            .then(0.0)
            .otherwise(numeric("Monthly Income"))
            .alias("Monthly_Income"),
            *(
                status.replace_strict({k: v[i] for k, v in DEFERRED_STATUS.items()})
                .cast(pl.Int64)
                .alias(name)
                for i, name in enumerate(("Deferred", "Payout_Alive", "Payout_Certain"))
            ),
            pl.col("Policy Number").cast(pl.String).alias("Policy_Number"),
            codes,
        )
        self.check_deferred(prepared, config)
        prepared = prepared.with_columns(
            pl.col(name).cast(pl.Int64 if name in DEFERRED_INTEGERS else pl.Float64)
            for name in self.fields
        )
        return ModelPoints(prepared, self.fields)

    def check_deferred(self, prepared: pl.DataFrame, config: PreparationConfig) -> None:
        """Ages within the tables, vesting before the terminal age, premiums paid within
        the schedule, and a horizon reaching every policy's last possible payment."""
        mortality = self.tables[ANNUITANT_MORTALITY]
        first = mortality.axes[0].start
        assert first is not None
        terminal_age = annuity_parameter(self.tables, "annuity_terminal_age")
        entry = prepared["Age_at_Entry"].to_numpy()
        months = prepared["Duration_in_Months"].to_numpy()
        vesting = prepared["Deferral_Months"].to_numpy()
        if (entry + (months - 1) // 12 < first).any() or (entry < first).any():
            raise InputError(f"Age at Policy Start is below the first age of {ANNUITANT_MORTALITY}")
        vesting_age = entry + vesting // 12
        factors = self.tables[ANNUITY_FACTORS].axes[0]
        assert factors.start is not None
        outside = (vesting_age < factors.start) | (vesting_age >= factors.start + factors.size)
        if outside.any():
            raise InputError(
                f"{self.table}: the age at vesting of {int(outside.sum())} row(s) is outside "
                f"{ANNUITY_FACTORS} (ages {factors.start} to {factors.start + factors.size - 1})"
            )
        if (vesting_age >= terminal_age).any():
            raise InputError(
                f"{self.table}: the age at vesting must be below the terminal age "
                f"{terminal_age:g} (annuity_terminal_age)"
            )
        terminal_month = (terminal_age - entry) * 12
        alive = prepared["Payout_Alive"].to_numpy() == 1
        reached = alive & (months >= terminal_month)
        if reached.any():
            raise InputError(
                f"{self.table}: {int(reached.sum())} living annuitant(s) have reached the "
                f"terminal age {terminal_age:g}"
            )
        deferred = prepared["Deferred"].to_numpy() == 1
        self.check_premiums_paid(prepared.filter(pl.Series(deferred)))
        guarantee = prepared["Guarantee_Months"].to_numpy()
        last = np.where(
            prepared["Payout_Certain"].to_numpy() == 1,
            vesting + guarantee,
            np.maximum(terminal_month, vesting + guarantee),
        )
        steps = last - months
        short = steps + 1 > config.projection_term * 12
        if short.any():
            raise InputError(
                f"Projection_Term {config.projection_term} years ends before the last possible "
                f"payment of {int(short.sum())} {self.code} policies; set it to at least "
                f"{math.ceil((int(steps.max()) + 1) / 12)} years"
            )
