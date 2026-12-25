"""Term model points: vectorized preparation from the run's validated tables."""

from datetime import date

import numpy as np
import polars as pl

from avk.inputs.policies import PreparationConfig, dates, numeric
from avk.inputs.validation import Issue, Stage, row_finding
from avk.model.data import ModelPoints
from avk.products.authoring import (
    ProductModelPointAdapter,
    age_faults,
    initial_expense_rates,
    key_faults,
    months_in_force,
    renewal_expense_rates,
)
from avk.products.term.validation import GENDER_CODES, SMOKING_CODES
from avk.runtime.errors import InputError

# Policy keys that index a table directly: (column, table, table axis, error fragment).
KEYED_LOOKUPS = (
    ("Premium Frequency", "premium_frequency_factors", 0, "premium frequency not in Modal_Factor"),
    ("Distribution Channel", "lapse_rates_term", 1, "channel not in"),
    ("Distribution Channel", "commissions_term", 1, "channel not in"),
)


class TermModelPointAdapter(ProductModelPointAdapter):
    def key_faults(self, frame: pl.DataFrame) -> list[Issue]:
        """Rows whose keyed lookups would miss their table, each for the first table it misses."""
        return key_faults(frame, self.tables, self.table, KEYED_LOOKUPS, prefix="")

    def prepare_status(self, prepared: pl.DataFrame) -> pl.DataFrame:
        if "Policy_Status" not in prepared.columns:
            if "Policy Status" not in prepared.columns:
                message = f"{self.table}: missing required column 'Policy Status'"
                finding = Issue(
                    "error",
                    message,
                    "policy.missing_column",
                    table=self.table,
                    column="Policy Status",
                    accepted="a Policy Status column",
                    action="Add the Policy Status column to the extract",
                    count=prepared.height,
                    total=prepared.height,
                    stage=Stage.BASIS,
                )
                raise InputError(message, findings=(finding,))
            prepared = prepared.with_columns(pl.col("Policy Status").alias("Policy_Status"))
        if prepared.schema["Policy_Status"] == pl.String:
            # Text blanks are accepted; a streamed book stores the status as a number.
            prepared = prepared.with_columns(numeric("Policy_Status"))
        if prepared["Policy_Status"].null_count() == prepared.height:
            prepared = prepared.with_columns(pl.lit(float("nan")).alias("Policy_Status"))
        return prepared

    def age_faults(
        self, frame: pl.DataFrame, prepared: pl.DataFrame, names: tuple[str, ...]
    ) -> list[Issue]:
        """Rows whose entry or attained age lies before the first age of a table, each for the
        first such table."""
        entry = prepared["Age_at_Entry"]
        return age_faults(
            frame,
            self.tables,
            names,
            entry,
            entry + (prepared["Duration_in_Months"] - 1) // 12,
            table=self.table,
            action="Correct the entry age or start date, or extend the age table",
        )

    def policy_columns(
        self, frame: pl.DataFrame, config: PreparationConfig, premium: str, *also: pl.Expr
    ) -> pl.DataFrame:
        """The rows with the fields that the protection products read alike."""
        codes = self.dispatched_codes(frame, config)
        start = dates("Policy Start Date", frame.schema["Policy Start Date"])
        prepared = frame.with_columns(
            start.alias("Policy Start Date"),
            numeric("Policy Term (Years)").alias("Policy_Term"),
            numeric("Premium Payment Term").cast(pl.Int64).alias("Premium_Payment_Term"),
            numeric("Age at Policy Start").cast(pl.Int64).alias("Age_at_Entry"),
            numeric("Sum Assured").alias("Sum_Assured"),
            numeric(premium).alias("Premium_Amount"),
            numeric("Premium Frequency").cast(pl.Int64).alias("Premium_Frequency"),
            numeric("Distribution Channel").cast(pl.Int64).alias("Distribution_Channel"),
            pl.col("Gender").replace_strict(GENDER_CODES).cast(pl.Int64).alias("Gender_Code"),
            pl.col("Smoking Status")
            .replace_strict(SMOKING_CODES)
            .cast(pl.Int64)
            .alias("Smoking_Status_Code"),
            self.duration(start, config.valuation_date).cast(pl.Int64).alias("Duration_in_Months"),
            pl.col("Policy Number").cast(pl.String).alias("Policy_Number"),
            codes,
            *also,
        )
        return self.prepare_status(prepared)

    def duration(self, start: pl.Expr, valuation_date: date) -> pl.Expr:
        """The policy month at the valuation date."""
        return months_in_force(start, valuation_date)

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        faults = self.key_faults(frame)
        prepared = self.policy_columns(frame, config, "Premium Amount")
        additions: list[pl.Series | pl.Expr] = []
        sa = prepared["Sum_Assured"].to_numpy()
        smoker = prepared["Smoking_Status_Code"].to_numpy()
        for name, field in (
            ("mortality_loadings_term", "EMR"),
            ("reinsurance_mortality_loadings_term", "reins_EMR"),
        ):
            values = self.tables[name].values
            # Work over the tiny table categories, never over policy rows.
            result = np.empty(prepared.height, dtype=np.float64)
            below = np.zeros(prepared.height, dtype=np.bool_)
            for code in np.unique(smoker):
                bands = values[values[:, 2] == code]
                bands = bands[np.argsort(bands[:, 0])]
                mask = smoker == code
                if not len(bands):
                    below[mask] = True
                    continue
                amounts = sa[mask]
                indices = np.searchsorted(bands[:, 0], amounts, side="right") - 1
                below[mask] = amounts < bands[0, 0]
                result[mask] = bands[indices, 3]
            if below.any():
                faults.append(
                    row_finding(
                        "error",
                        "basis.below_band",
                        f"Sum Assured is below the first sum-assured band of {name}",
                        frame,
                        pl.Series(below),
                        table=self.table,
                        column="Sum Assured",
                        accepted="an amount at or above the first band for the smoking status",
                        action="Correct Sum Assured or supply a band that covers the amount "
                        "for the smoking status",
                        stage=Stage.BASIS,
                    )
                )
            additions.append(pl.Series(field, result))
        for name, prefix in (
            ("expenses_term", "initial"),
            ("ifrs17_initial_expenses_term", "ifrs_initial"),
        ):
            additions += initial_expense_rates(self.tables[name].values, sa, prefix)
        # Renewal expense categories are resolved here, like the initial-expense knots.
        renewal = self.tables["expenses_term/renewal"].values
        additions += renewal_expense_rates(renewal, "claim_expense_percent")
        faults += self.age_faults(frame, prepared, ("mortality", "reinsurance_mortality"))
        self.refuse(faults)
        return ModelPoints(prepared.with_columns(additions), self.fields)
