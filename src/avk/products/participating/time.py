"""The two clocks and the flags of the participating projection (design 5.5).

Projection step `t` counts months from the valuation date (step 0 carries no cashflow and
no decrement). The policy month `m = Duration_in_Months + t` counts whole months since
issue, so `m = 0` is the issue instant of a policy written on the valuation date.
"""

from avk.model.lang import Component, if_


class PolicyClock(Component):
    """Policy month, policy year, completed years and attained age."""

    def policy_month(self, t):
        """Whole months since issue: those elapsed at the valuation date plus the step."""
        return self.policy.Duration_in_Months + t

    def policy_year(self, t):
        """Policy year, from 1 in policy months 1 to 12; 0 at the issue instant."""
        return (self.policy_month(t) > 0) * ((self.policy_month(t) - 1) // 12 + 1)

    def completed_years(self, t):
        """Completed policy years at the end of the policy month."""
        return self.policy_month(t) // 12

    def age(self, t):
        """Attained age: entry age plus completed years at the start of the policy month."""
        return self.policy.Age_at_Entry + max(0, (self.policy_month(t) - 1) // 12)

    def term_months(self, t):
        """Length of coverage from issue in months."""
        return self.policy.Policy_Term_Months

    def ppt_months(self, t):
        """Length of the contractual premium payment period in months."""
        return self.policy.Premium_Term_Months

    def paid_up_status(self, t):
        """Whether the contract was already reduced paid-up at valuation."""
        return self.policy.Is_Paid_Up


class PolicyFlags(Component):
    """0/1 flags: in the term, premium due, bonus vests and maturity.

    "Not paid-up" reads the status at the valuation date; policies that convert to paid-up
    in the projection leave the active population through the decrement formulas."""

    REQUIRES = ("policy_month", "term_months", "ppt_months", "paid_up_status")

    def in_projection(self, t):
        """1 while the policy month lies inside the term."""
        return 1.0 * ((self.policy_month(t) > 0) and (self.policy_month(t) <= self.term_months(t)))

    def premium_due(self, t):
        """1 in a projected month that opens an instalment period within the premium term,
        for a policy not paid-up at the valuation date."""
        return 1.0 * (
            (t > 0)
            and (self.policy_month(t) <= self.ppt_months(t))
            and ((self.policy_month(t) - 1) % self.policy.Instalment_Gap == 0)
            and (self.paid_up_status(t) == 0)
        )

    def bonus_vests(self, t):
        """1 at a projected policy anniversary inside the term, for a policy not paid-up at
        the valuation date."""
        return 1.0 * (
            (t > 0)
            and (self.policy_month(t) > 0)
            and (self.policy_month(t) % 12 == 0)
            and (self.policy_month(t) <= self.term_months(t))
            and (self.paid_up_status(t) == 0)
        )

    def maturity(self, t):
        """1 in the policy month that ends the term."""
        return 1.0 * (self.policy_month(t) == self.term_months(t))

    def instalments_paid(self, t):
        """Scheduled instalments to date, or the frozen payment history of paid-up contracts."""
        return if_(
            self.paid_up_status(t),
            if_(
                self.policy.Instalment_Premium > 0,
                self.policy.Premiums_Paid_To_Date / max(self.policy.Instalment_Premium, 1e-300),
                self.policy.Instalments_Paid,
            ),
            min(
                self.policy.Instalments_Payable,
                max(
                    0,
                    (self.policy_month(t) - 1) // self.policy.Instalment_Gap
                    + (self.policy_month(t) > 0),
                ),
            ),
        )

    def premiums_paid(self, t):
        """Cumulative premiums including modal adjustment per policy."""
        return self.instalments_paid(t) * self.policy.Instalment_Premium

    def paid_up_proportion(self, t):
        """Share of the contractual instalments paid to date."""
        return min(1, self.instalments_paid(t) / self.policy.Instalments_Payable)

    def paid_up_sum_assured(self, t):
        """Reduced sum assured supported by the instalments paid to date."""
        return self.policy.Sum_Assured * self.paid_up_proportion(t)
