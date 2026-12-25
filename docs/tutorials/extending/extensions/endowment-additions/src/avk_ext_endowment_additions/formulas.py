"""Endowment with guaranteed additions, made from the savings endowment."""

from avk.model.lang import Component, at_basis, override, param
from avk.products.savings.formulas import NonparSavings


class PremiumAdditions(Component):
    """A share of a year's premium is added at the end of each year in which premiums are paid.
    What was added stays until the policy ends."""

    REQUIRES = ("policy_year", "lives_begin")
    addition_share = param("guaranteed_addition_share")

    def additions_pp(self, t):
        """The additions of the completed policy years, at most one for each year of premiums."""
        return (
            self.addition_share
            * self.policy.Premium_Amount
            * min(max(self.policy_year(t), 1) - 1, self.policy.Premium_Payment_Term)
        )

    def additions_in_force(self, t):
        """The additions of the lives at the start of the month."""
        return self.additions_pp(t) * at_basis("be", self.lives_begin)(t) * (t > 0)


class EndowmentAdditions(PremiumAdditions, NonparSavings):
    """Endowment with guaranteed additions. A surrender does not receive the additions."""

    CODE = "ENDOWMENT_ADDITIONS"
    LABEL = "Endowment with guaranteed additions"

    @override
    def death_benefit_pp(self, t):
        """The death sum assured and additions, at least the declared multiple of the premiums
        paid and at least the surrender value."""
        return max(
            self.policy.Death_Sum_Assured + self.additions_pp(t),
            self.death_premium_multiple * self.account_end(t),
            self.surrender_value_pp(t),
        )

    @override
    def maturity_benefit_pp(self, t):
        """The maturity sum assured and an addition for every year of premiums."""
        return (
            self.policy.Maturity_Sum_Assured
            + self.addition_share * self.policy.Premium_Amount * self.policy.Premium_Payment_Term
        )
