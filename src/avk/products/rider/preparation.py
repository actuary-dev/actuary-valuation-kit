"""Vectorized rider preparation; dates and Rider_Option resolve before the kernel."""

from datetime import date

import polars as pl

from avk.inputs.policies import PreparationConfig, numeric
from avk.inputs.validation import day_to_come
from avk.model.data import ModelPoints
from avk.products.authoring import initial_expense_rates, renewal_expense_rates
from avk.products.rider.validation import OPTIONS
from avk.products.term.preparation import TermModelPointAdapter


class RiderModelPointAdapter(TermModelPointAdapter):
    rider: str  # the built-in rider that the product is, or is made from

    def product_codes(self, frame: pl.DataFrame) -> pl.Series:
        return frame.select(
            numeric("Rider Option")
            .replace_strict(
                {n: self.code if name == self.rider else name for n, name in OPTIONS.items()},
                return_dtype=pl.String,
            )
            .alias("Product_Code")
        ).to_series()

    def duration(self, start: pl.Expr, valuation_date: date) -> pl.Expr:
        """A month counts from its day in the start date, or from its last day if that is
        earlier."""
        return super().duration(start, valuation_date) - day_to_come(start, valuation_date)

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        faults = self.key_faults(frame)
        prepared = self.policy_columns(
            frame,
            config,
            "Rider Premium",
            numeric("Base Premium").alias("Base_Premium"),
            numeric("Rider Option").cast(pl.Int64).alias("Rider_Option"),
        )
        sa = prepared["Sum_Assured"].to_numpy()
        additions: list[pl.Series | pl.Expr] = []
        for name, prefix in (
            ("expenses_rider", "initial"),
            ("ifrs17_initial_expenses_rider", "ifrs_initial"),
        ):
            additions += initial_expense_rates(self.tables[name].values, sa, prefix)
        renewal = self.tables["expenses_rider/renewal"].values
        additions += renewal_expense_rates(renewal, "claim_expense_percent")
        self.refuse(faults + self.age_faults(frame, prepared, ("mortality",)))
        return ModelPoints(prepared.with_columns(additions), self.fields)
