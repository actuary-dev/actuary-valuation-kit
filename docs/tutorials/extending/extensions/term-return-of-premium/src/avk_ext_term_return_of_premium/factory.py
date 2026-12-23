"""What a run needs to know about Term with return of premium; everything else is inherited."""

from dataclasses import replace

from avk.extend.added_basis import AddedBasis, WithAddedBasis
from avk.outputs.schema import OutputSchema
from avk.products.capabilities import Capabilities
from avk.products.term.factory import TermFactory
from avk_ext_term_return_of_premium.formulas import TermReturnOfPremium


class TermReturnOfPremiumFactory(WithAddedBasis, TermFactory):
    code = "TERM_ROP"
    definition_class = TermReturnOfPremium
    added_basis = AddedBasis(
        "npr",
        parameters={
            "npr_interest_rate": 0.03,
            "npr_mortality_margin": 0.1,
            "npr_zillmer_rate": 0.0,
        },
        net_premium=True,
        tables={"mortality/npr_age": "mortality"},
    )
    capabilities = Capabilities(
        {"Valuation": ("reserving", "be"), "Cases": ("reserving", "be")},
        bases=("reserving", "be"),
        note="a product package supports valuations and cases",
    )

    def output_schema(self, run_type: str) -> OutputSchema:
        schema = super().output_schema(run_type)
        added = (
            ("CASHFLOWS_RETURNED_PREMIUMS_RESERVING", "returned_premiums", "reserving"),
            ("CASHFLOWS_RETURNED_PREMIUMS_BE", "returned_premiums", "be"),
        )
        return replace(schema, entries=schema.entries + added)
