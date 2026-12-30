"""Bind the US contract and publish the valuation-date reserve alongside the account."""

from dataclasses import replace

from avk.assumptions.context import AssumptionSpec
from avk.assumptions.models import CommissionAssumption
from avk.outputs.schema import OutputSchema
from avk.products.authoring import ACCOUNT_SCENARIOS, AssumptionTables, layered
from avk.products.universal_life.factory import (
    PremiumPatternAssumption,
    SurrenderChargeAssumption,
    UniversalLifeFactory,
)
from avk.products.us_life.bindings import (
    BASES,
    CAPABILITIES,
    INSURED_MORTALITY,
    VALUATION_MORTALITY,
    VALUATION_RATES,
)
from avk.products.us_life.factory import ValuationRateAssumption, by_age
from avk.products.us_universal_life import bindings as b
from avk.products.us_universal_life.formulas import UsUniversalLife
from avk.products.us_universal_life.preparation import Adapter, Validator


class UsUniversalLifeFactory(UniversalLifeFactory):
    code = parameter_column = b.CODE
    policy_table = b.POLICY_TABLE
    definition_class = UsUniversalLife
    validator_class = Validator
    adapter_class = Adapter
    capabilities = replace(CAPABILITIES, modes={**CAPABILITIES.modes, "USGAAP": ("be",)})

    def assumption_spec(self) -> AssumptionSpec:
        tables = AssumptionTables(self.definition_class)
        for name in (INSURED_MORTALITY, VALUATION_MORTALITY, b.COI, b.MAXIMUM, b.GUARANTEE):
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
        tables.year_channel(b.SURRENDERS)
        tables.year_channel(b.LAPSES)
        tables.year_channel(b.CHARGES, SurrenderChargeAssumption)
        tables.year_channel(b.COMMISSIONS, CommissionAssumption)
        tables.add(
            b.PATTERNS,
            PremiumPatternAssumption,
            "universal_life_year_key",
            "fraction",
            format_name="avk_ul_year_key_v1",
        )
        tables.expenses(b.EXPENSES)
        tables.modal_factors(self.parameter_column)
        tables.curve()
        tables.ifrs17_curve()
        return AssumptionSpec(
            self.code, tables, ACCOUNT_SCENARIOS, parameter_column=self.parameter_column
        )

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        reserve = layered("cashflows", ("net_premium_reserve",), ("reserving",))
        exits = layered("decrements", ("ordinary_lapses", "guarantee_lapses"), BASES)
        keys = ("guarantee_account", "guarantee_holds", "waived_charges")
        steps = tuple((name, name.lower(), None, 0) for name in UsUniversalLife.RESERVE_FIELDS)
        return replace(
            schema,
            keys=(*schema.keys, *(("CONTRACT_" + name, name, None) for name in keys)),
            entries=(*schema.entries, *exits, *reserve),
            opening_only=frozenset({reserve[0][0]}),
            seriatim=(*schema.seriatim, *steps, ("NPR", "net_premium_reserve", None, 0)),
        )
