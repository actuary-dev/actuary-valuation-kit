"""IMMEDIATE_ANNUITY model points: vectorized preparation from the run's validated tables.

Preparation also proves, before projection, that every annuitant's age lies in the mortality
table and that no living annuitant has reached the terminal age.
"""

import math
from collections.abc import Mapping

import polars as pl

from avk.inputs.policies import ModelPointAdapter, PreparationConfig, dates, numeric
from avk.inputs.validation import Stage, row_finding
from avk.model.data import ModelPoints, Table
from avk.products.authoring import (
    age_faults,
    months_in_force,
    parameter,
    parameter_fault,
    product_codes,
)
from avk.products.immediate_annuity.bindings import (
    GENDER_CODES,
    MORTALITY_TABLE,
    STATUS_CODES,
    TERMINAL_AGE,
    TIMING_CODES,
)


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
        self.check_ages(frame, prepared)
        return ModelPoints(prepared, self.fields)

    def check_ages(self, frame: pl.DataFrame, prepared: pl.DataFrame) -> None:
        """Check mortality ages before projecting payments."""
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
        terminal_month = (terminal_age - entry) * 12
        below = entry < first
        reached = alive & (months >= terminal_month) & ~below
        faults = age_faults(
            frame,
            self.tables,
            (MORTALITY_TABLE,),
            entry,
            message="Age at Policy Start is below the first age of {name}",
            action="Correct the entry age or extend the mortality table",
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
