"""A policy account rolled forward month by month: the reusable savings ledger.

The ledger holds one policy's account while the policy is in force. Each month, in order:

1. the month opens with last month's closing account (at the valuation instant, the opening
   account from the policy data: the in-force state, never re-derived by the projection);
2. the month's deposit is added and its charges are deducted at the start of the month;
3. interest is credited for the month on what remains, at the product's monthly rate;
4. withdrawals are paid at the end of the month.

    account_end = account_begin + account_deposit + account_credit
                  - account_charge - account_withdrawal

holds every month for every policy, and `account_begin(t) == account_end(t - 1)`. Month 0 is
the valuation instant: products supply no deposit, charge, crediting or withdrawal then, so
the account closes month 0 at its opening value.

The `*_in_force` columns are the same items for the expected lives in force, so the book
reconciles as well: the opening in-force account plus deposits and crediting, less charges,
withdrawals and the accounts of the lives that exit in the month (deaths, surrenders,
maturities or vesting), is the closing in-force account.

Ports the product supplies (per policy in force): `opening_account`, `account_deposit`,
`account_charge`, `account_crediting_rate` (monthly) and `account_withdrawal`, with
`lives_begin` and `lives_end`.
"""

from avk.model.lang import Component, prev


class AccountLedger(Component):
    """The policy account and its in-force roll-forward."""

    REQUIRES = (
        "opening_account",
        "account_deposit",
        "account_charge",
        "account_crediting_rate",
        "account_withdrawal",
        "lives_begin",
        "lives_end",
    )

    def account_begin(self, t):
        """The account at the start of the month: last month's closing account; at the
        valuation instant, the opening account from the policy data."""
        return prev(self.account_end, self.opening_account(t))

    def account_credit(self, t):
        """Interest credited for the month on the account after its deposit and charges."""
        return (
            self.account_begin(t) + self.account_deposit(t) - self.account_charge(t)
        ) * self.account_crediting_rate(t)

    def account_end(self, t):
        """The account at the end of the month: opening, plus deposit and crediting, less
        charges and withdrawals."""
        return (
            self.account_begin(t)
            + self.account_deposit(t)
            + self.account_credit(t)
            - self.account_charge(t)
            - self.account_withdrawal(t)
        )

    def account_begin_in_force(self, t):
        """The opening account of the expected lives in force at the start of the month."""
        return self.account_begin(t) * self.lives_begin(t)

    def account_deposit_in_force(self, t):
        """Deposits made by the lives in force at the start of the month."""
        return self.account_deposit(t) * self.lives_begin(t)

    def account_credit_in_force(self, t):
        """Interest credited to the accounts of the lives in force at the start of the month."""
        return self.account_credit(t) * self.lives_begin(t)

    def account_charge_in_force(self, t):
        """Charges deducted from the accounts of the lives in force at the start of the
        month."""
        return self.account_charge(t) * self.lives_begin(t)

    def account_withdrawal_in_force(self, t):
        """Withdrawals paid from the accounts of the lives in force at the start of the
        month."""
        return self.account_withdrawal(t) * self.lives_begin(t)

    def account_exits_in_force(self, t):
        """The closing accounts of the lives that exit during the month."""
        return self.account_end(t) * (self.lives_begin(t) - self.lives_end(t))

    def account_end_in_force(self, t):
        """The closing account of the expected lives in force at the end of the month."""
        return self.account_end(t) * self.lives_end(t)
