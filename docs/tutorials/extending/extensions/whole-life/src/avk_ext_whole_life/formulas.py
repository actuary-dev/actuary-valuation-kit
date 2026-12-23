"""Whole life with guaranteed additions, made from the savings endowment."""

from avk.model.lang import Component, at_basis, override, param
from avk.products.savings.formulas import NonparSavings


class GuaranteedAdditions(Component):
    """A share of the sum assured is added at the end of every policy year."""

    REQUIRES = ("policy_year", "lives_begin")
    addition_rate = param("guaranteed_addition_rate")

    def additions_pp(self, t):
        """The additions a death in the month receives: one for each completed policy year."""
        return (
            self.addition_rate * self.policy.Death_Sum_Assured * (max(self.policy_year(t), 1) - 1)
        )

    def additions_in_force(self, t):
        """The additions of the lives at the start of the month."""
        return self.additions_pp(t) * at_basis("be", self.lives_begin)(t) * (t > 0)


class WholeLife(GuaranteedAdditions, NonparSavings):
    """Cover for life. The policy term runs to age 100, when a survivor is paid the sum
    assured and all additions."""

    CODE = "WHOLE_LIFE"
    LABEL = "Whole life with guaranteed additions"

    @override
    def death_benefit_pp(self, t):
        """The sum assured and additions, at least the declared multiple of the premiums paid
        and at least the surrender value."""
        return max(
            self.policy.Death_Sum_Assured + self.additions_pp(t),
            self.death_premium_multiple * self.account_end(t),
            self.surrender_value_pp(t),
        )

    @override
    def maturity_benefit_pp(self, t):
        """The sum assured and an addition for every year of the term."""
        return self.policy.Maturity_Sum_Assured * (1 + self.addition_rate * self.policy.Policy_Term)
