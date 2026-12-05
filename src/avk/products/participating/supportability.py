"""Maturity payout and asset-share diagnostics on the projection bases."""

from avk.model.lang import Component, at_basis, if_, nxt


class Supportability(Component):
    """Bring the contractual maturity values back to the valuation month."""

    REQUIRES = (
        "as_claim",
        "discount_factor",
        "in_force_end",
        "maturities_active",
        "maturities_paid_up",
        "declarations",
        "guaranteed_benefit",
        "maturity",
        "maturity_benefit",
        "tb_rate",
    )

    def as_claim_at_maturity(self, t):
        """Asset share at the claim point in the maturity month."""
        return if_(self.maturity(t), self.as_claim(t), nxt(self.as_claim_at_maturity, 0))

    def payout_at_maturity(self, t):
        """Contractual payout per maturing policy."""
        return if_(self.maturity(t), self.maturity_benefit(t), nxt(self.payout_at_maturity, 0))

    def guarantee_at_maturity(self, t):
        """Basic sum assured and vesting at maturity."""
        return if_(self.maturity(t), self.guaranteed_benefit(t), nxt(self.guarantee_at_maturity, 0))

    def payout_ratio(self, t):
        """Ratio of the contractual payout to a positive maturity asset share."""
        return if_(
            self.as_claim_at_maturity(t) > 0,
            self.payout_at_maturity(t) / max(self.as_claim_at_maturity(t), 1e-300),
            0,
        )

    def cost_of_guarantee(self, t):
        """Shortfall of maturity asset share against the guaranteed payout."""
        return max(0, self.guarantee_at_maturity(t) - self.as_claim_at_maturity(t))

    def cost_of_smoothing(self, t):
        """Signed payout cost remaining after the guarantee shortfall."""
        return self.payout_at_maturity(t) - self.as_claim_at_maturity(t) - self.cost_of_guarantee(t)

    def cost_of_guarantee_pct(self, t):
        """Guarantee shortfall as a fraction of a positive maturity asset share."""
        return if_(
            self.as_claim_at_maturity(t) > 0,
            self.cost_of_guarantee(t) / max(self.as_claim_at_maturity(t), 1e-300),
            0,
        )

    def payout_within_target(self, t):
        """P10 indicator for an observed maturity payout within the target band."""
        return if_(
            self.as_claim_at_maturity(t) > 0,
            abs(self.payout_ratio(t) - self.policy.B_payout_target) <= 0.15,
            0,
        )

    def supportable_rate_base(self, t):
        """Compound-growth multiple implied by the target at the maturity claim point."""
        return (
            (self.policy.B_payout_target * self.as_claim(t) - self.policy.Sum_Assured)
            / (1 + self.tb_rate(t))
            + self.policy.Sum_Assured
        ) / max(self.policy.Sum_Assured + self.policy.Vested_Bonus, 1e-300)

    def supportable_rate_closed_form(self, t):
        """Diagnostic rate with the maturity asset share and terminal scale held fixed."""
        return if_(
            self.maturity(t),
            if_(
                self.declarations(t) > 0
                and self.policy.Sum_Assured + self.policy.Vested_Bonus > 0
                and self.supportable_rate_base(t) > 0,
                self.supportable_rate_base(t) ** (1 / max(self.declarations(t), 1)) - 1,
                0,
            ),
            nxt(self.supportable_rate_closed_form, 0),
        )

    def discounted_guarantee_flow(self, t):
        """BE maturity shortfall weighted by the maturing lives and the risk-free factor."""
        return (
            at_basis("be", self.cost_of_guarantee)(t)
            * (
                at_basis("be", self.maturities_active)(t)
                + at_basis("be", self.maturities_paid_up)(t)
            )
            * at_basis("mc", self.discount_factor)(t)
        )

    def discounted_guarantee_from(self, t):
        """Carry the discounted maturity shortfall back to valuation."""
        return self.discounted_guarantee_flow(t) + nxt(self.discounted_guarantee_from, 0)

    def discounted_guarantee_cost(self, t):
        """Discounted cost per life in force at valuation."""
        return if_(
            t == 0 and at_basis("be", self.in_force_end)(t) > 0,
            self.discounted_guarantee_from(t) / max(at_basis("be", self.in_force_end)(t), 1e-300),
            0,
        )
