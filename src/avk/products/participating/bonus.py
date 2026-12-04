"""Reversionary, interim and terminal bonuses and guaranteed contract benefits."""

from avk.model.lang import Component, if_, int_axis, keymap, on, prev, table


class Bonus(Component):
    """Vesting and benefits per policy on each basis."""

    REQUIRES = (
        "bonus_vests",
        "completed_years",
        "in_projection",
        "maturity",
        "paid_up_status",
        "policy_month",
        "premiums_paid",
    )

    terminal_in_force = table(
        "par_bonus_scales/terminal_in_force",
        axes=(
            int_axis("completed_years", below="clamp", above="clamp"),
            keymap("Variant_Id", unknown="error", above="error"),
        ),
    )

    def rb_rate_basis(self, t):
        """Annual rate chosen for the best-estimate basis."""
        return if_(
            self.policy.B_bonus_mode == 1, self.policy.B_rate_be_derived, self.policy.B_rate_be
        )

    @on("reserving", overrides="rb_rate_basis")
    def rb_rate_basis_reserving(self, t):
        """Annual rate projected for valuation."""
        return self.policy.B_rate_reserving

    @on("mc", overrides="rb_rate_basis")
    def rb_rate_basis_mc(self, t):
        """Annual rate projected on the market-consistent basis."""
        return self.policy.B_rate_mc

    def rb_rate(self, t):
        """Annual bonus rate applicable within the projected premium-paying contract."""
        return if_(
            t > 0 and self.in_projection(t) and self.paid_up_status(t) == 0,
            self.rb_rate_basis(t),
            0,
        )

    def rb_open(self, t):
        """Vested bonus brought forward into the month."""
        return prev(self.rb_vested, self.policy.Vested_Bonus)

    def rb_vesting(self, t):
        """Compound bonus declared at this policy anniversary."""
        return self.bonus_vests(t) * self.rb_rate(t) * (self.policy.Sum_Assured + self.rb_open(t))

    def rb_vested(self, t):
        """Vested bonus after any declaration in the current month."""
        return self.rb_open(t) + self.rb_vesting(t)

    def interim_bonus(self, t):
        """Pro-rated unvested bonus payable on death when the variant provides it."""
        return (
            self.rb_rate(t)
            * (self.policy.Sum_Assured + self.rb_open(t))
            * (max(self.policy_month(t) - 1, 0) % 12)
            / 12
            * self.policy.V_interim_bonus_on
        )

    def tb_rate(self, t):
        """Terminal bonus rate on vested amounts for an active contract."""
        return if_(
            self.completed_years(t) < self.policy.V_terminal_bonus_first_year,
            0,
            self.terminal_in_force[self.completed_years(t), self.policy.Variant_Id],
        )

    def terminal_bonus(self, t):
        """Terminal bonus on the end-of-month vested bonus."""
        return self.tb_rate(t) * self.rb_vested(t)

    def sa_on_death(self, t):
        """Death sum assured with the premium multiple and paid-premium floors."""
        return max(
            self.policy.Sum_Assured,
            self.policy.Death_Benefit_Multiple * self.policy.Annualised_Premium,
            self.policy.R_death_premium_floor * self.premiums_paid(t),
        )

    def death_benefit(self, t):
        """Death payment per active policy, including the applicable bonuses."""
        return (
            self.sa_on_death(t)
            + self.rb_open(t)
            + self.interim_bonus(t)
            + self.tb_rate(t) * self.rb_open(t)
        )

    def maturity_benefit(self, t):
        """Active policy payment in the contractual maturity month."""
        return self.maturity(t) * (self.guaranteed_benefit(t) + self.terminal_bonus(t))

    def guaranteed_benefit(self, t):
        """Basic sum assured and vested bonus per active policy."""
        return self.policy.Sum_Assured + self.rb_vested(t)

    def declarations(self, t):
        """Count of projected anniversaries with a declaration."""
        return if_(
            self.paid_up_status(t),
            0,
            max(
                0,
                min(self.completed_years(t), self.policy.Policy_Term)
                - self.policy.Duration_in_Months // 12,
            ),
        )

    def rb_closed_form(self, t):
        """Vested bonus obtained independently by compound growth from valuation."""
        return (self.policy.Sum_Assured + self.policy.Vested_Bonus) * (
            1 + self.rb_rate_basis(t)
        ) ** self.declarations(t) - self.policy.Sum_Assured
