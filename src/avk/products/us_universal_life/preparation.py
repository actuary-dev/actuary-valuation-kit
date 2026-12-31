"""Policy checks and valuation-date amounts for universal life with a guarantee."""

import numpy as np
import polars as pl

from avk.inputs.policies import numeric
from avk.inputs.validation import Issue, Stage
from avk.products.authoring import ROW_COUNT, Number, PolicyChecks, age_faults, parameter
from avk.products.term.validation import SMOKING, SMOKING_CODES
from avk.products.universal_life.preparation import INTEGER_FIELDS, UniversalLifeModelPointAdapter
from avk.products.universal_life.validation import UniversalLifePolicyValidator
from avk.products.us_life.bindings import INSURED_MORTALITY, VALUATION_MORTALITY
from avk.products.us_life.issue import Vector
from avk.products.us_life.preparation import (
    FREQUENCY_LOOKUP,
    UsLifeModelPointAdapter,
    channel_lookups,
)
from avk.products.us_life.rates import term_rate
from avk.products.us_life.validation import (
    AGE,
    FIRST_ISSUE,
    PAYMENT,
    POSITIVE,
    RATING,
    START,
    TERM,
    optional,
)
from avk.products.us_universal_life import bindings as b
from avk.products.us_universal_life.formulas import UsUniversalLife
from avk.products.us_universal_life.reserve import NO_FACTORS, Terms, reserve

GUARANTEE = "Guarantee Term (Years)"
PAID = "Guarantee Account"
FEE = "Guarantee Monthly Charge"


class Validator(UniversalLifePolicyValidator):
    def validate(self, frame: pl.DataFrame) -> list[Issue]:
        issues = super().validate(frame)
        checks = PolicyChecks(self.prefix)
        if not checks.required(frame, ("Smoking Status", GUARANTEE, PAID, FEE), sample=True):
            return issues + checks.issues
        checks.labels(frame, "Smoking Status", SMOKING)
        rules = {GUARANTEE: Number(integer=True, minimum=6), PAID: Number(), FEE: Number(minimum=0)}
        if RATING in frame.columns:
            rules[RATING] = POSITIVE
        values = checks.numbers(frame, rules)
        if any(i.severity == "error" for i in issues + checks.issues):
            return issues + checks.issues
        start = checks.dates(frame, START)
        dates = frame.select(numeric(AGE), numeric(TERM), numeric(PAYMENT))
        checks.stage = Stage.CROSS
        for column, mask, rule, action in (
            (
                START,
                start.cast(pl.Date) < FIRST_ISSUE,
                "issue on or after 2020-01-01",
                "Value earlier policies under their issue year rules",
            ),
            (
                GUARANTEE,
                values[GUARANTEE] > dates[TERM],
                "a guarantee no longer than the policy term",
                "Correct the guarantee or policy term",
            ),
            (
                TERM,
                dates[TERM] + dates[AGE] > 121,
                "cover ending by age 121",
                "Correct the issue age or policy term",
            ),
            (
                PAYMENT,
                dates[PAYMENT] < 1,
                "at least one premium year",
                "Enter the original payment term for the level premium calculation",
            ),
        ):
            checks.rows(
                "error",
                "fields.eligibility",
                f"{column} needs {rule}. {ROW_COUNT}",
                frame,
                mask,
                column=column,
                accepted=rule,
                action=action,
            )
        return issues + checks.issues


class Adapter(UniversalLifeModelPointAdapter, UsLifeModelPointAdapter):
    integer_fields = INTEGER_FIELDS | {"Risk_Class", "Guarantee_Term"}
    lookups = (
        FREQUENCY_LOOKUP,
        *channel_lookups(b.SURRENDERS, b.CHARGES, b.COMMISSIONS, b.LAPSES),
        ("Premium Pattern", b.PATTERNS, 1, "premium pattern not in"),
    )
    expenses = b.EXPENSES
    patterns = b.PATTERNS
    age_tables = (INSURED_MORTALITY, VALUATION_MORTALITY, b.COI, b.GUARANTEE, b.MAXIMUM)

    def age_faults(self, frame: pl.DataFrame, prepared: pl.DataFrame) -> list[Issue]:
        names: tuple[str, ...] = self.age_tables
        if b.FACTORS in self.tables:
            names = (*names, b.FACTORS)
        return age_faults(
            frame, self.tables, names, prepared["Age_at_Entry"]
        ) + self.issue_year_faults(frame, prepared[START].dt.year())

    def additional_fields(self, prepared: pl.DataFrame) -> pl.DataFrame:
        frame = prepared.with_columns(
            (
                pl.col("Gender_Code")
                + 2 * pl.col("Smoking Status").replace_strict(SMOKING_CODES).cast(pl.Int64)
            ).alias("Risk_Class"),
            optional(prepared, RATING, 1.0).alias("Mortality_Rating"),
            pl.col(START).dt.year().alias("Issue_Year"),
            numeric(GUARANTEE).cast(pl.Int64).alias("Guarantee_Term"),
            numeric(PAID).alias("Guarantee_Account"),
            numeric(FEE).alias("Guarantee_Monthly_Charge"),
        )
        checks = PolicyChecks(self.table, stage=Stage.BASIS)

        def check(mask: pl.Series, column: str, rule: str, action: str) -> None:
            checks.rows(
                "error",
                "fields.state",
                f"{rule}. {ROW_COUNT}",
                frame,
                mask,
                column=column,
                accepted=rule,
                action=action,
            )

        d = frame["Duration_in_Months"]
        years = frame["Guarantee_Term"]
        paid = frame["Guarantee_Account"]
        check(
            (frame["Grace_Months"] > 0) & (d <= 12 * years) & (paid > -0.005),
            "Grace Months Elapsed",
            "Grace months must be zero while the guarantee holds",
            "Correct the guarantee account or reset grace to zero",
        )
        check(
            (d < 1) & (paid != 0),
            PAID,
            "The guarantee account must start at zero",
            "Check the start date or reset the guarantee account",
        )

        def param(name: str) -> float:
            return parameter(self.tables, name)

        load, fee = param("maximum_premium_load"), param("maximum_monthly_fee")
        gload, interest = param("guarantee_premium_load"), param("guarantee_interest_rate")
        for invalid, rule in (
            (
                not 0 <= param("premium_load") <= load < 1,
                "Keep premium_load at or below maximum_premium_load. Use rates from 0 to below 1",
            ),
            (
                not 0 <= param("monthly_policy_fee") <= fee,
                "Keep monthly_policy_fee at or below maximum_monthly_fee and both nonnegative",
            ),
            (not 0 <= gload < 1, "Keep guarantee_premium_load from zero to below one"),
            (interest <= -1, "Set guarantee_interest_rate above -100%"),
            (
                param("prudent_margin_guarantee_lapse") < -1,
                "Set prudent_margin_guarantee_lapse to -1 or more to avoid negative lapses",
            ),
        ):
            if invalid:
                check(years > 0, FEE, rule, "Correct product_parameters")
        statutory = self.statutory(frame)
        check(
            pl.Series(statutory <= 0),
            START,
            "The statutory rate must exceed zero",
            "Check the rate for the issue year",
        )
        self.refuse(checks.issues)
        credit = term_rate(statutory)
        charges = self.tables[b.CHARGES]
        channels = list(charges.axes[1].keys)
        first = charges.axes[0].start
        assert first is not None

        def rates(name: str, age: int, risk: int, term: int) -> Vector:
            table = self.tables[name]
            start = table.axes[0].start
            assert start is not None
            result: Vector = table.values[
                np.minimum(np.arange(term) + age - start, len(table.values) - 1), risk
            ]
            return result

        results = []
        excessive = np.zeros(frame.height, dtype=bool)
        exhausted = np.zeros(frame.height, dtype=bool)
        free = np.zeros(frame.height, dtype=bool)
        for index, row in enumerate(frame.iter_rows(named=True)):
            age, risk, term = row["Age_at_Entry"], row["Risk_Class"], int(row["Policy_Term"])
            n, pay = row["Guarantee_Term"], row["Premium_Payment_Term"]
            face, inc = row["Face_Amount"], bool(row["Death_Benefit_Option"])
            maximum = rates(b.MAXIMUM, age, risk, term)
            guarantee = rates(b.GUARANTEE, age, risk, n)
            factors = rates(b.FACTORS, age, risk, term) if b.FACTORS in self.tables else NO_FACTORS
            if len(factors) and (
                ((maximum / 12) * (factors - 1) >= 1).any()
                or ((guarantee / 12) * (factors[:n] - 1) >= 1).any()
            ):
                exhausted[index] = True
                continue
            excessive[index] = (rates(b.COI, age, risk, term) > maximum).any()
            free[index] = not row["Guarantee_Monthly_Charge"] and not guarantee.any()
            g = Terms(
                face,
                inc,
                n,
                min(n, pay),
                row["Guarantee_Monthly_Charge"],
                gload,
                (1 + interest) ** (1 / 12),
                guarantee,
                factors,
            )
            contract = Terms(
                face,
                inc,
                term,
                pay,
                fee,
                load,
                (1 + row["Minimum_Credited_Rate"]) ** (1 / 12),
                maximum,
                factors,
            )
            q = np.minimum(
                rates(VALUATION_MORTALITY, age, risk, term) * row["Mortality_Rating"], 1.0
            )
            elapsed = max(0, row["Duration_in_Months"])
            year = min(max(0, (elapsed + 11) // 12 - first), len(charges.values) - 1)
            charge = charges.values[year, channels.index(row["Distribution_Channel"])]
            results.append(
                reserve(
                    g,
                    contract,
                    q,
                    credit[index],
                    statutory[index],
                    elapsed,
                    row["Guarantee_Account"],
                    row["Account_Value"],
                    charge,
                )
            )
        check(
            pl.Series(exhausted),
            AGE,
            "US_7702 insurance can take the whole account",
            "Check Interest_Rate, mortality and insurance rates",
        )
        check(
            pl.Series(excessive),
            AGE,
            "A current cost of insurance rate exceeds the maximum",
            "Check the rates for the policy's ages and risk class",
        )
        check(
            pl.Series(free),
            FEE,
            "The guarantee costs nothing",
            "Enter a positive monthly charge or guarantee insurance rates",
        )
        self.refuse(checks.issues)
        names = [*UsUniversalLife.RESERVE_FIELDS, "NPR"]
        return frame.hstack(pl.DataFrame(results, schema=names, orient="row"))
