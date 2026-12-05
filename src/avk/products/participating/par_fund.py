"""Participating fund assets, estate and analysis of surplus."""

from avk.model.lang import Component, at_basis, if_, prev


class ParFund(Component):
    """Roll assets and estate forward on the selected best-estimate return path."""

    REQUIRES = (
        "acquisition_expense",
        "as_acquisition",
        "as_bonus_cost",
        "as_claim",
        "as_claim_expense",
        "as_close",
        "as_commission",
        "as_cost_of_capital",
        "as_death_paid",
        "as_estate_absorbs",
        "as_guarantee",
        "as_maintenance",
        "as_maturity_payment",
        "as_premium",
        "as_q_maturity",
        "as_sh_transfer",
        "as_surrender_paid",
        "claim_expense_outgo",
        "commission",
        "death_outgo",
        "deaths_active",
        "deaths_paid_up",
        "fund_return",
        "in_force_end",
        "lapses_nv",
        "maintenance_expense",
        "maturities_active",
        "maturities_paid_up",
        "maturity",
        "maturity_outgo",
        "net_outgo",
        "premium_income",
        "res_held_if",
        "res_in_force",
        "res_rate",
        "res_raw_pp",
        "reserve_pp",
        "sh_transfer_if",
        "surrender_outgo",
        "surrenders_active",
        "surrenders_paid_up",
    )

    def pf_return(self, t):
        """Net monthly fund return before policyholder-fund tax."""
        return at_basis("be", self.fund_return)(t)

    def pf_in_force(self, t):
        """Best-estimate surviving population."""
        return at_basis("be", self.in_force_end)(t)

    def asset_shares_if(self, t):
        """Closing asset shares allocated to surviving policies."""
        return at_basis("be", self.as_close)(t) * self.pf_in_force(t)

    def guarantee_cost_maturity_pp(self, t):
        """Expected maturity guarantee shortfall per opening policy."""
        return (
            at_basis("be", self.as_q_maturity)(t)
            * self.maturity(t)
            * max(0, at_basis("be", self.as_guarantee)(t) - at_basis("be", self.as_claim)(t))
        )

    def estate_absorbed_pp(self, t):
        """Maturity settlement cost retained by the estate per opening policy."""
        return at_basis("be", self.as_estate_absorbs)(t) - (
            1 - self.policy.B_estate_absorbs
        ) * self.guarantee_cost_maturity_pp(t)

    def shareholder_guarantee_cost(self, t):
        """Shareholder contribution to the fund for the maturity guarantee."""
        return (
            (1 - self.policy.B_estate_absorbs)
            * self.guarantee_cost_maturity_pp(t)
            * prev(self.pf_in_force, 0)
        )

    def estate(self, t):
        """Unallocated fund assets, starting with a flat and reserve-related contribution."""
        return if_(
            t == 0,
            self.opening_estate_per_policy + self.opening_estate_pct_reserve * self.res_held_if(t),
            (prev(self.estate, 0) - prev(self.pf_in_force, 0) * self.estate_absorbed_pp(t))
            * (1 + self.pf_return(t) * (1 - self.tax_rate)),
        )

    def fund_assets(self, t):
        """Closing assets after fund cashflows, contributions and after-tax return."""
        return if_(
            t == 0,
            self.asset_shares_if(t) + self.estate(t),
            (
                prev(self.fund_assets, 0)
                + prev(self.pf_in_force, 0)
                * (
                    at_basis("be", self.as_premium)(t)
                    - at_basis("be", self.as_commission)(t)
                    - at_basis("be", self.as_acquisition)(t)
                    - at_basis("be", self.as_maintenance)(t)
                    - at_basis("be", self.as_claim_expense)(t)
                    - at_basis("be", self.as_death_paid)(t)
                    - at_basis("be", self.as_surrender_paid)(t)
                    - at_basis("be", self.as_sh_transfer)(t)
                    - at_basis("be", self.as_cost_of_capital)(t)
                    - at_basis("be", self.as_maturity_payment)(t)
                )
                + self.shareholder_guarantee_cost(t)
            )
            * (1 + self.pf_return(t) * (1 - self.tax_rate)),
        )

    def fund_identity(self, t):
        """Difference between rolled fund assets and allocated plus unallocated assets."""
        return self.fund_assets(t) - self.asset_shares_if(t) - self.estate(t)

    def res_open_held(self, t):
        """Opening reserve on the best-estimate population."""
        return prev(self.reserve_pp, 0) * prev(self.pf_in_force, 0)

    def res_interest(self, t):
        """Fund earnings on the opening reserve."""
        return self.res_open_held(t) * self.pf_return(t)

    def net_outgo_be(self, t):
        """Total best-estimate outgo on the cashflow timing basis."""
        return at_basis("be", self.net_outgo)(t)

    def res_close_held(self, t):
        """Closing reserve on the best-estimate population."""
        return self.reserve_pp(t) * self.pf_in_force(t)

    def surplus_arising(self, t):
        """Release of opening reserves and investment earnings less outgo and closing reserves."""
        return (t > 0) * (
            self.res_open_held(t)
            + self.res_interest(t)
            - self.net_outgo_be(t)
            - self.res_close_held(t)
        )

    def population_scale(self, t):
        """Opening best-estimate lives per opening reserving life."""
        return if_(
            prev(self.res_in_force, 0) <= 0,
            0,
            prev(self.pf_in_force, 0) / max(prev(self.res_in_force, 0), 1e-300),
        )

    def surplus_mortality(self, t):
        """Net reserve release and outgo experience from deaths."""
        return (t > 0) * (
            self.reserve_pp(t)
            * (
                (at_basis("be", self.deaths_active)(t) + at_basis("be", self.deaths_paid_up)(t))
                - (
                    at_basis("reserving", self.deaths_active)(t)
                    + at_basis("reserving", self.deaths_paid_up)(t)
                )
                * self.population_scale(t)
            )
            - (
                at_basis("be", self.death_outgo)(t)
                - at_basis("reserving", self.death_outgo)(t) * self.population_scale(t)
            )
        )

    def surplus_surrender(self, t):
        """Net reserve release and outgo experience from surrenders and lapses."""
        return (t > 0) * (
            self.reserve_pp(t)
            * (
                (
                    at_basis("be", self.surrenders_active)(t)
                    + at_basis("be", self.surrenders_paid_up)(t)
                    + at_basis("be", self.lapses_nv)(t)
                )
                - (
                    at_basis("reserving", self.surrenders_active)(t)
                    + at_basis("reserving", self.surrenders_paid_up)(t)
                    + at_basis("reserving", self.lapses_nv)(t)
                )
                * self.population_scale(t)
            )
            - (
                at_basis("be", self.surrender_outgo)(t)
                - at_basis("reserving", self.surrender_outgo)(t) * self.population_scale(t)
            )
        )

    def surplus_maturity(self, t):
        """Net reserve release and outgo experience from maturities."""
        return (t > 0) * (
            self.reserve_pp(t)
            * (
                (
                    at_basis("be", self.maturities_active)(t)
                    + at_basis("be", self.maturities_paid_up)(t)
                )
                - (
                    at_basis("reserving", self.maturities_active)(t)
                    + at_basis("reserving", self.maturities_paid_up)(t)
                )
                * self.population_scale(t)
            )
            - (
                at_basis("be", self.maturity_outgo)(t)
                - at_basis("reserving", self.maturity_outgo)(t) * self.population_scale(t)
            )
        )

    def surplus_expense(self, t):
        """Experience in premiums and expenses at nominal cashflow timing."""
        return (t > 0) * (
            (
                at_basis("reserving", self.maintenance_expense)(t)
                + at_basis("reserving", self.acquisition_expense)(t)
                + at_basis("reserving", self.claim_expense_outgo)(t)
                + at_basis("reserving", self.commission)(t)
                - at_basis("reserving", self.premium_income)(t)
            )
            * self.population_scale(t)
            - at_basis("be", self.maintenance_expense)(t)
            - at_basis("be", self.acquisition_expense)(t)
            - at_basis("be", self.claim_expense_outgo)(t)
            - at_basis("be", self.commission)(t)
            + at_basis("be", self.premium_income)(t)
        )

    def surplus_investment(self, t):
        """Return above the valuation rate on the opening reserve."""
        return (t > 0) * (self.pf_return(t) - self.res_rate(t)) * self.res_open_held(t)

    def surplus_transfer(self, t):
        """Release from shareholder cashflows below the reserving basis."""
        return (t > 0) * (
            at_basis("reserving", self.sh_transfer_if)(t) * self.population_scale(t)
            - at_basis("be", self.sh_transfer_if)(t)
        )

    def surplus_flooring(self, t):
        """Release of the previous month's additional reserve plus valuation interest."""
        return (
            (t > 0)
            * (prev(self.reserve_pp, 0) - prev(self.res_raw_pp, 0))
            * prev(self.pf_in_force, 0)
            * (1 + self.res_rate(t))
        )

    def surplus_residual(self, t):
        """Surplus left after the identified sources of experience."""
        return (
            self.surplus_arising(t)
            - self.surplus_mortality(t)
            - self.surplus_expense(t)
            - self.surplus_surrender(t)
            - self.surplus_maturity(t)
            - self.surplus_investment(t)
            - self.surplus_transfer(t)
            - self.surplus_flooring(t)
        )

    def ph_distribution(self, t):
        """Cost of bonuses distributed to policyholders in the fund."""
        return at_basis("be", self.as_bonus_cost)(t) * prev(self.pf_in_force, 0)

    def sh_transfer_fund(self, t):
        """Shareholder portion of the total distribution cost in the fund."""
        return self.ph_distribution(t) * self.policy.R_shareholder_fraction

    def fund_cost_total(self, t):
        """Combined policyholder and shareholder cost of declarations."""
        return self.ph_distribution(t) / self.policy.R_policyholder_share

    def estate_ratio(self, t):
        """Estate as a share of closing reserving liabilities held on best-estimate lives."""
        return if_(
            self.res_close_held(t) <= 0, 0, self.estate(t) / max(self.res_close_held(t), 1e-300)
        )
