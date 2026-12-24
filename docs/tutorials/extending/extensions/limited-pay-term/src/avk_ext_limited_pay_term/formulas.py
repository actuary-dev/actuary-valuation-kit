"""Limited-pay term with surrender value: premiums stop early, cover goes on, and a policy given
up after two years gets part of its premiums back."""

from avk.model.lang import Component, override, param
from avk.products.term.formulas import Term


class UnusedPremiums(Component):
    """A share of the premiums paid, in proportion to the months of cover still to come."""

    REQUIRES = ("policy_month", "term_months", "modal_factor")
    surrender_share = param("surrender_value_share")
    first_month = param("surrender_value_first_month")

    def premiums_paid(self, t):
        """The instalments paid up to the month, this one included, never more than all of them."""
        return (
            self.policy.Premium_Amount
            * self.modal_factor(t)
            * min(
                (max(self.policy_month(t), 1) - 1) // (12 / self.policy.Premium_Frequency) + 1,
                self.policy.Premium_Payment_Term * self.policy.Premium_Frequency,
            )
        )

    def surrender_value(self, t):
        """The value of a policy given up at the end of the month; none in the first two years."""
        return (
            self.surrender_share
            * self.premiums_paid(t)
            * max(1 - self.policy_month(t) / self.term_months(t), 0.0)
            * (self.policy_month(t) >= self.first_month)
        )


class LimitedPayTerm(UnusedPremiums, Term):
    """Limited-pay term with surrender value. The reserve is not raised to the surrender value."""

    CODE = "LIMITED_PAY_TERM"
    LABEL = "Limited-pay term with surrender value"

    @override
    def surrender_benefits(self, t):
        """The surrender value of each policy given up."""
        return self.surrender_value(t) * self.lapses(t) * (t > 0)
