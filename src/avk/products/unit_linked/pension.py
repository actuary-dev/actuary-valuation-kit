"""Pension surrender rules and presentation of the vesting payment."""

from avk.model.lang import if_, override
from avk.products.unit_linked.lives import FeatureLives


class Pension(FeatureLives):
    """Keep pension contracts invested after lock-in through vesting."""

    REQUIRES = (
        "highest_nav_cost",
        "maturity_guarantee_A",
        "maturity_guarantee_R",
        "maturity_unit_A",
        "maturity_unit_R",
        "return_of_charges",
    )

    @override
    def surrenders_A(self, t):
        """Active survivors surrender only during lock-in on pension variants."""
        return (
            (self.A_begin(t) - self.deaths_A(t))
            * (
                self.w_surrender(t)
                + (1 - self.w_surrender(t))
                * if_(t == 1 and self.live(t) and self.case_mass_lapse > 0, self.case_mass_lapse, 0)
            )
            * (1 - self.policy.V_pension_on * (1 - self.lock_in(t)))
        )

    @override
    def surrenders_R(self, t):
        """Surrenders among paid-up survivors with surrender rights."""
        return (
            (self.R_begin(t) - self.deaths_R(t))
            * self.w_surrender_full(t)
            * (1 - self.policy.V_pension_on)
        )

    def vesting_benefit(self, t):
        """Pension maturity paid from units, guarantee top-ups and refunds."""
        return self.policy.V_pension_on * (
            self.maturity_unit_A(t)
            + self.maturity_unit_R(t)
            + self.maturity_guarantee_A(t)
            + self.maturity_guarantee_R(t)
            + self.return_of_charges(t)
            + self.highest_nav_cost(t)
        )

    def vesting_commutation_requested(self, t):
        """Contractual cash fraction of the vesting benefit."""
        return self.policy.V_pension_commutation_fraction * self.vesting_benefit(t)

    def vesting_commutation(self, t):
        """Cash lump sum, adjusted at a rounding boundary so the split adds back exactly."""
        return if_(
            self.vesting_commutation_requested(t)
            + (self.vesting_benefit(t) - self.vesting_commutation_requested(t))
            == self.vesting_benefit(t),
            self.vesting_commutation_requested(t),
            self.vesting_benefit(t)
            - (self.vesting_benefit(t) - self.vesting_commutation_requested(t)),
        )

    def annuity_purchase(self, t):
        """Amount paid to the annuity provider at vesting."""
        return self.vesting_benefit(t) - self.vesting_commutation(t)
