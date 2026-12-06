"""Monthly mortality and discontinuance of active and reduced paid-up lives."""

from avk.model.lang import (
    Component,
    by_basis,
    clip,
    if_,
    int_axis,
    keymap,
    on,
    param,
    prev,
    run_param,
    table,
)


class Decrements(Component):
    """Rates, population transfers, and exits by projection basis."""

    REQUIRES = (
        "age",
        "completed_years",
        "in_projection",
        "maturity",
        "policy_month",
        "policy_year",
        "ppt_months",
        "premium_due",
        "rb_rate_basis",
        "rb_rate_held",
    )

    mortality = table(
        "mortality",
        axes=(
            int_axis("mortality_age", below="clamp", above="clamp"),
            keymap("Mortality_Column", unknown="error", above="error"),
        ),
    )
    discontinuance = table(
        "lapse_rates_par",
        value="rate",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    mortality_experience_pct = param("mortality_experience_pct")
    female_setback_years = param("female_setback_years")
    smoker_loading = param("smoker_loading")
    mortality_margin = by_basis(reserving=param("reserving_margin_mortality"), be=0, mc=0)
    lapse_margin = by_basis(reserving=param("reserving_margin_lapse"), be=0, mc=0)
    paid_up_surrender_rate = param("paid_up_surrender_rate")
    dyn_lapse_cut_slope = param("dyn_lapse_cut_slope")
    dyn_lapse_rise_slope = param("dyn_lapse_rise_slope")
    dyn_lapse_mult_floor = param("dyn_lapse_mult_floor")
    dyn_lapse_mult_cap = param("dyn_lapse_mult_cap")
    cash_take_up = param("cash_take_up")
    stress_on = by_basis(reserving=0, be=1, mc=1)
    mortality_mult = run_param("mortality_mult", monthly=True)
    mortality_add = run_param("mortality_add", monthly=True)
    lapse_mult = run_param("lapse_mult", monthly=True)

    def mortality_age(self, t):
        """Attained age after the female setback, within the mortality scale."""
        return clip(
            self.age(t) - self.female_setback_years * (self.policy.Gender_Code == 1), 1, 115
        )

    def q_base(self, t):
        """Annual mortality including experience, smoking and individual rating."""
        return (
            self.mortality[self.mortality_age(t), self.policy.Mortality_Column]
            * self.mortality_experience_pct
            * if_(self.policy.Smoker_Code == 1, self.smoker_loading, 1)
            * self.policy.EMR
        )

    def q_annual(self, t):
        """Annual mortality with the relevant margin or stress."""
        return min(
            0.999,
            self.q_base(t) * if_(self.stress_on, self.mortality_mult[t], 1 + self.mortality_margin)
            + if_(
                self.completed_years(t) * 12 < self.policy.Flat_Extra_Term_Months,
                self.policy.Flat_Extra / 1000,
                0,
            )
            + self.stress_on * self.mortality_add[t],
        )

    def q_monthly(self, t):
        """Monthly mortality on the basis."""
        return 1 - (1 - self.q_annual(t)) ** (1 / 12)

    def lapse_factor(self, t):
        """Multiplier for the reserving margin or the best-estimate stress."""
        return if_(self.stress_on, self.lapse_mult[t], 1 + self.lapse_margin)

    def bonus_cut(self, t):
        """Base rate less the declaration in force at the opening of the month."""
        return if_(t == 0, 0, self.rb_rate_basis(t) - prev(self.rb_rate_held, 0))

    def lapse_dyn_mult(self, t):
        """Bounded policyholder response to the most recent declaration."""
        return if_(
            self.policy.B_dynamic_lapses == 1,
            clip(
                1
                + self.dyn_lapse_cut_slope * max(0, self.bonus_cut(t))
                - self.dyn_lapse_rise_slope * max(0, -self.bonus_cut(t)),
                self.dyn_lapse_mult_floor,
                self.dyn_lapse_mult_cap,
            ),
            1.0,
        )

    @on("reserving", overrides="lapse_dyn_mult")
    def lapse_dyn_mult_reserving(self, t):
        """Reserving discontinuance uses its prescribed assumptions."""
        return 1.0

    @on("mc", overrides="lapse_dyn_mult")
    def lapse_dyn_mult_mc(self, t):
        """Market-consistent discontinuance uses the static best-estimate assumptions."""
        return 1.0

    def lapse_annual(self, t):
        """Annual discontinuance for the distribution channel and policy year."""
        return (
            self.discontinuance[self.policy_year(t), self.policy.Distribution_Channel]
            * self.lapse_factor(t)
            * self.lapse_dyn_mult(t)
        )

    def lapse_per_instalment(self, t):
        """Discontinuance probability over one modal payment interval."""
        return 1 - (1 - min(self.lapse_annual(t), 0.99)) ** (self.policy.Instalment_Gap / 12)

    def pup_surrender_monthly(self, t):
        """Monthly surrender probability on lives with no further premiums."""
        return 1 - (
            1
            - min(self.paid_up_surrender_rate * self.lapse_factor(t) * self.lapse_dyn_mult(t), 0.99)
        ) ** (1 / 12)

    def before_paid_up_years(self, t):
        """Whether premiums precede the qualifying period for paid-up value."""
        return (self.policy_month(t) - 1) // 12 < self.policy.R_paid_up_years

    def active_begin(self, t):
        """Active lives at the opening of the month."""
        return prev(self.active_end, (self.policy.Policy_Status == 0) + self.policy.Is_Revived)

    def paid_up_begin(self, t):
        """Reduced paid-up lives at the opening of the month."""
        return prev(self.paid_up_end, self.policy.Is_Paid_Up)

    def deaths_active(self, t):
        """Deaths on opening active lives."""
        return self.active_begin(t) * self.q_monthly(t) * self.in_projection(t) * (t > 0)

    def deaths_paid_up(self, t):
        """Deaths on opening reduced paid-up lives."""
        return self.paid_up_begin(t) * self.q_monthly(t) * self.in_projection(t) * (t > 0)

    def discontinuing(self, t):
        """Premium cessations on active lives surviving death in a due month."""
        return (
            (self.active_begin(t) - self.deaths_active(t))
            * self.lapse_per_instalment(t)
            * self.premium_due(t)
        )

    def lapses_nv(self, t):
        """Discontinuances before the qualifying period for paid-up value."""
        return self.discontinuing(t) * self.before_paid_up_years(t)

    def surrenders_active(self, t):
        """Cash surrenders by active lives during and after the payment period."""
        return self.discontinuing(t) * if_(
            self.before_paid_up_years(t), 0, self.cash_take_up
        ) + if_(
            t > 0 and self.in_projection(t) and self.policy_month(t) > self.ppt_months(t),
            (self.active_begin(t) - self.deaths_active(t)) * self.pup_surrender_monthly(t),
            0,
        )

    def conversions(self, t):
        """Discontinuances becoming reduced paid-up contracts."""
        return self.discontinuing(t) * if_(self.before_paid_up_years(t), 0, 1 - self.cash_take_up)

    def surrenders_paid_up(self, t):
        """Cash surrenders by reduced paid-up lives surviving death."""
        return (
            (self.paid_up_begin(t) - self.deaths_paid_up(t))
            * self.pup_surrender_monthly(t)
            * self.in_projection(t)
            * (t > 0)
        )

    def active_before_maturity(self, t):
        """Active lives remaining after death and discontinuance."""
        return (
            self.active_begin(t)
            - self.deaths_active(t)
            - self.surrenders_active(t)
            - self.conversions(t)
            - self.lapses_nv(t)
        )

    def paid_up_before_maturity(self, t):
        """Paid-up lives after death, surrender and conversion."""
        return (
            self.paid_up_begin(t)
            - self.deaths_paid_up(t)
            - self.surrenders_paid_up(t)
            + self.conversions(t)
        )

    def maturities_active(self, t):
        """Active lives settling at maturity."""
        return self.maturity(t) * (t > 0) * self.active_before_maturity(t)

    def maturities_paid_up(self, t):
        """Paid-up lives settling at maturity."""
        return self.maturity(t) * (t > 0) * self.paid_up_before_maturity(t)

    def active_end(self, t):
        """Active lives after all decrements and transfers this month."""
        return self.active_before_maturity(t) - self.maturities_active(t)

    def paid_up_end(self, t):
        """Reduced paid-up lives after all decrements and transfers this month."""
        return self.paid_up_before_maturity(t) - self.maturities_paid_up(t)

    def in_force_end(self, t):
        """Total closing lives on this basis."""
        return self.active_end(t) + self.paid_up_end(t)

    def exits(self, t):
        """Total deaths, cash surrenders, maturities and lapses without value."""
        return (
            self.deaths_active(t)
            + self.deaths_paid_up(t)
            + self.surrenders_active(t)
            + self.surrenders_paid_up(t)
            + self.lapses_nv(t)
            + self.maturities_active(t)
            + self.maturities_paid_up(t)
        )

    def exits_cumulative(self, t):
        """Cumulative exits since the valuation date."""
        return prev(self.exits_cumulative, 0) + self.exits(t)

    def decrement_identity(self, t):
        """Opening policy mass accounted for by cumulative exits and closing lives."""
        return self.exits_cumulative(t) + self.in_force_end(t)

    def active_share(self, t):
        """Proportion of opening in-force lives in the active population."""
        return if_(
            prev(self.in_force_end, 0) <= 0,
            0,
            prev(self.active_end, 0) / max(prev(self.in_force_end, 0), 1e-300),
        )
