"""The factories of United States level term and whole life."""

from collections.abc import Mapping
from dataclasses import replace
from typing import Literal

import numpy as np
import numpy.typing as npt
import polars as pl

from avk.assumptions.context import AssumptionContext, AssumptionSpec
from avk.assumptions.models import CommissionAssumption, MortalityAssumption, TabularAssumption
from avk.inputs.validation import Issue
from avk.outputs.names import output_name
from avk.outputs.schema import OutputSchema
from avk.products.authoring import (
    LAYERS,
    MARKET_SCENARIOS,
    MODAL_FACTOR,
    SERIATIM_PREMIUM,
    AssumptionTables,
    DefinedProductFactory,
    layered,
    monthly_schema,
)
from avk.products.horizon import horizon_findings, maturity
from avk.products.term.validation import lapse_issues, lapse_shocks, parameter_issues
from avk.products.us_life.bindings import (
    BASES,
    CAPABILITIES,
    INSURED_MORTALITY,
    LEVEL_END_LAPSES,
    LEVEL_END_MORTALITY,
    LEVEL_TERM,
    RENEWAL_PREMIUMS,
    RISK_CLASSES,
    TERM_COMMISSIONS,
    TERM_EXPENSES,
    TERM_LAPSES,
    TERM_POLICY_TABLE,
    VALUATION_MORTALITY,
    VALUATION_RATES,
    WHOLE_LIFE,
    WHOLE_LIFE_COMMISSIONS,
    WHOLE_LIFE_EXPENSES,
    WHOLE_LIFE_LAPSES,
    WHOLE_LIFE_POLICY_TABLE,
)
from avk.products.us_life.formulas import LevelTerm, WholeLife
from avk.products.us_life.output_columns import CASHFLOWS, EXITS, RESERVE_STEPS
from avk.products.us_life.preparation import (
    LevelTermModelPointAdapter,
    WholeLifeModelPointAdapter,
)
from avk.products.us_life.validation import LevelTermPolicyValidator, WholeLifePolicyValidator


class ValuationRateAssumption(TabularAssumption):
    """Published statutory valuation rates by year of issue and guarantee duration."""

    kind: Literal["us_calendar_key"]


class LevelEndAssumption(TabularAssumption):
    """What happens in the years after a level premium period, by its length."""

    kind: Literal["us_year_key"]


def by_age(tables: AssumptionTables, name: str, units: str) -> None:
    """A table by attained age with one column for each sex and smoking status."""
    tables.add(
        name,
        MortalityAssumption,
        "age_sex",
        units,
        columns=RISK_CLASSES,
        format_name="avk_mortality_v1",
    )


# Below -1 a margin would make a probability negative.
MARGINS = {"prudent_margin_mortality": (lambda value: value >= -1, "a margin of -1 or more")}


class UsLifeFactory(DefinedProductFactory):
    """Valuation, with or without Cases, on the reserving and best-estimate bases, and the net
    premium reserve in the same projection."""

    capabilities = replace(CAPABILITIES, modes={**CAPABILITIES.modes, "USGAAP": ("be",)})
    supported_shocks = frozenset({"mortality", "lapse", "expense", "inflation", "interest"})
    # Cases compare the gross premium value at the valuation date: the prescribed reserve has
    # fixed assumptions, so it moves only with the lives.
    case_impact_step = 0
    case_impact_metrics = tuple(
        output_name("CASHFLOWS_GROSS_PREMIUM_VALUE", LAYERS[basis]) for basis in BASES
    )
    parameter_column: str
    lapses: str
    commissions: str
    expenses: str

    def tables(self) -> AssumptionTables:
        tables = AssumptionTables(self.definition_class)
        for name in (INSURED_MORTALITY, VALUATION_MORTALITY):
            by_age(tables, name, "probability")
        tables.add(
            VALUATION_RATES,
            ValuationRateAssumption,
            "us_calendar_key",
            "annual_effective",
            columns=("Valuation Rate",),
            below="error",
            above="error",
        )
        tables.year_channel(self.lapses)
        tables.year_channel(self.commissions, CommissionAssumption)
        tables.expenses(self.expenses)
        tables.modal_factors(self.parameter_column)
        tables.curve()
        return tables

    def assumption_spec(self) -> AssumptionSpec:
        scenarios = tuple(v for v in MARKET_SCENARIOS if v.name in ("roi", "vroi"))
        return AssumptionSpec(
            self.code, self.tables(), scenarios, parameter_column=self.parameter_column
        )

    def output_schema(self, run_type: str) -> OutputSchema:
        """Lives, cashflows and both reserves on each basis; the policy file adds how the net
        premium reserve at the valuation date is built."""
        return monthly_schema(
            (
                *layered("decrements", EXITS, BASES),
                *layered("cashflows", CASHFLOWS, BASES),
                ("NET_PREMIUM_RESERVE_PP", "net_premium_reserve_pp", None),
            ),
            keys=(MODAL_FACTOR,),
            seriatim=(
                *((name, column, None, 0) for name, column in RESERVE_STEPS),
                *(
                    (output_name("OPENING", "gross_reserve", LAYERS[b]), "ceding_reserve_pp", b, 0)
                    for b in BASES
                ),
                SERIATIM_PREMIUM,
            ),
        )

    def aggregate_ratios(self, schema: OutputSchema) -> dict[str, tuple[str, str, str, float]]:
        """Total reserves per policy still in force."""
        return super().aggregate_ratios(schema) | {
            "NET_PREMIUM_RESERVE_PP": ("net_premium_reserve", "lives_end", "be", 1.0)
        }

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        issues = parameter_issues(self.code, contexts, MARGINS)
        shocks = lapse_shocks(parameters, months)
        for basis, context in contexts.items():
            issues += lapse_issues(
                self.code,
                self.definition_class,
                basis,
                context,
                points,
                shocks,
                months,
                lapse_table=self.lapses,
            )
        return issues

    def runoff_issues(self, points: pl.DataFrame, months: int) -> list[Issue]:
        """The net premium reserve reads the benefits of every later year, so a projection that
        ends before the cover does is refused."""
        return horizon_findings(self.code, points, maturity(points), months, required=True)


class LevelTermFactory(UsLifeFactory):
    code = parameter_column = LEVEL_TERM
    policy_table = TERM_POLICY_TABLE
    definition_class = LevelTerm
    adapter_class = LevelTermModelPointAdapter
    validator_class = LevelTermPolicyValidator
    lapses, commissions, expenses = TERM_LAPSES, TERM_COMMISSIONS, TERM_EXPENSES

    def tables(self) -> AssumptionTables:
        tables = super().tables()
        by_age(tables, RENEWAL_PREMIUMS, "amount")
        for name, column, units in (
            (LEVEL_END_LAPSES, "Extra Lapse Rate", "probability"),
            (LEVEL_END_MORTALITY, "Mortality Factor", "fraction"),
        ):
            tables.add(
                name,
                LevelEndAssumption,
                "us_year_key",
                units,
                columns=(column,),
                format_name="avk_ul_year_key_v1",
            )
        return tables

    def decrement_issues(
        self,
        contexts: Mapping[str, AssumptionContext],
        points: pl.DataFrame,
        parameters: Mapping[str, float | npt.NDArray[np.float64]],
        months: int,
    ) -> list[Issue]:
        issues = super().decrement_issues(contexts, points, parameters, months)
        factors = next(iter(contexts.values())).tables[LEVEL_END_MORTALITY].table.values
        if (factors < 0).any():
            issues.append(
                Issue(
                    "error",
                    f"{LEVEL_END_MORTALITY}: a mortality factor is {factors.min():.6g}, but must "
                    "be 0 or more",
                    "basis.invalid_factor",
                )
            )
        return issues


class WholeLifeFactory(UsLifeFactory):
    code = parameter_column = WHOLE_LIFE
    policy_table = WHOLE_LIFE_POLICY_TABLE
    definition_class = WholeLife
    adapter_class = WholeLifeModelPointAdapter
    validator_class = WholeLifePolicyValidator
    lapses, commissions, expenses = (
        WHOLE_LIFE_LAPSES,
        WHOLE_LIFE_COMMISSIONS,
        WHOLE_LIFE_EXPENSES,
    )
