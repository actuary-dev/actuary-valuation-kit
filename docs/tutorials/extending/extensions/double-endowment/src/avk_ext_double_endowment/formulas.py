"""With-profits double endowment: the sum assured is paid on death and twice at the end of the
term, with the same bonuses in both cases."""

from avk.model.lang import if_, nxt, override, param
from avk.products.participating.formulas import Participating


class DoubleEndowment(Participating):
    """With-profits double endowment. Bonuses, surrender values and the death benefit stay as they
    are; bonuses are declared on the single sum assured."""

    CODE = "DOUBLE_ENDOWMENT"
    LABEL = "With-profits double endowment"

    survival_multiple = param("survival_sum_assured_multiple")

    def survival_addition(self, t):
        """What a survivor is paid above the sum assured, before bonuses."""
        return (self.survival_multiple - 1) * self.policy.Sum_Assured

    @override
    def maturity_benefit(self, t):
        """The multiple of the sum assured, with vested and terminal bonus."""
        return self.maturity(t) * (
            self.guaranteed_benefit(t) + self.survival_addition(t) + self.terminal_bonus(t)
        )

    @override
    def maturity_benefit_static(self, t):
        """The same benefit at the base bonus rate, for asset shares on the reserving basis."""
        return self.maturity(t) * (
            self.guaranteed_benefit_static(t)
            + self.survival_addition(t)
            + self.terminal_bonus_static(t)
        )

    @override
    def pup_maturity_payable(self, t):
        """A paid-up policy gets the multiple of its reduced sum assured, with its bonuses."""
        return if_(
            self.pup_sa_open(t) > 0,
            self.survival_multiple * self.pup_sa_open(t)
            + self.pup_rb_open(t) * (1 + self.pup_tb_rate(t)),
            0,
        )

    @override
    def guarantee_at_maturity(self, t):
        """The guaranteed part of the payment at the end of the term."""
        return if_(
            self.maturity(t),
            self.guaranteed_benefit(t) + self.survival_addition(t),
            nxt(self.guarantee_at_maturity, 0),
        )
