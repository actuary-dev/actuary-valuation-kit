"""Reversionary, interim and terminal bonuses and guaranteed contract benefits."""

from avk.model.lang import Component, clip, floor, if_, int_axis, keymap, on, prev, table


class Bonus(Component):
    """Vesting and benefits per policy on each basis."""

    REQUIRES = (
        "as_close",
        "as_expected",
        "bonus_vests",
        "completed_years",
        "in_projection",
        "maturity",
        "paid_up_status",
        "policy_month",
        "premiums_paid",
    )

    terminal_in_force = table(
        "par_bonus_scales/terminal_in_force",
        axes=(
            int_axis("completed_years", below="clamp", above="clamp"),
            keymap("Variant_Id", unknown="error", above="error"),
        ),
    )

    def rb_rate_basis(self, t):
        """Annual rate chosen for the best-estimate basis."""
        return if_(
            self.policy.B_bonus_mode == 1, self.policy.B_rate_be_derived, self.policy.B_rate_be
        )

    @on("reserving", overrides="rb_rate_basis")
    def rb_rate_basis_reserving(self, t):
        """Annual rate projected for valuation."""
        return self.policy.B_rate_reserving

    @on("mc", overrides="rb_rate_basis")
    def rb_rate_basis_mc(self, t):
        """Annual rate projected on the market-consistent basis."""
        return self.policy.B_rate_mc

    def rb_rate(self, t):
        """Annual bonus rate applicable within the projected premium-paying contract."""
        return if_(
            t > 0 and self.in_projection(t) and self.paid_up_status(t) == 0,
            self.rb_rate_applied(t),
            0,
        )

    def rb_open(self, t):
        """Vested bonus brought forward into the month."""
        return prev(self.rb_vested, self.policy.Vested_Bonus)

    def rb_vesting(self, t):
        """Compound bonus declared at this policy anniversary."""
        return self.bonus_vests(t) * self.rb_rate(t) * (self.policy.Sum_Assured + self.rb_open(t))

    def rb_vested(self, t):
        """Vested bonus after any declaration in the current month."""
        return self.rb_open(t) + self.rb_vesting(t)

    def interim_bonus(self, t):
        """Pro-rated unvested bonus payable on death when the variant provides it."""
        return (
            self.rb_rate(t)
            * (self.policy.Sum_Assured + self.rb_open(t))
            * (max(self.policy_month(t) - 1, 0) % 12)
            / 12
            * self.policy.V_interim_bonus_on
        )

    def tb_rate(self, t):
        """Terminal bonus rate on vested amounts for an active contract."""
        return if_(
            self.completed_years(t) < self.policy.V_terminal_bonus_first_year,
            0,
            self.terminal_in_force[self.completed_years(t), self.policy.Variant_Id],
        )

    def terminal_bonus(self, t):
        """Terminal bonus on the end-of-month vested bonus."""
        return self.tb_rate(t) * self.rb_vested(t)

    def sa_on_death(self, t):
        """Death sum assured with the premium multiple and paid-premium floors."""
        return max(
            self.policy.Sum_Assured,
            self.policy.Death_Benefit_Multiple * self.policy.Annualised_Premium,
            self.policy.R_death_premium_floor * self.premiums_paid(t),
        )

    def death_benefit(self, t):
        """Death payment per active policy, including the applicable bonuses."""
        return (
            self.sa_on_death(t)
            + self.rb_open(t)
            + self.interim_bonus(t)
            + self.tb_rate(t) * self.rb_open(t)
        )

    def maturity_benefit(self, t):
        """Active policy payment in the contractual maturity month."""
        return self.maturity(t) * (self.guaranteed_benefit(t) + self.terminal_bonus(t))

    def guaranteed_benefit(self, t):
        """Basic sum assured and vested bonus per active policy."""
        return self.policy.Sum_Assured + self.rb_vested(t)

    def declarations(self, t):
        """Count of projected anniversaries with a declaration."""
        return if_(
            self.paid_up_status(t),
            0,
            max(
                0,
                min(self.completed_years(t), self.policy.Policy_Term)
                - self.policy.Duration_in_Months // 12,
            ),
        )

    def rb_closed_form(self, t):
        """Vested bonus obtained independently by compound growth from valuation."""
        return (self.policy.Sum_Assured + self.policy.Vested_Bonus) * (
            1 + self.rb_rate_basis(t)
        ) ** self.declarations(t) - self.policy.Sum_Assured

    def bonus_experience(self, t):
        """Investment experience before declaration as a share of the opening guarantee."""
        return (
            prev(self.as_close, self.policy.Opening_Asset_Share)
            - prev(self.as_expected, self.policy.Opening_Asset_Share)
        ) / (self.policy.Sum_Assured + self.rb_open(t))

    @on("reserving", overrides="bonus_experience")
    def bonus_experience_reserving(self, t):
        """Reserving uses the prescribed valuation bonus rate."""
        return 0.0

    @on("mc", overrides="bonus_experience")
    def bonus_experience_mc(self, t):
        """The certainty-equivalent basis uses its own base rate."""
        return 0.0

    def rb_rate_prior(self, t):
        """Rate in force before this month's declaration."""
        return if_(t == 0, self.rb_rate_basis(t), prev(self.rb_rate_held, 0))

    def rb_rate_target(self, t):
        """Base rate adjusted for the investment gain or loss."""
        return self.rb_rate_basis(t) + self.policy.B_rule_sensitivity * self.bonus_experience(t)

    def rb_rate_change(self, t):
        """Proposed change bounded by the cut and rise settings, then rounded to the step."""
        return self.policy.B_rule_rate_step * floor(
            clip(
                self.rb_rate_target(t) - self.rb_rate_prior(t),
                -self.policy.B_rule_max_cut,
                self.policy.B_rule_max_rise,
            )
            / self.policy.B_rule_rate_step
            + 0.5
        )

    def rb_rate_declared(self, t):
        """Rate available for declaration after applying its floor and cap."""
        return clip(
            self.rb_rate_prior(t) + self.rb_rate_change(t),
            self.policy.B_rule_rate_floor,
            self.policy.B_rule_rate_cap,
        )

    def rb_rate_held_value(self, t):
        """Apply the rule at an anniversary and carry the rate between anniversaries."""
        return if_(
            self.policy.B_dynamic_bonus == 1 and self.bonus_vests(t),
            self.rb_rate_declared(t),
            self.rb_rate_prior(t),
        )

    @on("reserving", overrides="rb_rate_held_value")
    def rb_rate_held_reserving(self, t):
        """Hold the valuation bonus rate."""
        return self.rb_rate_basis(t)

    @on("mc", overrides="rb_rate_held_value")
    def rb_rate_held_mc(self, t):
        """Hold the market-consistent base rate."""
        return self.rb_rate_basis(t)

    def rb_rate_held(self, t):
        """Closing declaration rate, carried into the next month."""
        return self.rb_rate_held_value(t)

    def rb_rate_applied(self, t):
        """Use the dynamic rate when the best-estimate rule is enabled."""
        return if_(self.policy.B_dynamic_bonus == 1, self.rb_rate_held(t), self.rb_rate_basis(t))

    @on("reserving", overrides="rb_rate_applied")
    def rb_rate_applied_reserving(self, t):
        """Use the prescribed valuation bonus rate."""
        return self.rb_rate_basis(t)

    @on("mc", overrides="rb_rate_applied")
    def rb_rate_applied_mc(self, t):
        """Use the market-consistent base rate."""
        return self.rb_rate_basis(t)

    def rb_growth_index(self, t):
        """Compound growth index of the successive rates actually vested."""
        return prev(self.rb_growth_index, 1) * (1 + self.bonus_vests(t) * self.rb_rate(t))

    def rb_closed_form_dynamic(self, t):
        """P18 compound check for variable declarations."""
        return if_(
            self.policy.B_dynamic_bonus == 1,
            (self.policy.Sum_Assured + self.policy.Vested_Bonus) * self.rb_growth_index(t)
            - self.policy.Sum_Assured,
            self.rb_closed_form(t),
        )

    @on("reserving", overrides="rb_closed_form_dynamic")
    def rb_closed_form_dynamic_reserving(self, t):
        """The reserving compound check uses the prescribed rate."""
        return self.rb_closed_form(t)

    @on("mc", overrides="rb_closed_form_dynamic")
    def rb_closed_form_dynamic_mc(self, t):
        """The market-consistent compound check uses the static rate."""
        return self.rb_closed_form(t)

    def rb_rate_static(self, t):
        """Base rate applicable to an active contract on the static projection."""
        return if_(
            t > 0 and self.in_projection(t) and self.paid_up_status(t) == 0,
            self.rb_rate_basis(t),
            0,
        )

    def rb_open_static(self, t):
        """Opening vested bonus under the base rate."""
        return prev(self.rb_vested_static, self.policy.Vested_Bonus)

    def rb_vesting_static(self, t):
        """Vesting at the base rate before best-estimate management actions."""
        return (
            self.bonus_vests(t)
            * self.rb_rate_static(t)
            * (self.policy.Sum_Assured + self.rb_open_static(t))
        )

    def rb_vested_static(self, t):
        """Closing vested bonus under the base rate."""
        return self.rb_open_static(t) + self.rb_vesting_static(t)

    def interim_bonus_static(self, t):
        """Interim bonus on the static projection."""
        return (
            self.rb_rate_static(t)
            * (self.policy.Sum_Assured + self.rb_open_static(t))
            * (max(self.policy_month(t) - 1, 0) % 12)
            / 12
            * self.policy.V_interim_bonus_on
        )

    def terminal_bonus_static(self, t):
        """Terminal bonus on the static vested amount."""
        return self.tb_rate(t) * self.rb_vested_static(t)

    def death_benefit_static(self, t):
        """Active death benefit under the base rate."""
        return (
            self.sa_on_death(t)
            + self.rb_open_static(t)
            + self.interim_bonus_static(t)
            + self.tb_rate(t) * self.rb_open_static(t)
        )

    def guaranteed_benefit_static(self, t):
        """Active guarantee under the base rate."""
        return self.policy.Sum_Assured + self.rb_vested_static(t)

    def maturity_benefit_static(self, t):
        """Active maturity benefit under the base rate."""
        return self.maturity(t) * (
            self.guaranteed_benefit_static(t) + self.terminal_bonus_static(t)
        )
