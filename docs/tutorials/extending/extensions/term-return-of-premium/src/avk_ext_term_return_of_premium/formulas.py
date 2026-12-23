"""Term with return of premium: Term assurance that pays the premiums back at the end."""

from avk.model.lang import Component, override
from avk.products.term.formulas import Term
from avk_ext_term_return_of_premium.npr_basis import NprBasis


class ReturnOfPremium(Component):
    """Every annual premium of the contract is paid back to a policy that reaches the end of
    its term, without interest and without the loading for paying in instalments."""

    REQUIRES = ("maturities",)

    def returned_premiums(self, t):
        """The annual premiums of the whole payment term, for each policy that matures."""
        return (
            self.policy.Premium_Amount
            * self.policy.Premium_Payment_Term
            * self.maturities(t)
            * (t > 0)
        )


class TermReturnOfPremium(ReturnOfPremium, NprBasis, Term):
    """Term with return of premium."""

    CODE = "TERM_ROP"
    LABEL = "Term with return of premium"

    @override
    def benefit_outgo(self, t):
        """Death benefits, surrender benefits and the premiums paid back."""
        return self.death_benefits(t) + self.surrender_benefits(t) + self.returned_premiums(t)
