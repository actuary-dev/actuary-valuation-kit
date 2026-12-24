"""IMMEDIATE_ANNUITY definition-layer factory: loading specification, preparation, validation
and the Valuation output schema."""

from collections.abc import Mapping

from avk.assumptions.context import AssumptionSpec
from avk.inputs.policies import ModelPointAdapter
from avk.model.data import Table
from avk.model.manifest import table_bindings
from avk.outputs.names import output_name
from avk.outputs.schema import OutputSchema
from avk.products.authoring import (
    LAYERS,
    POLICY_MONTH_KEYS,
    declare_age_sex,
    declare_interest_curves,
    layered,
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
from avk.products.registry import ProductFactory
from avk.products.term.factory import SCENARIOS
from avk.runtime.errors import ConfigError

BASES = ("reserving", "be")


class ImmediateAnnuityFactory(ProductFactory):
    code = CODE
    policy_table = POLICY_TABLE
    definition_class = ImmediateAnnuity
    # A product built on this one may keep the annuity's parameter column.
    parameter_column = CODE
    capabilities = CAPABILITIES
    # Cases compare the reserves at the valuation date (step 0).
    case_impact_step = 0
    case_impact_metrics = tuple(output_name("CASHFLOWS_RESERVE", LAYERS[basis]) for basis in BASES)
    supported_shocks = frozenset({"mortality", "expense", "inflation", "interest"})

    def definition(self, extensions: tuple[str, ...] = ()) -> type[ImmediateAnnuity]:
        if extensions:
            raise ConfigError(f"{self.code} extensions are not implemented: {extensions}")
        return self.definition_class

    def assumption_spec(self) -> AssumptionSpec:
        declared = table_bindings(self.definition_class)
        tables = {
            MORTALITY_TABLE: declare_age_sex(declared, MORTALITY_TABLE, SEX),
            "interest_rates": declare_interest_curves(declared),
        }
        scenarios = tuple(v for v in SCENARIOS if v.name in ("vroi", "reference_forward"))
        return AssumptionSpec(self.code, tables, scenarios, parameter_column=self.parameter_column)

    def model_point_adapter(self, tables: Mapping[str, Table]) -> ModelPointAdapter:
        return ImmediateAnnuityModelPointAdapter(
            self.code, self.policy_table, tables, self.definition_class.FIELDS
        )

    def validator(self) -> ImmediateAnnuityPolicyValidator:
        return ImmediateAnnuityPolicyValidator(self.code)

    def output_schema(self, run_type: str) -> OutputSchema:
        """States, then cashflows and reserves, on each basis. The seriatim file holds each
        policy's reserve at the valuation date on both bases and its monthly income."""
        return OutputSchema(
            entries=layered("decrements", STATES, BASES) + layered("cashflows", CASHFLOWS, BASES),
            keys=POLICY_MONTH_KEYS,
            integer_keys=frozenset({"Policy_Month"}),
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
