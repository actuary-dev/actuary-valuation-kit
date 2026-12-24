"""Savings definition-layer factories: loading specification, preparation, validation and
the labelled Valuation outputs."""

from collections.abc import Mapping
from typing import Literal

from avk.assumptions.context import AssumptionSpec, declare
from avk.assumptions.models import (
    CommissionAssumption,
    ExpenseAssumption,
    InterestCurveAssumption,
    LapseAssumption,
    ModalFactorAssumption,
    MortalityAssumption,
    TabularAssumption,
)
from avk.inputs.policies import ModelPointAdapter
from avk.model.data import Table
from avk.model.manifest import table_bindings
from avk.outputs.names import output_name
from avk.outputs.schema import CALENDAR, POLICY, STEP, OutputSchema
from avk.products.authoring import (
    LAYERS,
    POLICY_MONTH_KEYS,
    declare_age_sex,
    declare_interest_curves,
    layered,
)
from avk.products.immediate_annuity.bindings import MORTALITY_TABLE as ANNUITANT_MORTALITY
from avk.products.immediate_annuity.bindings import SEX as ANNUITY_SEX
from avk.products.registry import ProductFactory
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
from avk.products.term.bindings import INITIAL, RENEWAL, SEX
from avk.products.term.factory import SCENARIOS
from avk.runtime.errors import ConfigError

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


class NonparSavingsFactory(ProductFactory):
    """The non-participating endowment: Valuation (with or without Cases) and Sensitivities on
    the reserving and best-estimate bases."""

    code = ENDOWMENT
    policy_table = ENDOWMENT_POLICY_TABLE
    definition_class = NonparSavings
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

    def definition(self, extensions: tuple[str, ...] = ()) -> type[NonparSavings]:
        if extensions:
            raise ConfigError(f"{self.code} extensions are not implemented: {extensions}")
        return self.definition_class

    def assumption_spec(self) -> AssumptionSpec:
        declared = table_bindings(self.definition_class)
        tables = {
            "mortality": declare(
                declared, "mortality", MortalityAssumption, "age_sex", "probability", columns=SEX
            ),
            SURRENDER_RATES: declare(
                declared, SURRENDER_RATES, LapseAssumption, "year_channel", "probability"
            ),
            COMMISSIONS: declare(
                declared, COMMISSIONS, CommissionAssumption, "year_channel", "probability"
            ),
            SURRENDER_VALUES: declare(
                declared,
                SURRENDER_VALUES,
                SurrenderValueAssumption,
                "savings_year_key",
                "fraction",
                columns=("Surrender Value Factor",),
                format_name="avk_ul_year_key_v1",
            ),
            EXPENSES: declare(
                declared,
                EXPENSES,
                ExpenseAssumption,
                "knots",
                "mixed",
                columns=INITIAL,
                below="clamp",
                above="clamp",
            ),
            f"{EXPENSES}/renewal": declare(
                declared,
                f"{EXPENSES}/renewal",
                ExpenseAssumption,
                "categories",
                "mixed",
                columns=RENEWAL,
                below="error",
                above="error",
                logical_name=EXPENSES,
                format_name="avk_expenses_v1",
            ),
            "premium_frequency_factors": declare(
                declared,
                "premium_frequency_factors",
                ModalFactorAssumption,
                "frequency",
                "fraction",
                columns=(self.parameter_column,),
                below="error",
                above="error",
            ),
        }
        for name, columns in (
            ("interest_rates", ("ROI", "VROI", "Reference Forward Rates")),
            (
                "ifrs17_interest_rates",
                ("if17_Current_ROI", "if17_Locked_in_Rate", "if17_Reference Forward Rates"),
            ),
        ):
            tables[name] = declare(
                declared,
                name,
                InterestCurveAssumption,
                "annual_curve",
                "annual_effective",
                columns=columns,
                below="error",
                above="error",
            )
        return AssumptionSpec(
            self.code, tables, ENDOWMENT_SCENARIOS, parameter_column=self.parameter_column
        )

    def model_point_adapter(self, tables: Mapping[str, Table]) -> ModelPointAdapter:
        return EndowmentModelPointAdapter(
            self.code, self.policy_table, tables, self.definition_class.FIELDS
        )

    def validator(self) -> EndowmentPolicyValidator:
        return EndowmentPolicyValidator(self.code)

    def output_schema(self, run_type: str) -> OutputSchema:
        """The endowment's labelled outputs in file order.

        Decrements and cashflows on both bases (with the reserves), the policy account per
        policy in force (shared) and for the expected lives in force (both bases), the
        best-estimate profit chain and capital, and the present values. The seriatim file
        holds each policy's opening account, reserves and present values at step 0 and its
        annualised premium at step 1.
        """
        res, be = "reserving", "BE"
        decrements = tuple(
            (output_name("DECREMENTS", label, suffix), column, basis)
            for suffix, basis in ((res, "reserving"), (be, "be"))
            for label, column in EXITS
        )
        cashflows = tuple(
            (output_name("CASHFLOWS", name, res), name, "reserving") for name in CASHFLOWS
        )
        best_estimate = (
            *((output_name("CASHFLOWS", name, be), column, "be") for name, column in BE_LAYER),
            ("CASHFLOWS_BE_MATURITY_BENEFITS_BE", "maturity_benefits", "be"),
            # The best-estimate basis's own gross reserve: its cashflows at its own rate.
            ("CASHFLOWS_DISCOUNTED_NET_CF_BE", "discounted_net_cf", "be"),
            ("CASHFLOWS_GROSS_RESERVE_PP_BE", "gross_reserve_pp", "be"),
            *((output_name("MCEV", name, be), column, "be") for name, column in PRESENT_VALUES),
        )
        ledger = (
            *((output_name("LEDGER", name, "PP"), name, None) for name, _, _ in LEDGER_PER_POLICY),
            *(
                (output_name("LEDGER", name, suffix), name, basis)
                for suffix, basis in ((res, "reserving"), (be, "be"))
                for name in LEDGER_IN_FORCE
            ),
        )
        seriatim = (
            ("LEDGER_OPENING_ACCOUNT", "account_begin", None, 0),
            *(
                (output_name("MCEV", name, be), name, "be", 0)
                for name in ("pvfp", "pv_premium", "bel", "fcc")
            ),
            # The reserve per policy at the valuation date on each basis (the reported gross
            # reserve is zero at step 0; the ceding reserve is the same value unmasked).
            ("CASHFLOWS_OPENING_RESERVE_PP_RESERVING", "ceding_reserve_pp", "reserving", 0),
            ("CASHFLOWS_OPENING_RESERVE_PP_BE", "ceding_reserve_pp", "be", 0),
            ("ANNUALISED_PREMIUM", "annualised_premium", None, 1),
        )
        return OutputSchema(
            entries=decrements + cashflows + best_estimate + ledger,
            keys=(
                ("Policy_Number", POLICY, None),
                ("Policy_Month", "policy_month", None),
                ("Calendar_Month", CALENDAR, None),
                ("Projection_Step", STEP, None),
                ("MODAL_FACTOR", "modal_factor", None),
            ),
            integer_keys=frozenset({"Policy_Month"}),
            seriatim=seriatim,
        )

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        """The reserve ratios of every product, and the per-policy account and benefits as
        averages over the best-estimate lives in force."""
        ratios = super().aggregate_ratios(schema)
        ratios.update(
            {
                output_name("LEDGER", name, "PP"): (numerator, lives, "be", 1.0)
                for name, numerator, lives in LEDGER_PER_POLICY
            }
        )
        return ratios


class AnnuityFactorAssumption(TabularAssumption):
    """Guaranteed annuity factors by age at vesting and guaranteed period."""

    kind: Literal["savings_year_key"]


class DeferredAnnuityFactory(ProductFactory):
    """The deferred annuity: Valuation and Cases on the reserving and best-estimate bases."""

    code = DEFERRED
    policy_table = DEFERRED_POLICY_TABLE
    definition_class = DeferredAnnuity
    parameter_column = DEFERRED
    capabilities = DEFERRED_CAPABILITIES
    # Cases compare the reserves at the valuation date (step 0), as for the immediate annuity.
    case_impact_step = 0
    case_impact_metrics = ("CASHFLOWS_RESERVE_RESERVING", "CASHFLOWS_RESERVE_BE")
    supported_shocks = frozenset({"mortality", "lapse", "expense", "inflation", "interest"})

    def definition(self, extensions: tuple[str, ...] = ()) -> type[DeferredAnnuity]:
        if extensions:
            raise ConfigError(f"{self.code} extensions are not implemented: {extensions}")
        return self.definition_class

    def assumption_spec(self) -> AssumptionSpec:
        declared = table_bindings(self.definition_class)
        tables = {
            ANNUITANT_MORTALITY: declare_age_sex(declared, ANNUITANT_MORTALITY, ANNUITY_SEX),
            DEFERRED_SURRENDER_RATES: declare(
                declared, DEFERRED_SURRENDER_RATES, LapseAssumption, "year_channel", "probability"
            ),
            DEFERRED_SURRENDER_CHARGES: declare(
                declared,
                DEFERRED_SURRENDER_CHARGES,
                LapseAssumption,
                "year_channel",
                "probability",
            ),
            DEFERRED_COMMISSIONS: declare(
                declared, DEFERRED_COMMISSIONS, CommissionAssumption, "year_channel", "probability"
            ),
            ANNUITY_FACTORS: declare(
                declared,
                ANNUITY_FACTORS,
                AnnuityFactorAssumption,
                "savings_year_key",
                "fraction",
                columns=("Annuity Factor",),
                format_name="avk_ul_year_key_v1",
            ),
            "premium_frequency_factors": declare(
                declared,
                "premium_frequency_factors",
                ModalFactorAssumption,
                "frequency",
                "fraction",
                columns=(self.parameter_column,),
                below="error",
                above="error",
            ),
            "interest_rates": declare_interest_curves(declared),
        }
        scenarios = tuple(v for v in SCENARIOS if v.name in ("vroi", "reference_forward"))
        return AssumptionSpec(self.code, tables, scenarios, parameter_column=self.parameter_column)

    def model_point_adapter(self, tables: Mapping[str, Table]) -> ModelPointAdapter:
        return DeferredAnnuityModelPointAdapter(
            self.code, self.policy_table, tables, self.definition_class.FIELDS
        )

    def validator(self) -> DeferredAnnuityPolicyValidator:
        return DeferredAnnuityPolicyValidator(self.code)

    def output_schema(self, run_type: str) -> OutputSchema:
        """States, then cashflows and reserves, on each basis; the policy account per policy
        in deferral and in force; the seriatim file holds each policy's opening account and
        reserves at the valuation date and its income (in payment, or bought at vesting)."""
        bases = ("reserving", "be")
        ledger = (
            *((output_name("LEDGER", name, "PP"), name, None) for name, _, _ in LEDGER_PER_POLICY),
            *layered("ledger", ((name, name) for name in LEDGER_IN_FORCE), bases),
        )
        return OutputSchema(
            entries=layered("decrements", DEFERRED_STATES, bases)
            + layered("cashflows", DEFERRED_CASHFLOWS, bases)
            + ledger,
            keys=POLICY_MONTH_KEYS,
            integer_keys=frozenset({"Policy_Month"}),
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
            **{
                output_name("LEDGER", name, "PP"): (numerator, lives, "be", 1.0)
                for name, numerator, lives in LEDGER_PER_POLICY
            },
        }
