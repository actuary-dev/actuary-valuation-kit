"""Savings definition-layer factories: loading specification, preparation, validation and
the labelled Valuation outputs."""

from typing import Literal

from avk.assumptions.context import AssumptionSpec
from avk.assumptions.models import (
    CommissionAssumption,
    TabularAssumption,
)
from avk.outputs.names import output_name
from avk.outputs.schema import OutputSchema
from avk.products.authoring import (
    LAYERS,
    AssumptionTables,
    DefinedProductFactory,
    account_ratios,
    account_schema,
    declare_age_sex,
    layered,
    monthly_schema,
)
from avk.products.immediate_annuity.bindings import MORTALITY_TABLE as ANNUITANT_MORTALITY
from avk.products.immediate_annuity.bindings import SEX as ANNUITY_SEX
from avk.products.savings.bindings import (
    ANNUITY_FACTORS,
    COMMISSIONS,
    DEFERRED,
    DEFERRED_CAPABILITIES,
    DEFERRED_COMMISSIONS,
    DEFERRED_POLICY_TABLE,
    DEFERRED_SURRENDER_CHARGES,
    DEFERRED_SURRENDER_RATES,
    ENDOWMENT,
    ENDOWMENT_CAPABILITIES,
    ENDOWMENT_POLICY_TABLE,
    EXPENSES,
    SURRENDER_RATES,
    SURRENDER_VALUES,
)
from avk.products.savings.deferred import DeferredAnnuity
from avk.products.savings.formulas import NonparSavings
from avk.products.savings.output_columns import (
    BE_LAYER,
    CASHFLOWS,
    DEFERRED_CASHFLOWS,
    DEFERRED_STATES,
    EXITS,
    LEDGER_IN_FORCE,
    LEDGER_PER_POLICY,
    PRESENT_VALUES,
)
from avk.products.savings.preparation import (
    DeferredAnnuityModelPointAdapter,
    EndowmentModelPointAdapter,
)
from avk.products.savings.validation import (
    DeferredAnnuityPolicyValidator,
    EndowmentPolicyValidator,
)
from avk.products.term.bindings import SEX
from avk.products.term.factory import SCENARIOS

# The endowment binds no IFRS 17 measurement variables: the expected and valuation rates, the
# reference curve and the IFRS reference curve its frictional cost of capital reads.
ENDOWMENT_SCENARIOS = tuple(
    variable
    for variable in SCENARIOS
    if variable.name in ("roi", "vroi", "reference_forward", "ifrs_reference_forward")
)


class SurrenderValueAssumption(TabularAssumption):
    """Surrender value factors by policy year and premium payment term."""

    kind: Literal["savings_year_key"]


class NonparSavingsFactory(DefinedProductFactory):
    """The non-participating endowment: Valuation (with or without Cases) and Sensitivities on
    the reserving and best-estimate bases."""

    code = ENDOWMENT
    policy_table = ENDOWMENT_POLICY_TABLE
    definition_class = NonparSavings
    adapter_class = EndowmentModelPointAdapter
    validator_class = EndowmentPolicyValidator
    parameter_column = ENDOWMENT
    capabilities = ENDOWMENT_CAPABILITIES
    supported_shocks = frozenset({"mortality", "lapse", "expense", "inflation", "interest"})
    case_impact_metrics = (
        "CASHFLOWS_GROSS_RESERVE_PP_RESERVING",
        "CASHFLOWS_NET_RESERVE_PP_RESERVING",
        "CASHFLOWS_BE_RESERVES_BE",
        "MCEV_BEL_BE",
        "MCEV_PVFP_BE",
        "MCEV_PV_PREMIUM_BE",
        "MCEV_FCC_BE",
        "CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE",
    )

    def assumption_spec(self) -> AssumptionSpec:
        tables = AssumptionTables(self.definition_class)
        tables.age_sex("mortality", SEX)
        tables.year_channel(SURRENDER_RATES)
        tables.year_channel(COMMISSIONS, CommissionAssumption)
        tables.add(
            SURRENDER_VALUES,
            SurrenderValueAssumption,
            "savings_year_key",
            "fraction",
            columns=("Surrender Value Factor",),
            format_name="avk_ul_year_key_v1",
        )
        tables.expenses(EXPENSES)
        tables.modal_factors(self.parameter_column)
        tables.curve()
        tables.ifrs17_curve()
        return AssumptionSpec(
            self.code, tables, ENDOWMENT_SCENARIOS, parameter_column=self.parameter_column
        )

    def output_schema(self, run_type: str) -> OutputSchema:
        return account_schema(
            exits=EXITS,
            cashflows=CASHFLOWS,
            be_layer=BE_LAYER,
            present_values=PRESENT_VALUES,
            per_policy=LEDGER_PER_POLICY,
            in_force=LEDGER_IN_FORCE,
        )

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        """The reserve ratios of every product, and the per-policy account."""
        return super().aggregate_ratios(schema) | account_ratios(LEDGER_PER_POLICY)


class AnnuityFactorAssumption(TabularAssumption):
    """Guaranteed annuity factors by age at vesting and guaranteed period."""

    kind: Literal["savings_year_key"]


class DeferredAnnuityFactory(DefinedProductFactory):
    """The deferred annuity: Valuation and Cases on the reserving and best-estimate bases."""

    code = DEFERRED
    policy_table = DEFERRED_POLICY_TABLE
    definition_class = DeferredAnnuity
    adapter_class = DeferredAnnuityModelPointAdapter
    validator_class = DeferredAnnuityPolicyValidator
    parameter_column = DEFERRED
    capabilities = DEFERRED_CAPABILITIES
    # Cases compare the reserves at the valuation date (step 0), as for the immediate annuity.
    case_impact_step = 0
    case_impact_metrics = ("CASHFLOWS_RESERVE_RESERVING", "CASHFLOWS_RESERVE_BE")
    supported_shocks = frozenset({"mortality", "lapse", "expense", "inflation", "interest"})

    def assumption_spec(self) -> AssumptionSpec:
        tables = AssumptionTables(self.definition_class)
        tables[ANNUITANT_MORTALITY] = declare_age_sex(
            tables.declared, ANNUITANT_MORTALITY, ANNUITY_SEX
        )
        tables.year_channel(DEFERRED_SURRENDER_RATES)
        tables.year_channel(DEFERRED_SURRENDER_CHARGES)
        tables.year_channel(DEFERRED_COMMISSIONS, CommissionAssumption)
        tables.add(
            ANNUITY_FACTORS,
            AnnuityFactorAssumption,
            "savings_year_key",
            "fraction",
            columns=("Annuity Factor",),
            format_name="avk_ul_year_key_v1",
        )
        tables.modal_factors(self.parameter_column)
        tables.curve()
        scenarios = tuple(v for v in SCENARIOS if v.name in ("vroi", "reference_forward"))
        return AssumptionSpec(self.code, tables, scenarios, parameter_column=self.parameter_column)

    def output_schema(self, run_type: str) -> OutputSchema:
        """States, then cashflows and reserves, on each basis; the policy account per policy
        in deferral and in force; the seriatim file holds each policy's opening account and
        reserves at the valuation date and its income (in payment, or bought at vesting)."""
        bases = ("reserving", "be")
        return monthly_schema(
            (
                *layered("decrements", DEFERRED_STATES, bases),
                *layered("cashflows", DEFERRED_CASHFLOWS, bases),
                *(
                    (output_name("LEDGER", name, "PP"), name, None)
                    for name, _, _ in LEDGER_PER_POLICY
                ),
                *layered("ledger", LEDGER_IN_FORCE, bases),
            ),
            seriatim=(
                ("LEDGER_OPENING_ACCOUNT", "account_begin", None, 0),
                *(
                    (output_name("CASHFLOWS_RESERVE", LAYERS[b]), "total_reserve", b, 0)
                    for b in bases
                ),
                ("VESTING_MONTH", "vesting_month", None, 0),
                ("ANNUITY_FACTOR", "annuity_factor", None, 0),
            ),
            integer_slices=frozenset({"VESTING_MONTH"}),
        )

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        """The book reserve per contract (deferral and payout reserves over the contracts in
        force) and the average account per life in deferral."""
        return {
            **{
                output_name("CASHFLOWS_RESERVE_PP", LAYERS[basis]): (
                    "total_reserve",
                    "total_in_force_end",
                    basis,
                    1.0,
                )
                for basis in ("reserving", "be")
            },
            **account_ratios(LEDGER_PER_POLICY),
        }
