"""Term model points: vectorized preparation from the run's validated tables."""

from collections.abc import Mapping

import numpy as np
import polars as pl

from avk.inputs.policies import ModelPointAdapter, PreparationConfig, dates, numeric
from avk.inputs.validation import Issue, Stage, row_finding
from avk.model.data import ModelPoints, Table
from avk.products.term.bindings import RENEWAL
from avk.products.term.validation import GENDER_CODES, SMOKING_CODES
from avk.runtime.errors import InputError

# Policy keys that index a table directly: (column, table, table axis, error fragment).
KEYED_LOOKUPS = (
    ("Premium Frequency", "premium_frequency_factors", 0, "premium frequency not in Modal_Factor"),
    ("Distribution Channel", "lapse_rates_term", 1, "channel not in"),
    ("Distribution Channel", "commissions_term", 1, "channel not in"),
)


class TermModelPointAdapter(ModelPointAdapter):
    def __init__(
        self, code: str, table: str, tables: Mapping[str, Table], fields: tuple[str, ...]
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

    def key_faults(self, frame: pl.DataFrame) -> list[Issue]:
        """Rows whose keyed lookups would miss their table, each for the first table it misses."""
        found: list[Issue] = []
        reported: dict[str, pl.Series] = {}
        for column, name, axis, fragment in KEYED_LOOKUPS:
            keys = self.tables[name].axes[axis].keys
            values = frame.select(numeric(column)).to_series()
            unknown = ~values.is_in(list(keys)).fill_null(False)
            if column in reported:
                unknown = unknown & ~reported[column]
            if unknown.any():
                reported[column] = unknown | reported.get(column, unknown)
                found.append(
                    row_finding(
                        "error",
                        "basis.unknown_key",
                        f"{fragment} {name}",
                        frame,
                        unknown,
                        table=self.table,
                        column=column,
                        accepted=f"a key listed in {name}",
                        action=f"Use a {column} listed in {name} or correct the assumption table",
                        stage=Stage.BASIS,
                    )
                )
        return found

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
        found: list[Issue] = []
        reported = pl.repeat(False, prepared.height, dtype=pl.Boolean, eager=True)
        # Month-zero lookups are evaluated even for future or matured policies.
        entry_age = prepared["Age_at_Entry"]
        minimum_age = entry_age + (prepared["Duration_in_Months"] - 1) // 12
        for name in names:
            first = self.tables[name].axes[0].start
            assert first is not None
            below = ((minimum_age < first) | (entry_age < first)) & ~reported
            if below.any():
                reported = reported | below
                found.append(
                    row_finding(
                        "error",
                        "basis.age_outside_table",
                        f"Policy age is below the first age of {name} ({first})",
                        frame,
                        below,
                        table=self.table,
                        column="Age at Policy Start",
                        accepted=f"entry and attained ages at or above {first}",
                        action="Correct the entry age or start date, or extend the age table",
                        stage=Stage.BASIS,
                    )
                )
        return found

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        faults = self.key_faults(frame)
        codes = self.dispatched_codes(frame, config)
        start = dates("Policy Start Date", frame.schema["Policy Start Date"])
        duration = (
            (config.valuation_date.year - start.dt.year()) * 12
            + config.valuation_date.month
            - start.dt.month()
            + 1
        )
        prepared = frame.with_columns(
            start.alias("Policy Start Date"),
            numeric("Policy Term (Years)").alias("Policy_Term"),
            numeric("Premium Payment Term").cast(pl.Int64).alias("Premium_Payment_Term"),
            numeric("Age at Policy Start").cast(pl.Int64).alias("Age_at_Entry"),
            numeric("Sum Assured").alias("Sum_Assured"),
            numeric("Premium Amount").alias("Premium_Amount"),
            numeric("Premium Frequency").cast(pl.Int64).alias("Premium_Frequency"),
            numeric("Distribution Channel").cast(pl.Int64).alias("Distribution_Channel"),
            pl.col("Gender").replace_strict(GENDER_CODES).cast(pl.Int64).alias("Gender_Code"),
            pl.col("Smoking Status")
            .replace_strict(SMOKING_CODES)
            .cast(pl.Int64)
            .alias("Smoking_Status_Code"),
            duration.cast(pl.Int64).alias("Duration_in_Months"),
            pl.col("Policy Number").cast(pl.String).alias("Policy_Number"),
            codes,
        )
        prepared = self.prepare_status(prepared)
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
            values = self.tables[name].values
            for index, field in ((1, "percent_prem"), (2, "fixed"), (3, "percent_sa")):
                additions.append(
                    pl.Series(
                        f"{prefix}_{field}_expense_rate",
                        np.interp(sa, values[:, 0], values[:, index]),
                    )
                )
        # Renewal expense categories are resolved here, like the initial-expense knots.
        renewal = self.tables["expenses_term/renewal"].values
        for category, field in (
            ("Fixed expenses", "renewal_fixed_expense"),
            ("% of Prem", "renewal_percent_prem_expense_rate"),
            ("Claim expenses", "claim_expense_percent"),
        ):
            value = float(renewal[RENEWAL.index(category)])
            additions.append(pl.lit(value, dtype=pl.Float64).alias(field))
        faults += self.age_faults(frame, prepared, ("mortality", "reinsurance_mortality"))
        self.refuse(faults)
        return ModelPoints(prepared.with_columns(additions), self.fields)
