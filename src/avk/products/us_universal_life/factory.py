"""Bind the US contract and publish the valuation-date reserve alongside the account."""

from dataclasses import replace

import numpy as np

from avk.assumptions.context import AssumptionSpec
from avk.assumptions.models import CommissionAssumption, TabularAssumption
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
    RISK_CLASSES,
    VALUATION_MORTALITY,
    VALUATION_RATES,
)
from avk.products.us_life.factory import ValuationRateAssumption, by_age
from avk.products.us_universal_life import bindings as b
from avk.products.us_universal_life.formulas import TaxBenefit, UsUniversalLife
from avk.products.us_universal_life.preparation import Adapter, Validator
from avk.runtime.errors import ConfigError


class UsUniversalLifeFactory(UniversalLifeFactory):
    code = parameter_column = b.CODE
    policy_table = b.POLICY_TABLE
    definition_class = UsUniversalLife
    validator_class = Validator
    adapter_class = Adapter
    capabilities = CAPABILITIES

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


class TaxBenefitFactory(UsUniversalLifeFactory):
    """Bind a derived table by attained age and risk class only for section 7702."""

    definition_class = TaxBenefit

    def __init__(self, interest: float | None, mortality: str | None):
        self.interest = interest
        self.mortality = mortality or VALUATION_MORTALITY

    def assumption_spec(self) -> AssumptionSpec:
        spec = super().assumption_spec()
        binding = replace(
            spec.tables[VALUATION_MORTALITY], logical_name=self.mortality, transform=self.factors
        )
        return replace(spec, tables={**spec.tables, b.FACTORS: binding})

    def factors(self, source: TabularAssumption) -> TabularAssumption:
        """Corridor percentages or reciprocal net single premiums by age."""
        table = source.table
        if (
            len(table.axes) != 2
            or table.axes[0].name != "age"
            or table.axes[0].kind != "int"
            or table.axes[0].start is None
            or table.axes[1].name != "sex"
            or table.axes[1].kind != "keymap"
            or table.axes[1].keys != tuple(range(len(RISK_CLASSES)))
        ):
            raise ConfigError(
                "US_7702 Mortality_Table needs attained ages and all four risk classes. "
                "Use the avk_mortality_v1 format"
            )
        ages, classes = table.axes
        start = ages.start
        assert start is not None
        if self.interest is None:
            points = (40, 45, 50, 55, 60, 65, 70, 75, 90, 95)
            percent = (250, 215, 185, 150, 130, 120, 115, 105, 105, 100)
            values = np.interp(np.arange(96), points, percent) / 100
            factors = np.repeat(values[:, None], classes.size, axis=1)
            start = 0
        else:
            if start + ages.size < 95:
                raise ConfigError(
                    f"US_7702 Mortality_Table ends at age {start + ages.size - 1}. Give rates "
                    "up to age 94 or later. Section 7702(e)(1) sets maturity at ages 95 to 100"
                )
            years = max(0, min(ages.size, 100 - start))
            premiums = np.ones((years + 1, classes.size))
            with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
                for k in range(years - 1, -1, -1):
                    q = table.values[k]
                    premiums[k] = (q + (1 - q) * premiums[k + 1]) / (1 + self.interest)
                factors = 1 / premiums
            if not np.isfinite(factors).all() or (factors <= 0).any():
                raise ConfigError("Check US_7702 Interest_Rate. The single premium is out of range")
        axes = (replace(ages, start=start, size=len(factors)), classes)
        result = replace(table, name=b.FACTORS, axes=axes, values=factors)
        return source.model_copy(update={"table": result, "units": "mixed"})

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        flag = "TAX_BENEFIT_RAISED"
        return replace(
            schema,
            keys=(*schema.keys, ("TAX_FACTOR", "tax_factor", None), (flag, "tax_raised", "be")),
            seriatim=(*schema.seriatim, (flag, "tax_ever_raised", "be", 0)),
        )
