"""An invented extension of Term: a loyalty credit is paid with the commission.

One formula is replaced, one is added, and one product parameter is added.
"""

from avk.model.lang import override, param
from avk.products.term.factory import TermFactory
from avk.products.term.formulas import Term


class LoyaltyTerm(Term):
    loyalty_share = param("Loyalty Share")

    def loyalty_credit(self, t):
        """A share of the premiums collected, credited to the policyholder."""
        return self.premiums(t) * self.loyalty_share

    @override
    def commissions(self, t):
        """Commission on the premiums collected, and the loyalty credit."""
        return self.premiums(t) * self.commission_rate(t) + self.loyalty_credit(t)


class LoyaltyTermFactory(TermFactory):
    code = "LOYALTY_TERM"
    definition_class = LoyaltyTerm
