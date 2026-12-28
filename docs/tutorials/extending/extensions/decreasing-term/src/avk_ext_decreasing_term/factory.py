"""What a run needs to know about Decreasing term; everything else is inherited."""

from dataclasses import replace

from avk.outputs.schema import OutputSchema
from avk.products.capabilities import Capabilities
from avk.products.term.factory import TermFactory
from avk_ext_decreasing_term.formulas import DecreasingTerm


class DecreasingTermFactory(TermFactory):
    code = "DECREASING_TERM"
    definition_class = DecreasingTerm
    capabilities = Capabilities(
        {"Valuation": ("reserving", "be"), "Cases": ("reserving", "be"), "IFRS17": ("be",)},
        bases=("reserving", "be"),
        note="a product package supports valuations, cases and IFRS 17",
    )

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        added = (("CASHFLOWS_COVER_IN_FORCE_BE", "cover_in_force", None),)
        return replace(schema, entries=schema.entries + added)
