"""Decreasing term: Term assurance whose sum assured falls at each policy anniversary."""

from avk.model.lang import Component, at_basis, override
from avk.products.term.formulas import Term


class DecreasingCover(Component):
    """The sum assured falls by the same amount at every anniversary and is used up at the end
    of the term."""

    REQUIRES = ("policy_year", "lives_begin")

    def cover(self, t):
        """The amount payable on a death in the month: the original sum assured times the years
        of the term still to run, this one included, over the whole term."""
        return self.policy.Sum_Assured * max(
            1 - (max(self.policy_year(t), 1) - 1) / self.policy.Policy_Term, 0.0
        )

    def cover_in_force(self, t):
        """The cover of the lives at the start of the month."""
        return self.cover(t) * at_basis("be", self.lives_begin)(t) * (t > 0)


class DecreasingTerm(DecreasingCover, Term):
    """Decreasing term. The initial expense stays a share of the original sum assured."""

    CODE = "DECREASING_TERM"
    LABEL = "Decreasing term"

    @override
    def sum_assured(self, t):
        """The month's cover, which reinsurance and solvency capital read."""
        return self.cover(t)

    @override
    def death_benefits(self, t):
        """The month's cover on each death."""
        return self.cover(t) * self.deaths(t) * (t > 0)

    @override
    def claim_expenses(self, t):
        """The cost of settling each death claim, a percentage of the month's cover."""
        return (
            self.cover(t)
            * ((self.policy.claim_expense_percent * self.expense_mult[t]) / 100)
            * self.deaths(t)
            * (t > 0)
        )

    @override
    def coverage_units(self, t):
        """The month's cover on surviving best-estimate lives; no service at month zero."""
        return self.cover(t) * at_basis("be", self.lives_end)(t) * (t > 0)
