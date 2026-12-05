"""Participating benefits, expense timing and prospective liabilities."""

from avk.model.lang import Component, at_basis, if_, nxt, on, prev


class Cashflows(Component):
    """Cashflows per initial policy, using the decrements and benefits on each basis."""

    REQUIRES = (
        "active_end",
        "active_begin",
        "as_inflation",
        "bonus_cost_pp",
        "as_close",
        "death_benefit",
        "deaths_active",
        "deaths_paid_up",
        "disc_rate",
        "discount_factor",
        "fund_cost_pp",
        "in_force_end",
        "in_projection",
        "maturities_active",
        "maturities_paid_up",
        "maturity_benefit",
        "paid_up_begin",
        "policy_month",
        "policy_year",
        "premium_due",
        "pup_death_payable",
        "pup_maturity_payable",
        "pup_sv_payable",
        "rb_vested",
        "rb_vesting",
        "sa_on_death",
        "surrenders_active",
        "surrenders_paid_up",
        "sv_pp",
        "unit_pv",
    )

    def cf_expense_mult(self, t):
        """Best-estimate expense level, including the run's monthly shock."""
        return self.expense_mult[t]

    @on("reserving", overrides="cf_expense_mult")
    def cf_expense_mult_reserving(self, t):
        """Prudent expense level on the valuation basis."""
        return 1 + self.reserving_margin_expense

    @on("mc", overrides="cf_expense_mult")
    def cf_expense_mult_mc(self, t):
        """Unshocked expense level on the market-consistent basis."""
        return 1.0

    def cf_inflation(self, t):
        """Best-estimate expense price index."""
        return self.as_inflation(t)

    @on("reserving", overrides="cf_inflation")
    def cf_inflation_reserving(self, t):
        """Expense price index with the valuation inflation margin."""
        return (1 + self.expense_inflation + self.reserving_margin_inflation) ** (t / 12)

    @on("mc", overrides="cf_inflation")
    def cf_inflation_mc(self, t):
        """Expense price index at the unstressed inflation rate."""
        return (1 + self.expense_inflation) ** (t / 12)

    def lives_serviced(self, t):
        """In-force lives at the start of each cashflow month."""
        return (t > 0) * prev(self.in_force_end, 0)

    def in_force_begin(self, t):
        """Opening active and paid-up lives on the projection basis."""
        return self.active_begin(t) + self.paid_up_begin(t)

    def vested_bonus_if(self, t):
        """Vested bonus held for surviving active lives."""
        return self.rb_vested(t) * self.active_end(t)

    def asset_share_if(self, t):
        """Closing asset share weighted by in-force lives on the layer."""
        return self.as_close(t) * self.in_force_end(t)

    def premium_income(self, t):
        """Instalments due from the opening active lives."""
        return self.premium_due(t) * self.policy.Instalment_Premium * prev(self.active_end, 0)

    def commission(self, t):
        """Commission on received instalments."""
        return (
            self.premium_income(t)
            * self.commission_schedule[self.policy_year(t), self.policy.Distribution_Channel]
        )

    def acquisition_expense(self, t):
        """Acquisition expense on new active policies."""
        return (
            (t > 0)
            * (self.policy_month(t) == 1)
            * (
                self.acquisition_expense_fixed
                + self.acquisition_expense_pct_ap * self.policy.Annualised_Premium
            )
            * self.cf_expense_mult(t)
            * self.cf_inflation(t)
            * prev(self.active_end, 0)
        )

    def maintenance_expense(self, t):
        """One month's servicing expense on the opening population."""
        return (
            self.in_projection(t)
            * self.maintenance_expense_pa
            / 12
            * self.cf_expense_mult(t)
            * self.cf_inflation(t)
            * self.lives_serviced(t)
        )

    def claim_expense_outgo(self, t):
        """Settlement expense on deaths, cash surrenders and maturities."""
        return (
            self.claim_expense
            * self.cf_expense_mult(t)
            * self.cf_inflation(t)
            * (
                self.deaths_active(t)
                + self.deaths_paid_up(t)
                + self.surrenders_active(t)
                + self.surrenders_paid_up(t)
                + self.maturities_active(t)
                + self.maturities_paid_up(t)
            )
        )

    def death_outgo(self, t):
        """Death payments from the active and paid-up populations."""
        return self.deaths_active(t) * self.death_benefit(t) + self.deaths_paid_up(
            t
        ) * self.pup_death_payable(t)

    def maturity_outgo(self, t):
        """Maturity payments from the active and paid-up populations."""
        return self.maturities_active(t) * self.maturity_benefit(t) + self.maturities_paid_up(
            t
        ) * self.pup_maturity_payable(t)

    def surrender_outgo(self, t):
        """Surrender payments using the surrender amounts on the cashflow basis."""
        return self.surrenders_active(t) * self.sv_pp(t) + self.surrenders_paid_up(
            t
        ) * self.pup_sv_payable(t)

    def bonus_vesting_if(self, t):
        """Reversionary bonus vested on surviving active lives."""
        return self.rb_vesting(t) * self.active_end(t)

    def bonus_cost_if(self, t):
        """Cost of new policyholder declarations on surviving active lives."""
        return self.bonus_cost_pp(t) * self.active_end(t)

    def bonus_fund_cost_if(self, t):
        """Combined policyholder and shareholder cost on surviving active lives."""
        return self.fund_cost_pp(t) * self.active_end(t)

    def sh_transfer_if(self, t):
        """Shareholder share of the declaration cost on surviving active lives."""
        return (
            self.rb_vesting(t)
            * self.unit_pv(t)
            * self.active_end(t)
            * self.policy.R_shareholder_fraction
        )

    def start_net(self, t):
        """Start-of-month outgo net of received premiums."""
        return (
            self.commission(t)
            + self.acquisition_expense(t)
            + self.maintenance_expense(t)
            - self.premium_income(t)
        )

    def start_interest(self, t):
        """Carry start-of-month cashflows to the end of the month."""
        return self.start_net(t) * self.disc_rate(t)

    def end_net(self, t):
        """Benefits, settlement expenses and transfers paid at month-end."""
        return (
            self.death_outgo(t)
            + self.maturity_outgo(t)
            + self.surrender_outgo(t)
            + self.claim_expense_outgo(t)
            + self.sh_transfer_if(t)
        )

    def net_outgo(self, t):
        """Total net outgo valued at the end of the month."""
        return self.start_net(t) + self.start_interest(t) + self.end_net(t)

    def pv_net_from(self, t):
        """Value one month earlier of outgo from this month onward."""
        return (nxt(self.pv_net_from, 0) + self.net_outgo(t)) / (1 + self.disc_rate(t))

    def liability_if(self, t):
        """End-of-month prospective liability per initial policy."""
        return nxt(self.pv_net_from, 0)

    def liability_pp(self, t):
        """End-of-month liability per surviving policy."""
        return if_(
            self.in_force_end(t) <= 1e-9, 0, self.liability_if(t) / max(self.in_force_end(t), 1e-9)
        )

    def pv_net_disc_from(self, t):
        """Sum of valuation-date discounted outgo from this month onward."""
        return self.net_outgo(t) * self.discount_factor(t) + nxt(self.pv_net_disc_from, 0)

    def liability_summed(self, t):
        """End-of-month liability from the independent discount-factor sum."""
        return if_(
            self.discount_factor(t) == 0,
            0,
            nxt(self.pv_net_disc_from, 0) / max(self.discount_factor(t), 1e-300),
        )

    def benefit_outgo(self, t):
        """Payments to policyholders, including bonuses paid with the benefit."""
        return self.death_outgo(t) + self.maturity_outgo(t) + self.surrender_outgo(t)

    def acquisition_cost(self, t):
        """Acquisition expenses and commission."""
        return self.commission(t) + self.acquisition_expense(t)

    def expense_outgo(self, t):
        """Ongoing servicing expenses."""
        return self.maintenance_expense(t)

    def coverage_units(self, t):
        """Service proxy on opening best-estimate lives for the valuation kernel."""
        return (self.sa_on_death(t) + at_basis("be", self.rb_vested)(t)) * at_basis(
            "be", self.lives_serviced
        )(t)
