"""Family income plan: a monthly income to the end of the term in place of a lump sum."""

from avk.model.lang import at_basis, nxt, override, param, prev
from avk.products.common.cashflows import ValuationInterest
from avk.products.term.formulas import Term


class MonthlyIncome(ValuationInterest):
    """The income after a death: what is paid each month, and its value at the death."""

    REQUIRES = ("policy_month", "term_months", "deaths")
    income_rate = param("family_income_rate")

    def income_due_pp(self, t):
        """The payment to one family at the end of the month, while the term lasts."""
        return (
            self.income_rate
            * self.policy.Sum_Assured
            * (self.policy_month(t) > 0)
            * (self.policy_month(t) <= self.term_months(t))
        )

    def income_from(self, t):
        """The value at the start of the month of the payments from its end onwards."""
        return (nxt(self.income_from, 0.0) + self.income_due_pp(t)) / (1 + self.interest_rate[t])

    def income_value_pp(self, t):
        """The value at the end of the month of the income for a death in it."""
        return (self.income_due_pp(t) + nxt(self.income_from, 0.0)) * (self.policy_month(t) > 0)

    def families(self, t):
        """The deaths of this and every earlier projected month."""
        return prev(self.families, 0.0) + self.deaths(t) * (t > 0)

    def income_paid(self, t):
        """The payments at the end of the month to every family that has had a death."""
        return self.income_due_pp(t) * self.families(t) * (t > 0)


class FamilyIncome(MonthlyIncome, Term):
    """Family income plan."""

    CODE = "FAMILY_INCOME"
    LABEL = "Family income plan"

    @override
    def sum_assured(self, t):
        """What a death costs: the value of the income to the end of the term."""
        return self.income_value_pp(t)

    @override
    def death_benefits(self, t):
        """The value of the income for each death."""
        return self.income_value_pp(t) * self.deaths(t) * (t > 0)

    @override
    def claim_expenses(self, t):
        """The cost of settling each claim, a percentage of its value."""
        return (
            self.income_value_pp(t)
            * ((self.policy.claim_expense_percent * self.expense_mult[t]) / 100)
            * self.deaths(t)
            * (t > 0)
        )

    @override
    def coverage_units(self, t):
        """The value of the income on surviving best-estimate lives."""
        return at_basis("be", self.income_value_pp)(t) * at_basis("be", self.lives_end)(t) * (t > 0)
