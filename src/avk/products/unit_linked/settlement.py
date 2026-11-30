"""Maturity elections and subsequent payouts from the settlement cohort."""

from avk.model.lang import override, prev
from avk.products.unit_linked.premium_funding import PremiumFunding


class Settlement(PremiumFunding):
    """Retain elected maturity units and settle on the selected modal schedule."""

    REQUIRES = (
        "mortality_rate",
        "stl_death_total",
        "stl_close_total",
        "stl_first_total",
        "stl_fmc_total",
        "stl_later_total",
        "pfb_close_total",
        "term_months",
    )

    def settle_interval(self, t):
        """Months between instalments."""
        return 12 / max(self.policy.V_settlement_frequency, 1)

    def settle_months(self, t):
        """Number of months from the first to the last instalment."""
        return (self.policy.V_settlement_instalments - 1) * self.settle_interval(t)

    def settle_elapsed(self, t):
        """Months since maturity payment, which is at least one step from valuation."""
        return t - max(self.term_months(t) - self.policy.Duration_in_Months, 1)

    def settle_live(self, t):
        """Whether a carried settlement balance is still invested."""
        return (
            self.policy.V_settlement_on
            and self.settle_elapsed(t) > 0
            and self.settle_elapsed(t) <= self.settle_months(t)
        )

    def settle_due(self, t):
        """Whether a subsequent instalment is due this month."""
        return self.settle_live(t) and self.settle_elapsed(t) % self.settle_interval(t) == 0

    def settle_remaining(self, t):
        """Instalments remaining immediately before a scheduled payment."""
        return max(
            self.policy.V_settlement_instalments
            - self.settle_elapsed(t) // self.settle_interval(t),
            1,
        )

    def settle_elect(self, t):
        """Share of the original maturity cohorts electing settlement."""
        return self.policy.V_settlement_on * self.policy.V_settlement_take_up

    def settle_cash_fraction(self, t):
        """Share of maturing units paid immediately, including the first instalment."""
        return (1 - self.settle_elect(t)) + self.settle_elect(t) / max(
            self.policy.V_settlement_instalments, 1
        )

    def to_settlement(self, t):
        """New settlement lives from active, paid-up and funded maturities."""
        return self.settle_elect(t) * (
            self.maturities_A(t) + self.maturities_R(t) + self.maturities_F(t)
        )

    def S_begin(self, t):
        """Opening expected settlement lives."""
        return prev(self.S_end, 0)

    def q_settle(self, t):
        """Monthly experience mortality during settlement on the current basis."""
        return (1 - (1 - self.mortality_rate(t)) ** (1 / 12)) * self.settle_live(t)

    def deaths_S(self, t):
        """Deaths from the opening settlement cohort."""
        return self.S_begin(t) * self.q_settle(t)

    def S_last(self, t):
        """Settlement lives exiting on the last instalment, after deaths."""
        return (self.S_begin(t) - self.deaths_S(t)) * (
            self.settle_live(t) and self.settle_remaining(t) == 1
        )

    def S_end(self, t):
        """Closing expected settlement lives after payments and new elections."""
        return self.S_begin(t) - self.deaths_S(t) - self.S_last(t) + self.to_settlement(t)

    @override
    def maturity_unit_A(self, t):
        """Active unit payment at maturity, including any first instalment."""
        return self.maturities_A(t) * self.fund_close_total(t) * self.settle_cash_fraction(t)

    @override
    def maturity_unit_R(self, t):
        """Paid-up unit payment at maturity, including any first instalment."""
        return self.maturity_fund_R(t) * self.settle_cash_fraction(t)

    @override
    def maturity_unit_F(self, t):
        """Funded unit payment at maturity, including any first instalment."""
        return self.maturity_fund_F(t) * self.settle_cash_fraction(t)

    def settlement_instalment_outgo(self, t):
        """All scheduled instalments, including the first instalment at maturity."""
        return self.stl_first_total(t) + self.stl_later_total(t)

    def settlement_death_outgo(self, t):
        """Settlement unit value paid to lives dying after maturity."""
        return self.stl_death_total(t)

    def settlement_fmc_income(self, t):
        """FMC from the carried settlement funds."""
        return self.stl_fmc_total(t)

    def maturity_exits_F(self, t):
        """Funded lives exiting outright at maturity."""
        return self.maturities_F(t) * (1 - self.settle_elect(t))

    def settlement_exits(self, t):
        """Settlement lives leaving through death or the final instalment."""
        return self.deaths_S(t) + self.S_last(t)

    @override
    def unit_reserve(self, t):
        """Closing unit funds across all five states."""
        return (
            self.unit_reserve_A(t)
            + self.rpu_close_total(t)
            + self.dpf_close(t)
            + self.pfb_close_total(t)
            + self.stl_close_total(t)
        )

    @override
    def pac_income(self, t):
        """Allocation charges on external and funded premiums."""
        return self.A_begin(t) * self.pac_pp(t) + self.pfb_pac_income(t)

    @override
    def admin_income(self, t):
        """Administration charges on active, paid-up and funded lives."""
        return self.A_begin(t) * self.admin_pp(t) + self.rpu_admin(t) + self.pfb_admin(t)

    @override
    def gc_income(self, t):
        """Guarantee charges on active, paid-up and funded units."""
        return self.A_begin(t) * self.gc_pp(t) + self.rpu_gc(t) + self.pfb_gc(t)

    @override
    def charge_income(self, t):
        """All unit and premium charges plus any discontinuance charge."""
        return (
            self.pac_income(t)
            + self.admin_income(t)
            + self.mc_income(t)
            + self.gc_income(t)
            + self.fmc_income_A(t)
            + self.rpu_fmc_total(t)
            + self.dpf_fmc(t)
            + self.disc_charge_income(t)
            + self.switch_charge_income(t)
            + self.pfb_fmc_total(t)
            + self.settlement_fmc_income(t)
        )

    @override
    def unit_exit_benefits(self, t):
        """Unit benefits at exit and during settlement. Maturities include instalment one."""
        return (
            self.death_unit_A(t)
            + self.surrender_unit_A(t)
            + self.maturity_unit_A(t)
            + self.dpf_death_paid(t)
            + self.dpf_lockin_paid(t)
            + self.death_unit_R(t)
            + self.surrender_unit_R(t)
            + self.expiry_unit_R(t)
            + self.maturity_unit_R(t)
            + self.maturity_unit_F(t)
            + self.stl_later_total(t)
            + self.settlement_death_outgo(t)
        )

    @override
    def non_unit_benefit_outgo(self, t):
        """General-fund external claims and transfers to unit funds."""
        return (
            self.death_non_unit_A(t)
            + self.death_non_unit_R(t)
            + self.return_of_charges(t)
            + self.maturity_guarantee_A(t)
            + self.maturity_guarantee_R(t)
            + self.addition_outgo(t)
            + self.dpf_guarantee_cost(t)
            + self.highest_nav_cost(t)
            + self.maturity_guarantee_F(t)
            + self.pfb_premium_outgo(t)
        )
