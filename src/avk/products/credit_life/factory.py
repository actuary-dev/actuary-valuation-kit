"""Stateless CREDIT_LIFE factory, preparation and the Valuation output schema."""

from collections.abc import Mapping

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext, AssumptionSpec
from avk.assumptions.models import (
    CommissionAssumption,
    MortalityAssumption,
)
from avk.inputs.policies import ModelPointAdapter
from avk.inputs.validation import Issue
from avk.model.data import Table
from avk.outputs.schema import OutputSchema
from avk.products.authoring import (
    MODAL_FACTOR,
    SERIATIM_RESERVES,
    SERIATIM_VALUES,
    AssumptionTables,
    DefinedProductFactory,
    declare_age_sex,
    layered,
    monthly_schema,
)
from avk.products.credit_life.formulas import CreditLife, IfrsCreditLife
from avk.products.credit_life.output_columns import CASHFLOWS, EXITS
from avk.products.credit_life.preparation import (
    CreditLifeModelPointAdapter,
    CreditLifePolicyValidator,
)
from avk.products.shock_scope import ShockChannel
from avk.products.term.bindings import SEX
from avk.products.term.factory import SCENARIOS
from avk.products.term.output_columns import BE_LAYER, PRESENT_VALUES
from avk.products.term.validation import (
    CEDED_SHARE,
    ceded_share,
    lapse_issues,
    lapse_shocks,
    parameter_issues,
)

REINSURANCE = ("reins_sum_assured", "reins_premiums", "reins_recoveries")


class CreditLifeFactory(DefinedProductFactory):
    shock_channels = {
        "mortality": (
            ShockChannel(
                "direct",
                "mortality_rate",
                "sum_assured",
                "lives_begin",
                ("deaths", "death_benefits"),
                ("Mortality_Flag", 0.0),
            ),
            ShockChannel(
                "ceded", "reins_rate", "reins_sum_assured", "lives_begin", ("reins_premiums",)
            ),
        ),
        # Lapse exposure is sum assured per policy.
        "lapse": (
            ShockChannel("direct", "monthly_lapse", "sum_assured", "lives_begin", ("lapses",)),
        ),
    }

    code, policy_table = "CREDIT_LIFE", "policies_credit_life"
    parameter_column = "CREDIT_LIFE"
    definition_class = CreditLife
    measurement = False

    def assumption_spec(self) -> AssumptionSpec:
        tables = AssumptionTables(self.definition_class)
        ceded, loadings = "reinsurance_mortality_credit_life", "mortality_loadings_credit_life"
        tables["mortality"] = declare_age_sex(tables.declared, "mortality", SEX)
        tables[ceded] = declare_age_sex(tables.declared, ceded, SEX, units="fraction")
        for basis, prefix in (("reserving", "RE"), ("be", "BE")):
            tables.add(
                f"{loadings}/{basis}",
                MortalityAssumption,
                "age_sex",
                "fraction",
                columns=tuple(f"{prefix}_{key}" for key in ("M_NS", "M_S", "F_NS", "F_S")),
                logical_name=loadings,
                format_name="avk_mortality_v1",
            )
        tables.year_channel("lapse_rates_credit_life")
        tables.year_channel("commissions_credit_life", CommissionAssumption)
        tables.expenses("expenses_credit_life")
        tables.curve()
        tables.ifrs17_renewal("ifrs17_renewal_expenses_credit_life")
        tables.ifrs17_curve()
        return AssumptionSpec(
            self.code,
            tables,
            SCENARIOS if self.measurement else SCENARIOS[:3] + SCENARIOS[4:],
            parameter_column=self.parameter_column,
        )

    def model_point_adapter(self, tables: Mapping[str, Table]) -> ModelPointAdapter:
        return CreditLifeModelPointAdapter(self.code, tables, self.definition_class.FIELDS)

    def validator(self) -> CreditLifePolicyValidator:
        return CreditLifePolicyValidator(self.code)

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        """Lapse: clip((rate + add) x mult, max(0, rate - maximum decrease), 1) x (1 + MAD)
        has no cap after the margin and is read in every projected month, before issue and
        after the loan ends included. A rate above 1 has no monthly equivalent, and an
        undefined rate would count as no lapse at all. The formula caps mortality, and the
        flat rates are checked with the parameters."""
        shocks = lapse_shocks(parameters, months)
        issues = parameter_issues(
            self.code, contexts, {CEDED_SHARE: (ceded_share, "a share between 0 and 1")}
        )
        return issues + [
            issue
            for basis, context in contexts.items()
            for issue in lapse_issues(
                self.code,
                self.definition_class,
                basis,
                context,
                points,
                shocks,
                months,
                first_lapse=None,
                every_step=True,
                lapse_table="lapse_rates_credit_life",
            )
        ]

    def output_schema(self, run_type: str) -> OutputSchema:
        reserving, be = ("reserving",), ("be",)
        return monthly_schema(
            (
                *layered("decrements", EXITS, ("reserving", "be")),
                *layered("cashflows", CASHFLOWS, reserving),
                *layered("cashflows", REINSURANCE, be),
                *layered("cashflows", BE_LAYER, be),
                *layered("mcev", PRESENT_VALUES, be),
            ),
            keys=(MODAL_FACTOR,),
            seriatim=(
                *SERIATIM_VALUES,
                *SERIATIM_RESERVES,
                ("ANNUALISED_PREMIUM", "premiums", "be", 1),
            ),
        )


class IfrsCreditLifeFactory(CreditLifeFactory):
    measurement = True
    definition_class = IfrsCreditLife
