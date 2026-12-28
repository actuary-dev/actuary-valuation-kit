"""IMMEDIATE_ANNUITY definition-layer factory: loading specification, preparation, validation
and the Valuation output schema."""

from avk.assumptions.context import AssumptionSpec
from avk.model.manifest import table_bindings
from avk.outputs.names import output_name
from avk.outputs.schema import OutputSchema
from avk.products.authoring import (
    LAYERS,
    DefinedProductFactory,
    declare_age_sex,
    declare_interest_curves,
    layered,
    monthly_schema,
)
from avk.products.immediate_annuity.bindings import (
    CAPABILITIES,
    CODE,
    MORTALITY_TABLE,
    POLICY_TABLE,
    SEX,
)
from avk.products.immediate_annuity.formulas import ImmediateAnnuity
from avk.products.immediate_annuity.output_columns import CASHFLOWS, STATES
from avk.products.immediate_annuity.preparation import ImmediateAnnuityModelPointAdapter
from avk.products.immediate_annuity.validation import ImmediateAnnuityPolicyValidator
from avk.products.term.factory import SCENARIOS

BASES = ("reserving", "be")


class ImmediateAnnuityFactory(DefinedProductFactory):
    code = CODE
    policy_table = POLICY_TABLE
    definition_class = ImmediateAnnuity
    adapter_class = ImmediateAnnuityModelPointAdapter
    validator_class = ImmediateAnnuityPolicyValidator
    # A product built on this one may keep the annuity's parameter column.
    parameter_column = CODE
    capabilities = CAPABILITIES
    # Cases compare the reserves at the valuation date (step 0).
    case_impact_step = 0
    case_impact_metrics = tuple(output_name("CASHFLOWS_RESERVE", LAYERS[basis]) for basis in BASES)
    supported_shocks = frozenset({"mortality", "expense", "inflation", "interest"})

    def assumption_spec(self) -> AssumptionSpec:
        declared = table_bindings(self.definition_class)
        tables = {
            MORTALITY_TABLE: declare_age_sex(declared, MORTALITY_TABLE, SEX),
            "interest_rates": declare_interest_curves(declared),
        }
        scenarios = tuple(v for v in SCENARIOS if v.name in ("vroi", "reference_forward"))
        return AssumptionSpec(self.code, tables, scenarios, parameter_column=self.parameter_column)

    def output_schema(self, run_type: str) -> OutputSchema:
        """States, then cashflows and reserves, on each basis. The seriatim file holds each
        policy's reserve at the valuation date on both bases and its monthly income."""
        return monthly_schema(
            layered("decrements", STATES, BASES) + layered("cashflows", CASHFLOWS, BASES),
            seriatim=(
                *((output_name("CASHFLOWS_RESERVE", LAYERS[b]), "reserve", b, 0) for b in BASES),
                ("MONTHLY_INCOME", "payment_amount", None, 0),
            ),
        )

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        """The book reserve per contract: summed reserves over contracts in force."""
        return {
            output_name("CASHFLOWS_RESERVE_PP", LAYERS[basis]): (
                "reserve",
                "in_force_end",
                basis,
                1.0,
            )
            for basis in BASES
        }
