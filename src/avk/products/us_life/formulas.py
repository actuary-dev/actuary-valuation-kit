"""United States life insurance (US_TERM, US_WHOLE_LIFE). One method = one projected column.

Level term: the premium is level for 10, 20 or 30 policy years, then rises every year with the
attained age until cover ends. An extra lapse falls at the end of the level period and mortality
is higher afterwards. There is no cash value.

Whole life without dividends: level cover to age 121, a level premium for life or for a shorter
term, and the smallest cash value that the Standard Nonforfeiture Law allows.

Both carry the net premium reserve of VM-20 section 3, which has its own prescribed mortality,
interest and lapses. It is projected with the policy, so every past step of a figure can be
read. The projection reads the reserve backwards one policy year at a time; preparation solves
only the net premium at issue. docs/united-states.md states each rule with its source.

The gross premium reserve on the `reserving` and `be` bases, the lives and the cashflows are the
components that the other products share.
"""

from avk.model.lang import (
    Component,
    ProtectionProduct,
    by_basis,
    clip,
    curve,
    if_,
    int_axis,
    keymap,
    nxt,
    override,
    param,
    prev,
    table,
)
from avk.products.common.case_shocks import CaseShocks
from avk.products.common.cashflows import NetCashflows, ValuationInterest
from avk.products.common.decrements import PolicyCalendar
from avk.products.common.lives import LivesAndExits
from avk.products.common.premiums import AccountCashflows, Instalments
from avk.products.common.reserves import PolicyReserves
from avk.products.common.sharing import shares
from avk.products.savings.formulas import Unreinsured


@shares(PolicyCalendar)
class InsuredRates(CaseShocks):
    """Monthly mortality and lapse rates. The reserving basis loads each annual rate by
    (1 + MAD); the best-estimate basis uses the rate without a margin.

    A lapse during the year happens when the next instalment falls due. `year_end_lapse` is an
    extra share of the survivors that leaves at the end of a policy year. The product binds its
    `persistency` table by policy year and channel."""

    REQUIRES = ("selection_factor", "year_end_lapse")
    insured_mortality = table(
        "us_mortality",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Risk_Class", unknown="error", above="error"),
        ),
    )
    mad_mortality = by_basis(reserving=param("prudent_margin_mortality"), be=0.0)
    mad_lapse = by_basis(reserving=param("prudent_margin_lapse"), be=0.0)

    def mortality_rate(self, t):
        """Annual mortality from policy month 1: the table rate of the attained age, times the
        policy's rating and the selection factor, loaded by (1 + MAD), never above 1."""
        return min(
            clip(
                (
                    self.insured_mortality[self.age(t), self.policy.Risk_Class]
                    + self.mortality_add[t]
                )
                * self.mortality_mult[t],
                0.0,
                1.0,
            )
            * self.policy.Mortality_Rating
            * self.selection_factor(t)
            * (self.policy_month(t) > 0)
            * (1 + self.mad_mortality),
            1.0,
        )

    def q(self, t):
        """Monthly mortality, decremented rather than divided; none at the valuation instant."""
        return (1 - (1 - self.mortality_rate(t)) ** (1 / 12)) * (t > 0)

    def lapse_due(self, t):
        """1 in the last month before an instalment falls due, from policy month 1 and never in
        the month cover ends."""
        return (
            (self.policy_month(t) % (12 / self.policy.Premium_Frequency) == 0)
            * (self.policy_month(t) > 0)
            * (self.policy_month(t) < self.term_months(t))
        )

    def lapse_rate(self, t):
        """Annual lapse rate in a month lapses are tested, loaded by (1 + MAD)."""
        return (
            clip(
                (
                    self.persistency[self.policy_year(t), self.policy.Distribution_Channel]
                    + self.lapse_add[t]
                )
                * self.lapse_mult[t],
                max(
                    0.0,
                    self.persistency[self.policy_year(t), self.policy.Distribution_Channel]
                    - self.lapse_maximum_decrease[t],
                ),
                1.0,
            )
            * self.lapse_due(t)
            * (1 + self.mad_lapse)
            * if_(
                self.lapses_after_payment_term,
                1.0,
                self.policy_month(t) <= self.policy.Premium_Payment_Term * 12,
            )
        )

    def w(self, t):
        """Monthly lapse: the year's rate spread over its instalments, then the extra share at
        the end of a policy year; none at month 0."""
        return (
            1
            - (1 - self.lapse_rate(t)) ** (1 / self.policy.Premium_Frequency)
            * (1 - self.year_end_lapse(t) * self.lapse_due(t))
        ) * (t > 0)


@shares(Instalments, AccountCashflows)
class InsuredCashflows(CaseShocks):
    """Premiums, expenses and benefits of a level sum assured. Every item is an expected amount
    for the projected lives; month 0 carries none. The product binds its `commission` table by
    policy year and channel; premium taxes belong in that table."""

    REQUIRES = (
        "annual_premium",
        "cash_value_pp",
        "maturity_benefit_pp",
        "lives_begin",
        "deaths",
        "lapses",
        "maturities",
        "lives_end",
        "inflation_factor",
        "mad_expense",
        "policy_month",
        "policy_year",
        "pv_net_cashflows",
    )

    def premium_pp(self, t):
        """The instalment premium per opening life, before the payment indicator."""
        return self.annual_premium(t) * self.modal_factor(t)

    def premiums(self, t):
        """Instalments falling due, for the opening lives."""
        return self.premium_pp(t) * self.premium_due(t) * self.lives_begin(t)

    def initial_expense(self, t):
        """A fixed amount plus shares of the first annual premium and the sum assured, once, in
        policy month 1: never for policies already in force."""
        return (
            (
                (self.policy.initial_fixed_expense_rate + self.expense_add[t])
                * self.expense_mult[t]
                + self.policy.initial_percent_prem_expense_rate
                * self.expense_mult[t]
                * self.policy.Premium_Amount
                + self.policy.initial_percent_sa_expense_rate
                * self.expense_mult[t]
                * self.policy.Sum_Assured
            )
            * (self.policy_month(t) == 1)
            * self.lives_begin(t)
            * (t > 0)
        )

    def renewal_expense_pp(self, t):
        """The yearly expense of one opening life spread monthly from policy year 2: a fixed
        amount and a share of the annual premium of the policy year while premiums are payable,
        inflated from the valuation date and loaded by the expense margin on the reserving
        basis."""
        return (
            (
                (self.policy.renewal_fixed_expense + self.expense_add[t]) * self.expense_mult[t]
                + self.policy.renewal_percent_prem_expense_rate
                * self.expense_mult[t]
                * self.annual_premium(t)
                * (self.policy_month(t) <= self.policy.Premium_Payment_Term * 12)
            )
            / 12
            * self.inflation_factor(t)
            * (1 + self.mad_expense)
            * (self.policy_year(t) > 1)
            * (t > 0)
        )

    def renewal_expenses(self, t):
        """The renewal expense of the opening lives."""
        return self.renewal_expense_pp(t) * self.lives_begin(t)

    def death_benefit_pp(self, t):
        """The level sum assured."""
        return self.policy.Sum_Assured

    def death_benefits(self, t):
        """The sum assured on each death."""
        return self.death_benefit_pp(t) * self.deaths(t) * (t > 0)

    def surrender_benefits(self, t):
        """The cash value on each surrender."""
        return self.cash_value_pp(t) * self.lapses(t) * (t > 0)

    def maturity_benefits(self, t):
        """The amount paid to the lives still insured when cover ends."""
        return self.maturity_benefit_pp(t) * self.maturities(t) * (t > 0)

    def gross_premium_value(self, t):
        """The value at the end of the month of all later benefits and expenses less premiums,
        for the whole group, positive or negative."""
        return nxt(self.pv_net_cashflows, 0.0)

    def coverage_units(self, t):
        """The sum assured of the lives in force at the end of the month."""
        return self.death_benefit_pp(t) * self.lives_end(t) * (t > 0)


class NetPremiumReserve(Component):
    """The net premium reserve of VM-20 section 3 for one policy in force.

    The product supplies the valuation net premium of the policy year, the prescribed lapse at
    its end, the amount paid when cover ends and the cash value."""

    REQUIRES = (
        "valuation_net_premium",
        "valuation_lapse",
        "maturity_benefit_pp",
        "cash_value_pp",
        "policy_month",
        "policy_year",
        "term_months",
        "age",
        "lives_end",
    )
    valuation_mortality = table(
        "us_valuation_mortality",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Risk_Class", unknown="error", above="error"),
        ),
    )

    def insured_at_month_end(self, t):
        """1 from policy month 1 to the last month of cover, the months a reserve is held for."""
        return (self.policy_month(t) > 0) * (self.policy_month(t) <= self.term_months(t))

    def months_into_year(self, t):
        """Completed months of the policy year, from 1 to 12."""
        return (self.policy_month(t) - 1) % 12 + 1

    def valuation_death_rate(self, t):
        """The prescribed annual death rate of the policy year: the valuation table at the
        attained age times the policy's rating, never above 1."""
        return min(
            self.valuation_mortality[self.age(t), self.policy.Risk_Class]
            * self.policy.Mortality_Rating,
            1.0,
        )

    def valuation_discount(self, t):
        """One year's discount at the valuation interest rate of the year of issue."""
        return 1 / (1 + self.policy.Valuation_Interest)

    def year_death_cost(self, t):
        """The value at the start of the policy year of its death benefits: deaths spread evenly
        over the year and paid at once (`issue.immediate_payment`)."""
        return (
            self.valuation_death_rate(t)
            * self.policy.Sum_Assured
            * self.policy.Valuation_Death_Payment
        )

    def opening_terminal_reserve(self, t):
        """The reserve at the start of the policy year, before its net premium is paid."""
        return (
            self.year_death_cost(t)
            - self.valuation_net_premium(t)
            + self.valuation_discount(t)
            * (1 - self.valuation_death_rate(t))
            * (1 - self.valuation_lapse(t))
            * self.terminal_reserve(t)
        )

    def terminal_reserve(self, t):
        """The reserve at the end of the policy year for a policy still in force then: next
        year's opening reserve, and the amount paid when cover ends in the last year."""
        return if_(
            self.policy_month(t) >= self.term_months(t),
            self.maturity_benefit_pp(t),
            if_(
                self.policy_month(t) % 12 == 0,
                nxt(self.opening_terminal_reserve, 0.0),
                nxt(self.terminal_reserve, 0.0),
            ),
        )

    def reserve_before_floors(self, t):
        """The reserve at the end of the month: a straight line over the policy year from the
        opening reserve with the year's net premium to the terminal reserve."""
        return (
            (1 - self.months_into_year(t) / 12)
            * (self.opening_terminal_reserve(t) + self.valuation_net_premium(t))
            + self.months_into_year(t) / 12 * self.terminal_reserve(t)
        ) * self.insured_at_month_end(t)

    def months_to_next_premium(self, t):
        """Whole months from the end of the month to the next instalment date."""
        return -self.policy_month(t) % (12 / self.policy.Premium_Frequency)

    def insurance_cost_floor(self, t):
        """The cost of insurance to the next instalment date, not discounted."""
        return (
            self.valuation_death_rate(t)
            * self.policy.Sum_Assured
            * self.months_to_next_premium(t)
            / 12
            * self.insured_at_month_end(t)
        )

    def net_premium_reserve_pp(self, t):
        """The net premium reserve of a policy in force: never below the cost of insurance to
        the next instalment date, the cash value or zero."""
        return max(
            self.reserve_before_floors(t),
            self.insurance_cost_floor(t),
            self.cash_value_pp(t),
            0.0,
        )

    def deferred_premium_pp(self, t):
        """The part of the policy year's net premium in instalments that are not yet due."""
        return (
            self.valuation_net_premium(t)
            * ((12 - self.months_into_year(t)) // (12 / self.policy.Premium_Frequency))
            / self.policy.Premium_Frequency
            * self.insured_at_month_end(t)
        )

    def net_premium_reserve(self, t):
        """The net premium reserve of the lives in force at the end of the month."""
        return self.net_premium_reserve_pp(t) * self.lives_end(t)

    def deferred_premium(self, t):
        """The deferred premium asset of the lives in force at the end of the month."""
        return self.deferred_premium_pp(t) * self.lives_end(t)


@shares(ValuationInterest)
class LevelTermContract(Component):
    """What the level term policy promises: the premium after the level period, no cash value,
    and the lapse and mortality that follow the end of the level period."""

    REQUIRES = (
        "policy_year",
        "policy_month",
        "term_months",
        "age",
        "q",
        "w",
        "premium_pp",
        "premium_due",
        "commission_rate",
        "renewal_expense_pp",
        "death_benefit_pp",
    )
    renewal_rates = table(
        "renewal_premiums_us_term",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Risk_Class", unknown="error", above="error"),
        ),
    )
    level_end_lapses = table(
        "level_end_lapses_us_term",
        axes=(
            int_axis("level_end_year", below="zero_rows", above="clamp"),
            keymap("Level_Period", unknown="error", above="error"),
        ),
    )
    level_end_mortality = table(
        "level_end_mortality_us_term",
        axes=(
            int_axis("years_after_level", below="clamp", above="clamp"),
            keymap("Level_Period", unknown="error", above="error"),
        ),
    )

    count_losses_only = by_basis(reserving=1.0, be=0.0)

    def years_after_level(self, t):
        """Policy years since the level period: 1 in the first year of a higher premium, 0 or
        less in the level period."""
        return self.policy_year(t) - self.policy.Level_Period

    def level_end_year(self, t):
        """1 in the last year of the level premium, 2 in the first year of a higher one."""
        return self.years_after_level(t) + 1

    def annual_premium(self, t):
        """The annual premium of the policy year: level first, then the guaranteed rate per
        1,000 at the attained age plus the policy fee."""
        return if_(
            self.years_after_level(t) <= 0,
            self.policy.Premium_Amount,
            self.renewal_rates[self.age(t), self.policy.Risk_Class] * self.policy.Sum_Assured / 1000
            + self.policy.Policy_Fee,
        )

    def value_after_level(self, t):
        """The value at the start of the month, for one opening life, of the outgo less premiums
        that remain after the level period; 0 in the level period."""
        return if_(
            (self.years_after_level(t) > 0) * (self.policy_month(t) <= self.term_months(t)),
            self.renewal_expense_pp(t)
            - self.premium_pp(t) * self.premium_due(t) * (1 - self.commission_rate(t))
            + (
                self.q(t)
                * self.death_benefit_pp(t)
                * (1 + self.policy.claim_expense_rate * self.expense_mult[t])
                + (1 - self.q(t)) * (1 - self.w(t)) * nxt(self.value_after_level, 0.0)
            )
            / (1 + self.interest_rate[t]),
            0.0,
        )

    def year_end_lapse(self, t):
        """The extra lapse at the end of the last level year (row 1) and of each later year.
        On the reserving basis every policy leaves with the level period when the years after it
        would bring a profit, so that the reserve counts losses only (VM-20 section 9.D.6)."""
        return if_(
            self.count_losses_only
            * (self.level_end_year(t) == 1)
            * (nxt(self.value_after_level, 0.0) < 0),
            1.0,
            self.level_end_lapses[self.level_end_year(t), self.policy.Level_Period],
        ) * (self.policy_month(t) % 12 == 0)

    def selection_factor(self, t):
        """Mortality after the level period relative to the table, because healthy lives leave
        first: row 1 is the first year of a higher premium; 1 in the level period."""
        return if_(
            self.years_after_level(t) > 0,
            self.level_end_mortality[self.years_after_level(t), self.policy.Level_Period],
            1.0,
        )

    def cash_value_pp(self, t):
        """Level term has no cash value."""
        return 0.0

    def maturity_benefit_pp(self, t):
        """Nothing is paid when cover ends."""
        return 0.0


class LevelTermValuation(Component):
    """The valuation net premiums and the prescribed lapses of level term: VM-20 sections 3.B.4
    and 3.C.3.b. Preparation solves the two uniform percentages at issue."""

    REQUIRES = ("annual_premium", "policy_year", "years_after_level")

    def adjusted_gross_premium(self, t):
        """The gross premium the net premium is a share of: none of the first year's, 90% of
        years 2 to 5, all of it afterwards."""
        return self.annual_premium(t) * if_(
            self.policy_year(t) <= 1, 0.0, if_(self.policy_year(t) <= 5, 0.9, 1.0)
        )

    def valuation_net_premium(self, t):
        """The valuation net premium of the policy year: one share of the adjusted gross premium
        in the level period, and one after it."""
        return self.adjusted_gross_premium(t) * if_(
            self.years_after_level(t) <= 0,
            self.policy.Net_Premium_Ratio,
            self.policy.Net_Premium_Ratio_Renewal,
        )

    def valuation_lapse(self, t):
        """The prescribed lapse at the end of the policy year: 6% in the level period, 10% after
        it. Preparation finds the lapse at the end of the level period: 70%, or 80% when the
        next premium is at least 400% higher."""
        return if_(
            self.years_after_level(t) < 0,
            0.06,
            if_(
                self.years_after_level(t) == 0,
                self.policy.Level_End_Valuation_Lapse,
                0.1,
            ),
        )


class WholeLifeContract(Component):
    """What the whole life policy promises: a level premium, the sum assured on death or at age
    121, and the smallest cash value the Standard Nonforfeiture Law allows."""

    REQUIRES = (
        "policy_year",
        "policy_month",
        "term_months",
        "months_into_year",
        "valuation_death_rate",
        "insured_at_month_end",
    )

    def annual_premium(self, t):
        """The level annual premium."""
        return self.policy.Premium_Amount

    def year_end_lapse(self, t):
        """No extra lapse at the end of a policy year."""
        return 0.0

    def selection_factor(self, t):
        """The table rate as it is."""
        return 1.0

    def maturity_benefit_pp(self, t):
        """The sum assured, paid to a person who reaches age 121."""
        return self.policy.Sum_Assured

    def opening_cash_value_reserve(self, t):
        """The value at the start of the policy year of the benefits less the adjusted premiums,
        at the cash value interest rate, with deaths paid at the end of the year."""
        return (
            self.valuation_death_rate(t) * self.policy.Sum_Assured
            + (1 - self.valuation_death_rate(t)) * self.closing_cash_value_reserve(t)
        ) / (1 + self.policy.Cash_Value_Interest) - self.policy.Adjusted_Premium * (
            self.policy_year(t) <= self.policy.Premium_Payment_Term
        )

    def closing_cash_value_reserve(self, t):
        """The same value at the end of the policy year."""
        return if_(
            self.policy_month(t) >= self.term_months(t),
            self.policy.Sum_Assured,
            if_(
                self.policy_month(t) % 12 == 0,
                nxt(self.opening_cash_value_reserve, 0.0),
                nxt(self.closing_cash_value_reserve, 0.0),
            ),
        )

    def cash_value_pp(self, t):
        """The cash value at the end of the month: a straight line between the two
        anniversaries, each never below zero."""
        return (
            (1 - self.months_into_year(t) / 12) * max(self.opening_cash_value_reserve(t), 0.0)
            + self.months_into_year(t) / 12 * max(self.closing_cash_value_reserve(t), 0.0)
        ) * self.insured_at_month_end(t)


class WholeLifeValuation(Component):
    """The modified net premium of the commissioners reserve valuation method: VM-20 section
    3.B.6 and Standard Valuation Law section 5.A. Preparation solves it at issue."""

    REQUIRES = ("policy_year",)

    def valuation_net_premium(self, t):
        """The level modified net premium while premiums are payable."""
        return self.policy.Modified_Net_Premium * (
            self.policy_year(t) <= self.policy.Premium_Payment_Term
        )

    def valuation_lapse(self, t):
        """The method assumes no lapses."""
        return 0.0


FIELDS = (
    "Policy_Term",
    "Premium_Payment_Term",
    "Sum_Assured",
    "Premium_Amount",
    "Premium_Frequency",
    "Distribution_Channel",
    "Age_at_Entry",
    "Risk_Class",
    "Mortality_Rating",
    "Duration_in_Months",
    "Valuation_Interest",
    "Valuation_Death_Payment",
    "initial_fixed_expense_rate",
    "initial_percent_prem_expense_rate",
    "initial_percent_sa_expense_rate",
    "renewal_fixed_expense",
    "renewal_percent_prem_expense_rate",
    "claim_expense_rate",
)


class LevelTerm(
    InsuredRates,
    LivesAndExits,
    LevelTermContract,
    InsuredCashflows,
    Unreinsured,
    NetCashflows,
    PolicyReserves,
    LevelTermValuation,
    NetPremiumReserve,
    ProtectionProduct,
):
    CODE, LABEL, BASES = "US_TERM", "United States level term", ("reserving", "be")
    FIELDS = (
        *FIELDS,
        "Level_Period",
        "Policy_Fee",
        "Level_End_Valuation_Lapse",
        "Net_Premium_Ratio",
        "Net_Premium_Ratio_Renewal",
    )
    persistency = table(
        "lapse_rates_us_term",
        value="Lapse Rate",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    commission = table(
        "commissions_us_term",
        value="Commission Rates",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    # Preparation reads these: the expense rates, and the statutory rates by year of issue.
    initial_expense_rates = table("expenses_us_term", axes=())
    renewal_expense_rates = table("expenses_us_term/renewal", axes=())
    valuation_rates = table("us_valuation_rates", axes=())
    interest_curve = curve("interest_rates")

    @override
    def lives_begin(self, t):
        """Opening lives: last month's closing lives. On the reserving basis a policy that is past
        its level period at the valuation date and would bring a profit is left out from month 1."""
        return prev(self.lives_end, 1.0) * (
            1
            - self.count_losses_only
            * (t == 1)
            * (self.years_after_level(t) > 0)
            * (self.value_after_level(t) < 0)
        )


class WholeLife(
    InsuredRates,
    LivesAndExits,
    WholeLifeContract,
    InsuredCashflows,
    Unreinsured,
    NetCashflows,
    PolicyReserves,
    WholeLifeValuation,
    NetPremiumReserve,
    ProtectionProduct,
):
    CODE, LABEL, BASES = "US_WHOLE_LIFE", "United States whole life", ("reserving", "be")
    FIELDS = (*FIELDS, "Modified_Net_Premium", "Adjusted_Premium", "Cash_Value_Interest")
    persistency = table(
        "surrender_rates_us_whole_life",
        value="Surrender Rate",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    commission = table(
        "commissions_us_whole_life",
        value="Commission Rates",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    initial_expense_rates = table("expenses_us_whole_life", axes=())
    renewal_expense_rates = table("expenses_us_whole_life/renewal", axes=())
    valuation_rates = table("us_valuation_rates", axes=())
    interest_curve = curve("interest_rates")
