"""Variable fee measurement on participating cashflows and risk-free forwards."""

from avk.model.lang import Component, at_basis, if_, nxt, param, prev


class IfrsMeasurement(Component):
    """Fulfilment cashflows, non-financial risk and the service margin."""

    REQUIRES = (
        "claim_expense_outgo",
        "coverage_units",
        "death_outgo",
        "fund_return",
        "lives_serviced",
        "maintenance_expense",
        "maturity_benefit",
        "maturity_outgo",
        "mc_rate",
        "mc_v",
        "net_outgo",
        "nh_driver",
        "nh_driver_t1",
        "rb_vested",
        "sa_on_death",
        "surrender_outgo",
    )

    nf_capital_flat = param("nf_capital_flat")
    nf_capital_ratio = param("nf_capital_ratio")
    nsp_threshold = param("nsp_threshold")

    def i17_reinsurance(self, t):
        """No reinsurance held in the participating product."""
        return 0.0

    def i17_outgo(self, t):
        """Net best-estimate cashflow carried to the end of its month."""
        return at_basis("be", self.net_outgo)(t)

    def i17_rf(self, t):
        """Monthly risk-free forward rate used for fulfilment cashflows."""
        return self.mc_rate(t)

    def i17_fcf(self, t):
        """Present value of future net cashflows, calculated recursively."""
        return (nxt(self.i17_fcf, 0) + nxt(self.i17_outgo, 0)) / (1 + nxt(self.i17_rf, 0))

    def i17_pv_outgo_from(self, t):
        """Cumulative valuation-date discounted outgo from this month onward."""
        return self.i17_outgo(t) * self.mc_v(t) + nxt(self.i17_pv_outgo_from, 0)

    def i17_fcf_direct(self, t):
        """Present value of future net cashflows, calculated by direct summation."""
        return nxt(self.i17_pv_outgo_from, 0) / self.mc_v(t)

    def i17_fcf_unwind(self, t):
        """Interest on opening fulfilment cashflows."""
        return (t > 0) * prev(self.i17_fcf, 0) * self.i17_rf(t)

    def nf_capital_t1(self, t):
        """Non-financial capital at month one."""
        return if_(
            self.stress_capital_source == 1,
            self.policy.Nonfinancial_Capital,
            self.nf_capital_flat + self.nf_capital_ratio * self.nh_driver_t1(t),
        )

    def nf_requirement(self, t):
        """Non-financial capital scaled by the driver relative to month one."""
        return if_(
            self.nh_driver_t1(t) <= 0,
            0,
            self.nf_capital_t1(t) * self.nh_driver(t) / max(self.nh_driver_t1(t), 1e-300),
        )

    def ra_charge(self, t):
        """Monthly capital cost on the opening non-financial requirement."""
        return (t > 0) * prev(self.nf_requirement, 0) * self.ifrs17_coc_rate / 12

    def ra_monthly_rate(self, t):
        """Monthly risk adjustment discount and unwind rate."""
        return (1 + self.ifrs17_ra_discount_rate) ** (1 / 12) - 1

    def risk_adjustment(self, t):
        """Present value of future non-financial capital charges."""
        return (nxt(self.risk_adjustment, 0) + nxt(self.ra_charge, 0)) / (
            1 + self.ra_monthly_rate(t)
        )

    def ra_unwind(self, t):
        """Interest on the opening risk adjustment."""
        return (t > 0) * prev(self.risk_adjustment, 0) * self.ra_monthly_rate(t)

    def ra_release(self, t):
        """Decrease in the risk adjustment after allowing for interest."""
        return (t > 0) * (
            prev(self.risk_adjustment, 0) + self.ra_unwind(t) - self.risk_adjustment(t)
        )

    def benefit_measure(self, t):
        """Quantity of service on the selected coverage-unit basis."""
        return if_(
            self.policy.B_coverage_unit_basis == 0,
            at_basis("be", self.sa_on_death)(t) + at_basis("be", self.rb_vested)(t),
            at_basis("be", self.maturity_benefit)(t),
        )

    def remaining_units_pv(self, t):
        """Risk-free present value of coverage units after this month."""
        return (nxt(self.remaining_units_pv, 0) + nxt(self.coverage_units, 0)) / (
            1 + nxt(self.i17_rf, 0)
        )

    def release_fraction(self, t):
        """Current units as a fraction of current plus discounted future units."""
        return if_(
            self.coverage_units(t) + self.remaining_units_pv(t) > 0,
            self.coverage_units(t)
            / max(self.coverage_units(t) + self.remaining_units_pv(t), 1e-300),
            0,
        )

    def recognition_margin(self, t):
        """Excess of net inflows over the non-financial risk adjustment."""
        return -(self.i17_fcf(t) + self.risk_adjustment(t))

    def opening_csm(self, t):
        """Contractual service margin carried forward from last month."""
        return prev(self.csm, 0)

    def variable_fee_change(self, t):
        """Accretion of the opening CSM at the best-estimate fund return."""
        return self.opening_csm(t) * at_basis("be", self.fund_return)(t)

    def csm_before_release(self, t):
        """Recognised or accreted CSM before release for service."""
        return if_(
            t == 0,
            max(0, self.recognition_margin(t)),
            self.opening_csm(t) + self.variable_fee_change(t),
        )

    def csm_release(self, t):
        """Contractual service margin recognised for the month's service."""
        return self.csm_before_release(t) * self.release_fraction(t)

    def csm(self, t):
        """Closing contractual service margin."""
        return self.csm_before_release(t) - self.csm_release(t)

    def opening_loss(self, t):
        """Loss component carried forward from last month."""
        return prev(self.loss_component, 0)

    def loss_component(self, t):
        """Closing loss component after fund return and service release."""
        return if_(
            t == 0,
            max(0, -self.recognition_margin(t)),
            max(
                0,
                self.opening_loss(t)
                * (1 + at_basis("be", self.fund_return)(t))
                * (1 - self.release_fraction(t)),
            ),
        )

    def lrc(self, t):
        """Fulfilment cashflows, risk adjustment and closing margin."""
        return self.i17_fcf(t) + self.risk_adjustment(t) + self.csm(t)

    def investment_component(self, t):
        """Expected surrender payments excluded from revenue and service expense."""
        return at_basis("be", self.surrender_outgo)(t)

    def claims_and_expenses(self, t):
        """Expected benefit payments, maintenance and settlement expenses."""
        return (
            at_basis("be", self.death_outgo)(t)
            + at_basis("be", self.maturity_outgo)(t)
            + self.investment_component(t)
            + at_basis("be", self.maintenance_expense)(t)
            + at_basis("be", self.claim_expense_outgo)(t)
        )

    def claims_in_revenue(self, t):
        """Claims and expenses eligible for insurance revenue."""
        return self.claims_and_expenses(t) - self.investment_component(t)

    def insurance_revenue(self, t):
        """Expected service outgo and the release of risk adjustment and margin."""
        return self.claims_in_revenue(t) + self.ra_release(t) + self.csm_release(t)

    def service_expense(self, t):
        """Expected service outgo net of the investment component."""
        return self.claims_in_revenue(t)

    def service_result(self, t):
        """Insurance revenue less insurance service expenses."""
        return self.insurance_revenue(t) - self.service_expense(t)

    def finance_expense(self, t):
        """Unwind of fulfilment cashflows and risk adjustment."""
        return self.i17_fcf_unwind(t) + self.ra_unwind(t)

    def profitability_code(self, t):
        """Recognition code: 0 onerous, 1 no significant possibility, 2 other."""
        return if_(
            self.recognition_margin(t) < 0,
            0,
            if_(self.recognition_margin(t) >= self.nsp_threshold * self.policy.Sum_Assured, 1, 2),
        )
