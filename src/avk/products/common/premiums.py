"""Instalment premiums, and the cashflow items every premium-paying product derives alike.

Every item is an expected amount for the projected lives; month 0 carries none.
"""

from avk.model.lang import Component, at_basis, by_basis, if_, keymap, param, table
from avk.products.common.case_shocks import CaseShocks


class Instalments(Component):
    """When an instalment falls due, and the loading of one paid more often than yearly."""

    REQUIRES = ("policy_month",)
    modal_factors = table(
        "premium_frequency_factors",
        axes=(keymap("Premium_Frequency", unknown="error", above="error"),),
    )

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


class PremiumCashflows(CaseShocks):
    """Commission on the product's `premiums`, and the family's income and expense ports. The
    product binds its `commission` table by policy year and channel."""

    REQUIRES = ("premiums", "initial_expense", "renewal_expenses", "policy_year")
    mad_expense = by_basis(reserving=param("prudent_margin_expense"), be=0.0)

    def commission_rate(self, t):
        """Commission rate by policy year and channel."""
        return self.commission[self.policy_year(t), self.policy.Distribution_Channel]

    def commissions(self, t):
        """Commission on the premiums collected."""
        return self.premiums(t) * self.commission_rate(t)

    def premium_income(self, t):
        """The family's premium income port."""
        return self.premiums(t)

    def acquisition_cost(self, t):
        """The acquisition cost port: commissions and the initial expense."""
        return self.commissions(t) + self.initial_expense(t)

    def expense_outgo(self, t):
        """The maintenance expense port: renewal expenses."""
        return self.renewal_expenses(t)


class AccountCashflows(PremiumCashflows):
    """The ports of a product that pays death, surrender and maturity benefits from a policy
    account."""

    REQUIRES = (
        "modal_factor",
        "death_benefits",
        "surrender_benefits",
        "maturity_benefits",
        "death_benefit_pp",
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

    def benefit_outgo(self, t):
        """The benefit outgo port: death, surrender and maturity benefits."""
        return self.death_benefits(t) + self.surrender_benefits(t) + self.maturity_benefits(t)

    def annualised_premium(self, t):
        """The annual premium represented by the instalment falling due for the opening lives.

        Divide the best-estimate instalment by the modal factor (the instalment per unit of
        annual premium). A month with no instalment due shows 0.
        """
        return at_basis("be", self.premiums)(t) / self.modal_factor(t)


class YearlyRenewalExpense(CaseShocks):
    """The renewal expense of a policy with a premium payment term: a fixed amount and a share
    of the annual premium."""

    REQUIRES = ("inflation_factor", "mad_expense", "lives_begin", "policy_month", "policy_year")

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
