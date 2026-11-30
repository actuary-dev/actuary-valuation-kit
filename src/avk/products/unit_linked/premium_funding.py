"""Premium funding after a covered death and the aggregate funded cohort."""

from avk.model.lang import if_, override, prev
from avk.products.unit_linked.benefits import UnitSegment
from avk.products.unit_linked.premiums import ActiveCashflows


class PremiumFunding(ActiveCashflows, UnitSegment):
    """Transfer eligible deaths to funded units and pay remaining base premiums."""

    REQUIRES = (
        "maturity",
        "paying",
        "pfb_after_fmc_total",
        "pfb_after_premium_total",
        "pfb_fmc_total",
    )

    def pfb_eligible(self, t):
        """Active cover includes PFB within the premium term."""
        return (
            self.policy.V_pfb_on
            and self.paying(t)
            and self.policy_month(t) < self.policy.Premium_Payment_Term * 12
        )

    def deaths_pfb(self, t):
        """Active deaths that continue as funded lives."""
        return self.deaths_A(t) * self.pfb_eligible(t)

    def pfb_lump_sum_pp(self, t):
        """Immediate insured payment on an eligible death."""
        return max(self.sa_eff(t), self.floor_db(t)) * self.pfb_eligible(t)

    def pfb_lump_sum(self, t):
        """Expected PFB lump sum paid by the general fund."""
        return self.deaths_pfb(t) * self.pfb_lump_sum_pp(t)

    def pfb_instalments_remaining(self, t):
        """Scheduled base premiums due strictly after this policy month."""
        return max(
            self.policy.Premium_Payment_Term * self.policy.Premium_Frequency
            - (
                (max(self.policy_month(t), 1) - 1) // (12 / max(self.policy.Premium_Frequency, 1))
                + 1
            ),
            0,
        )

    def pfb_discount(self, t):
        """Discount for one modal interval."""
        return (1 + self.policy.V_pfb_sar_rate) ** (-1 / max(self.policy.Premium_Frequency, 1))

    def pfb_annuity_pp(self, t):
        """Annuity-due value of the remaining base premiums for an eligible life."""
        return if_(
            self.pfb_eligible(t),
            self.policy.Instalment_Premium
            * if_(
                self.pfb_discount(t) < 1,
                (1 - self.pfb_discount(t) ** self.pfb_instalments_remaining(t))
                / (1 - self.pfb_discount(t)),
                self.pfb_instalments_remaining(t),
            ),
            0,
        )

    @override
    def sar(self, t):
        """Mortality-charge sum at risk, including remaining funded premiums when eligible."""
        return if_(
            self.policy.V_death_benefit_type == 1,
            max(
                max(self.sa_eff(t), self.floor_db(t))
                + self.pfb_annuity_pp(t)
                - self.fund_before_mortality(t),
                0,
            ),
            max(self.sa_eff(t), self.floor_db(t) - self.fund_before_mortality(t)),
        )

    @override
    def death_unit_A(self, t):
        """Active units paid on ordinary deaths."""
        return if_(self.pfb_eligible(t), 0, self.deaths_A(t) * self.fund_close_total(t))

    @override
    def death_non_unit_A(self, t):
        """The PFB lump sum or the ordinary active death top-up."""
        return if_(
            self.pfb_eligible(t),
            self.pfb_lump_sum(t),
            self.deaths_A(t)
            * if_(
                self.policy.V_death_benefit_type == 1,
                max(self.sa_eff(t), self.floor_db(t), self.fund_close_total(t))
                - self.fund_close_total(t),
                max(self.sa_eff(t) + self.fund_close_total(t), self.floor_db(t))
                - self.fund_close_total(t),
            ),
        )

    def F_begin(self, t):
        """Opening expected funded lives."""
        return prev(self.F_end, 0)

    def maturities_F(self, t):
        """Funded lives reaching maturity."""
        return self.F_begin(t) * self.maturity(t)

    def F_end(self, t):
        """Funded lives after maturities and incoming transfers."""
        return self.F_begin(t) - self.maturities_F(t) + self.deaths_pfb(t)

    def pfb_premium_outgo(self, t):
        """Gross base premiums funded by the insurer."""
        return self.F_begin(t) * self.policy.Instalment_Premium * self.premium_due(t)

    def pfb_pac_income(self, t):
        """Allocation charge deducted from the funded premiums."""
        return (
            self.pfb_premium_outgo(t)
            * self.premium_allocation_rate[self.policy_year(t), self.policy.Variant_Id]
        )

    def pfb_allocated_premium(self, t):
        """Internal premium credit to funded units, net of allocation charge."""
        return self.pfb_premium_outgo(t) - self.pfb_pac_income(t)

    def pfb_admin_req(self, t):
        """Administration charge requested from opening funded lives."""
        return self.F_begin(t) * self.admin_req_rate(t)

    def pfb_gc_req(self, t):
        """Guarantee charge requested from funded units after premium allocation."""
        return self.pfb_after_premium_total(t) * self.gc_rate(t)

    def pfb_deduction_req(self, t):
        """Total charges requested on funded units before investment growth."""
        return self.pfb_admin_req(t) + self.pfb_gc_req(t)

    def pfb_deduction_scale(self, t):
        """Common scale if funded units cannot cover both charges."""
        return if_(
            self.pfb_deduction_req(t) > self.pfb_after_premium_total(t),
            self.pfb_after_premium_total(t) / self.pfb_deduction_req(t),
            1,
        )

    def pfb_admin(self, t):
        """Administration charge taken from funded units."""
        return self.pfb_admin_req(t) * self.pfb_deduction_scale(t)

    def pfb_gc(self, t):
        """Guarantee charge taken from funded units."""
        return self.pfb_gc_req(t) * self.pfb_deduction_scale(t)

    def pfb_retention(self, t):
        """Proportion of each funded slot left after deductions."""
        return if_(
            self.pfb_after_premium_total(t) > self.pfb_deduction_req(t),
            1 - (self.pfb_admin(t) + self.pfb_gc(t)) / self.pfb_after_premium_total(t),
            0,
        )

    def pfb_charge_income(self, t):
        """Allocation, administration, guarantee and management charges on F."""
        return self.pfb_pac_income(t) + self.pfb_admin(t) + self.pfb_gc(t) + self.pfb_fmc_total(t)

    def pfb_tpp_funded(self, t):
        """Premiums credited to opening funded lives, including this month's payment."""
        return prev(self.pfb_tpp_close, 0) + self.pfb_premium_outgo(t)

    def pfb_tpp_close(self, t):
        """Premium history carried by funded survivors and newly funded lives."""
        return self.pfb_tpp_funded(t) * (1 - self.maturity(t)) + self.deaths_pfb(t) * self.tpp_pp(t)

    def maturity_fund_F(self, t):
        """Funded units due at maturity."""
        return self.pfb_after_fmc_total(t) * self.maturity(t)

    def maturity_unit_F(self, t):
        """Funded units paid at maturity."""
        return self.maturity_fund_F(t)

    def maturity_guarantee_F(self, t):
        """Funded maturity guarantee based on all funded lives' premiums."""
        return (
            self.policy.V_gmmb_on
            * self.maturity(t)
            * max(
                self.policy.V_gmmb_premium_multiple * self.pfb_tpp_funded(t)
                - self.pfb_after_fmc_total(t),
                0,
            )
        )
