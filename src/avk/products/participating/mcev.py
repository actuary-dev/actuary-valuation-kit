"""Market-consistent embedded value components before TVOG."""

from avk.model.lang import Component, at_basis, if_, nxt, param, prev


class MarketConsistentValue(Component):
    """Risk-free values of transfers, capital costs and direct shareholder cashflows."""

    REQUIRES = (
        "as_claim",
        "as_guarantee",
        "as_q_maturity",
        "capital_pp",
        "disc_rate",
        "discount_factor",
        "in_force_end",
        "maturity",
        "reserve_pp",
        "sar_pp",
        "sh_transfer_if",
    )

    nh_capital_flat = param("nh_capital_flat")
    nh_capital_ratio = param("nh_capital_ratio")

    def mc_in_force(self, t):
        """Surviving population on the market-consistent basis."""
        return at_basis("mc", self.in_force_end)(t)

    def mc_v(self, t):
        """Risk-free discount factor to the valuation date."""
        return at_basis("mc", self.discount_factor)(t)

    def mc_rate(self, t):
        """Risk-free monthly forward return."""
        return at_basis("mc", self.disc_rate)(t)

    def mc_guarantee_cost(self, t):
        """Certainty-equivalent guarantee cost assigned to the shareholder."""
        return (
            (1 - self.policy.B_estate_absorbs)
            * self.maturity(t)
            * at_basis("mc", self.as_q_maturity)(t)
            * max(0, at_basis("mc", self.as_guarantee)(t) - at_basis("mc", self.as_claim)(t))
            * prev(self.mc_in_force, 0)
        )

    def mcev_transfer(self, t):
        """Shareholder transfer after the shareholder's guarantee contribution."""
        return at_basis("mc", self.sh_transfer_if)(t) - self.mc_guarantee_cost(t)

    def mcev_transfer_tax(self, t):
        """Tax on the certainty-equivalent transfer."""
        return self.mcev_transfer(t) * self.tax_rate

    def mcev_transfer_after_tax(self, t):
        """Certainty-equivalent transfer after tax."""
        return self.mcev_transfer(t) - self.mcev_transfer_tax(t)

    def pvfp_flow(self, t):
        """After-tax shareholder transfer discounted to valuation."""
        return self.mcev_transfer_after_tax(t) * self.mc_v(t)

    def mcev_capital(self, t):
        """Held shareholder capital used in the certainty-equivalent valuation."""
        return self.capital_pp(t) * self.mc_in_force(t)

    def capital_movement(self, t):
        """This month's increase in held capital after valuation."""
        return (t > 0) * (self.mcev_capital(t) - prev(self.mcev_capital, 0))

    def capital_movement_disc(self, t):
        """Change in held capital discounted to valuation."""
        return self.capital_movement(t) * self.mc_v(t)

    def capital_rf_return(self, t):
        """Risk-free earnings on opening capital."""
        return (t > 0) * prev(self.mcev_capital, 0) * self.mc_rate(t)

    def capital_rf_return_disc(self, t):
        """Risk-free earnings on capital discounted to valuation."""
        return self.capital_rf_return(t) * self.mc_v(t)

    def capital_rf_tax(self, t):
        """Tax on capital earnings."""
        return self.capital_rf_return(t) * self.tax_rate

    def capital_expense(self, t):
        """Monthly investment expense on opening capital."""
        return (
            (t > 0) * prev(self.mcev_capital, 0) * ((1 + self.investment_expense) ** (1 / 12) - 1)
        )

    def frictional_flow(self, t):
        """Tax and investment expense incurred by holding capital."""
        return self.capital_rf_tax(t) + self.capital_expense(t)

    def frictional_disc(self, t):
        """Frictional capital cost discounted to valuation."""
        return self.frictional_flow(t) * self.mc_v(t)

    def nh_driver(self, t):
        """Reserve and floored sum at risk on market-consistent lives."""
        return (self.reserve_pp(t) + self.sar_pp(t)) * self.mc_in_force(t)

    def nh_driver_t1(self, t):
        """Month-one driver carried through the run-off."""
        return if_(t == 0, nxt(self.nh_driver, 0), prev(self.nh_driver_t1, 0))

    def nh_capital_t1(self, t):
        """Supplied flat amount plus a multiple of the month-one driver."""
        return if_(
            self.stress_capital_source == 1,
            self.policy.Nonhedgeable_Capital,
            self.nh_capital_flat + self.nh_capital_ratio * self.nh_driver_t1(t),
        )

    def nh_requirement(self, t):
        """Non-hedgeable capital scaled by the driver relative to month one."""
        return if_(
            self.nh_driver_t1(t) <= 0,
            0,
            self.nh_capital_t1(t) * self.nh_driver(t) / max(self.nh_driver_t1(t), 1e-300),
        )

    def crnhr_flow(self, t):
        """Monthly cost-of-capital charge on the opening non-hedgeable requirement."""
        return (t > 0) * prev(self.nh_requirement, 0) * self.ifrs17_coc_rate / 12

    def crnhr_disc(self, t):
        """Residual non-hedgeable risk charge discounted to valuation."""
        return self.crnhr_flow(t) * self.mc_v(t)

    def direct_flow(self, t):
        """After-tax transfer and net capital earnings less capital set aside."""
        return (
            self.mcev_transfer_after_tax(t)
            + self.capital_rf_return(t)
            - self.frictional_flow(t)
            - self.capital_movement(t)
        )

    def direct_disc(self, t):
        """Direct shareholder cashflow discounted to valuation."""
        return self.direct_flow(t) * self.mc_v(t)

    def pvfp_from(self, t):
        """Discounted sum of future shareholder profit from this month onward."""
        return self.pvfp_flow(t) + nxt(self.pvfp_from, 0)

    def pvfp(self, t):
        """Month-end value of future shareholder profit."""
        return nxt(self.pvfp_from, 0) / self.mc_v(t)

    def frictional_cost_from(self, t):
        """Discounted sum of frictional capital costs from this month onward."""
        return self.frictional_disc(t) + nxt(self.frictional_cost_from, 0)

    def frictional_cost(self, t):
        """Month-end value of future frictional capital costs."""
        return nxt(self.frictional_cost_from, 0) / self.mc_v(t)

    def crnhr_from(self, t):
        """Discounted sum of residual non-hedgeable risk charges from this month onward."""
        return self.crnhr_disc(t) + nxt(self.crnhr_from, 0)

    def crnhr(self, t):
        """Month-end value of future residual non-hedgeable risk charges."""
        return nxt(self.crnhr_from, 0) / self.mc_v(t)

    def pv_capital_movements_from(self, t):
        """Discounted sum of movements in held capital from this month onward."""
        return self.capital_movement_disc(t) + nxt(self.pv_capital_movements_from, 0)

    def pv_capital_movements(self, t):
        """Month-end value of future movements in held capital."""
        return nxt(self.pv_capital_movements_from, 0) / self.mc_v(t)

    def pv_capital_rf_return_from(self, t):
        """Discounted sum of risk-free returns on capital from this month onward."""
        return self.capital_rf_return_disc(t) + nxt(self.pv_capital_rf_return_from, 0)

    def pv_capital_rf_return(self, t):
        """Month-end value of future risk-free returns on capital."""
        return nxt(self.pv_capital_rf_return_from, 0) / self.mc_v(t)

    def direct_value_from(self, t):
        """Discounted sum of direct shareholder cashflows from this month onward."""
        return self.direct_disc(t) + nxt(self.direct_value_from, 0)

    def direct_value(self, t):
        """Month-end value of future direct shareholder cashflows."""
        return nxt(self.direct_value_from, 0) / self.mc_v(t)

    def vif_before_tvog(self, t):
        """Market-consistent value of in force before the charge for TVOG."""
        return self.pvfp(t) - self.frictional_cost(t) - self.crnhr(t)

    def anw(self, t):
        """Adjusted net worth represented by held capital."""
        return self.mcev_capital(t)

    def mcev_before_tvog(self, t):
        """Adjusted net worth and value of in force before TVOG."""
        return self.anw(t) + self.vif_before_tvog(t)

    def vnb_before_tvog(self, t):
        """Value of new business before TVOG for policies written at valuation."""
        return if_(
            self.policy.Duration_in_Months > 0, 0, self.vif_before_tvog(t) - self.reserve_pp(t)
        )
