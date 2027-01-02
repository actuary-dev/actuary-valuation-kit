"""Prepares United States annuity contracts: the fields that the formulas read and the valuation
rate that is fixed when each contract is issued."""

from collections.abc import Sequence
from dataclasses import replace

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.inputs.policies import PreparationConfig, dates, numeric
from avk.inputs.validation import Issue, Stage, row_finding
from avk.model.data import ModelPoints
from avk.products.authoring import (
    ProductModelPointAdapter,
    age_faults,
    key_faults,
    months_in_force,
)
from avk.products.immediate_annuity.bindings import GENDER_CODES, MORTALITY_TABLE
from avk.products.immediate_annuity.preparation import ImmediateAnnuityModelPointAdapter
from avk.products.us_annuity.bindings import (
    FIXED_VALUATION_RATES,
    GUARANTEE_END_SURRENDERS,
    INCOME_VALUATION_RATES,
    MORTALITY_IMPROVEMENT,
    RATE_LETTERS,
    SURRENDER_CHARGES,
    SURRENDER_RATES,
    VALUATION_MORTALITY,
)
from avk.products.us_annuity.validation import (
    ACCOUNT,
    AGE,
    CONTRACT,
    CREDITED,
    GUARANTEE,
    MINIMUM,
    START,
    IncomeAnnuityPolicyValidator,
)

STATUTORY = (VALUATION_MORTALITY, MORTALITY_IMPROVEMENT)
CHANNEL = "Distribution Channel"


def rate_letter(guarantee_months: npt.ArrayLike, age: npt.ArrayLike) -> npt.NDArray[np.int64]:
    """The position of the published rate, A to D, for a life income (VM-V section 1.C.1). The
    guarantee counts in whole years, half a year up; a longer one or a younger person means a
    later letter."""
    years = (np.asarray(guarantee_months, dtype=np.int64) + 6) // 12
    by_guarantee = np.searchsorted((5, 10, 15), years)  # 0 up to 5 years, ... 3 above 15
    ages = np.asarray(age, dtype=np.int64)
    by_age = 3 - (ages >= 70).astype(np.int64) - (ages >= 80) - (ages >= 90)
    result: npt.NDArray[np.int64] = np.maximum(by_guarantee, by_age)
    return result


def published_rates(
    adapter: ProductModelPointAdapter,
    name: str,
    frame: pl.DataFrame,
    key: pl.Series,
    what: str,
    *,
    optional: bool = False,
    fields: Sequence[str] = (),
    field: npt.NDArray[np.int64] | int = 0,
) -> tuple[npt.NDArray[np.float64], list[Issue]]:
    """Each contract's rate from a table by year of issue and `key`, and the contracts it lacks.
    `field` chooses among the `fields` of the file."""
    table = adapter.tables[name]
    year = dates(START, frame.schema[START])
    years = frame.select(year.dt.year().cast(pl.Int64)).to_series()
    first, keys = table.axes[0].start, list(table.axes[1].keys)
    assert first is not None
    known = (years >= first) & (years < first + table.axes[0].size) & key.is_in(keys)
    faults = (
        []
        if optional or known.all()
        else [
            row_finding(
                "error",
                "basis.unknown_key",
                f"{adapter.table}: {name} has no rate for the year of issue and {what} of "
                "{count} contracts, first at data row {row}",
                frame,
                ~known,
                column=START,
                accepted=f"a contract whose year of issue and {what} are in {name}",
                action=f"Add the valuation rate to {name}",
                stage=Stage.BASIS,
            )
        ]
    )
    rows = np.where(known, years.to_numpy() - first, 0)
    places = np.array([keys.index(k) if k in keys else 0 for k in key.to_list()], dtype=np.int64)
    values = np.stack([adapter.tables[one].values for one in fields or (name,)])
    return np.where(known, values[field, rows, places], np.nan), faults


class FixedAnnuityModelPointAdapter(ProductModelPointAdapter):
    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        codes = self.dispatched_codes(frame, config)
        start = dates(START, frame.schema[START])
        prepared = frame.with_columns(
            numeric(AGE).cast(pl.Int64).alias("Age_at_Entry"),
            pl.col("Gender").replace_strict(GENDER_CODES).cast(pl.Int64).alias("Gender_Code"),
            numeric(CHANNEL).cast(pl.Int64).alias("Distribution_Channel"),
            months_in_force(start, config.valuation_date)
            .cast(pl.Int64)
            .alias("Duration_in_Months"),
            numeric(ACCOUNT).cast(pl.Float64).alias("Account_Value"),
            numeric(CREDITED).cast(pl.Float64).alias("Credited_Rate"),
            numeric(MINIMUM).cast(pl.Float64).alias("Minimum_Rate"),
            numeric(GUARANTEE).cast(pl.Int64).alias("Guarantee_Years"),
            numeric(CONTRACT).cast(pl.Int64).alias("Contract_Years"),
            start.dt.year().cast(pl.Int64).alias("Issue_Year"),
            pl.col("Policy Number").cast(pl.String).alias("Policy_Number"),
            codes,
        )
        rates, faults = published_rates(
            self,
            FIXED_VALUATION_RATES,
            frame,
            prepared["Guarantee_Years"],
            "guarantee",
            optional=config.run_type in ("USAnnuityReserves", "USGAAP"),
        )
        faults += key_faults(
            frame,
            self.tables,
            self.table,
            (
                (CHANNEL, SURRENDER_RATES, 1, "channel not in"),
                (CHANNEL, SURRENDER_CHARGES, 1, "channel not in"),
                (GUARANTEE, GUARANTEE_END_SURRENDERS, 1, "guarantee period not in"),
            ),
            include_table=False,
        )
        faults += age_faults(
            frame, self.tables, (MORTALITY_TABLE, *STATUTORY), prepared["Age_at_Entry"]
        )
        self.refuse(faults)
        return ModelPoints(
            prepared.with_columns(
                pl.Series("Valuation_Rate", rates),
                (12 * pl.col("Contract_Years") - pl.col("Duration_in_Months")).alias("Last_Step"),
            ),
            self.fields,
        )


class IncomeAnnuityModelPointAdapter(ImmediateAnnuityModelPointAdapter):
    """The immediate annuity's fields and the published rate of the quarter of issue."""

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        start = dates(START, frame.schema[START])
        issued = frame.select(
            start.dt.year().cast(pl.Int64).alias("year"),
            start.dt.quarter().cast(pl.Int64).alias("quarter"),
            numeric(AGE).cast(pl.Int64).alias("age"),
            numeric("Guarantee Period (Months)").cast(pl.Int64).alias("guarantee"),
        )
        letters = rate_letter(issued["guarantee"].to_numpy(), issued["age"].to_numpy())
        rates, faults = published_rates(
            self,
            INCOME_VALUATION_RATES,
            frame,
            issued["quarter"],
            "quarter",
            optional=config.run_type in ("USAnnuityReserves", "USGAAP"),
            fields=tuple(RATE_LETTERS),
            field=letters,
        )
        faults += age_faults(frame, self.tables, STATUTORY, issued["age"])
        self.refuse(faults)
        points = super().prepare(
            frame.with_columns(
                issued["year"].alias("Issue_Year"), pl.Series("Valuation_Rate", rates)
            ),
            config,
        )
        last = IncomeAnnuityPolicyValidator(self.code).final_steps(points.frame, self.tables)
        return replace(points, frame=points.frame.with_columns(last.alias("Last_Step")))
