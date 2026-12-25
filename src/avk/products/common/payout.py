"""The payout contract: an income paid while the annuitant lives, and for a guaranteed
period whether the annuitant lives or not.

Each contract is in one of two states. While the annuitant is alive, deaths and the exit at
the terminal age leave the alive state. A contract whose annuitant has left that state
continues in the guarantee state while guaranteed payments remain, and pays them to the
beneficiary. Payments are made in advance (at the start of the month, to the contracts in
force then) or in arrears (at the end of the month, to the annuitants who survived it and,
for a guaranteed payment, to every contract in the guarantee).

The present value follows the engine's convention (`common/reserves.py`): the net cashflow
is outgo at the end of the month, so a payment at the start of the month is carried to the
end with a month's interest, and `pv(t) = (pv(t + 1) + cf(t)) / (1 + i(t))`. Month 0 is the
valuation instant and carries no cashflow; the reserve at step 0 is the value at the
valuation date.

Ports the product supplies:

- `q`: monthly mortality, zero at the valuation instant;
- `terminal`: 1 in the month the surviving annuitants reach the terminal age (they exit at
  its end, after an arrears payment);
- `policy_month`, `initial_alive` (1 when the annuitant is alive at the valuation date, 0
  when only the guarantee continues) and `guarantee_end_month` (the policy month of the last
  guaranteed payment, 0 for none);
- `payment_due` (1 in a month with a payment), `in_advance` (1 for payment at the start of
  the month, 0 at the end), `payment_amount` and `expense_per_payment`;
- `discount_rate`, the basis's monthly rate;
- the family ports `payment_outgo` and `expense_outgo` (`lang.PayoutProduct`).
"""

from avk.model.lang import Component, by_basis, curve, if_, nxt, param, prev, scen
from avk.products.common.case_shocks import ExpenseInflation, RateShocks


class PayoutLives(Component):
    """The alive and guarantee states of each contract, and the contracts paid each month."""

    REQUIRES = (
        "q",
        "terminal",
        "policy_month",
        "initial_alive",
        "guarantee_end_month",
        "in_advance",
    )

    def alive_begin(self, t):
        """Annuitants alive at the start of the month; at the valuation instant 1 for a living
        annuitant and 0 when only the guarantee continues."""
        return prev(self.alive_end, self.initial_alive(t))

    def deaths(self, t):
        """Deaths of annuitants during the month."""
        return self.alive_begin(t) * self.q(t)

    def terminal_exits(self, t):
        """Annuitants surviving the month in which they reach the terminal age: they leave the
        alive state at its end."""
        return (self.alive_begin(t) - self.deaths(t)) * self.terminal(t)

    def alive_end(self, t):
        """Annuitants alive at the end of the month, floored at zero."""
        return max(self.alive_begin(t) - self.deaths(t) - self.terminal_exits(t), 0.0)

    def guaranteed(self, t):
        """1 when the month's payment is guaranteed: paid whether or not the annuitant lives."""
        return self.policy_month(t) <= self.guarantee_end_month(t)

    def certain_begin(self, t):
        """Contracts paying only the guarantee at the start of the month; at the valuation
        instant 1 when the annuitant has already died within the guarantee."""
        return prev(self.certain_end, 1 - self.initial_alive(t))

    def certain_end(self, t):
        """Contracts paying only the guarantee at the end of the month: those at its start, the
        month's deaths and terminal exits, while a guaranteed payment remains after it."""
        return (self.certain_begin(t) + self.deaths(t) + self.terminal_exits(t)) * (
            self.policy_month(t) < self.guarantee_end_month(t)
        )

    def contract_exits(self, t):
        """Contracts with no payment left after the month: deaths and terminal exits after the
        guarantee, and guarantees paid out in full."""
        return self.alive_begin(t) + self.certain_begin(t) - self.alive_end(t) - self.certain_end(t)

    def in_force_end(self, t):
        """Contracts with payments still to come at the end of the month."""
        return self.alive_end(t) + self.certain_end(t)

    def paid_lives(self, t):
        """Contracts paid the month's payment. In advance: the annuitants alive at its start
        and the guarantee contracts. In arrears: the annuitants surviving the month and, for a
        guaranteed payment, the guarantee contracts including the month's deaths."""
        return if_(
            self.in_advance(t) > 0,
            self.alive_begin(t) + self.certain_begin(t) * self.guaranteed(t),
            self.alive_begin(t)
            - self.deaths(t)
            + (self.certain_begin(t) + self.deaths(t)) * self.guaranteed(t),
        )


class PayoutCashflows(Component):
    """Expected payments and the per-payment maintenance expense."""

    REQUIRES = ("paid_lives", "payment_due", "payment_amount", "expense_per_payment")

    def payments(self, t):
        """The payment for each contract paid this month."""
        return self.payment_amount(t) * self.paid_lives(t) * self.payment_due(t)

    def expenses(self, t):
        """The maintenance expense of each payment made, paid with it."""
        return self.expense_per_payment(t) * self.paid_lives(t) * self.payment_due(t)


class PayoutReserves(Component):
    """Outgo by timing, the net cashflow and the reserve: the present value of the payments
    and expenses still to come, at the basis's discount rate."""

    REQUIRES = ("payment_outgo", "expense_outgo", "in_advance", "discount_rate", "in_force_end")

    def outgo_at_start(self, t):
        """Payments and expenses made at the start of the month (in advance)."""
        return (self.payment_outgo(t) + self.expense_outgo(t)) * self.in_advance(t)

    def outgo_at_end(self, t):
        """Payments and expenses made at the end of the month (in arrears)."""
        return (self.payment_outgo(t) + self.expense_outgo(t)) * (1 - self.in_advance(t))

    def interest_on_cashflows(self, t):
        """The month's interest on the start-of-month outgo: negative, the interest the
        reserve no longer earns on what it paid out."""
        return -self.outgo_at_start(t) * self.discount_rate(t)

    def net_cashflows(self, t):
        """Outgo at the end of the month, interest included: positive when the reserve pays."""
        return (self.outgo_at_start(t) + self.outgo_at_end(t) - self.interest_on_cashflows(t)) * (
            t > 0
        )

    def pv_net_cashflows(self, t):
        """Present value at the start of month `t` of the net cashflows from `t` onwards."""
        return (nxt(self.pv_net_cashflows, 0.0) + self.net_cashflows(t)) / (
            1 + self.discount_rate(t)
        )

    def reserve(self, t):
        """The reserve for the contracts at the end of month `t`: the present value of what is
        still to be paid. At step 0 it is the value at the valuation date."""
        return nxt(self.pv_net_cashflows, 0.0)

    def reserve_pp(self, t):
        """The reserve per contract in force at the end of the month (zero once none is)."""
        return self.reserve(t) / max(self.in_force_end(t), 1e-6)


class PaymentBasis(RateShocks, ExpenseInflation):
    """When a payment is made, what it costs to make and the rate that discounts it."""

    expense_amount = param("expense_per_payment")
    mad_expense = by_basis(reserving=param("prudent_margin_expense"), be=0.0)
    valuation_rate = by_basis(reserving=scen("vroi"), be=scen("reference_forward"))
    # The curve the scenario generator reads for `vroi` and `reference_forward`.
    interest_curve = curve("interest_rates")

    def in_advance(self, t):
        """1 for payment at the start of each month, 0 for payment at its end."""
        return self.policy.Payment_Advance

    def expense_per_payment(self, t):
        """The maintenance expense of one payment, with the case shock, inflated from the
        valuation date and loaded by the expense margin on the reserving basis."""
        return (
            (self.expense_amount + self.expense_add[t])
            * self.expense_mult[t]
            * self.inflation_factor(t)
            * (1 + self.mad_expense)
        )

    def discount_rate(self, t):
        """The basis's monthly discount rate: VROI on reserving, reference forward on BE."""
        return self.valuation_rate[t]
