"""Participating fund asset share per policy in force, on three earnings paths."""

from avk.model.lang import (
    Component,
    at_basis,
    if_,
    int_axis,
    keymap,
    on,
    param,
    prev,
    run_param,
    scen,
    table,
)


class AssetShare(Component):
    """Claim-point balances, release of asset shares, survivor costs and earnings."""

    REQUIRES = (
        "active_share",
        "death_benefit",
        "death_benefit_static",
        "deaths_active",
        "deaths_paid_up",
        "disc_rate",
        "guaranteed_benefit",
        "guaranteed_benefit_static",
        "in_force_end",
        "in_projection",
        "lapses_nv",
        "maturities_active",
        "maturities_paid_up",
        "maturity",
        "maturity_benefit",
        "maturity_benefit_static",
        "net_fund_return_annual",
        "policy_month",
        "policy_year",
        "premium_due",
        "rb_vesting",
        "rb_vesting_static",
        "surrenders_active",
        "surrenders_paid_up",
        "sv_pp",
        "unit_pv",
    )

    commission_schedule = table(
        "commissions_par",
        value="rate",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    par_fund_return = scen("par_fund_return")
    expense_inflation_add = scen("expense_inflation_add")
    acquisition_expense_fixed = param("acquisition_expense_fixed")
    acquisition_expense_pct_ap = param("acquisition_expense_pct_ap")
    maintenance_expense_pa = param("maintenance_expense_pa")
    claim_expense = param("claim_expense")
    expense_inflation = param("expense_inflation")
    tax_rate = param("tax_rate")
    hurdle_rate = param("hurdle_rate")
    equity_fall = run_param("equity_fall")
    expense_mult = run_param("expense_mult", monthly=True)
    inflation_add = run_param("inflation_add")

    def as_equity_loss(self, t):
        """First-month loss on the fund's equity allocation."""
        return (t == 1) * self.equity_fall * self.policy.F_equity_weight

    def fund_return(self, t):
        """Selected net monthly return after the immediate equity stress."""
        return if_(t > 0, self.par_fund_return[t] - self.as_equity_loss(t), 0)

    @on("reserving", overrides="fund_return")
    def fund_return_reserving(self, t):
        """Central net monthly return after the immediate equity stress."""
        return if_(
            t > 0, (1 + self.net_fund_return_annual(t)) ** (1 / 12) - 1 - self.as_equity_loss(t), 0
        )

    @on("mc", overrides="fund_return")
    def fund_return_mc(self, t):
        """Risk-free forward return on the market-consistent path."""
        return self.disc_rate(t)

    def as_inflation(self, t):
        """Expense price factor using the annual equivalent of the scenario addition."""
        return (
            1
            + self.expense_inflation
            + self.inflation_add
            + ((1 + self.expense_inflation_add[t]) ** 12 - 1)
        ) ** (t / 12)

    def as_expense_factor(self, t):
        """Combined inflation and expense level adjustment."""
        return self.expense_mult[t] * self.as_inflation(t)

    def as_active_share(self, t):
        """Active fraction of the opening best-estimate population."""
        return self.as_src_active(t)

    def as_src_active(self, t):
        """Active fraction of the static best-estimate population."""
        return at_basis("mc", self.active_share)(t)

    @on("be", overrides="as_src_active")
    def as_src_active_be(self, t):
        """Active fraction including best-estimate policyholder actions."""
        return at_basis("be", self.active_share)(t)

    def as_premium(self, t):
        """Instalment income per opening policy in force."""
        return self.premium_due(t) * self.policy.Instalment_Premium * self.as_active_share(t)

    def as_commission(self, t):
        """Commission payable on the projected premium."""
        return (
            self.as_premium(t)
            * self.commission_schedule[self.policy_year(t), self.policy.Distribution_Channel]
        )

    def as_acquisition(self, t):
        """Acquisition expense in the first policy month."""
        return (
            (t > 0)
            * (self.policy_month(t) == 1)
            * (
                self.acquisition_expense_fixed
                + self.acquisition_expense_pct_ap * self.policy.Annualised_Premium
            )
            * self.as_expense_factor(t)
        )

    def as_maintenance(self, t):
        """Maintenance expense per opening policy in force."""
        return (
            (t > 0)
            * self.in_projection(t)
            * self.maintenance_expense_pa
            / 12
            * self.as_expense_factor(t)
        )

    def as_open_lives(self, t):
        """Opening best-estimate lives available to release asset shares."""
        return self.as_src_lives(t)

    def as_src_lives(self, t):
        """Opening lives from the static best-estimate population."""
        return prev(at_basis("mc", self.in_force_end), 0)

    @on("be", overrides="as_src_lives")
    def as_src_lives_be(self, t):
        """Opening lives including best-estimate policyholder actions."""
        return prev(at_basis("be", self.in_force_end), 0)

    def as_src_deaths(self, t):
        """Deaths in the static best-estimate population."""
        return at_basis("mc", self.deaths_active)(t) + at_basis("mc", self.deaths_paid_up)(t)

    @on("be", overrides="as_src_deaths")
    def as_src_deaths_be(self, t):
        """Deaths in the best-estimate population."""
        return at_basis("be", self.deaths_active)(t) + at_basis("be", self.deaths_paid_up)(t)

    def as_src_surrenders(self, t):
        """Cash surrenders in the static best-estimate population."""
        return at_basis("mc", self.surrenders_active)(t) + at_basis("mc", self.surrenders_paid_up)(
            t
        )

    @on("be", overrides="as_src_surrenders")
    def as_src_surrenders_be(self, t):
        """Cash surrenders in the best-estimate population."""
        return at_basis("be", self.surrenders_active)(t) + at_basis("be", self.surrenders_paid_up)(
            t
        )

    def as_src_lapses(self, t):
        """Lapses without value in the static best-estimate population."""
        return at_basis("mc", self.lapses_nv)(t)

    @on("be", overrides="as_src_lapses")
    def as_src_lapses_be(self, t):
        """Lapses without value in the best-estimate population."""
        return at_basis("be", self.lapses_nv)(t)

    def as_src_maturities(self, t):
        """Maturities in the static best-estimate population."""
        return at_basis("mc", self.maturities_active)(t) + at_basis("mc", self.maturities_paid_up)(
            t
        )

    @on("be", overrides="as_src_maturities")
    def as_src_maturities_be(self, t):
        """Maturities in the best-estimate population."""
        return at_basis("be", self.maturities_active)(t) + at_basis("be", self.maturities_paid_up)(
            t
        )

    def as_q_death(self, t):
        """Share of opening lives leaving due to death."""
        return if_(
            self.as_open_lives(t) <= 0,
            0,
            self.as_src_deaths(t) / max(self.as_open_lives(t), 1e-300),
        )

    def as_q_surrender(self, t):
        """Share of opening lives leaving due to surrender."""
        return if_(
            self.as_open_lives(t) <= 0,
            0,
            self.as_src_surrenders(t) / max(self.as_open_lives(t), 1e-300),
        )

    def as_q_lapse(self, t):
        """Share of opening lives leaving due to lapse."""
        return if_(
            self.as_open_lives(t) <= 0,
            0,
            self.as_src_lapses(t) / max(self.as_open_lives(t), 1e-300),
        )

    def as_q_maturity(self, t):
        """Share of opening lives leaving due to maturity."""
        return if_(
            self.as_open_lives(t) <= 0,
            0,
            self.as_src_maturities(t) / max(self.as_open_lives(t), 1e-300),
        )

    def as_surviving_fraction(self, t):
        """Share of opening lives left after all exits."""
        return (
            1
            - self.as_q_death(t)
            - self.as_q_surrender(t)
            - self.as_q_lapse(t)
            - self.as_q_maturity(t)
        )

    def as_spread(self, t):
        """Factor allocating an opening-policy cost across the month's survivors."""
        return if_(
            self.as_surviving_fraction(t) <= 0, 0, 1 / max(self.as_surviving_fraction(t), 1e-300)
        )

    def as_claim_expense(self, t):
        """Handling cost on death and surrender per opening policy."""
        return (
            (self.as_q_death(t) + self.as_q_surrender(t))
            * self.claim_expense
            * self.as_expense_factor(t)
        )

    def as_death_benefit(self, t):
        """Death benefit used for the asset-share cost."""
        return self.death_benefit(t)

    @on("reserving", overrides="as_death_benefit")
    def as_death_benefit_reserving(self, t):
        """Best-estimate amount used on the central path."""
        return at_basis("be", self.death_benefit_static)(t)

    def as_guarantee(self, t):
        """Guaranteed benefit underlying the capital proxy."""
        return self.guaranteed_benefit(t)

    @on("reserving", overrides="as_guarantee")
    def as_guarantee_reserving(self, t):
        """Best-estimate amount used on the central path."""
        return at_basis("be", self.guaranteed_benefit_static)(t)

    def as_maturity_benefit(self, t):
        """Benefit used in the asset-share settlement."""
        return self.maturity_benefit(t)

    @on("reserving", overrides="as_maturity_benefit")
    def as_maturity_benefit_reserving(self, t):
        """Best-estimate amount used on the central path."""
        return at_basis("be", self.maturity_benefit_static)(t)

    def as_bonus_cost(self, t):
        """Declaration cost per opening policy in force."""
        return self.rb_vesting(t) * self.unit_pv(t) * self.as_active_share(t)

    def as_bonus_cost_static(self, t):
        """Declaration cost using the base rate and expected active share."""
        return self.rb_vesting_static(t) * self.unit_pv(t) * at_basis("mc", self.active_share)(t)

    @on("reserving", overrides="as_bonus_cost")
    def as_bonus_cost_reserving(self, t):
        """Best-estimate declaration cost used on the central path."""
        return at_basis("be", self.as_bonus_cost_static)(t)

    def as_sh_transfer(self, t):
        """Shareholder transfer generated by the declaration."""
        return self.as_bonus_cost(t) * self.policy.R_shareholder_fraction

    def as_fund_cost(self, t):
        """Total declaration cost including the shareholder transfer."""
        return self.as_bonus_cost(t) / self.policy.R_policyholder_share

    def as_open(self, t):
        """Opening asset share per policy in force."""
        return prev(self.as_close, self.policy.Opening_Asset_Share)

    def as_after_premium(self, t):
        """Asset share after premium income."""
        return self.as_open(t) + self.as_premium(t)

    def as_after_commission(self, t):
        """Asset share after commission."""
        return self.as_after_premium(t) - self.as_commission(t)

    def as_after_acquisition(self, t):
        """Asset share after acquisition expenses."""
        return self.as_after_commission(t) - self.as_acquisition(t)

    def as_claim(self, t):
        """Claim-point asset share after maintenance expenses."""
        return self.as_after_acquisition(t) - self.as_maintenance(t)

    def as_death_paid(self, t):
        """Death benefits per opening life."""
        return self.as_q_death(t) * self.as_death_benefit(t)

    def as_released_death(self, t):
        """Asset share released by deaths per opening life."""
        return self.as_q_death(t) * self.as_claim(t)

    def as_cost_death(self, t):
        """Net death cost after release of asset shares."""
        return self.as_death_paid(t) - self.as_released_death(t)

    def as_surrender_paid(self, t):
        """Surrender benefits per opening life."""
        return self.as_q_surrender(t) * self.sv_pp(t)

    def as_released_surrender(self, t):
        """Asset share released by cash surrenders per opening life."""
        return self.as_q_surrender(t) * self.as_claim(t)

    def as_cost_surrender(self, t):
        """Net surrender cost after release of asset shares."""
        return self.as_surrender_paid(t) - self.as_released_surrender(t)

    def as_released_lapse(self, t):
        """Asset shares released by lapses without value."""
        return self.as_q_lapse(t) * self.as_claim(t)

    def as_cost_lapse(self, t):
        """Net lapse cost after crediting released asset shares."""
        return -self.as_released_lapse(t)

    def as_capital_proxy(self, t):
        """Solvency proxy on asset shares and excess guaranteed benefits."""
        return (
            (t > 0)
            * self.policy.R_control_level
            * (
                self.policy.R_solvency_factor_reserve * max(self.as_claim(t), 0)
                + self.policy.R_solvency_factor_sum_at_risk
                * max(0, self.as_guarantee(t) - self.as_claim(t))
            )
        )

    def as_cost_of_capital(self, t):
        """Monthly financing charge on the asset-share capital proxy."""
        return self.hurdle_rate / 12 * self.as_capital_proxy(t)

    def as_total_cost(self, t):
        """Total non-maturity costs before allocation to survivors."""
        return (
            self.as_cost_death(t)
            + self.as_cost_surrender(t)
            + self.as_cost_lapse(t)
            + self.as_claim_expense(t)
            + self.as_sh_transfer(t)
            + self.as_cost_of_capital(t)
        )

    def as_after_death(self, t):
        """Asset share after allocating death cost to survivors."""
        return self.as_claim(t) - self.as_cost_death(t) * self.as_spread(t)

    def as_after_surrender(self, t):
        """Asset share after allocating surrender cost to survivors."""
        return self.as_after_death(t) - self.as_cost_surrender(t) * self.as_spread(t)

    def as_after_lapse(self, t):
        """Asset share after allocating lapse cost to survivors."""
        return self.as_after_surrender(t) - self.as_cost_lapse(t) * self.as_spread(t)

    def as_after_claim_expense(self, t):
        """Asset share after allocating claim expense cost to survivors."""
        return self.as_after_lapse(t) - self.as_claim_expense(t) * self.as_spread(t)

    def as_after_transfer(self, t):
        """Asset share after allocating transfer cost to survivors."""
        return self.as_after_claim_expense(t) - self.as_sh_transfer(t) * self.as_spread(t)

    def as_before_return(self, t):
        """Asset share after costs and before investment earnings."""
        return if_(
            self.maturity(t),
            0,
            self.as_after_transfer(t) - self.as_cost_of_capital(t) * self.as_spread(t),
        )

    def as_investment_income(self, t):
        """Investment earnings on the asset share after costs."""
        return self.as_before_return(t) * self.fund_return(t)

    def as_tax(self, t):
        """Tax on investment earnings in the asset share."""
        return self.tax_rate * self.as_investment_income(t)

    def as_after_return(self, t):
        """Asset share after investment return and before investment tax."""
        return self.as_before_return(t) + self.as_investment_income(t)

    def as_close(self, t):
        """Closing asset share held per policy in force."""
        return if_(
            t == 0,
            self.as_open(t),
            if_(
                self.maturity(t) or self.in_projection(t) == 0,
                0,
                self.as_after_return(t) - self.as_tax(t),
            ),
        )

    def bonus_ref_return(self, t):
        """Monthly central fund return before any equity shock."""
        return if_(t > 0, (1 + self.net_fund_return_annual(t)) ** (1 / 12) - 1, 0)

    def as_expected_before(self, t):
        """Reference balance with this month's actual movements before returns."""
        return prev(self.as_expected, self.policy.Opening_Asset_Share) + (
            self.as_before_return(t) - self.as_open(t)
        )

    def as_expected_value(self, t):
        """Reference balance rolled forward using the central investment return."""
        return if_(
            t == 0,
            self.policy.Opening_Asset_Share,
            if_(
                self.maturity(t) or self.in_projection(t) == 0,
                0,
                self.as_expected_before(t)
                + self.as_expected_before(t) * self.bonus_ref_return(t)
                - self.tax_rate * (self.as_expected_before(t) * self.bonus_ref_return(t)),
            ),
        )

    @on("reserving", overrides="as_expected_value")
    def as_expected_reserving(self, t):
        """The reserving asset share does not use a bonus-rule reference balance."""
        return 0.0

    @on("mc", overrides="as_expected_value")
    def as_expected_mc(self, t):
        """The market-consistent asset share does not use a bonus-rule reference balance."""
        return 0.0

    def as_expected(self, t):
        """Closing asset share at the central reference return, carried between months."""
        return self.as_expected_value(t)

    def asset_share(self, t):
        """Closing retrospective asset share per policy in force."""
        return self.as_close(t)

    def as_recon(self, t):
        """Residual from combining the claim point, costs, earnings and tax."""
        return if_(
            t == 0 or self.maturity(t) or self.in_projection(t) == 0,
            0,
            self.as_claim(t)
            - self.as_total_cost(t) * self.as_spread(t)
            + self.as_investment_income(t)
            - self.as_tax(t)
            - self.as_close(t),
        )

    def as_maturity_payment(self, t):
        """Maturity benefit paid per opening policy."""
        return self.maturity(t) * self.as_q_maturity(t) * self.as_maturity_benefit(t)

    def as_cost_maturity(self, t):
        """Maturity payment cost after release of the asset share."""
        return (
            self.maturity(t)
            * self.as_q_maturity(t)
            * (self.as_maturity_benefit(t) - self.as_claim(t))
        )

    def as_estate_absorbs(self, t):
        """Net cost assigned to the estate at settlement."""
        return self.maturity(t) * (self.as_total_cost(t) + self.as_cost_maturity(t))
