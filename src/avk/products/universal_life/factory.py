"""UNIVERSAL_LIFE definition-layer factory: loading specification, preparation, validation
and the labelled Valuation outputs."""

from typing import Literal

from avk.assumptions.context import AssumptionSpec
from avk.assumptions.models import (
    CommissionAssumption,
    TabularAssumption,
)
from avk.model.lang import Product
from avk.outputs.names import output_name
from avk.outputs.schema import OutputSchema
from avk.products.authoring import (
    ACCOUNT_IMPACT_METRICS,
    ACCOUNT_SCENARIOS,
    AssumptionTables,
    DefinedProductFactory,
    account_ratios,
    account_schema,
    declare_age_sex,
)
from avk.products.term.bindings import SEX
from avk.products.universal_life.bindings import (
    CAPABILITIES,
    CODE,
    COI_RATES,
    COMMISSIONS,
    EXPENSES,
    POLICY_TABLE,
    PREMIUM_PATTERNS,
    SURRENDER_CHARGES,
    SURRENDER_RATES,
)
from avk.products.universal_life.formulas import UniversalLife
from avk.products.universal_life.output_columns import (
    BE_LAYER,
    CASHFLOWS,
    CONTRACT,
    EXITS,
    LEDGER_IN_FORCE,
    LEDGER_PER_POLICY,
    PRESENT_VALUES,
)
from avk.products.universal_life.preparation import UniversalLifeModelPointAdapter
from avk.products.universal_life.validation import UniversalLifePolicyValidator


class SurrenderChargeAssumption(TabularAssumption):
    """Surrender charges as a share of the account, by policy year and channel."""

    kind: Literal["year_channel"]


class PremiumPatternAssumption(TabularAssumption):
    """The share of the planned premium paid, by policy year and premium pattern."""

    kind: Literal["universal_life_year_key"]


class UniversalLifeFactory(DefinedProductFactory):
    """Universal life: Valuation (deterministic or stochastic) and Cases on the reserving and
    best-estimate bases."""

    code = CODE
    policy_table = POLICY_TABLE
    definition_class: type[Product] = UniversalLife
    adapter_class = UniversalLifeModelPointAdapter
    validator_class = UniversalLifePolicyValidator
    parameter_column = CODE
    capabilities = CAPABILITIES
    supported_shocks = frozenset({"mortality", "lapse", "expense", "inflation", "interest"})
    case_impact_metrics = ACCOUNT_IMPACT_METRICS

    def assumption_spec(self) -> AssumptionSpec:
        tables = AssumptionTables(self.definition_class)
        for name in ("mortality", COI_RATES):
            tables[name] = declare_age_sex(tables.declared, name, SEX)
        tables.year_channel(SURRENDER_RATES)
        tables.year_channel(SURRENDER_CHARGES, SurrenderChargeAssumption)
        tables.year_channel(COMMISSIONS, CommissionAssumption)
        tables.add(
            PREMIUM_PATTERNS,
            PremiumPatternAssumption,
            "universal_life_year_key",
            "fraction",
            format_name="avk_ul_year_key_v1",
        )
        tables.expenses(EXPENSES)
        tables.modal_factors(self.parameter_column)
        tables.curve()
        tables.ifrs17_curve()
        return AssumptionSpec(
            self.code, tables, ACCOUNT_SCENARIOS, parameter_column=self.parameter_column
        )

    def output_schema(self, run_type: str) -> OutputSchema:
        return account_schema(
            exits=EXITS,
            cashflows=CASHFLOWS,
            be_layer=BE_LAYER,
            present_values=PRESENT_VALUES,
            per_policy=LEDGER_PER_POLICY,
            in_force=LEDGER_IN_FORCE,
            # The contract's charges, rates and grace state lead each per-policy-month row;
            # the aggregate file does not sum them.
            keys=tuple((output_name("CONTRACT", name), name, None) for name in CONTRACT),
        )

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        """The reserve ratios of every product, and the per-policy account."""
        return super().aggregate_ratios(schema) | account_ratios(LEDGER_PER_POLICY)
