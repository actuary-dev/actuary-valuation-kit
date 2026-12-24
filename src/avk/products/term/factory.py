"""Term definition-layer factory: loading specification, preparation, validation."""

from collections.abc import Mapping
from copy import copy
from typing import cast

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext, AssumptionSpec, ScenarioVariable
from avk.assumptions.models import (
    CommissionAssumption,
    ReinsuranceAssumption,
)
from avk.inputs.validation import Issue
from avk.outputs.schema import OutputSchema
from avk.products.authoring import (
    MODAL_FACTOR,
    SERIATIM_PREMIUM,
    SERIATIM_RESERVES,
    SERIATIM_VALUES,
    AssumptionTables,
    DefinedProductFactory,
    layered,
    monthly_schema,
)
from avk.products.common.ifrs17 import IfrsMeasurement
from avk.products.shock_scope import ShockChannel
from avk.products.term.bindings import SEX
from avk.products.term.formulas import IfrsTerm, Term
from avk.products.term.output_columns import (
    BE_LAYER,
    CASHFLOWS,
    EXITS,
    PRESENT_VALUES,
)
from avk.products.term.preparation import TermModelPointAdapter
from avk.products.term.validation import TermPolicyValidator, decrement_domain, runoff

SCENARIOS = (
    ScenarioVariable("roi", "interest_rates", "ROI", "lag", months=1),
    ScenarioVariable("vroi", "interest_rates", "VROI", "lag", months=1),
    ScenarioVariable(
        "reference_forward", "interest_rates", "Reference Forward Rates", "lag", months=1
    ),
    ScenarioVariable(
        "ifrs_current",
        "ifrs17_interest_rates",
        "if17_Current_ROI",
        "fiscal_lag",
        months=13,
        fiscal_start_month="fiscal_start_month",
    ),
    ScenarioVariable(
        "ifrs_locked_in",
        "ifrs17_interest_rates",
        "if17_Locked_in_Rate",
        "fiscal_lead",
        fiscal_start_month="fiscal_start_month",
    ),
    # Unshifted: policy start offsets are applied by the later kernel.
    ScenarioVariable(
        "ifrs_reference_forward", "ifrs17_interest_rates", "if17_Reference Forward Rates", "lag"
    ),
)


class TermFactory(DefinedProductFactory):
    shock_channels = {
        "mortality": (
            ShockChannel(
                "direct",
                "mortality_rate",
                "sum_assured",
                "lives_begin",
                ("deaths", "death_benefits"),
            ),
            ShockChannel(
                "ceded",
                "reins_mortality_rate",
                "reins_sum_assured",
                "lives_begin",
                ("reins_premiums",),
            ),
        ),
        # Lapse exposure is sum assured per policy.
        "lapse": (ShockChannel("direct", "lapse_rate", "sum_assured", "lives_begin", ("lapses",)),),
    }

    code = "TERM"
    policy_table = "policies_term"
    definition_class = Term
    adapter_class = TermModelPointAdapter
    validator_class = TermPolicyValidator
    parameter_column = "TERM"

    def assumption_spec(self) -> AssumptionSpec:
        tables = AssumptionTables(self.definition_class)
        for name in ("mortality", "reinsurance_mortality"):
            tables.age_sex(name, SEX)
        tables.year_channel("lapse_rates_term")
        tables.year_channel("commissions_term", CommissionAssumption)
        for name in ("mortality_loadings_term", "reinsurance_mortality_loadings_term"):
            tables.add(
                name,
                ReinsuranceAssumption,
                "smoker_sa_bands",
                "mixed",
                columns=("Band_Lower Limit", "Band_Upper Limit", "Is_Smoker", "Value"),
                below="error",
                above="clamp",
            )
        tables.expenses("expenses_term", "ifrs17_initial_expenses_term")
        tables.ifrs17_renewal("ifrs17_renewal_expenses_term")
        tables.curve()
        tables.ifrs17_curve()
        tables.modal_factors(self.parameter_column)
        return AssumptionSpec(self.code, tables, SCENARIOS, parameter_column=self.parameter_column)

    def output_schema(self, run_type: str) -> OutputSchema:
        """Term output columns in file order.

        The reserving layer (decrements, gross cashflows, reinsurance, net reserve), the BE
        decrements, the BE layer (cashflows, profit chain, solvency capital), the BE
        reinsurance and the present values, the IFRS BEL group (`MCEV_IFRS_*`) last. The
        seriatim file holds four present
        values and both reserves at step 0 and the annualised premium at step 1.
        """
        reserving, be = ("reserving",), ("be",)
        return monthly_schema(
            (
                *layered("decrements", EXITS, reserving),
                *layered("cashflows", CASHFLOWS, reserving),
                *layered("decrements", EXITS, be),
                *layered("cashflows", BE_LAYER, be),
                *layered("cashflows", CASHFLOWS[11:15], be),
                *layered("mcev", PRESENT_VALUES, be),
            ),
            keys=(MODAL_FACTOR,),
            seriatim=(*SERIATIM_VALUES, *SERIATIM_RESERVES, SERIATIM_PREMIUM),
        )

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        return decrement_domain(
            self.code, self.definition_class, contexts, points, parameters, months
        )

    def runoff_issues(self, points: pl.DataFrame, months: int) -> list[Issue]:
        return runoff(self.code, points, months)


class IfrsTermFactory(TermFactory):
    definition_class = IfrsTerm


def measured(factory: TermFactory) -> TermFactory:
    """A product made from term with the same IFRS17 measurement ports over its own formulas."""
    own = factory.definition_class
    made = copy(factory)
    made.definition_class = cast(
        type[Term], type(f"Ifrs{own.__name__}", (IfrsMeasurement, own), {"__doc__": own.__doc__})
    )
    return made
