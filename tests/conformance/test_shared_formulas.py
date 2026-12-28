"""Shared formulas belong to the product's own components, which outside models name."""

import pytest

from avk.model.kernel import emit_product
from avk.model.lang import Component, override
from avk.products.common.case_shocks import CaseShocks
from avk.products.common.premiums import Instalments
from avk.products.common.sharing import shares
from avk.products.credit_life.formulas import CreditLife
from avk.products.rider.formulas import AccidentalDeath
from avk.products.savings.formulas import NonparSavings, SavingsDecrementRates
from avk.products.term.formulas import Term, TermCashflows, TermDecrementRates
from avk.products.universal_life.formulas import UniversalLife


@pytest.mark.parametrize(
    ("product", "column", "owner"),
    [
        (Term, "commissions", "TermCashflows"),
        (Term, "premium_due", "TermCashflows"),
        (Term, "policy_month", "TermDecrementRates"),
        (AccidentalDeath, "lapse_rate", "RiderRates"),
        (CreditLife, "acquisition_cost", "CreditLifeCashflows"),
        (NonparSavings, "be_reserves", "NonparSavings"),
        (NonparSavings, "surrender_rate", "SavingsDecrementRates"),
        (UniversalLife, "premium_due", "FlexiblePremiumAccount"),
    ],
)
def test_the_products_component_owns_a_shared_column(product, column, owner):
    quantities = emit_product(product, bases=("reserving", "be")).ir.quantities
    assert {q.owner for q in quantities if q.name == column} == {owner}


def test_a_shared_formula_is_an_attribute_of_the_component():
    assert {"commissions", "premium_due", "modal_factors"} <= vars(TermCashflows).keys()
    assert "lapse_rate" in vars(TermDecrementRates)
    assert "surrenders" in vars(SavingsDecrementRates)
    assert TermCashflows.__bases__ == (CaseShocks,)


def test_replacing_a_shared_formula_needs_override():
    with pytest.raises(TypeError, match="premium_due replaces a shared formula"):

        @shares(Instalments)
        class Silent(Component):
            def premium_due(self, t):
                """Every month."""
                return 1

    @shares(Instalments)
    class Stated(Component):
        @override
        def premium_due(self, t):
            """Every month."""
            return 1

    assert vars(Stated)["premium_due"].__doc__ == "Every month."
