"""General-fund (non-unit) cashflows: charge income, outgo and interest.

`net_cashflows` is outgo less income, interest included, so it is positive when the
general fund reserve pays out. Charges other than the fund management and discontinuance
charges are deducted at the start of the month and earn a month's interest with the
acquisition and maintenance expenses and the anniversary additions, which are paid then;
the rest arrive or are paid at the month's end.
"""

from avk.model.lang import if_, override, policy_schedule
from avk.products.unit_linked.gf_interest import GeneralFundInterest


class GeneralFundCashflows(GeneralFundInterest):
    """Income, outgo and the net cashflow the general fund reserve funds."""

    REQUIRES = (
        "A_begin",
        "acquisition_cost",
        "addition_outgo",
        "admin_income",
        "allocation_total",
        "anniversary",
        "charge_income",
        "claim_expenses",
        "dpf_fmc",
        "disc_charge_income",
        "expense_outgo",
        "fmc_income_A",
        "gc_income",
        "mc_income",
        "non_unit_benefit_outgo",
        "pac_income",
        "policy_year",
        "rpu_fmc_total",
        "switch_charge_income",
    )
    riy_schedule = policy_schedule("RIY_Residual_Schedule", index="riy_schedule_index")

    def riy_schedule_index(self, t):
        """Zero-based number of the future anniversary relative to the valuation date."""
        return self.policy_year(t) - self.policy.Duration_in_Months // 12 - 1

    def residual_addition_pp(self, t):
        """End-of-month RIY credit per opening active life."""
        return if_(
            self.policy.V_riy_additions_on == 1
            and self.anniversary(t)
            and self.A_begin(t) > 0
            and self.allocation_total(t) > 0,
            self.riy_schedule[self.riy_schedule_index(t)],
            0.0,
        )

    def residual_additions(self, t):
        """Expected general-fund outgo for the reduction-in-yield credit."""
        return self.A_begin(t) * self.residual_addition_pp(t)

    def charges_start(self, t):
        """Charges deducted at the start of the month: allocation, administration,
        mortality and guarantee charges, active and paid-up, and switch charges on
        strategy sales."""
        return (
            self.pac_income(t)
            + self.admin_income(t)
            + self.mc_income(t)
            + self.gc_income(t)
            + self.switch_charge_income(t)
        )

    def charges_end(self, t):
        """Charges taken at the end of the month: fund management charges on every state
        and discontinuance charges."""
        return (
            self.fmc_income_A(t)
            + self.rpu_fmc_total(t)
            + self.dpf_fmc(t)
            + self.disc_charge_income(t)
        )

    def interest_earning_cashflow(self, t):
        """The start-of-month cashflow: those charges less acquisition costs, maintenance
        expenses and the anniversary additions, which the units receive before the
        month's growth."""
        return (
            self.charges_start(t)
            - self.acquisition_cost(t)
            - self.expense_outgo(t)
            - self.addition_outgo(t)
        )

    def interest_on_cashflows(self, t):
        """A month's interest on the interest-earning cashflow, at the basis's rate."""
        return self.interest_earning_cashflow(t) * self.interest_rate[t] * (t > 0)

    def net_cashflows(self, t):
        """Outgo less income, interest included: positive when the reserve pays out."""
        return -(
            self.charge_income(t)
            - self.acquisition_cost(t)
            - self.expense_outgo(t)
            - self.claim_expenses(t)
            - self.non_unit_benefit_outgo(t)
            - self.residual_additions(t)
            + self.interest_on_cashflows(t)
        ) * (t > 0)


class FeatureGeneralFundCashflows(GeneralFundCashflows):
    """Funded and settlement cashflows with their payment timings."""

    REQUIRES = ("pfb_fmc_total", "pfb_premium_outgo", "settlement_fmc_income")

    @override
    def charges_end(self, t):
        """Closing FMC across five states and discontinuance charges."""
        return (
            self.fmc_income_A(t)
            + self.rpu_fmc_total(t)
            + self.dpf_fmc(t)
            + self.disc_charge_income(t)
            + self.pfb_fmc_total(t)
            + self.settlement_fmc_income(t)
        )

    @override
    def interest_earning_cashflow(self, t):
        """Start-of-month charges net of expenses, anniversary credits and funded premiums."""
        return (
            self.charges_start(t)
            - self.acquisition_cost(t)
            - self.expense_outgo(t)
            - self.addition_outgo(t)
            - self.pfb_premium_outgo(t)
        )
