"""What a run needs to know about Term with critical illness cover; the rest is inherited."""

from dataclasses import replace

from avk.assumptions.context import AssumptionSpec
from avk.assumptions.models import MorbidityAssumption
from avk.outputs.schema import OutputSchema
from avk.products.authoring import AssumptionTables
from avk.products.capabilities import Capabilities
from avk.products.term.factory import TermFactory
from avk_ext_critical_illness_term.formulas import CriticalIllnessTerm


class CriticalIllnessTermFactory(TermFactory):
    code = "CRITICAL_ILLNESS_TERM"
    definition_class = CriticalIllnessTerm
    capabilities = Capabilities(
        {"Valuation": ("reserving", "be"), "Cases": ("reserving", "be"), "IFRS17": ("be",)},
        bases=("reserving", "be"),
        note="a product package supports valuations, cases and IFRS 17",
    )

    def assumption_spec(self) -> AssumptionSpec:
        """The term assumptions and the yearly rates of a first covered illness."""
        spec = super().assumption_spec()
        added = AssumptionTables(self.definition_class)
        added.add(
            "morbidity",
            MorbidityAssumption,
            "age_sex",
            "probability",
            columns=("Critical illness - Male", "Critical illness - Female"),
            format_name="avk_morbidity_v1",
        )
        return replace(spec, tables={**spec.tables, **added})

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        added = (
            ("DECREMENTS_ILLNESS_CLAIMS_BE", "illness_claims", "be"),
            ("CASHFLOWS_ILLNESS_BENEFITS_BE", "illness_benefits", "be"),
        )
        return replace(schema, entries=schema.entries + added)
