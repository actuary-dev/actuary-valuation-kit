"""Reduced sums assured and vested bonus held after paid-up conversion."""

from avk.model.lang import Component, at_basis, if_, int_axis, keymap, on, prev, table


class PaidUp(Component):
    """Paid-up stock and the benefits payable from opening balances."""

    REQUIRES = (
        "completed_years",
        "conversions",
        "in_projection",
        "maturity",
        "paid_up_end",
        "paid_up_status",
        "paid_up_sum_assured",
        "pup_surrender_monthly",
        "q_monthly",
        "rb_vested",
        "rb_vested_static",
    )

    terminal_paid_up = table(
        "par_bonus_scales/terminal_paid_up",
        axes=(
            int_axis("completed_years", below="clamp", above="clamp"),
            keymap("Variant_Id", unknown="error", above="error"),
        ),
    )

    def pup_entry_bonus(self, t):
        """Vested bonus carried into a newly converted paid-up policy."""
        return self.rb_vested(t)

    @on("mc", overrides="pup_entry_bonus")
    def pup_entry_bonus_mc(self, t):
        """Best-estimate bonus carried into market-consistent paid-up cashflows."""
        return at_basis("be", self.rb_vested_static)(t)

    def pup_retention(self, t):
        """Proportion of opening paid-up lives surviving death and surrender."""
        return (1 - self.q_monthly(t) * self.in_projection(t)) * (
            1 - self.pup_surrender_monthly(t) * self.in_projection(t)
        )

    def pup_sa_stock(self, t):
        """Reduced sums assured held by closing paid-up lives."""
        return if_(
            t == 0,
            self.paid_up_status(t) * self.policy.Paid_Up_Sum_Assured,
            if_(
                self.maturity(t),
                0,
                prev(self.pup_sa_stock, 0) * self.pup_retention(t)
                + self.conversions(t) * self.paid_up_sum_assured(t),
            ),
        )

    def pup_rb_stock(self, t):
        """Vested bonus held by closing paid-up lives."""
        return if_(
            t == 0,
            self.paid_up_status(t) * self.policy.Vested_Bonus,
            if_(
                self.maturity(t),
                0,
                prev(self.pup_rb_stock, 0) * self.pup_retention(t)
                + self.conversions(t) * self.pup_entry_bonus(t),
            ),
        )

    def pup_sa_pp(self, t):
        """Reduced sum assured per closing paid-up life."""
        return if_(
            self.paid_up_end(t) <= 1e-9, 0, self.pup_sa_stock(t) / max(self.paid_up_end(t), 1e-9)
        )

    def pup_rb_pp(self, t):
        """Vested bonus per closing paid-up life."""
        return if_(
            self.paid_up_end(t) <= 1e-9, 0, self.pup_rb_stock(t) / max(self.paid_up_end(t), 1e-9)
        )

    def pup_tb_rate(self, t):
        """Terminal bonus rate on vested bonus held by paid-up lives."""
        return if_(
            self.completed_years(t) < self.policy.V_terminal_bonus_first_year,
            0,
            self.terminal_paid_up[self.completed_years(t), self.policy.Variant_Id],
        )

    def pup_sa_open(self, t):
        """Reduced sum assured per opening paid-up life, including at valuation."""
        return if_(t == 0, self.pup_sa_pp(t), prev(self.pup_sa_pp, 0))

    def pup_rb_open(self, t):
        """Vested bonus per opening paid-up life, including at valuation."""
        return if_(t == 0, self.pup_rb_pp(t), prev(self.pup_rb_pp, 0))

    def pup_open_fraction(self, t):
        """Reduced opening sum assured as a proportion of full cover."""
        return if_(
            self.policy.Sum_Assured > 0,
            self.pup_sa_open(t) / max(self.policy.Sum_Assured, 1e-300),
            0,
        )

    def pup_premiums_open(self, t):
        """Historical premiums per opening paid-up life."""
        return (
            self.pup_open_fraction(t)
            * self.policy.Instalments_Payable
            * self.policy.Instalment_Premium
        )

    def pup_death_payable(self, t):
        """Death benefit per opening paid-up life, including the premium floor."""
        return if_(
            self.pup_sa_open(t) > 0,
            max(self.pup_sa_open(t), self.policy.R_death_premium_floor * self.pup_premiums_open(t))
            + self.pup_rb_open(t) * (1 + self.pup_tb_rate(t)),
            0,
        )

    def pup_maturity_payable(self, t):
        """Maturity benefit per opening paid-up life, including bonuses."""
        return if_(
            self.pup_sa_open(t) > 0,
            self.pup_sa_open(t) + self.pup_rb_open(t) * (1 + self.pup_tb_rate(t)),
            0,
        )
