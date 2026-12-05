"""Factor-based capital, distributable profit and the shareholder tax account."""

from avk.model.lang import Component, at_basis, nxt, prev


class Capital(Component):
    """Capital held against reserving liabilities on best-estimate lives."""

    REQUIRES = (
        "as_capital_proxy",
        "pf_in_force",
        "pf_return",
        "reserve_pp",
        "sar_pp",
        "sh_transfer_if",
        "shareholder_guarantee_cost",
    )

    def rsm_reserve_part_pp(self, t):
        """Reserve-based contribution to the margin per policy."""
        return self.policy.R_solvency_factor_reserve * self.reserve_pp(t)

    def rsm_sar_part_pp(self, t):
        """Sum-at-risk contribution to the margin per policy."""
        return self.policy.R_solvency_factor_sum_at_risk * self.sar_pp(t)

    def rsm_pp(self, t):
        """Required solvency margin per policy."""
        return self.rsm_reserve_part_pp(t) + self.rsm_sar_part_pp(t)

    def rsm_if(self, t):
        """Required solvency margin for the surviving population."""
        return self.rsm_pp(t) * self.pf_in_force(t)

    def capital_pp(self, t):
        """Capital per policy at the control level."""
        return self.rsm_pp(t) * self.policy.R_control_level

    def capital_if(self, t):
        """Capital held on best-estimate lives, including at valuation."""
        return self.capital_pp(t) * self.pf_in_force(t)

    def capital_proxy_gap(self, t):
        """Asset-share proxy less held capital per policy."""
        return at_basis("be", self.as_capital_proxy)(t) - self.capital_pp(t)

    def profit_transfer(self, t):
        """Shareholder income from best-estimate declarations."""
        return at_basis("be", self.sh_transfer_if)(t)

    def capital_interest(self, t):
        """Fund earnings on opening shareholder capital."""
        return (t > 0) * prev(self.capital_if, 0) * self.pf_return(t)

    def profit_before_tax(self, t):
        """Transfer and capital earnings after shareholder guarantee costs."""
        return (
            self.profit_transfer(t) + self.capital_interest(t) - self.shareholder_guarantee_cost(t)
        )

    def tax_loss_bf(self, t):
        """Unused tax losses carried into the month."""
        return prev(self.tax_loss_cf, 0)

    def tax_relief_used(self, t):
        """Past losses used to shelter this month's positive profit."""
        return min(max(self.profit_before_tax(t), 0), self.tax_loss_bf(t))

    def taxable_profit(self, t):
        """Nonnegative tax base after relief."""
        return max(0, self.profit_before_tax(t) - self.tax_relief_used(t))

    def tax_loss_cf(self, t):
        """Opening losses net of relief plus this month's loss."""
        return self.tax_loss_bf(t) - self.tax_relief_used(t) + max(0, -self.profit_before_tax(t))

    def shareholder_tax(self, t):
        """Tax payable after loss relief."""
        return self.taxable_profit(t) * self.tax_rate

    def profit_after_tax(self, t):
        """Profit less tax payable."""
        return self.profit_before_tax(t) - self.shareholder_tax(t)

    def contingency_appropriation(self, t):
        """Contingency allocation out of positive after-tax profit."""
        return max(0, self.profit_after_tax(t)) * self.contingency_rate

    def profit_after_appropriation(self, t):
        """Profit remaining after tax and contingency allocation."""
        return self.profit_after_tax(t) - self.contingency_appropriation(t)

    def capital_increase(self, t):
        """Capital set aside this month, negative on release."""
        return (t > 0) * (self.capital_if(t) - prev(self.capital_if, 0))

    def distributable_profit(self, t):
        """Profit after allowance for the change in held capital."""
        return self.profit_after_appropriation(t) - self.capital_increase(t)

    def distributable_discounted(self, t):
        """Distributable profit discounted to valuation at the hurdle rate."""
        return self.distributable_profit(t) * (1 + self.hurdle_rate) ** (-t / 12)

    def vif_trad_from(self, t):
        """Discounted distributable profit from this month onward."""
        return self.distributable_discounted(t) + nxt(self.vif_trad_from, 0)

    def vif_traditional(self, t):
        """Traditional value of later distributable profits at this month-end."""
        return nxt(self.vif_trad_from, 0) * (1 + self.hurdle_rate) ** (t / 12)
