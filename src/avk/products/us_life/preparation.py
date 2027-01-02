"""Prepares the United States life policies: the codes that the formulas read, the statutory
interest rates of the year of issue, and the net premiums that are solved at issue."""

import math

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
    parameter,
    renewal_expense_rates,
)
from avk.products.term.validation import GENDER_CODES, SMOKING_CODES
from avk.products.us_life import issue, rates
from avk.products.us_life.bindings import (
    CASH_VALUE_RATE_FLOOR,
    GUARANTEE_BANDS,
    INSURED_MORTALITY,
    LEVEL_END_LAPSES,
    LEVEL_END_MORTALITY,
    RENEWAL_PREMIUMS,
    TERM_COMMISSIONS,
    TERM_EXPENSES,
    TERM_LAPSES,
    VALUATION_MORTALITY,
    VALUATION_RATES,
    WHOLE_LIFE_COMMISSIONS,
    WHOLE_LIFE_EXPENSES,
    WHOLE_LIFE_LAPSES,
)
from avk.products.us_life.issue import ByYear, Vector, Whole
from avk.products.us_life.validation import FEE, LEVEL, PAYMENT, RATING, TERM, optional
from avk.runtime.errors import InputError

INTEGER_FIELDS = frozenset(
    {
        "Policy_Term",
        "Premium_Payment_Term",
        "Premium_Frequency",
        "Distribution_Channel",
        "Age_at_Entry",
        "Risk_Class",
        "Duration_in_Months",
        "Level_Period",
    }
)
FREQUENCY_LOOKUP = ("Premium Frequency", "premium_frequency_factors", 0, "premium frequency not in")


def channel_lookups(*tables: str) -> tuple[tuple[str, str, int, str], ...]:
    return tuple(("Distribution Channel", name, 1, "channel not in") for name in tables)


class UsLifeModelPointAdapter(ProductModelPointAdapter):
    lookups: tuple[tuple[str, str, int, str], ...]
    age_tables: tuple[str, ...] = (INSURED_MORTALITY, VALUATION_MORTALITY)
    expenses: str

    def prepare(self, frame: pl.DataFrame, config: PreparationConfig) -> ModelPoints[pl.DataFrame]:
        faults = key_faults(frame, self.tables, self.table, self.lookups, include_table=False)
        codes = self.dispatched_codes(frame, config)
        start = dates("Policy Start Date", frame.schema["Policy Start Date"])
        prepared = frame.with_columns(
            start.alias("Policy Start Date"),
            numeric(TERM).cast(pl.Int64).alias("Policy_Term"),
            numeric(PAYMENT).cast(pl.Int64).alias("Premium_Payment_Term"),
            numeric("Age at Policy Start").cast(pl.Int64).alias("Age_at_Entry"),
            numeric("Sum Assured").alias("Sum_Assured"),
            numeric("Premium Amount").alias("Premium_Amount"),
            numeric("Premium Frequency").cast(pl.Int64).alias("Premium_Frequency"),
            numeric("Distribution Channel").cast(pl.Int64).alias("Distribution_Channel"),
            # The order of RISK_CLASSES.
            (
                pl.col("Gender").replace_strict(GENDER_CODES).cast(pl.Int64)
                + 2 * pl.col("Smoking Status").replace_strict(SMOKING_CODES).cast(pl.Int64)
            ).alias("Risk_Class"),
            optional(frame, RATING, 1.0).alias("Mortality_Rating"),
            months_in_force(start, config.valuation_date)
            .cast(pl.Int64)
            .alias("Duration_in_Months"),
            start.dt.year().cast(pl.Int64).alias("Issue_Year"),
            pl.col("Policy Number").cast(pl.String).alias("Policy_Number"),
            codes,
            *self.product_columns(frame),
        )
        faults += age_faults(frame, self.tables, self.age_tables, prepared["Age_at_Entry"])
        faults += self.issue_year_faults(frame, prepared["Issue_Year"])
        self.refuse(faults)
        prepared = prepared.with_columns(
            initial_expense_rates(
                self.tables[self.expenses].values, prepared["Sum_Assured"].to_numpy()
            )
            + renewal_expense_rates(
                self.tables[f"{self.expenses}/renewal"].values, "claim_expense_rate"
            )
        )
        with np.errstate(divide="ignore", invalid="ignore"):  # refused below
            solved = self.solve(prepared)
        self.refuse(self.solved_faults(frame, solved))
        prepared = prepared.with_columns(pl.Series(name, values) for name, values in solved.items())
        prepared = prepared.with_columns(
            pl.col(name).cast(pl.Int64 if name in INTEGER_FIELDS else pl.Float64)
            for name in self.fields
        )
        return ModelPoints(prepared, self.fields)

    def product_columns(self, frame: pl.DataFrame) -> tuple[pl.Expr, ...]:
        return ()

    def solve(self, prepared: pl.DataFrame) -> dict[str, Vector]:
        raise NotImplementedError

    def solved_faults(self, frame: pl.DataFrame, solved: dict[str, Vector]) -> list[Issue]:
        """The policies whose values at issue do not exist."""
        no_rate = solved["Valuation_Interest"] <= 0
        no_premium = ~np.isfinite(np.stack(list(solved.values()))).all(axis=0) & ~no_rate
        return [
            row_finding(
                "error",
                code,
                f"{self.table}: {message} for {{count}} policies, first at data row {{row}}",
                frame,
                pl.Series(rows),
                column=column,
                accepted=accepted,
                action=action,
                stage=Stage.BASIS,
            )
            for code, message, rows, column, accepted, action in (
                (
                    "basis.valuation_rate",
                    f"{VALUATION_RATES} gives a rate of 0 or less",
                    no_rate,
                    "Policy Start Date",
                    "a rate above 0",
                    f"Correct the rate of the year of issue in {VALUATION_RATES}",
                ),
                (
                    "basis.no_net_premium",
                    "nobody is left to pay the net premium after the first year",
                    no_premium,
                    RATING,
                    "a prescribed death rate below 1 in the first year",
                    f"Correct the rating or {VALUATION_MORTALITY}",
                ),
            )
            if rows.any()
        ]

    def issue_year_faults(self, frame: pl.DataFrame, year: pl.Series) -> list[Issue]:
        axis = self.tables[VALUATION_RATES].axes[0]
        assert axis.start is not None
        first, last = axis.start, axis.start + axis.size - 1
        outside = (year < first) | (year > last)
        if not outside.any():
            return []
        return [
            row_finding(
                "error",
                "basis.unknown_key",
                f"{self.table}: {VALUATION_RATES} has no rate for the year of issue of {{count}} "
                "policies, first at data row {row}",
                frame,
                outside,
                column="Policy Start Date",
                accepted=f"a policy issued from {first} to {last}",
                action=f"Add the statutory valuation rate of each issue year to {VALUATION_RATES}",
                stage=Stage.BASIS,
            )
        ]

    def statutory(self, prepared: pl.DataFrame) -> Vector:
        """The published rate of the year of issue for a guarantee as long as the cover."""
        table = self.tables[VALUATION_RATES]
        first = table.axes[0].start
        assert first is not None
        keys = list(table.axes[1].keys)
        bands = np.array([keys.index(band) for band in GUARANTEE_BANDS])
        band = np.searchsorted(GUARANTEE_BANDS[:-1], prepared["Policy_Term"].to_numpy())
        result: Vector = table.values[prepared["Issue_Year"].to_numpy() - first, bands[band]]
        return result

    def by_age(self, name: str, prepared: pl.DataFrame) -> ByYear:
        """The table's value for each policy in policy year `k`, held at the last age."""
        table = self.tables[name]
        first = table.axes[0].start
        assert first is not None
        row = prepared["Age_at_Entry"].to_numpy() - first
        column = prepared["Risk_Class"].to_numpy()

        def value(year: int | Whole) -> Vector:
            result: Vector = table.values[np.minimum(row + year - 1, len(table.values) - 1), column]
            return result

        return value

    def valuation_deaths(self, prepared: pl.DataFrame) -> ByYear:
        table = self.by_age(VALUATION_MORTALITY, prepared)
        rating = prepared["Mortality_Rating"].to_numpy()

        def rate(year: int | Whole) -> Vector:
            result: Vector = np.minimum(table(year) * rating, 1.0)
            return result

        return rate


class LevelTermModelPointAdapter(UsLifeModelPointAdapter):
    lookups = (
        FREQUENCY_LOOKUP,
        *channel_lookups(TERM_LAPSES, TERM_COMMISSIONS),
        (LEVEL, LEVEL_END_LAPSES, 1, "level period not in"),
        (LEVEL, LEVEL_END_MORTALITY, 1, "level period not in"),
    )
    age_tables = (INSURED_MORTALITY, VALUATION_MORTALITY, RENEWAL_PREMIUMS)
    expenses = TERM_EXPENSES

    def product_columns(self, frame: pl.DataFrame) -> tuple[pl.Expr, ...]:
        return (
            numeric(LEVEL).cast(pl.Int64).alias("Level_Period"),
            optional(frame, FEE, 0.0).alias("Policy_Fee"),
        )

    def solve(self, prepared: pl.DataFrame) -> dict[str, Vector]:
        interest = rates.term_rate(self.statutory(prepared))
        amount, level = prepared["Sum_Assured"].to_numpy(), prepared["Level_Period"].to_numpy()
        first, fee = prepared["Premium_Amount"].to_numpy(), prepared["Policy_Fee"].to_numpy()
        rates_after = self.by_age(RENEWAL_PREMIUMS, prepared)

        def renewal(year: int | Whole) -> Vector:
            result: Vector = rates_after(year) * amount / 1000 + fee
            return result

        level_end = issue.level_end_lapse(first, renewal(level + 1))
        ratio, later = issue.level_term_ratios(
            term=prepared["Policy_Term"].to_numpy(),
            level=level,
            amount=amount,
            premium=lambda year: np.where(year <= level, first, renewal(year)),
            rate=self.valuation_deaths(prepared),
            level_end=level_end,
            interest=interest,
        )
        return {
            "Valuation_Interest": interest,
            "Valuation_Death_Payment": issue.immediate_payment(interest),
            "Level_End_Valuation_Lapse": level_end,
            "Net_Premium_Ratio": ratio,
            "Net_Premium_Ratio_Renewal": later,
        }


class WholeLifeModelPointAdapter(UsLifeModelPointAdapter):
    lookups = (FREQUENCY_LOOKUP, *channel_lookups(WHOLE_LIFE_LAPSES, WHOLE_LIFE_COMMISSIONS))
    expenses = WHOLE_LIFE_EXPENSES

    def solve(self, prepared: pl.DataFrame) -> dict[str, Vector]:
        interest = self.statutory(prepared)
        cash = rates.cash_value_rate(interest, parameter(self.tables, CASH_VALUE_RATE_FLOOR))
        years = prepared["Policy_Term"].to_numpy()
        payments = prepared["Premium_Payment_Term"].to_numpy()
        amount, rate = prepared["Sum_Assured"].to_numpy(), self.valuation_deaths(prepared)
        return {
            "Valuation_Interest": interest,
            "Valuation_Death_Payment": issue.immediate_payment(interest),
            "Cash_Value_Interest": cash,
            "Modified_Net_Premium": issue.modified_net_premium(
                years=years, payments=payments, amount=amount, rate=rate, interest=interest
            ),
            "Adjusted_Premium": issue.adjusted_premium(
                years=years, payments=payments, amount=amount, rate=rate, interest=cash
            ),
        }

    def net_premium_test(self, prepared: pl.DataFrame) -> issue.NetPremiumTest:
        """Compare the net and the guaranteed gross premiums of the later policy years. The net
        premiums use the prescribed mortality, or your own with its margin when that gives
        higher death claims (VM-20 section 6.B.5.d)."""
        years = prepared["Policy_Term"].to_numpy()
        payments = prepared["Premium_Payment_Term"].to_numpy()
        amount, interest = prepared["Sum_Assured"].to_numpy(), prepared["Valuation_Interest"]
        elapsed = prepared["Duration_in_Months"].to_numpy()
        prescribed = self.valuation_deaths(prepared)
        table = self.by_age(INSURED_MORTALITY, prepared)
        loading = prepared["Mortality_Rating"].to_numpy() * (
            1 + parameter(self.tables, "prudent_margin_mortality")
        )

        def own(year: int | Whole) -> Vector:
            result: Vector = np.minimum(table(year) * loading, 1.0)
            return result

        def claims(rate: ByYear) -> float:
            values = issue.later_death_claims(
                elapsed=elapsed, years=years, amount=amount, rate=rate, interest=interest.to_numpy()
            )
            return math.fsum(values)

        use_own = claims(own) > claims(prescribed)
        with np.errstate(divide="ignore", invalid="ignore"):  # refused below
            net = (
                issue.modified_net_premium(
                    years=years,
                    payments=payments,
                    amount=amount,
                    rate=own,
                    interest=interest.to_numpy(),
                )
                if use_own
                else prepared["Modified_Net_Premium"].to_numpy()
            )
        if not np.isfinite(net).all():
            raise InputError(
                f"{self.table}: with your own mortality nobody is left to pay the net premium "
                "after the first year, first at data row "
                f"{int(np.argmin(np.isfinite(net))) + 1}. Correct {INSURED_MORTALITY}, its margin "
                "or the rating"
            )
        later = np.maximum(payments - (elapsed + 11) // 12, 0)
        gross = prepared["Premium_Amount"].to_numpy()
        return issue.NetPremiumTest(math.fsum(net * later), math.fsum(gross * later), use_own)
