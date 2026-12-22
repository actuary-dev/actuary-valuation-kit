"""Savings model points: vectorized preparation from the run's validated tables."""

from collections.abc import Mapping
from dataclasses import replace

import numpy as np
import polars as pl

from avk.inputs.policies import ModelPointAdapter, PreparationConfig, dates, numeric
from avk.inputs.validation import Issue, Stage, row_finding
from avk.model.data import ModelPoints, Table
from avk.products.immediate_annuity.bindings import GENDER_CODES as ANNUITY_GENDERS
from avk.products.immediate_annuity.bindings import MORTALITY_TABLE as ANNUITANT_MORTALITY
from avk.products.immediate_annuity.bindings import TIMING_CODES
from avk.products.immediate_annuity.preparation import check_last_payment, parameter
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


def key_faults(
    frame: pl.DataFrame,
    tables: Mapping[str, Table],
    policy_table: str,
    lookups: tuple[tuple[str, str, int, str], ...],
) -> list[Issue]:
    """Each row and column is reported for its first missing key."""
    faults = []
    reported: dict[str, pl.Series] = {}
    for column, name, axis, fragment in lookups:
        keys = tables[name].axes[axis].keys
        values = frame.select(numeric(column)).to_series()
        unknown = ~values.is_in(list(keys)).fill_null(False)
        if column in reported:
            unknown = unknown & ~reported[column]
        if unknown.any():
            reported[column] = unknown | reported.get(column, unknown)
            faults.append(
                row_finding(
                    "error",
                    "basis.unknown_key",
                    f"{policy_table}: {fragment} {name}",
                    frame,
                    unknown,
                    column=column,
                    accepted=f"a key listed in {name}",
                    action=f"Use a {column} listed in {name} or correct the assumption table",
                    stage=Stage.BASIS,
                )
            )
    return faults


def age_fault(
    frame: pl.DataFrame,
    mask: pl.Series,
    message: str,
    accepted: str,
    *,
    code: str = "basis.age_outside_table",
) -> Issue:
    return row_finding(
        "error",
        code,
        message,
        frame,
        mask,
        column="Age at Policy Start",
        accepted=accepted,
        action="Correct the entry age or policy dates, or review the assumption table",
        stage=Stage.BASIS,
    )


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

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        faults = key_faults(frame, self.tables, self.table, self.lookups)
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
        faults.extend(self.premium_faults(frame, prepared))
        first = self.tables["mortality"].axes[0].start
        assert first is not None
        minimum_age = prepared["Age_at_Entry"] + (prepared["Duration_in_Months"] - 1) // 12
        below = (minimum_age < first) | (prepared["Age_at_Entry"] < first)
        if below.any():
            faults.append(
                age_fault(
                    frame,
                    below,
                    f"Policy age is below the first age of mortality ({first})",
                    f"entry and attained ages at or above {first}",
                )
            )
        self.refuse(faults)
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
        prepared = prepared.with_columns(additions)
        prepared = prepared.with_columns(
            pl.col(name).cast(pl.Int64 if name in INTEGER_FIELDS else pl.Float64)
            for name in self.fields
        )
        return ModelPoints(prepared, self.fields)

    def premium_faults(
        self, frame: pl.DataFrame, prepared: pl.DataFrame, *, eligible: pl.Series | None = None
    ) -> list[Issue]:
        """Check the schedule only on policies with a frequency that can be looked up."""
        factors = self.tables["premium_frequency_factors"]
        modal = dict(zip((int(k) for k in factors.axes[0].keys), factors.values, strict=True))
        frequency = prepared["Premium_Frequency"]
        keys = frequency.is_in(list(modal))
        regular = frequency.is_in([1, 2, 3, 4, 6, 12])
        bad = keys & ~regular
        faults = []
        if bad.any():
            faults.append(
                row_finding(
                    "error",
                    "value.not_accepted",
                    f"{self.table}: premium frequency must be 1, 2, 3, 4, 6 or 12",
                    frame,
                    bad,
                    column="Premium Frequency",
                    accepted="1, 2, 3, 4, 6 or 12",
                    action="Use a frequency that divides 12 months evenly",
                    stage=Stage.BASIS,
                )
            )
        valid = keys & regular
        if eligible is not None:
            valid = valid & eligible
        if not valid.any():
            return faults

        scheduled_rows = prepared.filter(valid)
        frequency_values = scheduled_rows["Premium_Frequency"].to_numpy()
        distinct = np.unique(frequency_values)
        instalment = (
            scheduled_rows["Premium_Amount"].to_numpy()
            * np.array([modal[int(f)] for f in distinct])[
                np.searchsorted(distinct, frequency_values)
            ]
        )
        scheduled = (
            instalments_due(
                scheduled_rows["Duration_in_Months"].to_numpy(),
                frequency_values,
                scheduled_rows["Premium_Payment_Term"].to_numpy(),
            )
            * instalment
        )
        paid = scheduled_rows["Premiums_Paid"].to_numpy()
        excess = paid > scheduled * (1 + PAID_TOLERANCE) + PAID_TOLERANCE
        if excess.any():
            mask = np.zeros(frame.height, dtype=bool)
            mask[valid.arg_true().to_numpy()] = excess
            finding = row_finding(
                "error",
                "fields.premiums_paid",
                f"{self.table}: 'Premiums Paid to Date' exceeds the instalments scheduled to "
                "the valuation date in {count} row(s), first at data row {row}",
                frame,
                pl.Series(mask),
                column="Premiums Paid to Date",
                accepted="no more than the premiums scheduled to the valuation date",
                action="Correct the premiums paid or the policy's premium schedule",
                stage=Stage.BASIS,
            )
            amounts = zip(finding.sample, np.flatnonzero(excess), strict=False)
            faults.append(
                replace(
                    finding,
                    sample=tuple(
                        replace(place, observed=f"{paid[i]:.2f} paid, {scheduled[i]:.2f} scheduled")
                        for place, i in amounts
                    ),
                )
            )
        return faults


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
        faults = key_faults(frame, self.tables, self.table, self.lookups)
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
        self.check_deferred(frame, prepared, config, faults)
        prepared = prepared.with_columns(
            pl.col(name).cast(pl.Int64 if name in DEFERRED_INTEGERS else pl.Float64)
            for name in self.fields
        )
        return ModelPoints(prepared, self.fields)

    def check_deferred(
        self,
        frame: pl.DataFrame,
        prepared: pl.DataFrame,
        config: PreparationConfig,
        faults: list[Issue],
    ) -> None:
        """The age and schedule domains, followed by the horizon to the last payment."""
        mortality = self.tables[ANNUITANT_MORTALITY]
        first = mortality.axes[0].start
        assert first is not None
        terminal_age = parameter(self.tables, "annuity_terminal_age")
        entry = prepared["Age_at_Entry"]
        months = prepared["Duration_in_Months"]
        vesting = prepared["Deferral_Months"]
        below = (entry + (months - 1) // 12 < first) | (entry < first)
        if below.any():
            faults.append(
                age_fault(
                    frame,
                    below,
                    f"Age at Policy Start is below the first age of {ANNUITANT_MORTALITY}",
                    f"entry and attained ages at or above {first}",
                )
            )
        vesting_age = entry + vesting // 12
        factors = self.tables[ANNUITY_FACTORS].axes[0]
        assert factors.start is not None
        last_age = factors.start + factors.size - 1
        outside = ((vesting_age < factors.start) | (vesting_age > last_age)) & ~below
        if outside.any():
            faults.append(
                age_fault(
                    frame,
                    outside,
                    f"{self.table}: the age at vesting of {{count}} row(s) is outside "
                    f"{ANNUITY_FACTORS} (ages {factors.start} to {last_age})",
                    f"a vesting age from {factors.start} to {last_age}",
                )
            )
        late = (vesting_age >= terminal_age) & ~(below | outside)
        if late.any():
            faults.append(
                age_fault(
                    frame,
                    late,
                    f"{self.table}: the age at vesting must be below the terminal age "
                    f"{terminal_age:g} (annuity_terminal_age)",
                    f"a vesting age below {terminal_age:g}",
                    code="fields.eligibility",
                )
            )
        terminal_month = (terminal_age - entry) * 12
        alive = prepared["Payout_Alive"] == 1
        reached = alive & (months >= terminal_month) & ~(below | outside | late)
        if reached.any():
            faults.append(
                age_fault(
                    frame,
                    reached,
                    f"{self.table}: {{count}} living annuitant(s) have reached "
                    f"the terminal age {terminal_age:g}",
                    f"attained ages below {terminal_age:g} for living annuitants",
                    code="fields.eligibility",
                )
            )
        faults.extend(self.premium_faults(frame, prepared, eligible=prepared["Deferred"] == 1))
        self.refuse(faults)
        guarantee_end = (vesting + prepared["Guarantee_Months"]).to_numpy()
        last = np.where(
            prepared["Payout_Certain"].to_numpy() == 1,
            guarantee_end,
            np.maximum(terminal_month.to_numpy(), guarantee_end),
        )
        steps = last - months.to_numpy()
        check_last_payment(self.code, frame, steps, config)
