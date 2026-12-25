"""What a run needs to know about Limited-pay term with surrender value; the rest is inherited."""

from dataclasses import replace

from avk.assumptions.context import AssumptionSpec
from avk.outputs.schema import OutputSchema
from avk.products.capabilities import Capabilities
from avk.products.term.factory import TermFactory
from avk_ext_limited_pay_term.formulas import LimitedPayTerm


class LimitedPayTermFactory(TermFactory):
    code = "LIMITED_PAY_TERM"
    definition_class = LimitedPayTerm
    capabilities = Capabilities(
        {"Valuation": ("reserving", "be"), "Cases": ("reserving", "be"), "IFRS17": ("be",)},
        bases=("reserving", "be"),
        note="a product package supports valuations, cases and IFRS 17",
    )

    def assumption_spec(self) -> AssumptionSpec:
        """The term assumptions, and the surrender terms a run may replace."""
        spec = super().assumption_spec()
        terms = {"surrender_value_share": 0.5, "surrender_value_first_month": 24.0}
        return replace(spec, parameter_defaults={**spec.parameter_defaults, **terms})

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        added = (("CASHFLOWS_SURRENDER_VALUE_PP", "surrender_value", None),)
        return replace(schema, entries=schema.entries + added)
