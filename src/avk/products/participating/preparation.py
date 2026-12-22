"""Participating model points: policy fields, the derived clocks' inputs, variant, bonus,
regime and fund features, and the minimum death-benefit multiple, all vectorised."""

from collections.abc import Mapping

import polars as pl

from avk.inputs.policies import ModelPointAdapter, PreparationConfig, dates, numeric
from avk.inputs.validation import Stage
from avk.model.data import ModelPoints, Table
from avk.products.participating.bindings import (
    BONUS_RATES_TABLE,
    CODE,
    FUND_MIX_TABLE,
    GENDER_CODES,
    MODES,
    POLICY_CAPITAL_FIELDS,
    POLICY_CAPITAL_TABLE,
    REGULATION_TABLE,
    SMOKER_CODES,
    STATUS_PAID_UP,
    STATUS_REVIVED,
    VARIANTS_TABLE,
)
from avk.products.participating.formulas import (
    BONUS_FEATURES,
    FIELDS,
    INTEGER_FIELDS,
    REGIME_FIELDS,
    VARIANT_FEATURES,
)
from avk.products.participating.validation import (
    equity_weight,
    expected_return,
    keyed_frames,
    policies_against_tables_findings,
    table_findings,
    whole_months,
)
from avk.products.unit_linked.validation import RowRules
from avk.runtime.errors import ConfigError

# Prepared policy fields read straight from raw columns: (field, column).
RAW_FIELDS = (
    ("Policy_Term", "Policy Term (Years)"),
    ("Premium_Payment_Term", "Premium Payment Term (Years)"),
    ("Premium_Frequency", "Premium Frequency"),
    ("Annualised_Premium", "Annualised Premium"),
    ("Sum_Assured", "Sum Assured"),
    ("Distribution_Channel", "Distribution Channel"),
    ("Age_at_Entry", "Age at Policy Start"),
    ("EMR", "EMR"),
    ("Flat_Extra", "Flat Extra"),
    ("Policy_Status", "Policy Status"),
    ("Paid_Up_Sum_Assured", "Paid Up Sum Assured"),
    ("Premiums_Paid_To_Date", "Premiums Paid To Date"),
    ("Instalments_Paid", "Instalments Paid"),
    ("Vested_Bonus", "Vested Reversionary Bonus"),
    ("Opening_Asset_Share", "Opening Asset Share"),
    ("Asset_Share_Scaling", "Asset Share Scaling"),
)
PREPARED_FIELDS = FIELDS  # the model-point contract, spelled in formulas.py
RUN_TYPES = ("Valuation", "Sensitivities", "IFRS17", "StressCapital")
VARIANT = "_variant"


def require_run_type(run_type: str) -> None:
    if run_type not in RUN_TYPES:
        raise ConfigError(f"{CODE} supports {', '.join(RUN_TYPES)}")


class ParticipatingModelPointAdapter(ModelPointAdapter):
    """Built per run from the validated tables; table rules run once per adapter."""

    def __init__(
        self,
        code: str,
        table: str,
        tables: Mapping[str, Table],
        fields: tuple[str, ...],
        *,
        capital: pl.DataFrame | None = None,
    ) -> None:
        self.code = code
        self.table = table
        self.tables = tables
        self.fields = fields
        self.capital = capital
        self._tables_checked = False

    def product_codes(self, frame: pl.DataFrame) -> pl.Series:
        for name in ("Product_Code", "Product Code"):
            if name in frame.columns:
                return frame[name].cast(pl.String).rename("Product_Code")
        return pl.repeat(self.code, frame.height, dtype=pl.String, eager=True).alias("Product_Code")

    def _check_tables(self) -> None:
        if not self._tables_checked:
            self.refuse(table_findings(self.tables))
            self._tables_checked = True

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        require_run_type(config.run_type)
        codes = self.dispatched_codes(frame, config)
        self._check_tables()
        faults = policies_against_tables_findings(frame, self.tables, config.valuation_date)
        self.refuse(faults)
        prepared = self._policy_fields(frame, codes, config)
        prepared = self._table_fields(prepared)
        if self.capital is None:
            prepared = prepared.with_columns(
                pl.lit(0.0).alias(field) for field in POLICY_CAPITAL_FIELDS
            )
        else:
            prepared = prepared.join(
                self.capital.select(
                    pl.col("Policy_Number").cast(pl.String).alias("_capital_key"),
                    *(pl.col(field).cast(pl.Float64) for field in POLICY_CAPITAL_FIELDS),
                ),
                left_on=pl.col("Policy_Number").cast(pl.String),
                right_on="_capital_key",
                how="left",
                maintain_order="left",
            ).drop("_capital_key")
            r = RowRules(frame, self.table, Stage.COMPANION)
            r.add(
                prepared.select(
                    pl.any_horizontal(pl.col(c).is_null() for c in POLICY_CAPITAL_FIELDS)
                ).to_series(),
                "Policy Number",
                "companion.missing_row",
                "one capital row per policy",
                message=f"{POLICY_CAPITAL_TABLE}: every policy needs a capital row",
            )
            self.refuse(r.faults)
        prepared = prepared.with_columns(
            pl.col(name).cast(pl.Int64 if name in INTEGER_FIELDS else pl.Float64)
            for name in self.fields
        )
        return ModelPoints(prepared, self.fields)

    def _policy_fields(
        self, frame: pl.DataFrame, codes: pl.Series, config: PreparationConfig
    ) -> pl.DataFrame:
        start = dates("Policy Start Date", frame.schema["Policy Start Date"])
        frequency = numeric("Premium Frequency")
        status = numeric("Policy Status")
        payable = frequency * numeric("Premium Payment Term (Years)")
        return frame.with_columns(
            *(numeric(column).alias(name) for name, column in RAW_FIELDS),
            pl.col("Policy Number").cast(pl.String).alias("Policy_Number"),
            numeric("Profitability Group")
            .cast(pl.Int64)
            .replace_strict({0: "onerous", 1: "no_significant_possibility", 2: "other"})
            .alias("IFRS_Profitability"),
            codes,
            whole_months(start, config.valuation_date).alias("Duration_in_Months"),
            pl.col("Gender").cast(pl.String).replace_strict(GENDER_CODES).alias("Gender_Code"),
            pl.col("Smoking Status")
            .cast(pl.String)
            .replace_strict(SMOKER_CODES)
            .alias("Smoker_Code"),
            # The male column of `mortality`; the female setback is a formula (design 5.7).
            pl.lit(0, dtype=pl.Int64).alias("Mortality_Column"),
            (numeric("Policy Term (Years)") * 12).alias("Policy_Term_Months"),
            (numeric("Premium Payment Term (Years)") * 12).alias("Premium_Term_Months"),
            (12 / frequency).alias("Instalment_Gap"),
            payable.alias("Instalments_Payable"),
            (numeric("Flat Extra Term (Years)") * 12).alias("Flat_Extra_Term_Months"),
            (status == STATUS_PAID_UP).cast(pl.Int64).alias("Is_Paid_Up"),
            (status == STATUS_REVIVED).cast(pl.Int64).alias("Is_Revived"),
            (numeric("Instalments Paid") / payable).alias("Paid_Up_Proportion"),
            pl.col("Product Variant").cast(pl.String).alias(VARIANT),
        )

    def _table_fields(self, prepared: pl.DataFrame) -> pl.DataFrame:
        keyed = keyed_frames(self.tables)
        variants = keyed[VARIANTS_TABLE].select(
            pl.col("key").alias(VARIANT),
            pl.col("variant_id").alias("Variant_Id"),
            pl.col("regime_id").alias("Regime_Id"),
            *(pl.col(name).alias(f"V_{name}") for name in VARIANT_FEATURES),
        )
        bonus_rates = keyed[BONUS_RATES_TABLE]
        derived = "rate_be_derived" if "rate_be_derived" in bonus_rates.columns else "rate_be"
        rates = bonus_rates.select(
            pl.col("key").alias(VARIANT),
            *(pl.col(name).alias(f"B_{name}") for name in BONUS_FEATURES),
            pl.col(derived).alias("B_rate_be_derived"),
        )
        regimes = keyed[REGULATION_TABLE].select(
            pl.col("regime_id").alias("Regime_Id"),
            *(pl.col(name).alias(f"R_{name}") for name in REGIME_FIELDS),
            *(
                pl.col(name).alias(f"_{name}")
                for name in (
                    "death_multiple_1",
                    "death_multiple_age_2",
                    "death_multiple_2",
                    "death_multiple_age_3",
                    "death_multiple_3",
                )
            ),
        )
        mix = keyed[FUND_MIX_TABLE]
        modal = pl.lit(None, dtype=pl.Float64)
        for frequency, mode in MODES.items():
            modal = (
                pl.when(pl.col("Premium_Frequency") == frequency)
                .then(pl.col(f"V_modal_factor_{mode}"))
                .otherwise(modal)
            )
        age = pl.col("Age_at_Entry")
        return (
            prepared.join(variants, on=VARIANT, how="left", maintain_order="left")
            .join(rates, on=VARIANT, how="left", maintain_order="left")
            .join(regimes, on="Regime_Id", how="left", maintain_order="left")
            .with_columns(modal.alias("Modal_Factor"))
            .with_columns(
                (
                    pl.col("Annualised_Premium")
                    * pl.col("Modal_Factor")
                    / pl.col("Premium_Frequency")
                ).alias("Instalment_Premium"),
                pl.when(age >= pl.col("_death_multiple_age_3"))
                .then(pl.col("_death_multiple_3"))
                .when(age >= pl.col("_death_multiple_age_2"))
                .then(pl.col("_death_multiple_2"))
                .otherwise(pl.col("_death_multiple_1"))
                .alias("Death_Benefit_Multiple"),
                pl.lit(equity_weight(mix), dtype=pl.Float64).alias("F_equity_weight"),
                pl.lit(expected_return(mix), dtype=pl.Float64).alias("F_expected_return"),
            )
            .drop(VARIANT, *(c for c in regimes.columns if c.startswith("_")))
        )
