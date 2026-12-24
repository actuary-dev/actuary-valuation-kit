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
    clip,
    curve,
    if_,
    int_axis,
    keymap,
    param,
    table,
)
from avk.products.common.case_shocks import CaseShocks
from avk.products.common.cashflows import NetCashflows
from avk.products.common.decrements import LoadedRates
from avk.products.common.ledger import AccountLedger
from avk.products.common.lives import LivesAndExits
from avk.products.common.mcev import MarketConsistentValue
from avk.products.common.premiums import AccountCashflows, Instalments
from avk.products.common.profit import OpeningReserveProfit, ProfitSignature
from avk.products.common.reserves import PolicyReserves
from avk.products.common.sharing import shares
from avk.products.common.solvency import SolvencyCapital


@shares(LoadedRates)
class SavingsDecrementRates(CaseShocks):
    """Monthly mortality and surrender rates and the maturity month.

    The reserving basis loads each annual rate by (1 + MAD); the best-estimate basis uses the
    rate without a margin. Surrenders may happen in any month after issue except the
    maturity month, and after the premium payment term only when `lapses_after_payment_term`
    is 1.
    """

    surrenders = table(
        "surrender_rates_nonpar_savings",
        value="Surrender Rate",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )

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


@shares(Instalments, AccountCashflows)
class SavingsCashflows(CaseShocks):
    """Premiums, commissions, expenses and the family's cashflow ports. Every item is an
    expected amount for the projected lives; month 0 carries none."""

    REQUIRES = ("lives_begin", "policy_month", "policy_year")
    commission = table(
        "commissions_nonpar_savings",
        value="Commission Rates",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )

    def premium_pp(self, t):
        """The instalment premium per opening life, before the payment indicator."""
        return self.policy.Premium_Amount * self.modal_factor(t)

    def premiums(self, t):
        """Instalments falling due, for the opening lives."""
        return self.premium_pp(t) * self.premium_due(t) * self.lives_begin(t)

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


@shares(OpeningReserveProfit)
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

    # Preparation resolves the expense rates into model-point fields; the scenario generator
    # reads the interest curves, and formulas read the variables it derives.
    initial_expense_rates = table("expenses_nonpar_savings", axes=())
    renewal_expense_rates = table("expenses_nonpar_savings/renewal", axes=())
    interest_curve = curve("interest_rates")
    ifrs_curve = curve("ifrs17_interest_rates")
