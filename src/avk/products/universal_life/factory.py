"""UNIVERSAL_LIFE definition-layer factory: loading specification, preparation, validation
and the labelled Valuation outputs."""

from collections.abc import Mapping
from typing import Literal

from avk.assumptions.context import AssumptionSpec, declare
from avk.assumptions.models import (
    CommissionAssumption,
    ExpenseAssumption,
    InterestCurveAssumption,
    LapseAssumption,
    ModalFactorAssumption,
    TabularAssumption,
)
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
from avk.products.registry import ProductFactory
from avk.products.term.bindings import INITIAL, RENEWAL, SEX
from avk.products.term.factory import SCENARIOS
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
from avk.runtime.errors import ConfigError

BASES = ("reserving", "be")
# The economic variables the formulas read: the return the declared rate follows (`roi`),
# the valuation rate, the reference curve (the market-consistent numeraire) and the IFRS
# reference curve the frictional cost of capital reads.
UNIVERSAL_LIFE_SCENARIOS = tuple(
    variable
    for variable in SCENARIOS
    if variable.name in ("roi", "vroi", "reference_forward", "ifrs_reference_forward")
)


class SurrenderChargeAssumption(TabularAssumption):
    """Surrender charges as a share of the account, by policy year and channel."""

    kind: Literal["year_channel"]


class PremiumPatternAssumption(TabularAssumption):
    """The share of the planned premium paid, by policy year and premium pattern."""

    kind: Literal["universal_life_year_key"]


class UniversalLifeFactory(ProductFactory):
    """Universal life: Valuation (deterministic or stochastic) and Cases on the reserving and
    best-estimate bases."""

    code = CODE
    policy_table = POLICY_TABLE
    definition_class = UniversalLife
    parameter_column = CODE
    capabilities = CAPABILITIES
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

    def definition(self, extensions: tuple[str, ...] = ()) -> type[UniversalLife]:
        if extensions:
            raise ConfigError(f"{self.code} extensions are not implemented: {extensions}")
        return self.definition_class

    def assumption_spec(self) -> AssumptionSpec:
        declared = table_bindings(self.definition_class)
        tables = {
            "mortality": declare_age_sex(declared, "mortality", SEX),
            COI_RATES: declare_age_sex(declared, COI_RATES, SEX),
            SURRENDER_RATES: declare(
                declared, SURRENDER_RATES, LapseAssumption, "year_channel", "probability"
            ),
            SURRENDER_CHARGES: declare(
                declared,
                SURRENDER_CHARGES,
                SurrenderChargeAssumption,
                "year_channel",
                "probability",
            ),
            COMMISSIONS: declare(
                declared, COMMISSIONS, CommissionAssumption, "year_channel", "probability"
            ),
            PREMIUM_PATTERNS: declare(
                declared,
                PREMIUM_PATTERNS,
                PremiumPatternAssumption,
                "universal_life_year_key",
                "fraction",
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
            "interest_rates": declare_interest_curves(declared),
            "ifrs17_interest_rates": declare(
                declared,
                "ifrs17_interest_rates",
                InterestCurveAssumption,
                "annual_curve",
                "annual_effective",
                columns=(
                    "if17_Current_ROI",
                    "if17_Locked_in_Rate",
                    "if17_Reference Forward Rates",
                ),
                below="error",
                above="error",
            ),
        }
        return AssumptionSpec(
            self.code, tables, UNIVERSAL_LIFE_SCENARIOS, parameter_column=self.parameter_column
        )

    def model_point_adapter(self, tables: Mapping[str, Table]) -> ModelPointAdapter:
        return UniversalLifeModelPointAdapter(
            self.code, self.policy_table, tables, self.definition_class.FIELDS
        )

    def validator(self) -> UniversalLifePolicyValidator:
        return UniversalLifePolicyValidator(self.code)

    def output_schema(self, run_type: str) -> OutputSchema:
        """The universal life's labelled outputs in file order.

        Decrements and cashflows on both bases (with the reserves), the policy account per
        policy in force (shared) and for the expected lives in force (both bases) with the
        interest the floor adds, the best-estimate profit chain and capital, and the present
        values. The per-policy-month file also leads each row with the contract's charges,
        rates and grace state (`contract_*`), which the aggregate file does not sum. The
        seriatim file holds each policy's opening account, reserves and present values at
        step 0 and its annualised premium at step 1.
        """
        res, be = "reserving", "BE"
        decrements = layered("decrements", EXITS, BASES)
        cashflows = tuple(
            (output_name("CASHFLOWS", name, res), name, "reserving") for name in CASHFLOWS
        )
        best_estimate = (
            *((output_name("CASHFLOWS", name, be), column, "be") for name, column in BE_LAYER),
            ("CASHFLOWS_BE_MATURITY_BENEFITS_BE", "maturity_benefits", "be"),
            ("CASHFLOWS_DISCOUNTED_NET_CF_BE", "discounted_net_cf", "be"),
            ("CASHFLOWS_GROSS_RESERVE_PP_BE", "gross_reserve_pp", "be"),
            *((output_name("MCEV", name, be), column, "be") for name, column in PRESENT_VALUES),
        )
        ledger = (
            *((output_name("LEDGER", name, "PP"), name, None) for name, _, _ in LEDGER_PER_POLICY),
            *(
                (output_name("LEDGER", name, LAYERS[basis]), name, basis)
                for basis in BASES
                for name in LEDGER_IN_FORCE
            ),
        )
        seriatim = (
            ("LEDGER_OPENING_ACCOUNT", "account_begin", None, 0),
            *(
                (output_name("MCEV", name, be), name, "be", 0)
                for name in ("pvfp", "pv_premium", "bel", "fcc")
            ),
            ("CASHFLOWS_OPENING_RESERVE_PP_RESERVING", "ceding_reserve_pp", "reserving", 0),
            ("CASHFLOWS_OPENING_RESERVE_PP_BE", "ceding_reserve_pp", "be", 0),
            ("ANNUALISED_PREMIUM", "annualised_premium", None, 1),
        )
        return OutputSchema(
            entries=decrements + cashflows + best_estimate + ledger,
            keys=(
                *POLICY_MONTH_KEYS,
                ("MODAL_FACTOR", "modal_factor", None),
                *((output_name("CONTRACT", name), name, None) for name in CONTRACT),
            ),
            integer_keys=frozenset({"Policy_Month"}),
            seriatim=seriatim,
        )

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        """The reserve ratios of every product, and the per-policy account as averages over
        the best-estimate lives in force."""
        ratios = super().aggregate_ratios(schema)
        ratios.update(
            {
                output_name("LEDGER", name, "PP"): (numerator, lives, "be", 1.0)
                for name, numerator, lives in LEDGER_PER_POLICY
            }
        )
        return ratios
