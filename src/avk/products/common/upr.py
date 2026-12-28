"""Unearned premium reserve for riders."""

from avk.model.lang import Component


class UnearnedPremiumReserve(Component):
    """The part of the last instalment that pays for cover still to come, as a reserve floor."""

    REQUIRES = ("policy_month", "term_months", "modal_factor")

    def premium_period(self, t):
        """Months between instalments."""
        return 12 / self.policy.Premium_Frequency

    def upr_months_used(self, t):
        """Months since the last instalment fell due, with the current month: 1 in its month."""
        return (self.policy_month(t) - 1) % self.premium_period(t) + 1

    def upr(self, t):
        """The unearned premium as a reserve floor; zero at step 0."""
        return self.unearned_premium(t) * (t > 0)

    def unearned_premium(self, t):
        """Unearned part of the last instalment, with half of the current month still to come.
        Zero before the start, after the last paid period and at maturity."""
        return (
            max(
                0.0,
                self.policy.Premium_Amount
                * self.modal_factor(t)
                * (self.premium_period(t) - self.upr_months_used(t) + 0.5)
                / self.premium_period(t),
            )
            * (self.policy_month(t) > 0)
            * (self.policy_month(t) <= self.policy.Premium_Payment_Term * 12)
            * (self.policy_month(t) < self.term_months(t))
        )
