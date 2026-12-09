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


def parameter(tables: Mapping[str, Table], name: str) -> float:
    """One product parameter from the run's loaded `product_parameters` table."""
    loaded = tables["product_parameters"]
    keys = loaded.axes[0].keys
    if name not in keys:
        raise InputError(f"product_parameters: missing parameter {name}")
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
        self.check_ages(prepared, config)
        return ModelPoints(prepared, self.fields)

    def check_ages(self, prepared: pl.DataFrame, config: PreparationConfig) -> None:
        """Ages within the table and below the terminal age; a horizon reaching every
        policy's last possible payment."""
        mortality = self.tables[MORTALITY_TABLE]
        first = mortality.axes[0].start
        assert first is not None
        terminal_age = parameter(self.tables, TERMINAL_AGE)
        if terminal_age != math.floor(terminal_age) or terminal_age <= first:
            raise InputError(
                f"product_parameters: {TERMINAL_AGE} must be a whole age above {first}"
            )
        entry = prepared["Age_at_Entry"].to_numpy()
        months = prepared["Duration_in_Months"].to_numpy()
        alive = prepared["Annuitant_Alive"].to_numpy() == 1
        guarantee = prepared["Guarantee_Months"].to_numpy()
        if (entry < first).any():
            raise InputError(f"Age at Policy Start is below the first age of {MORTALITY_TABLE}")
        terminal_month = (terminal_age - entry) * 12
        reached = alive & (months >= terminal_month)
        if reached.any():
            raise InputError(
                f"{self.table}: {int(reached.sum())} living annuitant(s) have reached the "
                f"terminal age {terminal_age:g} ({TERMINAL_AGE}); first at data row "
                f"{int(np.argmax(reached)) + 1}"
            )
        # Steps to the last possible payment: the terminal month or the guarantee's end.
        steps = np.where(alive, np.maximum(terminal_month, guarantee), guarantee) - months
        available = config.projection_term * 12
        short = steps + 1 > available
        if short.any():
            raise InputError(
                f"Projection_Term {config.projection_term} years ends before the last possible "
                f"payment of {int(short.sum())} {self.code} policies; set it to at least "
                f"{math.ceil((int(steps.max()) + 1) / 12)} years"
            )
