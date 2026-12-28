"""What a run needs to know about the unit-linked plan with bonus; the rest is inherited."""

from dataclasses import replace

from avk.assumptions.context import AssumptionSpec
from avk.outputs.schema import OutputSchema
from avk.products.capabilities import Capabilities
from avk.products.unit_linked.factory import UnitLinkedFactory
from avk_ext_unit_linked_bonus.formulas import UnitLinkedBonus


class UnitLinkedBonusFactory(UnitLinkedFactory):
    code = "UNIT_LINKED_BONUS"
    definition_class = UnitLinkedBonus
    capabilities = Capabilities(
        {"Valuation": ("reserving", "be", "mc"), "Cases": ("reserving", "be", "mc")},
        bases=("reserving", "be", "mc"),
        note="a product package supports valuations and cases",
    )

    def assumption_spec(self) -> AssumptionSpec:
        """The starting product's assumptions, and the bonus share a run may replace."""
        spec = super().assumption_spec()
        defaults = {**spec.parameter_defaults, "maturity_bonus_share": 0.03}
        return replace(spec, parameter_defaults=defaults)

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        added = (("CASHFLOWS_BENEFITS_NON_UNIT_MATURITY_BONUS_BE", "maturity_bonus", "be"),)
        return replace(schema, entries=schema.entries + added)
