"""Non-participating savings endowment (NONPAR_SAVINGS). One method = one projected column.

A level premium is paid for the premium payment term. The policy pays a guaranteed maturity
benefit to the lives surviving to the end of the term, a guaranteed death benefit on death
before then, and a surrender value on surrender. Bonuses and other discretionary benefits do
not exist: every benefit amount is fixed by the contract.

The policy account is the premiums-paid ledger (`common/ledger.py`): it opens at the
valuation date with the premiums paid to date from the policy data (the in-force state,
kept separate from the projection), receives each instalment paid and is never credited or
charged. The death and surrender benefits read it.

Same-month event order (the documented precedence):

1. start of the month: the instalment due is paid by the lives in force and added to their
   accounts; commission, initial and renewal expenses are paid;
2. during the month: deaths from the opening lives; the death benefit is paid at the end of
   the month, on the account after the month's instalment;
3. end of the month: surrenders from the survivors of death, paid the surrender value on
   the same account at the surrender year's factor;
4. end of the maturity month: every remaining life is paid the maturity benefit. Nobody
   surrenders in the maturity month; a death in it is paid the death benefit, never the
   maturity benefit.

Each benefit's claim expense is a share of the death and maturity benefits paid. The product
holds no reinsurance. The shared components project the net cashflow, the reserves, the
profit signature, solvency capital and the market-consistent present values.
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


class SavingsDecrementRates(CaseShocks):
    """Monthly mortality and surrender rates and the maturity month.

    The reserving basis loads each annual rate by (1 + MAD); the best-estimate basis uses the
    rate without a margin. Surrenders may happen in any month after issue except the
    maturity month, and after the premium payment term only when `lapses_after_payment_term`
    is 1.
    """

    mortality = table(
        "mortality",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )
    surrenders = table(
        "surrender_rates_nonpar_savings",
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
                    self.surrenders[self.policy_year(t), self.policy.Distribution_Channel]
                    + self.lapse_add[t]
                )
                * self.lapse_mult[t],
                max(
                    0.0,
                    self.surrenders[self.policy_year(t), self.policy.Distribution_Channel]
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
        """Monthly surrender rate; none at the valuation instant."""
        return (1 - (1 - min(self.surrender_rate(t), 1.0)) ** (1 / 12)) * (t > 0)


class PremiumsPaidAccount(Component):
    """The endowment's ledger ports: the premiums-paid account, never credited or charged."""

    REQUIRES = ("premium_pp", "premium_due")

    def opening_account(self, t):
        """Premiums paid to the valuation date, from the policy data."""
        return self.policy.Premiums_Paid

    def account_deposit(self, t):
        """The instalment paid at the start of the month."""
        return self.premium_pp(t) * self.premium_due(t)

    def account_charge(self, t):
        """The endowment deducts no charge from the account."""
        return 0.0

    def account_crediting_rate(self, t):
        """The account earns no interest: it records premiums paid."""
        return 0.0

    def account_withdrawal(self, t):
        """No partial withdrawal is allowed."""
        return 0.0


class SavingsBenefits(Component):
    """The guaranteed benefits per policy and their expected amounts.

    - Maturity: the guaranteed maturity sum assured.
    - Surrender: the surrender value factor for the policy year and premium payment term
      times the premiums paid, including the month's instalment.
    - Death: the largest of the guaranteed death sum assured, the declared multiple of the
      premiums paid and the surrender value.
    """

    REQUIRES = ("account_end", "policy_year", "deaths", "lapses", "maturities")
    surrender_scale = table(
        "surrender_values_nonpar_savings",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Premium_Payment_Term", unknown="error", above="error"),
        ),
    )
    death_premium_multiple = param("death_benefit_premium_multiple")

    def surrender_value_factor(self, t):
        """The surrender value factor for the policy year and premium payment term."""
        return self.surrender_scale[self.policy_year(t), self.policy.Premium_Payment_Term]

    def surrender_value_pp(self, t):
        """The surrender value per policy: the factor times the premiums paid."""
        return self.surrender_value_factor(t) * self.account_end(t)

    def death_benefit_pp(self, t):
        """The death benefit per policy: the death sum assured, at least the declared multiple
        of the premiums paid and at least the surrender value."""
        return max(
            self.policy.Death_Sum_Assured,
            self.death_premium_multiple * self.account_end(t),
            self.surrender_value_pp(t),
        )

    def maturity_benefit_pp(self, t):
        """The guaranteed maturity benefit per policy."""
        return self.policy.Maturity_Sum_Assured

    def death_benefits(self, t):
        """The death benefit on each death."""
        return self.death_benefit_pp(t) * self.deaths(t) * (t > 0)

    def surrender_benefits(self, t):
        """The surrender value on each surrender."""
        return self.surrender_value_pp(t) * self.lapses(t) * (t > 0)

    def maturity_benefits(self, t):
        """The maturity benefit on each maturity."""
        return self.maturity_benefit_pp(t) * self.maturities(t) * (t > 0)


class SavingsCashflows(CaseShocks):
    """Premiums, commissions, expenses and the family's cashflow ports. Every item is an
    expected amount for the projected lives; month 0 carries none."""

    REQUIRES = (
        "lives_begin",
        "policy_month",
        "policy_year",
        "death_benefits",
        "surrender_benefits",
        "maturity_benefits",
        "death_benefit_pp",
    )
    commission = table(
        "commissions_nonpar_savings",
        value="Commission Rates",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    modal_factors = table(
        "premium_frequency_factors",
        axes=(keymap("Premium_Frequency", unknown="error", above="error"),),
    )
    mad_expense = by_basis(reserving=param("prudent_margin_expense"), be=0.0)

    def modal_factor(self, t):
        """The loading of an instalment paid more often than yearly."""
        return self.modal_factors[self.policy.Premium_Frequency]

    def premium_due(self, t):
        """1 in a month an instalment falls due: every policy month for monthly premiums,
        otherwise the first month of each payment period; none before issue, none at the
        valuation instant and none after the premium payment term."""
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
        """The instalment premium per opening life, before the payment indicator."""
        return self.policy.Premium_Amount * self.modal_factor(t)

    def premiums(self, t):
        """Instalments falling due, for the opening lives."""
        return self.premium_pp(t) * self.premium_due(t) * self.lives_begin(t)

    def commission_rate(self, t):
        """Commission rate by policy year and channel."""
        return self.commission[self.policy_year(t), self.policy.Distribution_Channel]

    def commissions(self, t):
        """Commission on the premiums collected."""
        return self.premiums(t) * self.commission_rate(t)

    def initial_expense(self, t):
        """A fixed amount plus shares of the annual premium and the maturity sum assured
        (rates interpolated by maturity sum assured), once, in policy month 1: never for
        policies already in force."""
        return (
            (
                (self.policy.initial_fixed_expense_rate + self.expense_add[t])
                * self.expense_mult[t]
                + self.policy.initial_percent_prem_expense_rate
                * self.expense_mult[t]
                * self.policy.Premium_Amount
                + self.policy.initial_percent_sa_expense_rate
                * self.expense_mult[t]
                * self.policy.Maturity_Sum_Assured
            )
            * (self.policy_month(t) == 1)
            * self.lives_begin(t)
            * (t > 0)
        )

    def renewal_expenses(self, t):
        """The annual renewal expense spread monthly from policy year 2, inflated from the
        valuation date and loaded by the expense margin on the reserving basis."""
        return (
            (
                (self.policy.renewal_fixed_expense + self.expense_add[t]) * self.expense_mult[t]
                + self.policy.renewal_percent_prem_expense_rate
                * self.expense_mult[t]
                * self.policy.Premium_Amount
                * if_(
                    self.renewal_premium_expense_after_payment_term,
                    1.0,
                    self.policy_month(t) <= self.policy.Premium_Payment_Term * 12,
                )
            )
            / 12
            * self.inflation_factor(t)
            * (1 + self.mad_expense)
            * self.lives_begin(t)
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
        """The annual premium represented by the instalment falling due for the opening lives.

        Divide the best-estimate instalment by the modal factor (the instalment per unit of
        annual premium). A month with no instalment due shows 0.
        """
        return at_basis("be", self.premiums)(t) / self.modal_factor(t)


class Unreinsured(Component):
    """No reinsurance: the reinsurance ports are zero and the net cashflow is the gross."""

    REQUIRES = ("net_cashflows",)

    def reins_sum_assured(self, t):
        """No sum assured is ceded."""
        return 0.0

    def reins_premiums(self, t):
        """No reinsurance premium is paid."""
        return 0.0

    def reins_recoveries(self, t):
        """Nothing is recovered."""
        return 0.0

    def net_cf_with_reinsurance(self, t):
        """The reserving net cashflow on both bases, as for reinsured products."""
        return at_basis("reserving", self.net_cashflows)(t) * (t > 0)


class NonparSavings(
    SavingsDecrementRates,
    LivesAndExits,
    PremiumsPaidAccount,
    AccountLedger,
    SavingsBenefits,
    SavingsCashflows,
    Unreinsured,
    NetCashflows,
    PolicyReserves,
    ProfitSignature,
    SolvencyCapital,
    MarketConsistentValue,
    SavingsProduct,
):
    CODE, LABEL, BASES = (
        "NONPAR_SAVINGS",
        "Non-participating savings endowment",
        ("reserving", "be"),
    )
    FIELDS = (
        "Policy_Term",
        "Premium_Payment_Term",
        "Premium_Amount",
        "Premium_Frequency",
        "Distribution_Channel",
        "Age_at_Entry",
        "Gender_Code",
        "Duration_in_Months",
        "Maturity_Sum_Assured",
        "Death_Sum_Assured",
        "Premiums_Paid",
        "initial_fixed_expense_rate",
        "initial_percent_prem_expense_rate",
        "initial_percent_sa_expense_rate",
        "renewal_fixed_expense",
        "renewal_percent_prem_expense_rate",
        "claim_expense_rate",
    )

    @override
    def be_reserves(self, t):
        """The reserve held for the best-estimate lives, from the valuation date: a savings
        book in force holds its opening reserve, which backs the first month's profit and
        earns interest, so setting it up is not a loss of the first projected month."""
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
    initial_expense_rates = table("expenses_nonpar_savings", axes=())
    renewal_expense_rates = table("expenses_nonpar_savings/renewal", axes=())
    interest_curve = curve("interest_rates")
    ifrs_curve = curve("ifrs17_interest_rates")
