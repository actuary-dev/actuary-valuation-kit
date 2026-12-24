"""Unit-linked plan with maturity bonus: a share of the fund is added when a policy reaches the end
of its term, paid by the company and not from the units."""

from avk.model.lang import Component, override, param
from avk.products.unit_linked.formulas import UnitLinked


class MaturityBonus(Component):
    """The bonus on the units paid at the end of the term, paid-up policies included."""

    REQUIRES = ("maturity_unit_A", "maturity_unit_R")
    bonus_share = param("maturity_bonus_share")

    def maturity_bonus(self, t):
        """The share of the fund value of every policy that reaches the end of its term."""
        return self.bonus_share * (self.maturity_unit_A(t) + self.maturity_unit_R(t))


class UnitLinkedBonus(MaturityBonus, UnitLinked):
    """Unit-linked plan with maturity bonus. Charges and unit values stay as they are."""

    CODE = "UNIT_LINKED_BONUS"
    LABEL = "Unit-linked plan with maturity bonus"

    @override
    def non_unit_benefit_outgo(self, t):
        """The usual benefits the company pays above the units, and the bonus."""
        return (
            self.death_non_unit_A(t)
            + self.death_non_unit_R(t)
            + self.return_of_charges(t)
            + self.maturity_guarantee_A(t)
            + self.maturity_guarantee_R(t)
            + self.addition_outgo(t)
            + self.dpf_guarantee_cost(t)
            + self.highest_nav_cost(t)
            + self.maturity_guarantee_F(t)
            + self.pfb_premium_outgo(t)
            + self.maturity_bonus(t)
        )
