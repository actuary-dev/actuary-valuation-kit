"""IMMEDIATE_ANNUITY model points: vectorized preparation from the run's validated tables.

Preparation also proves, before projection, that every annuitant's age lies in the mortality
table, that no living annuitant has reached the terminal age, and that the projection
horizon reaches every policy's last possible payment (the present value is never truncated).
"""

import math
from collections.abc import Mapping

import numpy as np
import polars as pl

from avk.inputs.policies import ModelPointAdapter, PreparationConfig, dates, numeric
from avk.inputs.validation import Issue, Stage, row_finding
from avk.model.data import ModelPoints, Table
from avk.products.authoring import months_in_force, product_codes
from avk.products.immediate_annuity.bindings import (
    GENDER_CODES,
    MORTALITY_TABLE,
    STATUS_CODES,
    TERMINAL_AGE,
    TIMING_CODES,
)
from avk.runtime.errors import InputError


def parameter_fault(
    name: str,
    message: str,
    accepted: str,
    *,
    table: str = "product_parameters",
    code: str = "basis.invalid_parameter",
) -> InputError:
    """A setting of the basis that no policy can be prepared with; it is about no policy row."""
    finding = Issue(
        "error",
        message,
        code,
        table=table,
        column=name,
        accepted=accepted,
        action=f"Supply {accepted} in the basis",
        stage=Stage.BASIS,
    )
    return InputError(message, findings=(finding,))


def parameter(tables: Mapping[str, Table], name: str) -> float:
    """Read one product parameter from the loaded table."""
    loaded = tables["product_parameters"]
    keys = loaded.axes[0].keys
    if name not in keys:
        raise parameter_fault(
            name,
            f"product_parameters: missing parameter {name}",
            f"a value for {name} in product_parameters",
        )
    return float(loaded.values[keys.index(name)].ravel()[0])


class ImmediateAnnuityModelPointAdapter(ModelPointAdapter):
    def __init__(
        self, code: str, table: str, tables: Mapping[str, Table], fields: tuple[str, ...]
    ) -> None:
        self.code = code
        self.table = table
        self.tables = tables
        self.fields = fields

    def product_codes(self, frame: pl.DataFrame) -> pl.Series:
        return product_codes(frame, self.code)

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        codes = self.dispatched_codes(frame, config)
        start = dates("Policy Start Date", frame.schema["Policy Start Date"])
        prepared = frame.with_columns(
            start.alias("Policy Start Date"),
            numeric("Age at Policy Start").cast(pl.Int64).alias("Age_at_Entry"),
            pl.col("Gender").replace_strict(GENDER_CODES).cast(pl.Int64).alias("Gender_Code"),
            months_in_force(start, config.valuation_date)
            .cast(pl.Int64)
            .alias("Duration_in_Months"),
            numeric("Monthly Income").alias("Monthly_Income"),
            numeric("Guarantee Period (Months)").cast(pl.Int64).alias("Guarantee_Months"),
            pl.col("Payment Timing")
            .replace_strict(TIMING_CODES)
            .cast(pl.Int64)
            .alias("Payment_Advance"),
            pl.col("Annuitant Status")
            .replace_strict(STATUS_CODES)
            .cast(pl.Int64)
            .alias("Annuitant_Alive"),
            pl.col("Policy Number").cast(pl.String).alias("Policy_Number"),
            codes,
        )
        self.check_ages(frame, prepared, config)
        return ModelPoints(prepared, self.fields)

    def check_ages(
        self, frame: pl.DataFrame, prepared: pl.DataFrame, config: PreparationConfig
    ) -> None:
        """Prove the mortality age and the horizon reaching the last possible payment."""
        mortality = self.tables[MORTALITY_TABLE]
        first = mortality.axes[0].start
        assert first is not None
        terminal_age = parameter(self.tables, TERMINAL_AGE)
        if terminal_age != math.floor(terminal_age) or terminal_age <= first:
            raise parameter_fault(
                TERMINAL_AGE,
                f"product_parameters: {TERMINAL_AGE} must be a whole age above {first}",
                f"a whole age above {first}",
            )
        entry = prepared["Age_at_Entry"]
        months = prepared["Duration_in_Months"]
        alive = prepared["Annuitant_Alive"] == 1
        guarantee = prepared["Guarantee_Months"]
        terminal_month = (terminal_age - entry) * 12
        below = entry < first
        reached = alive & (months >= terminal_month) & ~below
        faults = []
        if below.any():
            faults.append(
                row_finding(
                    "error",
                    "basis.age_outside_table",
                    f"Age at Policy Start is below the first age of {MORTALITY_TABLE}",
                    frame,
                    below,
                    column="Age at Policy Start",
                    accepted=f"entry ages at or above {first}",
                    action="Correct the entry age or extend the mortality table",
                    stage=Stage.BASIS,
                )
            )
        if reached.any():
            faults.append(
                row_finding(
                    "error",
                    "fields.eligibility",
                    f"{self.table}: {{count}} living annuitant(s) have reached the "
                    f"terminal age {terminal_age:g} ({TERMINAL_AGE}); first at data row {{row}}",
                    frame,
                    reached,
                    column="Age at Policy Start",
                    accepted=f"attained ages below {terminal_age:g} for living annuitants",
                    action="Correct the age or start date, or remove policies past terminal age",
                    stage=Stage.BASIS,
                )
            )
        self.refuse(faults)
        # Steps to the last possible payment: the terminal month or the guarantee's end.
        steps = (
            np.where(
                alive.to_numpy(),
                np.maximum(terminal_month.to_numpy(), guarantee.to_numpy()),
                guarantee.to_numpy(),
            )
            - months.to_numpy()
        )
        check_last_payment(self.code, frame, steps, config)


def check_last_payment(
    code: str, frame: pl.DataFrame, steps: np.ndarray, config: PreparationConfig
) -> None:
    short = pl.Series(steps + 1 > config.projection_term * 12)
    if not short.any():
        return
    years = math.ceil((int(steps.max()) + 1) / 12)
    message = (
        f"Projection_Term {config.projection_term} years ends before the last possible "
        f"payment of {{count}} {code} policies"
    )
    finding = row_finding(
        "error",
        "horizon.short",
        message,
        frame,
        short,
        column="Guarantee Period (Months)",
        accepted="a projection that reaches the last possible payment",
        action="Increase Projection_Term to reach the last possible payment",
        stage=Stage.HORIZON,
    )
    raise InputError(f"{finding.message}; set it to at least {years} years", findings=(finding,))
