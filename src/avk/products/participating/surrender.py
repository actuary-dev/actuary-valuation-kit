"""Guaranteed and special surrender values for participating contracts."""

from avk.model.lang import Component, at_basis, if_, int_axis, keymap, nxt, on, param, table


class SurrenderScales(Component):
    """Contractual surrender scales and the comparator based on reduced benefits."""

    REQUIRES = (
        "completed_years",
        "paid_up_sum_assured",
        "policy_month",
        "policy_year",
        "premiums_paid",
        "q_monthly",
        "rb_vested",
        "rb_vested_static",
        "term_months",
    )

    gsv_premium_rate = table(
        "par_gsv_scales",
        axes=(
            int_axis("gsv_prescribed_year", below="clamp", above="clamp"),
            keymap("Regime_Id", unknown="error", above="error"),
        ),
    )
    ssv_comparator_rate = param("ssv_comparator_rate")

    def gsv_bonus_scale(self, t):
        """Portion of vested bonus retained in the guaranteed surrender value."""
        return if_(
            self.completed_years(t) < self.policy.V_bonus_sv_first_year,
            0,
            if_(
                self.completed_years(t) >= self.policy.Policy_Term,
                self.policy.V_bonus_sv_maturity_rate,
                self.policy.V_bonus_sv_start_rate
                + (self.policy.V_bonus_sv_maturity_rate - self.policy.V_bonus_sv_start_rate)
                * (self.completed_years(t) - self.policy.V_bonus_sv_first_year)
                / max(self.policy.Policy_Term - self.policy.V_bonus_sv_first_year, 1),
            ),
        )

    def gsv_prescribed_year(self, t):
        """Lookup year clamped to the last prescribed premium rate."""
        return min(self.policy_year(t), self.policy.R_gsv_prescribed_years)

    def gsv_prescribed_rate(self, t):
        """Premium surrender rate within the prescribed years."""
        return self.gsv_premium_rate[self.gsv_prescribed_year(t), self.policy.Regime_Id]

    def gsv_premium_scale(self, t):
        """Share of paid premiums retained in the guaranteed surrender value."""
        return if_(
            self.policy_year(t) <= 1,
            0,
            if_(
                self.policy_year(t) <= self.policy.R_gsv_prescribed_years,
                self.gsv_prescribed_rate(t),
                if_(
                    self.policy_year(t) > self.policy.Policy_Term - self.policy.R_gsv_final_years,
                    self.policy.R_gsv_final_rate,
                    self.gsv_prescribed_rate(t)
                    + (self.policy.R_gsv_final_rate - self.gsv_prescribed_rate(t))
                    * (self.policy_year(t) - self.policy.R_gsv_prescribed_years)
                    / max(
                        self.policy.Policy_Term
                        - self.policy.R_gsv_prescribed_years
                        - self.policy.R_gsv_final_years,
                        1,
                    ),
                ),
            ),
        )

    def gsv_vested_bonus(self, t):
        """Best-estimate vested bonus before management actions."""
        return at_basis("be", self.rb_vested_static)(t)

    @on("be", overrides="gsv_vested_bonus")
    def gsv_vested_bonus_be(self, t):
        """Best-estimate vested bonus after management actions."""
        return self.rb_vested(t)

    @on("mc", overrides="gsv_vested_bonus")
    def gsv_vested_bonus_mc(self, t):
        """Add the change in declarations on the path to the contractual base."""
        return at_basis("be", self.rb_vested_static)(t) + if_(
            self.mc_bonus_rule, self.rb_vested(t) - self.rb_vested_static(t), 0.0
        )

    def gsv_pp(self, t):
        """Guaranteed cash surrender value using best-estimate vested bonus."""
        return self.gsv_premium_scale(t) * self.premiums_paid(t) + self.gsv_bonus_scale(
            t
        ) * self.gsv_vested_bonus(t)

    def q_monthly_be(self, t):
        """Monthly mortality used in the paid-up benefit comparator."""
        return at_basis("be", self.q_monthly)(t)

    def unit_pup_pv(self, t):
        """Present value of one paid-up benefit payable on death or at maturity."""
        return if_(
            self.policy_month(t) >= self.term_months(t),
            1,
            (nxt(self.q_monthly_be, 0) + (1 - nxt(self.q_monthly_be, 0)) * nxt(self.unit_pup_pv, 0))
            / (1 + self.ssv_comparator_rate) ** (1 / 12),
        )

    def paid_up_benefit_pp(self, t):
        """Undiscounted reduced sum assured and vested bonus."""
        return self.paid_up_sum_assured(t) + self.gsv_vested_bonus(t)

    def ssv_comparator(self, t):
        """Present value of the paid-up benefit at the comparator rate."""
        return self.paid_up_benefit_pp(t) * self.unit_pup_pv(t)


class SurrenderAtClaim(Component):
    """Surrender decisions on the asset share at the claim point."""

    REQUIRES = (
        "as_claim",
        "gsv_bonus_scale",
        "gsv_pp",
        "gsv_premium_scale",
        "in_projection",
        "pup_open_fraction",
        "pup_premiums_open",
        "pup_rb_open",
        "ssv_comparator",
    )

    def ssv_pp(self, t):
        """Special surrender value under the contract's selected measure."""
        return if_(
            self.policy.V_ssv_basis == 0,
            self.as_claim(t),
            if_(
                self.policy.V_ssv_basis == 1,
                self.ssv_comparator(t),
                max(self.as_claim(t), self.ssv_comparator(t)),
            ),
        )

    def sv_pp(self, t):
        """Cash surrender payment per active contract."""
        return max(self.gsv_pp(t), self.ssv_pp(t))

    def sv_binding(self, t):
        """Code for the binding surrender amount within the policy term."""
        return if_(self.in_projection(t), if_(self.gsv_pp(t) > self.ssv_pp(t) + 0.005, 1, 2), 0)

    def ssv_below_paid_up_pv(self, t):
        """Indicator of a comparator shortfall when the comparator is enabled."""
        return if_(
            self.in_projection(t) == 0 or self.policy.V_ssv_basis == 0,
            0,
            self.sv_pp(t) < self.ssv_comparator(t) - 0.005,
        )

    def ssv_first_special_step(self, t):
        """Next projection step where special surrender value binds, or zero."""
        return if_(self.sv_binding(t) == 2, t, nxt(self.ssv_first_special_step, 0))

    def pup_sv_payable(self, t):
        """Paid-up surrender payment using this basis's claim-point asset share."""
        return max(
            self.gsv_premium_scale(t) * self.pup_premiums_open(t)
            + self.gsv_bonus_scale(t) * self.pup_rb_open(t),
            self.as_claim(t) * self.pup_open_fraction(t),
        )
