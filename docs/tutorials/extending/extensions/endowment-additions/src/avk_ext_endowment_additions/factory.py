"""What a run needs to know about Endowment with guaranteed additions; the rest is inherited."""

from dataclasses import replace

from avk.assumptions.context import AssumptionSpec
from avk.outputs.schema import OutputSchema
from avk.products.savings.factory import NonparSavingsFactory
from avk_ext_endowment_additions.formulas import EndowmentAdditions


class EndowmentAdditionsFactory(NonparSavingsFactory):
    code = "ENDOWMENT_ADDITIONS"
    definition_class = EndowmentAdditions

    def assumption_spec(self) -> AssumptionSpec:
        """The savings assumptions, and the addition share a run may replace."""
        spec = super().assumption_spec()
        defaults = {**spec.parameter_defaults, "guaranteed_addition_share": 0.06}
        return replace(spec, parameter_defaults=defaults)

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        added = (("CASHFLOWS_ADDITIONS_IN_FORCE_BE", "additions_in_force", None),)
        return replace(schema, entries=schema.entries + added)
