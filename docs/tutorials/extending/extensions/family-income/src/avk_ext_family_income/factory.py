"""What a run needs to know about Family income plan; the rest is inherited."""

from dataclasses import replace

from avk.assumptions.context import AssumptionSpec
from avk.outputs.schema import OutputSchema
from avk.products.capabilities import Capabilities
from avk.products.term.factory import TermFactory
from avk_ext_family_income.formulas import FamilyIncome


class FamilyIncomeFactory(TermFactory):
    code = "FAMILY_INCOME"
    definition_class = FamilyIncome
    capabilities = Capabilities(
        {
            "Valuation": ("reserving", "be"),
            "Cases": ("reserving", "be"),
            "StressCapital": ("be",),
            "IFRS17": ("be",),
            "IFRS17 roll-forward": ("be",),
        },
        bases=("reserving", "be"),
        note="a package runs valuations, cases, stress capital, IFRS 17 and its roll-forward",
    )

    def assumption_spec(self) -> AssumptionSpec:
        """The term assumptions, and the share of the sum assured paid each month."""
        spec = super().assumption_spec()
        defaults = {**spec.parameter_defaults, "family_income_rate": 0.01}
        return replace(spec, parameter_defaults=defaults)

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        added = (
            ("CASHFLOWS_FAMILY_INCOME_PAID_BE", "income_paid", "be"),
            ("CASHFLOWS_INCOME_VALUE_PP_RESERVING", "income_value_pp", "reserving"),
            ("CASHFLOWS_INCOME_VALUE_PP_BE", "income_value_pp", "be"),
        )
        return replace(schema, entries=schema.entries + added)
