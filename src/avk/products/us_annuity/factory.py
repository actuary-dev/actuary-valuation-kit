"""The factories of the United States fixed annuity and immediate annuity."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Literal

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext, AssumptionSpec
from avk.assumptions.models import TabularAssumption
from avk.inputs.validation import Issue
from avk.outputs.names import output_name
from avk.outputs.schema import OutputSchema
from avk.products.authoring import (
    LAYERS,
    MARKET_SCENARIOS,
    AssumptionTables,
    DefinedProductFactory,
    declare_age_sex,
    layered,
    monthly_schema,
)
from avk.products.horizon import horizon_findings
from avk.products.immediate_annuity.bindings import MORTALITY_TABLE, SEX
from avk.products.immediate_annuity.output_columns import STATES
from avk.products.term.validation import parameter_issues
from avk.products.us_annuity.bindings import (
    BASES,
    CAPABILITIES,
    FIXED,
    FIXED_POLICY_TABLE,
    FIXED_VALUATION_RATES,
    FUTURE_IMPROVEMENT,
    GUARANTEE_END_SURRENDERS,
    INCOME,
    INCOME_POLICY_TABLE,
    MORTALITY_IMPROVEMENT,
    RATE_LETTERS,
    SURRENDER_CHARGES,
    SURRENDER_RATES,
    VALUATION_MORTALITY,
)
from avk.products.us_annuity.formulas import FixedAnnuity, IncomeAnnuity
from avk.products.us_annuity.output_columns import (
    FIXED_CASHFLOWS,
    FIXED_STATES,
    GROUP_CASHFLOWS,
    INCOME_CASHFLOWS,
)
from avk.products.us_annuity.preparation import (
    FixedAnnuityModelPointAdapter,
    IncomeAnnuityModelPointAdapter,
)
from avk.products.us_annuity.validation import (
    CONTRACT,
    FixedAnnuityPolicyValidator,
    IncomeAnnuityPolicyValidator,
)


class ContractRateAssumption(TabularAssumption):
    """Valuation rates by year of issue, and what happens when a guarantee ends, by its length."""

    kind: Literal["us_contract_key"]


POSITIVE = (lambda value: value >= 0, "0 or more")
SHARE = (lambda value: 0 <= value <= 1, "from 0 to 1")
MARGIN = (lambda value: value >= -1, "a margin of -1 or more")
type Rules = Mapping[str, tuple[Callable[[float], bool], str]]
COMMON_RULES: Rules = {
    "Inflation": (lambda value: value > -1, "above -1"),
    "prudent_margin_mortality": MARGIN,
    "prudent_margin_expense": MARGIN,
    # A person's mortality can rise as well as fall in the exclusion test.
    FUTURE_IMPROVEMENT: (lambda value: -1 < value < 1, "between -1 and 1"),
    "valuation_mortality_year": (
        lambda value: value == int(value) and 1900 <= value <= 2200,
        "a calendar year",
    ),
}
FIXED_RULES: Rules = {
    **COMMON_RULES,
    "prudent_margin_lapse": MARGIN,
    "crediting_spread": (lambda value: -1 < value < 1, "between -1 and 1"),
    "rate_response": POSITIVE,
    "rate_threshold": POSITIVE,
    "charge_deterrent": POSITIVE,
    "surrender_rate_maximum": SHARE,
    "maintenance_expense": POSITIVE,
    "account_expense": POSITIVE,
}
INCOME_RULES: Rules = {**COMMON_RULES, "expense_per_payment": POSITIVE}


class UsAnnuityFactory(DefinedProductFactory):
    """Valuation, with or without Cases, on the reserving and best-estimate bases, with the
    reserve of the Standard Valuation Law in the same projection."""

    capabilities = CAPABILITIES
    # Cases compare the value of all outgo at the valuation date.
    case_impact_step = 0
    case_impact_metrics = tuple(output_name("CASHFLOWS_RESERVE", LAYERS[basis]) for basis in BASES)
    rules: Rules
    # The policy column that decides the last payment, and the product whose end it shares.
    period: str
    ends_like: str | None = None

    def tables(self) -> AssumptionTables:
        tables = AssumptionTables(self.definition_class)
        for name in (MORTALITY_TABLE, VALUATION_MORTALITY, MORTALITY_IMPROVEMENT):
            tables[name] = declare_age_sex(tables.declared, name, SEX)
        tables.curve()
        return tables

    def runoff_issues(self, points: pl.DataFrame, months: int) -> list[Issue]:
        """The reserve is the value of every later benefit, so a projection that ends before the
        contracts do is refused."""
        return [
            replace(issue, column=self.period)
            for issue in horizon_findings(
                self.code,
                points,
                points["Last_Step"],
                months,
                required=True,
                made_from=self.ends_like,
            )
        ]

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        """The formulas cap every probability at 1, so only the parameters and the yearly
        improvement need a check: with 100% nobody would ever die in an earlier year."""
        issues = parameter_issues(self.code, contexts, self.rules)
        scale = next(iter(contexts.values())).tables[MORTALITY_IMPROVEMENT].table.values
        if (scale >= 1).any():
            issues.append(
                Issue(
                    "error",
                    f"{MORTALITY_IMPROVEMENT}: an improvement is {scale.max():.6g} a year, but "
                    "must be below 1",
                    "basis.invalid_factor",
                )
            )
        return issues

    def valuation_rates(
        self, tables: AssumptionTables, name: str, column: str = "Valuation Rate"
    ) -> None:
        """Preparation reads the rate of each contract, so no formula declares the axes."""
        tables.add(
            name,
            ContractRateAssumption,
            "us_contract_key",
            "annual_effective",
            columns=(column,),
            below="error",
            above="error",
            logical_name=name.partition("/")[0],
            format_name="avk_calendar_key_v1",
        )


class FixedAnnuityFactory(UsAnnuityFactory):
    code = parameter_column = FIXED
    policy_table = FIXED_POLICY_TABLE
    definition_class = FixedAnnuity
    adapter_class = FixedAnnuityModelPointAdapter
    validator_class = FixedAnnuityPolicyValidator
    supported_shocks = frozenset({"mortality", "lapse", "expense", "inflation", "interest"})
    rules = FIXED_RULES
    period = CONTRACT

    def assumption_spec(self) -> AssumptionSpec:
        tables = self.tables()
        tables.year_channel(SURRENDER_RATES)
        tables.year_channel(SURRENDER_CHARGES)
        tables.add(
            GUARANTEE_END_SURRENDERS,
            ContractRateAssumption,
            "us_contract_key",
            "probability",
            columns=("Extra Surrender Rate",),
            format_name="avk_ul_year_key_v1",
        )
        self.valuation_rates(tables, FIXED_VALUATION_RATES)
        return AssumptionSpec(
            self.code, tables, MARKET_SCENARIOS, parameter_column=self.parameter_column
        )

    def output_schema(self, run_type: str) -> OutputSchema:
        """Contracts, benefits, the account and both reserves on each basis; the policy file adds
        what the reserve at the valuation date is made of."""
        return monthly_schema(
            (
                *layered("decrements", FIXED_STATES, BASES),
                *layered("cashflows", (*FIXED_CASHFLOWS, *GROUP_CASHFLOWS), BASES),
                ("CREDITED_RATE", "credited_rate", None),
            ),
            seriatim=(
                ("ACCOUNT", "account_end", None, 0),
                *opening(),
                ("RESERVE_PER_ACCOUNT", "value_when_declared", None, 0),
            ),
        )


class IncomeAnnuityFactory(UsAnnuityFactory):
    capabilities = replace(CAPABILITIES, modes={**CAPABILITIES.modes, "USGAAP": ("be",)})
    code = parameter_column = INCOME
    policy_table = INCOME_POLICY_TABLE
    definition_class = IncomeAnnuity
    adapter_class = IncomeAnnuityModelPointAdapter
    validator_class = IncomeAnnuityPolicyValidator
    supported_shocks = frozenset({"mortality", "expense", "inflation", "interest"})
    rules = INCOME_RULES
    period, ends_like = "Guarantee Period (Months)", "IMMEDIATE_ANNUITY"

    def assumption_spec(self) -> AssumptionSpec:
        tables = self.tables()
        for name, column in RATE_LETTERS.items():
            self.valuation_rates(tables, name, column)
        scenarios = tuple(v for v in MARKET_SCENARIOS if v.name in ("vroi", "reference_forward"))
        return AssumptionSpec(self.code, tables, scenarios, parameter_column=self.parameter_column)

    def output_schema(self, run_type: str) -> OutputSchema:
        """Contract states, payments and both reserves on each basis."""
        return monthly_schema(
            (
                *layered("decrements", STATES, BASES),
                *layered("cashflows", (*INCOME_CASHFLOWS, *GROUP_CASHFLOWS), BASES),
            ),
            seriatim=(("MONTHLY_INCOME", "payment_amount", None, 0), *opening()),
        )


def opening() -> tuple[tuple[str, str, str | None, int], ...]:
    """The valuation-date values of each contract in the policy file."""
    return (
        ("VALUATION_RATE", "valuation_rate_at_issue", None, 0),
        ("SURRENDER_VALUE", "surrender_value", "reserving", 0),
        ("FORMULA_RESERVE", "formula_reserve", "reserving", 0),
        *((output_name("CASHFLOWS_RESERVE", LAYERS[b]), "reserve", b, 0) for b in BASES),
    )
