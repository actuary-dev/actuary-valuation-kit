"""What a run needs to know about the with-profits double endowment; the rest is inherited."""

from dataclasses import replace

from avk.assumptions.context import AssumptionSpec
from avk.products.capabilities import Capabilities
from avk.products.participating.factory import ParticipatingFactory
from avk_ext_double_endowment.formulas import DoubleEndowment


class DoubleEndowmentFactory(ParticipatingFactory):
    code = "DOUBLE_ENDOWMENT"
    definition_class = DoubleEndowment
    capabilities = Capabilities(
        {"Valuation": ("reserving", "be", "mc"), "Cases": ("reserving", "be", "mc")},
        bases=("reserving", "be", "mc"),
        note="a product package supports valuations and cases",
    )

    def assumption_spec(self) -> AssumptionSpec:
        """The starting product's assumptions, and the multiple a run may replace."""
        spec = super().assumption_spec()
        defaults = {**spec.parameter_defaults, "survival_sum_assured_multiple": 2.0}
        return replace(spec, parameter_defaults=defaults)
