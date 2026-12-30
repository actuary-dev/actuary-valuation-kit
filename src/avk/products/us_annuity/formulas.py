"""United States annuities. One method = one projected column; docs/united-states.md gives the
rule and the formula of each step.

`US_FIXED_ANNUITY`: a single premium grows at a guaranteed rate for some years and then at a rate
declared each year, not below a minimum. The holder may surrender it, more often when new money
earns more. `US_INCOME_ANNUITY`: the immediate annuity with the United States reserve added.

Both hold the reserve of the Standard Valuation Law (`formula_reserve`), which has its own mortality
and interest. The bases project the cashflows: `reserving` with margins, `be` without.
"""

from avk.model.lang import (
    Component,
    SavingsProduct,
    by_basis,
    clip,
    curve,
    floor,
    if_,
    int_axis,
    keymap,
    nxt,
    override,
    param,
    prev,
    scen,
    table,
)
from avk.products.common.case_shocks import ExpenseInflation, RateShocks
from avk.products.common.ledger import AccountLedger
from avk.products.immediate_annuity.formulas import AnnuitantMortality, ImmediateAnnuity


class FutureImprovement(Component):
    """Mortality that falls each year after the valuation date."""

    REQUIRES = ("mortality_rate",)

    improvement = param("future_mortality_improvement")

    def improved_rate(self, t):
        """The yearly rate, reduced once for each full year since the valuation date. A negative
        improvement raises it, to 1 at most."""
        return min(1.0, self.mortality_rate(t) * (1 - self.improvement) ** ((t - 1) // 12))


class HolderMortality(RateShocks, FutureImprovement):
    """The mortality of the holders of a contract that ends after a term and not at an age."""

    holder_mortality = table(
        "annuitant_mortality",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )
    mad_mortality = by_basis(reserving=param("prudent_margin_mortality"), be=0.0)

    def policy_month(self, t):
        """Months since the contract started: those already elapsed plus the projection month."""
        return self.policy.Duration_in_Months + t

    def age(self, t):
        """Age at the start plus completed contract years."""
        return self.policy.Age_at_Entry + (self.policy_month(t) - 1) // 12

    def mortality_rate(self, t):
        """The yearly table rate with the case shock, loaded by (1 + margin), from 0 to 1."""
        return min(
            clip(
                (
                    self.holder_mortality[self.age(t), self.policy.Gender_Code]
                    + self.mortality_add[t]
                )
                * self.mortality_mult[t],
                0.0,
                1.0,
            )
            * (1 + self.mad_mortality),
            1.0,
        )

    def q(self, t):
        """The monthly rate; none at the valuation instant."""
        return (1 - (1 - self.improved_rate(t)) ** (1 / 12)) * (t > 0)


class ImprovingMortality(AnnuitantMortality, FutureImprovement):
    """The immediate annuity's mortality, falling each year after the valuation date."""

    @override
    def q(self, t):
        """The monthly rate; none at the valuation instant."""
        return (1 - (1 - self.improved_rate(t)) ** (1 / 12)) * (t > 0)


class StatutoryBasis(Component):
    """The mortality and interest that the valuation law sets for each contract."""

    REQUIRES = ("age", "policy_month")

    rates = table(
        "us_annuity_valuation_mortality",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )
    scale = table(
        "us_annuity_mortality_improvement",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )
    base_year = param("valuation_mortality_year")

    def statutory_mortality_rate(self, t):
        """The yearly rate of the table, improved to the calendar year in which the contract year
        starts, rounded to a millionth and never above 1."""
        return min(
            1.0,
            floor(
                self.rates[self.age(t), self.policy.Gender_Code]
                * (1 - self.scale[self.age(t), self.policy.Gender_Code])
                ** (self.policy.Issue_Year + (self.policy_month(t) - 1) // 12 - self.base_year)
                * 1e6
                + 0.5
            )
            / 1e6,
        )

    def statutory_q(self, t):
        """The monthly rate."""
        return 1 - (1 - self.statutory_mortality_rate(t)) ** (1 / 12)

    def valuation_rate_at_issue(self, t):
        """The yearly valuation rate, fixed when the contract was issued."""
        return self.policy.Valuation_Rate

    def statutory_discount(self, t):
        """One month's discount at the valuation rate of the year of issue."""
        return (1 + self.valuation_rate_at_issue(t)) ** (-1 / 12)


class DeclaredRates(Component):
    """The rate the contract earns: guaranteed, then declared at each anniversary."""

    REQUIRES = ("policy_month",)

    new_money = scen("roi")
    spread = param("crediting_spread")

    def new_money_rate(self, t):
        """The yearly rate on new investments."""
        return (1 + self.new_money[t]) ** 12 - 1

    def guarantee_month(self, t):
        """The last month of the guarantee."""
        return 12 * self.policy.Guarantee_Years

    def last_month(self, t):
        """The month at whose end the contract ends."""
        return 12 * self.policy.Contract_Years

    def in_guarantee(self, t):
        """1 in a month whose rate was guaranteed at issue."""
        return self.policy_month(t) <= self.guarantee_month(t)

    def credited_rate(self, t):
        """The yearly rate credited in the month."""
        return if_(
            self.in_guarantee(t) + (t == 0) > 0,
            self.policy.Credited_Rate,
            if_(
                (self.policy_month(t) - 1) % 12 == 0,
                max(self.policy.Minimum_Rate, self.new_money_rate(t) - self.spread),
                prev(self.credited_rate, self.policy.Credited_Rate),
            ),
        )


class FixedAccount(Component):
    """What the shared account ledger needs: nothing is paid in or taken out."""

    REQUIRES = ("credited_rate",)

    def opening_account(self, t):
        """The account at the valuation date, from the policy file."""
        return self.policy.Account_Value

    def account_deposit(self, t):
        """No later premium."""
        return 0.0

    def account_charge(self, t):
        """No charge to the account."""
        return 0.0

    def account_crediting_rate(self, t):
        """The month's interest."""
        return ((1 + self.credited_rate(t)) ** (1 / 12) - 1) * (t > 0)

    def account_withdrawal(self, t):
        """No partial withdrawal."""
        return 0.0


class FixedExits(RateShocks):
    """Deaths, surrenders that answer to interest rates, and the end of the contract."""

    REQUIRES = (
        "q",
        "policy_month",
        "guarantee_month",
        "last_month",
        "credited_rate",
        "new_money_rate",
    )

    surrender_rates = table(
        "surrender_rates_us_fixed_annuity",
        value="Surrender Rate",
        axes=(
            int_axis("contract_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    surrender_charges = table(
        "surrender_charges_us_fixed_annuity",
        value="Surrender Charge",
        axes=(
            int_axis("contract_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    guarantee_end_surrenders = table(
        "guarantee_end_surrenders_us_fixed_annuity",
        axes=(
            int_axis("guarantee_end_row", below="clamp", above="clamp"),
            keymap("Guarantee_Years", unknown="error", above="error"),
        ),
    )
    mad_lapse = by_basis(reserving=param("prudent_margin_lapse"), be=0.0)
    response = param("rate_response")
    threshold = param("rate_threshold")
    deterrent = param("charge_deterrent")
    maximum = param("surrender_rate_maximum")

    def contract_year(self, t):
        """Contract year, from 1."""
        return (self.policy_month(t) - 1) // 12 + 1

    def guarantee_end_row(self, t):
        """The extra rate at the end of the guarantee is in the table's first year."""
        return 1

    def surrender_charge(self, t):
        """The share of the account kept on surrender: none from the end of the guarantee."""
        return self.surrender_charges[self.contract_year(t), self.policy.Distribution_Channel] * (
            self.policy_month(t) < self.guarantee_month(t)
        )

    def base_surrender_rate(self, t):
        """The yearly rate of the table with the case shock, loaded by the margin."""
        return clip(
            (
                self.surrender_rates[self.contract_year(t), self.policy.Distribution_Channel]
                + self.lapse_add[t]
            )
            * self.lapse_mult[t],
            max(
                0.0,
                self.surrender_rates[self.contract_year(t), self.policy.Distribution_Channel]
                - self.lapse_maximum_decrease[t],
            ),
            1.0,
        ) * (1 + self.mad_lapse)

    def surrender_rate(self, t):
        """The yearly rate: higher when new money earns more than the contract by more than the
        threshold, less so while a surrender charge holds the money."""
        return min(
            self.maximum,
            self.base_surrender_rate(t)
            + self.response
            * max(0.0, self.new_money_rate(t) - self.credited_rate(t) - self.threshold)
            * max(0.0, 1 - self.deterrent * self.surrender_charge(t)),
        )

    def w(self, t):
        """The monthly rate, with the extra rate in the last month of the guarantee; none in the
        contract's last month or at the valuation instant."""
        return (
            1
            - (1 - self.surrender_rate(t)) ** (1 / 12)
            * (
                1
                - self.guarantee_end_surrenders[
                    self.guarantee_end_row(t), self.policy.Guarantee_Years
                ]
                * (self.policy_month(t) == self.guarantee_month(t))
            )
        ) * ((t > 0) * (self.policy_month(t) < self.last_month(t)))

    def lives_begin(self, t):
        """Contracts at the start of the month: all of them at the valuation date."""
        return prev(self.lives_end, 1.0)

    def deaths(self, t):
        """Deaths in the month."""
        return self.lives_begin(t) * self.q(t)

    def surrenders(self, t):
        """Surrenders at the end of the month, by the survivors."""
        return (self.lives_begin(t) - self.deaths(t)) * self.w(t)

    def contract_ends(self, t):
        """Every contract still there ends with its last month."""
        return (self.lives_begin(t) - self.deaths(t) - self.surrenders(t)) * (
            self.policy_month(t) == self.last_month(t)
        )

    def lives_end(self, t):
        """Contracts at the end of the month, floored at zero."""
        return max(
            self.lives_begin(t) - self.deaths(t) - self.surrenders(t) - self.contract_ends(t), 0.0
        )


class FixedCashflows(RateShocks, ExpenseInflation):
    """Benefits at the end of the month, expenses at its start, and their value."""

    REQUIRES = (
        "account_begin",
        "account_end",
        "surrender_charge",
        "lives_begin",
        "lives_end",
        "deaths",
        "surrenders",
        "contract_ends",
    )

    maintenance = param("maintenance_expense")
    account_share = param("account_expense")
    mad_expense = by_basis(reserving=param("prudent_margin_expense"), be=0.0)
    valuation_rate = by_basis(reserving=scen("vroi"), be=scen("reference_forward"))
    # The curve the scenario generator reads for the interest variables.
    interest_curve = curve("interest_rates")

    def surrender_value_pp(self, t):
        """What a contract pays on surrender at the end of the month."""
        return self.account_end(t) * (1 - self.surrender_charge(t))

    def surrender_value(self, t):
        """The surrender value of the contracts in force."""
        return self.surrender_value_pp(t) * self.lives_end(t)

    def death_benefits(self, t):
        """The account on each death."""
        return self.account_end(t) * self.deaths(t)

    def surrender_benefits(self, t):
        """The surrender value on each surrender."""
        return self.surrender_value_pp(t) * self.surrenders(t)

    def maturity_benefits(self, t):
        """The account of each contract that ends."""
        return self.account_end(t) * self.contract_ends(t)

    def benefits(self, t):
        """All that is paid to the holders in the month."""
        return self.death_benefits(t) + self.surrender_benefits(t) + self.maturity_benefits(t)

    def expenses(self, t):
        """A twelfth of the yearly amount, with inflation, and of the yearly share of the account,
        loaded by the margin."""
        return (
            (
                (self.maintenance + self.expense_add[t])
                * self.expense_mult[t]
                * self.inflation_factor(t)
                + self.account_share * self.account_begin(t)
            )
            * (1 + self.mad_expense)
            / 12
            * self.lives_begin(t)
            * (t > 0)
        )

    def outgo_at_start(self, t):
        """Outgo at the start of the month."""
        return self.expenses(t)

    def outgo_at_end(self, t):
        """Outgo at the end of the month."""
        return self.benefits(t)

    def discount_rate(self, t):
        """The basis's monthly rate: VROI on reserving, the reference forward rate on BE."""
        return self.valuation_rate[t]

    def value_of_outgo(self, t):
        """The value, at the start of the month, of its outgo and all later outgo."""
        return self.outgo_at_start(t) + (self.outgo_at_end(t) + nxt(self.value_of_outgo, 0.0)) / (
            1 + self.discount_rate(t)
        )

    def reserve(self, t):
        """The value of all outgo after the month."""
        return nxt(self.value_of_outgo, 0.0)


class FixedReserve(Component):
    """The reserve of the Standard Valuation Law, section 5a, for each 1 of account: the greatest
    value of the guaranteed benefits up to the end of a later contract year."""

    REQUIRES = (
        "policy_month",
        "in_guarantee",
        "last_month",
        "credited_rate",
        "surrender_charge",
        "statutory_q",
        "statutory_discount",
        "account_end_in_force",
    )

    def year_end(self, t):
        """1 in the last month of a contract year."""
        return self.policy_month(t) % 12 == 0

    def guaranteed_rate(self, t):
        """The yearly rate guaranteed at issue for the month."""
        return if_(self.in_guarantee(t), self.policy.Credited_Rate, self.policy.Minimum_Rate)

    def value_through_month(self, t):
        """The value at the start of the month when the issue guarantee applies from here on."""
        return (
            self.statutory_discount(t)
            * (1 + self.guaranteed_rate(t)) ** (1 / 12)
            * (self.statutory_q(t) + (1 - self.statutory_q(t)) * self.value_at_guarantee(t))
        )

    def value_at_guarantee(self, t):
        """The value at the end of the month on the issue guarantee: the greater of surrender and
        waiting at a year end, the whole account when the contract ends."""
        return if_(
            self.policy_month(t) >= self.last_month(t),
            1.0,
            max(
                (1 - self.surrender_charge(t)) * self.year_end(t),
                nxt(self.value_through_month, 0.0),
            ),
        )

    def declared_through_month(self, t):
        """The value at the start of the month at the rate declared for the contract year."""
        return (
            self.statutory_discount(t)
            * (1 + self.credited_rate(t)) ** (1 / 12)
            * (self.statutory_q(t) + (1 - self.statutory_q(t)) * self.value_when_declared(t))
        )

    def value_when_declared(self, t):
        """The value at the end of the month: the declared rate holds until the year ends."""
        return if_(
            self.year_end(t),
            self.value_at_guarantee(t),
            nxt(self.declared_through_month, 0.0),
        )

    def formula_reserve(self, t):
        """The reserve of the contracts in force, never below their surrender value."""
        return self.account_end_in_force(t) * max(
            1 - self.surrender_charge(t), self.value_when_declared(t)
        )


class FixedAnnuity(
    HolderMortality,
    StatutoryBasis,
    DeclaredRates,
    FixedAccount,
    FixedExits,
    AccountLedger,
    FixedCashflows,
    FixedReserve,
    SavingsProduct,
):
    """The fixed annuity: the shared account ledger with its own rates, exits and reserve."""

    CODE, LABEL, BASES = (
        "US_FIXED_ANNUITY",
        "United States fixed annuity with a guaranteed rate",
        ("reserving", "be"),
    )
    FIELDS = (
        "Age_at_Entry",
        "Gender_Code",
        "Distribution_Channel",
        "Duration_in_Months",
        "Account_Value",
        "Credited_Rate",
        "Minimum_Rate",
        "Guarantee_Years",
        "Contract_Years",
        "Issue_Year",
        "Valuation_Rate",
    )
    valuation_rates = table("us_fixed_annuity_valuation_rates", axes=())

    def premium_income(self, t):
        """The single premium was paid before the valuation date."""
        return 0.0

    def acquisition_cost(self, t):
        """The costs of the sale were paid before the valuation date."""
        return 0.0

    def expense_outgo(self, t):
        """The savings family's expense port."""
        return self.expenses(t)

    def benefit_outgo(self, t):
        """The savings family's benefit port."""
        return self.benefits(t)


class IncomeReserve(Component):
    """The reserve of the Standard Valuation Law for each 1 of monthly income: a guarantee has no
    choice in it, so the greatest value is the value of all payments."""

    REQUIRES = (
        "policy_month",
        "terminal_month",
        "guaranteed",
        "in_advance",
        "alive_end",
        "certain_end",
        "statutory_q",
        "statutory_discount",
        "payment_amount",
        "payments",
    )

    def certain_through_month(self, t):
        """The value at the start of the month of its guaranteed payment and the later ones."""
        return self.statutory_discount(t) * self.certain_value(t) + self.guaranteed(t) * if_(
            self.in_advance(t) > 0, 1.0, self.statutory_discount(t)
        )

    def certain_value(self, t):
        """The value of the guaranteed payments after the month."""
        return nxt(self.certain_through_month, 0.0)

    def life_through_month(self, t):
        """The same for the payments that need the annuitant to live."""
        return (
            (1 - self.guaranteed(t)) * if_(self.in_advance(t) > 0, 1.0, self.statutory_step(t))
            + self.statutory_step(t) * self.life_value(t)
        ) * (self.policy_month(t) <= self.terminal_month(t))

    def statutory_step(self, t):
        """One month's discount and survival."""
        return self.statutory_discount(t) * (1 - self.statutory_q(t))

    def life_value(self, t):
        """The value, for a living annuitant, of the payments after the guarantee."""
        return nxt(self.life_through_month, 0.0)

    def formula_reserve(self, t):
        """The reserve of the contracts in force."""
        return self.payment_amount(t) * (
            self.alive_end(t) * (self.certain_value(t) + self.life_value(t))
            + self.certain_end(t) * self.certain_value(t)
        )

    def benefits(self, t):
        """All that is paid to the holders in the month."""
        return self.payments(t)

    def surrender_value(self, t):
        """An income that has started has no surrender value."""
        return 0.0


class IncomeAnnuity(ImprovingMortality, StatutoryBasis, IncomeReserve, ImmediateAnnuity):
    """The immediate annuity with improving mortality and the United States reserve."""

    CODE, LABEL, BASES = (
        "US_INCOME_ANNUITY",
        "United States immediate annuity",
        ("reserving", "be"),
    )
    FIELDS = (*ImmediateAnnuity.FIELDS, "Issue_Year", "Valuation_Rate")
    # Preparation reads the four published rates of the quarter of issue.
    rate_a = table("us_income_annuity_valuation_rates", axes=())
    rate_b = table("us_income_annuity_valuation_rates/b", axes=())
    rate_c = table("us_income_annuity_valuation_rates/c", axes=())
    rate_d = table("us_income_annuity_valuation_rates/d", axes=())


class IncomeBenefits(IncomeAnnuity):
    """The income annuity with the timing split for the two reserve tests."""

    def benefits_in_advance(self, t):
        """Payments made at the start of the month, without expenses."""
        return self.payments(t) * self.in_advance(t)

    def benefits_in_arrears(self, t):
        """Payments due at month end, before aggregation."""
        return self.payments(t) * (1 - self.in_advance(t))
