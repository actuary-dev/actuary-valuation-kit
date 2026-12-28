"""The factories of the United States fixed annuity and immediate annuity."""

from collections.abc import Callable, Mapping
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
from avk.products.term.validation import lapse_issues, lapse_shocks, parameter_issues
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
    INCOME_VALUATION_RATES,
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
    FixedAnnuityPolicyValidator,
    IncomeAnnuityPolicyValidator,
)


class ContractRateAssumption(TabularAssumption):
    """Valuation rates by year of issue, and what happens when a guarantee ends, by its length."""

    kind: Literal["us_contract_key"]


FRACTION = (lambda value: 0 <= value < 1, "a fraction from 0 to below 1")
POSITIVE = (lambda value: value >= 0, "0 or more")
MARGIN = (lambda value: value >= -1, "a margin of -1 or more")
type Rules = Mapping[str, tuple[Callable[[float], bool], str]]
COMMON_RULES: Rules = {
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
    "surrender_rate_maximum": FRACTION,
    "maintenance_expense": POSITIVE,
    "account_expense": POSITIVE,
}


class UsAnnuityFactory(DefinedProductFactory):
    """Valuation, with or without Cases, on the reserving and best-estimate bases, with the
    reserve of the Standard Valuation Law in the same projection."""

    capabilities = CAPABILITIES
    # Cases compare the value of all outgo at the valuation date.
    case_impact_step = 0
    case_impact_metrics = tuple(output_name("CASHFLOWS_RESERVE", LAYERS[basis]) for basis in BASES)
    rules: Rules

    def tables(self) -> AssumptionTables:
        tables = AssumptionTables(self.definition_class)
        for name in (MORTALITY_TABLE, VALUATION_MORTALITY, MORTALITY_IMPROVEMENT):
            tables[name] = declare_age_sex(tables.declared, name, SEX)
        tables.curve()
        return tables

    def runoff_issues(self, points: pl.DataFrame, months: int) -> list[Issue]:
        """The reserve is the value of every later benefit, so a projection that ends before the
        contracts do is refused."""
        return horizon_findings(self.code, points, points["Last_Step"], months, required=True)

    def valuation_rates(
        self, tables: AssumptionTables, name: str, columns: tuple[str, ...]
    ) -> None:
        """Preparation reads the rate of each contract, so no formula declares the axes."""
        tables.add(
            name,
            ContractRateAssumption,
            "us_contract_key",
            "annual_effective",
            columns=columns,
            below="error",
            above="error",
            format_name="avk_ul_year_key_v1",
        )


class FixedAnnuityFactory(UsAnnuityFactory):
    code = parameter_column = FIXED
    policy_table = FIXED_POLICY_TABLE
    definition_class = FixedAnnuity
    adapter_class = FixedAnnuityModelPointAdapter
    validator_class = FixedAnnuityPolicyValidator
    supported_shocks = frozenset({"mortality", "lapse", "expense", "inflation", "interest"})
    rules = FIXED_RULES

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
        self.valuation_rates(tables, FIXED_VALUATION_RATES, ("Valuation Rate",))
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

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        issues = parameter_issues(self.code, contexts, self.rules)
        shocks = lapse_shocks(parameters, months)
        terms = points.with_columns(pl.col("Contract_Years").alias("Policy_Term"))
        for basis, context in contexts.items():
            issues += lapse_issues(
                self.code,
                self.definition_class,
                basis,
                context,
                terms,
                shocks,
                months,
                lapse_table=SURRENDER_RATES,
            )
        return issues


class IncomeAnnuityFactory(UsAnnuityFactory):
    code = parameter_column = INCOME
    policy_table = INCOME_POLICY_TABLE
    definition_class = IncomeAnnuity
    adapter_class = IncomeAnnuityModelPointAdapter
    validator_class = IncomeAnnuityPolicyValidator
    supported_shocks = frozenset({"mortality", "expense", "inflation", "interest"})
    rules = COMMON_RULES

    def assumption_spec(self) -> AssumptionSpec:
        tables = self.tables()
        self.valuation_rates(tables, INCOME_VALUATION_RATES, RATE_LETTERS)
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

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        return parameter_issues(self.code, contexts, self.rules)


def opening() -> tuple[tuple[str, str, str | None, int], ...]:
    """The valuation-date values of each contract in the policy file."""
    return (
        ("VALUATION_RATE", "valuation_rate_at_issue", None, 0),
        ("SURRENDER_VALUE", "surrender_value", "reserving", 0),
        ("FORMULA_RESERVE", "formula_reserve", "reserving", 0),
        *((output_name("CASHFLOWS_RESERVE", LAYERS[b]), "reserve", b, 0) for b in BASES),
    )
