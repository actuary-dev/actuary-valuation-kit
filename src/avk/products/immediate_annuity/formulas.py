"""Single-premium immediate annuity (IMMEDIATE_ANNUITY). One method = one projected column.

A level monthly income is paid while the annuitant lives, up to the terminal age, and for a
guaranteed number of months from the start of the policy whether the annuitant lives or not;
after a death within the guarantee the beneficiary receives the remaining guaranteed
payments. The policy chooses payment in advance or in arrears.

The product's own formulas are its annuitant mortality and terminal age (`AnnuitantMortality`)
and its income, expense and discount ports (`AnnuityIncome`); the shared payout components
(`common/payout.py`) project the states, the payments and the reserve. Generate the column map
with `avk compile IMMEDIATE_ANNUITY --explain`.

Bases: `reserving` loads mortality and expenses by the prudent margins and discounts at the
valuation rate of interest (VROI); `be` uses best-estimate mortality and expenses and
discounts at the reference forward rates.
"""

from avk.model.lang import (
    PayoutProduct,
    by_basis,
    clip,
    int_axis,
    keymap,
    param,
    table,
)
from avk.products.common.case_shocks import ExpenseInflation, RateShocks
from avk.products.common.payout import PaymentBasis, PayoutCashflows, PayoutLives, PayoutReserves
from avk.products.common.sharing import shares


class AnnuitantMortality(RateShocks):
    """Monthly annuitant mortality and the month the annuitant reaches the terminal age.

    The reserving basis multiplies each annual rate by (1 + margin): a negative margin is
    prudent for an annuity. The best-estimate basis uses the table rate."""

    mortality = table(
        "annuitant_mortality",
        axes=(
            int_axis("age", below="error", above="clamp"),
            keymap("Gender_Code", unknown="error", above="error"),
        ),
    )
    mad_mortality = by_basis(reserving=param("prudent_margin_mortality"), be=0.0)
    terminal_age = param("annuity_terminal_age")

    def policy_month(self, t):
        """Months since the policy started: those already elapsed plus the projection month."""
        return self.policy.Duration_in_Months + t

    def age(self, t):
        """Age: entry age plus completed policy years."""
        return self.policy.Age_at_Entry + (self.policy_month(t) - 1) // 12

    def mortality_rate(self, t):
        """Annual mortality: the table rate with the case shock, loaded by (1 + margin), a
        probability between 0 and 1."""
        return clip(
            clip(
                (self.mortality[self.age(t), self.policy.Gender_Code] + self.mortality_add[t])
                * self.mortality_mult[t],
                0.0,
                1.0,
            )
            * (1 + self.mad_mortality),
            0.0,
            1.0,
        )

    def q(self, t):
        """Monthly mortality, decremented rather than divided; none at the valuation instant."""
        return (1 - (1 - self.mortality_rate(t)) ** (1 / 12)) * (t > 0)

    def terminal_month(self, t):
        """The last policy month before the annuitant reaches the terminal age."""
        return (self.terminal_age - self.policy.Age_at_Entry) * 12

    def terminal(self, t):
        """1 in the terminal month: surviving annuitants exit at its end."""
        return (self.policy_month(t) == self.terminal_month(t)) * (t > 0)


@shares(PaymentBasis)
class AnnuityIncome(RateShocks, ExpenseInflation):
    """The income, its guarantee and timing, the per-payment expense and the discount rate."""

    def initial_alive(self, t):
        """1 when the annuitant is alive at the valuation date, 0 when only the guarantee
        continues."""
        return self.policy.Annuitant_Alive

    def guarantee_end_month(self, t):
        """The guarantee covers the payments of policy months 1 to its length."""
        return self.policy.Guarantee_Months

    def payment_due(self, t):
        """A payment falls due every month after the valuation instant."""
        return 1.0 * (t > 0)

    def payment_amount(self, t):
        """The level monthly income."""
        return self.policy.Monthly_Income


class ImmediateAnnuity(
    AnnuitantMortality,
    AnnuityIncome,
    PayoutLives,
    PayoutCashflows,
    PayoutReserves,
    PayoutProduct,
):
    """The immediate annuity: its own rates and ports joined to the shared payout contract."""

    CODE, LABEL, BASES = (
        "IMMEDIATE_ANNUITY",
        "Single-premium immediate annuity",
        ("reserving", "be"),
    )
    FIELDS = (
        "Age_at_Entry",
        "Gender_Code",
        "Duration_in_Months",
        "Monthly_Income",
        "Guarantee_Months",
        "Payment_Advance",
        "Annuitant_Alive",
    )

    def payment_outgo(self, t):
        """The payout family's payment port: the month's annuity payments."""
        return self.payments(t)

    def expense_outgo(self, t):
        """The payout family's expense port: the month's maintenance expenses."""
        return self.expenses(t)
