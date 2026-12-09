"""Universal life with a minimum crediting guarantee (UNIVERSAL_LIFE). One method = one
projected column.

The policyholder pays flexible premiums into a policy account (`common/ledger.py`). Each
month the account pays a premium load, a policy fee and a cost-of-insurance charge, and is
credited with interest at a declared rate that may not fall below the contract's minimum
credited rate (the floor). The policy pays the face amount or the account on death, the
account less a surrender charge on surrender and the account at maturity. The documented
rules (docs/products/universal-life.md) in the order they apply within a month:

1. start of the month: the premium paid is deposited (the planned instalment falling due
   times the premium pattern's fraction for the policy year); commission and initial and
   renewal expenses are paid;
2. charges due are deducted at the start of the month: the premium load, the monthly policy
   fee, then the cost of insurance on the net amount at risk after the first two. The
   account pays what it can and never falls below zero; a charge it cannot pay is a
   shortfall, never collected later;
3. interest is credited for the month on the account after deposit and charges, at the
   credited rate: the declared rate (the scenario's return on investments, annualised, less
   the crediting spread) raised to the floor when the floor applies, and never below -99%
   a year. With the floor off the declared rate is credited as it is, negative included;
4. during the month deaths come from the opening lives and are paid the death benefit on
   the closing account; at its end the survivors surrender at the surrender rate and are
   paid the closing account less the surrender charge;
5. a month with a charge shortfall is a month in grace; when the consecutive months in grace
   reach the grace period, every survivor of death lapses at the end of that month with the
   (empty) account and no benefit. There is no no-lapse guarantee;
6. at the end of the maturity month every remaining life is paid the closing account.
   Nobody surrenders or lapses in the maturity month; a death in it is paid the death
   benefit.

The account, its charges and its crediting are contractual and shared by both bases; the
decrements, expenses and discounting are on each basis. Surrender rates do not respond to
the credited rate (no dynamic lapse). The shared components project the net cashflow, the
reserves, the profit signature, solvency capital and the market-consistent present values.
"""

from avk.model.lang import (
    Component,
    SavingsProduct,
    at_basis,
    by_basis,
    clip,
    curve,
    if_,
    int_axis,
    keymap,
    override,
    param,
    prev,
    scen,
    table,
)
from avk.products.common.case_shocks import CaseShocks
from avk.products.common.cashflows import NetCashflows
from avk.products.common.ledger import AccountLedger
from avk.products.common.lives import LivesAndExits
from avk.products.common.mcev import MarketConsistentValue
from avk.products.common.profit import ProfitSignature
from avk.products.common.reserves import PolicyReserves
from avk.products.common.solvency import SolvencyCapital
from avk.products.savings.formulas import Unreinsured


class UniversalLifeDecrements(CaseShocks):
    """Monthly mortality and surrender rates, the maturity month and the depletion lapse.

    The reserving basis loads each annual rate by (1 + MAD); the best-estimate basis uses the
    rate without a margin. Surrenders may happen in any month after issue except the
    maturity month, and after the premium payment term only when `lapses_after_payment_term`
    is 1. In the month the grace period runs out every survivor of death lapses.
    """

    REQUIRES = ("depletion_lapse",)
    mortality = table(
        "mortality",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )
    surrender_table = table(
        "surrender_rates_universal_life",
        value="Surrender Rate",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    mad_mortality = by_basis(reserving=param("prudent_margin_mortality"), be=0.0)
    mad_lapse = by_basis(reserving=param("prudent_margin_lapse"), be=0.0)

    def policy_month(self, t):
        """Months since the policy started: those already elapsed plus the projection month."""
        return self.policy.Duration_in_Months + t

    def policy_year(self, t):
        """Policy year, from 1."""
        return (self.policy_month(t) - 1) // 12 + 1

    def age(self, t):
        """Age: entry age plus completed policy years."""
        return self.policy.Age_at_Entry + (self.policy_month(t) - 1) // 12

    def term_months(self, t):
        """The policy term in months."""
        return self.policy.Policy_Term * 12

    def in_term(self, t):
        """1 in a projected month from issue to maturity, when the account is charged and
        credited."""
        return (t > 0) * (self.policy_month(t) >= 1) * (self.policy_month(t) <= self.term_months(t))

    def maturity(self, t):
        """1 in the month the policy reaches the end of its term."""
        return self.policy_month(t) == self.term_months(t)

    def mortality_rate(self, t):
        """Annual mortality from policy month 1, loaded by (1 + MAD), never above 1."""
        return min(
            clip(
                (self.mortality[self.age(t), self.policy.Gender_Code] + self.mortality_add[t])
                * self.mortality_mult[t],
                0.0,
                1.0,
            )
            * (self.policy_month(t) > 0)
            * (1 + self.mad_mortality),
            1.0,
        )

    def q(self, t):
        """Monthly mortality, decremented rather than divided; none at the valuation instant."""
        return (1 - (1 - self.mortality_rate(t)) ** (1 / 12)) * (t > 0)

    def surrender_rate(self, t):
        """Annual surrender rate by policy year and channel, loaded by (1 + MAD): none before
        issue, none in the maturity month, and after the premium payment term only when
        surrenders continue after it."""
        return (
            clip(
                (
                    self.surrender_table[self.policy_year(t), self.policy.Distribution_Channel]
                    + self.lapse_add[t]
                )
                * self.lapse_mult[t],
                max(
                    0.0,
                    self.surrender_table[self.policy_year(t), self.policy.Distribution_Channel]
                    - self.lapse_maximum_decrease[t],
                ),
                1.0,
            )
            * (1 + self.mad_lapse)
            * (self.policy_month(t) > 0)
            * (self.policy_month(t) < self.term_months(t))
            * if_(
                self.lapses_after_payment_term,
                1.0,
                self.policy_month(t) <= self.policy.Premium_Payment_Term * 12,
            )
        )

    def w(self, t):
        """Monthly lapse rate from the survivors of death: every one in the month the grace
        period runs out, otherwise the monthly surrender rate; none at the valuation
        instant."""
        return if_(
            self.depletion_lapse(t),
            1.0,
            1 - (1 - min(self.surrender_rate(t), 1.0)) ** (1 / 12),
        ) * (t > 0)


class FlexiblePremiumAccount(Component):
    """The policy account's ledger ports: flexible premiums, monthly charges and crediting at
    the declared rate with the contractual floor, and the grace state they lead to.

    Every amount is per policy in force and the same on both bases: the account belongs to
    the contract, not to a basis."""

    REQUIRES = ("account_begin", "policy_month", "policy_year", "age", "in_term", "term_months")
    modal_factors = table(
        "premium_frequency_factors",
        axes=(keymap("Premium_Frequency", unknown="error", above="error"),),
    )
    premium_pattern = table(
        "premium_patterns_universal_life",
        value="Premium Fraction",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Premium_Pattern", unknown="error", above="error"),
        ),
    )
    coi_rates = table(
        "coi_rates_universal_life",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )
    premium_load = param("premium_load")
    policy_fee = param("monthly_policy_fee")
    crediting_spread = param("crediting_spread")
    floor_applies = param("crediting_floor_applies")
    grace_period = param("grace_period_months")
    scenario_return = scen("roi")

    def modal_factor(self, t):
        """The loading of an instalment paid more often than yearly."""
        return self.modal_factors[self.policy.Premium_Frequency]

    def premium_due(self, t):
        """1 in a month a planned instalment falls due: every policy month for monthly
        premiums, otherwise the first month of each payment period; none before issue, none at
        the valuation instant and none after the premium payment term."""
        return (
            if_(
                self.policy.Premium_Frequency == 12,
                1,
                self.policy_month(t) % (12 / self.policy.Premium_Frequency) == 1,
            )
            * (t > 0)
            * (self.policy_month(t) >= 1)
            * (self.policy_month(t) <= self.policy.Premium_Payment_Term * 12)
        )

    def premium_pp(self, t):
        """The planned instalment per opening life, before the payment indicator."""
        return self.policy.Planned_Premium * self.modal_factor(t)

    def premium_fraction(self, t):
        """The share of the planned instalment the premium pattern pays in the policy year."""
        return self.premium_pattern[self.policy_year(t), self.policy.Premium_Pattern]

    def opening_account(self, t):
        """The account at the valuation date, from the policy data."""
        return self.policy.Account_Value

    def account_deposit(self, t):
        """The premium paid at the start of the month: the planned instalment falling due
        times the pattern's fraction."""
        return self.premium_pp(t) * self.premium_due(t) * self.premium_fraction(t)

    def premium_load_charge(self, t):
        """The premium load: a share of the premium deposited."""
        return self.premium_load * self.account_deposit(t)

    def policy_fee_charge(self, t):
        """The monthly policy fee, in every month from issue to maturity."""
        return self.policy_fee * self.in_term(t)

    def net_amount_at_risk(self, t):
        """The death benefit in excess of the account after the premium load and policy fee:
        the face amount for the increasing option, the face in excess of the account for the
        level option, never negative."""
        return if_(
            self.policy.Death_Benefit_Option == 1,
            self.policy.Face_Amount,
            max(
                self.policy.Face_Amount
                - max(
                    self.account_begin(t)
                    + self.account_deposit(t)
                    - self.premium_load_charge(t)
                    - self.policy_fee_charge(t),
                    0.0,
                ),
                0.0,
            ),
        ) * self.in_term(t)

    def coi_rate(self, t):
        """The annual cost-of-insurance rate per unit of net amount at risk, by attained age
        and sex."""
        return self.coi_rates[self.age(t), self.policy.Gender_Code] * self.in_term(t)

    def coi_charge(self, t):
        """The month's cost of insurance: a twelfth of the annual rate on the net amount at
        risk."""
        return self.net_amount_at_risk(t) * self.coi_rate(t) / 12

    def charges_due(self, t):
        """Every charge due at the start of the month."""
        return self.premium_load_charge(t) + self.policy_fee_charge(t) + self.coi_charge(t)

    def account_charge(self, t):
        """The charges the account pays: those due, up to the account after the deposit."""
        return min(self.charges_due(t), self.account_begin(t) + self.account_deposit(t))

    def charge_shortfall(self, t):
        """Charges due that the account cannot pay: they are never collected later."""
        return self.charges_due(t) - self.account_charge(t)

    def grace_months(self, t):
        """Consecutive months in grace to the end of the month: one more after each month
        with a charge shortfall, back to zero after a month without; at the valuation date
        the in-force state from the policy data."""
        return if_(
            t == 0,
            self.policy.Grace_Months,
            if_(self.charge_shortfall(t) > 0, prev(self.grace_months, 0.0) + 1, 0.0),
        )

    def depletion_lapse(self, t):
        """1 in the month the grace period runs out, before maturity."""
        return (
            (self.grace_months(t) >= self.grace_period)
            * (t > 0)
            * (self.policy_month(t) < self.term_months(t))
        )

    def declared_rate(self, t):
        """The declared annual rate: the scenario's monthly return on investments compounded
        to a year, less the crediting spread. It may be negative."""
        return ((1 + self.scenario_return[t]) ** 12 - 1 - self.crediting_spread) * self.in_term(t)

    def credited_rate(self, t):
        """The annual rate credited: the declared rate, raised to the policy's minimum
        credited rate when the floor applies, and never below -99%."""
        return max(
            if_(
                self.floor_applies,
                max(self.declared_rate(t), self.policy.Minimum_Credited_Rate),
                self.declared_rate(t),
            ),
            -0.99,
        ) * self.in_term(t)

    def floor_binds(self, t):
        """1 in a month the floor applies and lifts the declared rate."""
        return (
            self.floor_applies
            * (self.policy.Minimum_Credited_Rate > self.declared_rate(t))
            * self.in_term(t)
        )

    def account_crediting_rate(self, t):
        """The monthly crediting rate equivalent to the annual credited rate."""
        return ((1 + self.credited_rate(t)) ** (1 / 12) - 1) * self.in_term(t)

    def unfloored_crediting_rate(self, t):
        """The monthly rate the declared rate alone would credit (the same -99% bound)."""
        return ((1 + max(self.declared_rate(t), -0.99)) ** (1 / 12) - 1) * self.in_term(t)

    def floor_credit(self, t):
        """The part of the month's credit the floor adds: the account after deposit and
        charges times the crediting rate in excess of the unfloored rate. Never negative,
        because the account after charges is never negative."""
        return (self.account_begin(t) + self.account_deposit(t) - self.account_charge(t)) * (
            self.account_crediting_rate(t) - self.unfloored_crediting_rate(t)
        )

    def account_withdrawal(self, t):
        """No partial withdrawal is modelled."""
        return 0.0


class UniversalLifeBenefits(Component):
    """The benefits per policy and their expected amounts.

    - Death: the level option pays the larger of the face amount and the closing account;
      the increasing option pays the face amount plus the closing account.
    - Surrender: the closing account less the surrender charge for the policy year and
      channel.
    - Depletion lapse: nothing (the account is empty).
    - Maturity: the closing account.
    """

    REQUIRES = (
        "account_end",
        "policy_year",
        "deaths",
        "lapses",
        "maturities",
        "depletion_lapse",
        "lives_begin",
        "floor_credit",
    )
    surrender_charges = table(
        "surrender_charges_universal_life",
        value="Surrender Charge",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )

    def surrender_charge_rate(self, t):
        """The surrender charge as a share of the account, by policy year and channel."""
        return self.surrender_charges[self.policy_year(t), self.policy.Distribution_Channel]

    def surrender_value_pp(self, t):
        """The surrender value per policy: the closing account less the surrender charge."""
        return self.account_end(t) * (1 - self.surrender_charge_rate(t))

    def death_benefit_pp(self, t):
        """The death benefit per policy on the closing account."""
        return if_(
            self.policy.Death_Benefit_Option == 1,
            self.policy.Face_Amount + self.account_end(t),
            max(self.policy.Face_Amount, self.account_end(t)),
        )

    def maturity_benefit_pp(self, t):
        """The maturity benefit per policy: the closing account."""
        return self.account_end(t)

    def depletion_lapses(self, t):
        """Lives that lapse because the grace period ran out."""
        return self.lapses(t) * self.depletion_lapse(t)

    def surrenders(self, t):
        """Lives that surrender voluntarily: every lapse that is not a depletion lapse."""
        return self.lapses(t) - self.depletion_lapses(t)

    def death_benefits(self, t):
        """The death benefit on each death."""
        return self.death_benefit_pp(t) * self.deaths(t) * (t > 0)

    def surrender_benefits(self, t):
        """The surrender value on each voluntary surrender; a depletion lapse is paid
        nothing."""
        return self.surrender_value_pp(t) * self.surrenders(t) * (t > 0)

    def maturity_benefits(self, t):
        """The closing account on each maturity."""
        return self.maturity_benefit_pp(t) * self.maturities(t) * (t > 0)

    def floor_credit_in_force(self, t):
        """Interest the floor adds to the accounts of the lives in force at the start of the
        month."""
        return self.floor_credit(t) * self.lives_begin(t)


class UniversalLifeCashflows(CaseShocks):
    """Premiums, commissions, expenses and the family's cashflow ports. Every item is an
    expected amount for the projected lives; month 0 carries none."""

    REQUIRES = (
        "lives_begin",
        "policy_month",
        "policy_year",
        "account_deposit",
        "modal_factor",
        "death_benefits",
        "surrender_benefits",
        "maturity_benefits",
        "death_benefit_pp",
    )
    commission = table(
        "commissions_universal_life",
        value="Commission Rates",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    mad_expense = by_basis(reserving=param("prudent_margin_expense"), be=0.0)

    def premiums(self, t):
        """Premiums paid into the accounts of the opening lives."""
        return self.account_deposit(t) * self.lives_begin(t)

    def commission_rate(self, t):
        """Commission rate by policy year and channel."""
        return self.commission[self.policy_year(t), self.policy.Distribution_Channel]

    def commissions(self, t):
        """Commission on the premiums collected."""
        return self.premiums(t) * self.commission_rate(t)

    def initial_expense(self, t):
        """A fixed amount plus shares of the annual planned premium and the face amount
        (rates interpolated by face amount), once, in policy month 1: never for policies
        already in force."""
        return (
            (
                (self.policy.initial_fixed_expense_rate + self.expense_add[t])
                * self.expense_mult[t]
                + self.policy.initial_percent_prem_expense_rate
                * self.expense_mult[t]
                * self.policy.Planned_Premium
                + self.policy.initial_percent_sa_expense_rate
                * self.expense_mult[t]
                * self.policy.Face_Amount
            )
            * (self.policy_month(t) == 1)
            * self.lives_begin(t)
            * (t > 0)
        )

    def renewal_expenses(self, t):
        """From policy year 2: the annual fixed expense spread monthly and inflated from the
        valuation date, plus a share of the premiums collected; loaded by the expense margin
        on the reserving basis."""
        return (
            (
                (self.policy.renewal_fixed_expense + self.expense_add[t])
                * self.expense_mult[t]
                / 12
                * self.inflation_factor(t)
                * self.lives_begin(t)
                + self.policy.renewal_percent_prem_expense_rate
                * self.expense_mult[t]
                * self.premiums(t)
            )
            * (1 + self.mad_expense)
            * (self.policy_year(t) > 1)
            * (t > 0)
        )

    def claim_expenses(self, t):
        """The cost of settling death and maturity claims: a share of the benefit paid."""
        return (
            self.policy.claim_expense_rate
            * self.expense_mult[t]
            * (self.death_benefits(t) + self.maturity_benefits(t))
            * (t > 0)
        )

    def sum_assured(self, t):
        """The amount payable on death, which the solvency capital's sum at risk reads."""
        return self.death_benefit_pp(t)

    def premium_income(self, t):
        """The savings family's premium income port."""
        return self.premiums(t)

    def acquisition_cost(self, t):
        """The acquisition cost port: commissions and the initial expense."""
        return self.commissions(t) + self.initial_expense(t)

    def expense_outgo(self, t):
        """The maintenance expense port: renewal expenses."""
        return self.renewal_expenses(t)

    def benefit_outgo(self, t):
        """The benefit outgo port: death, surrender and maturity benefits."""
        return self.death_benefits(t) + self.surrender_benefits(t) + self.maturity_benefits(t)

    def annualised_premium(self, t):
        """The annual premium the month's best-estimate premium represents: the premium
        collected without its modal loading (read at step 1, so a month with no instalment
        due shows 0)."""
        return at_basis("be", self.premiums)(t) / self.modal_factor(t)


class UniversalLife(
    UniversalLifeDecrements,
    LivesAndExits,
    FlexiblePremiumAccount,
    AccountLedger,
    UniversalLifeBenefits,
    UniversalLifeCashflows,
    Unreinsured,
    NetCashflows,
    PolicyReserves,
    ProfitSignature,
    SolvencyCapital,
    MarketConsistentValue,
    SavingsProduct,
):
    CODE, LABEL, BASES = (
        "UNIVERSAL_LIFE",
        "Universal life with a minimum crediting guarantee",
        ("reserving", "be"),
    )
    FIELDS = (
        "Policy_Term",
        "Premium_Payment_Term",
        "Planned_Premium",
        "Premium_Frequency",
        "Premium_Pattern",
        "Distribution_Channel",
        "Age_at_Entry",
        "Gender_Code",
        "Duration_in_Months",
        "Face_Amount",
        "Death_Benefit_Option",
        "Account_Value",
        "Minimum_Credited_Rate",
        "Grace_Months",
        "initial_fixed_expense_rate",
        "initial_percent_prem_expense_rate",
        "initial_percent_sa_expense_rate",
        "renewal_fixed_expense",
        "renewal_percent_prem_expense_rate",
        "claim_expense_rate",
    )

    @override
    def be_reserves(self, t):
        """The reserve held for the best-estimate lives, from the valuation date: a book in
        force holds its opening reserve, which backs the first month's profit and earns
        interest, so setting it up is not a loss of the first projected month."""
        return max(
            at_basis("reserving", self.net_reserve_pp)(t)
            * (at_basis("be", self.lives_end)(t) + at_basis("be", self.maturities)(t)),
            0.0,
        )

    @override
    def increase_in_reserves(self, t):
        """This month's reserve less last month's; none at the valuation instant, where the
        opening reserve is already held."""
        return (self.be_reserves(t) - prev(self.be_reserves, 0.0)) * (t > 0)

    # Preparation resolves the expense rates into model-point fields; the scenario generator
    # reads the interest curves, and formulas read the variables it derives.
    initial_expense_rates = table("expenses_universal_life", axes=())
    renewal_expense_rates = table("expenses_universal_life/renewal", axes=())
    interest_curve = curve("interest_rates")
    ifrs_curve = curve("ifrs17_interest_rates")
