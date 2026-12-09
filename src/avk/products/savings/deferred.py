"""Deferred annuity (DEFERRED_ANNUITY). One method = one projected column.

Premiums build a policy account during the deferral period. At the end of the vesting month
the account of each surviving life is converted into a level monthly income for life (to
the terminal age), with an optional guaranteed period, at the product's guaranteed annuity
factor for the age at vesting and the guarantee:

    monthly income = account at vesting / annuity factor

From the month after vesting the contract is an annuity in payment, projected by the shared
payout contract (`common/payout.py`: `PayoutLives`, `PayoutCashflows`, `PayoutReserves`),
exactly as the immediate annuity is. Three payout columns are extended, never copied:
vested lives join the annuitants at the end of the vesting month (`alive_end`), a policy
still in deferral starts with no guaranteed-only contract (`certain_begin`), and the vesting
counts as an entry in the contract exits (`contract_exits`).

Deferral, in each month (the documented order):

1. start: the instalment due is paid by the lives in deferral and deposited in their
   accounts; the annual management charge (a twelfth, on the account after the deposit)
   and the monthly policy fee are deducted; commission and expenses are paid;
2. the account is credited a month's interest at the policy's guaranteed rate;
3. during the month: deaths from the lives in deferral, paid the larger of the account and
   the premiums paid at the end of the month;
4. end: surrenders from the survivors of death, paid the account less the surrender charge
   of the policy year (no surrender in the vesting month);
5. end of the vesting month: every remaining life vests; the account is converted (no cash
   is paid) and the first income falls due in the next month.

One mortality table serves both phases (`annuitant_mortality`, the immediate annuity's
`AnnuitantMortality` component). The reserve is the present value of the deferral
cashflows (premiums less commission, expenses and benefits) plus that of the payments and
their expenses, both at the basis's discount rate (VROI on reserving, the reference forward
rate on best estimate, as for the immediate annuity).
"""

from avk.model.lang import (
    Component,
    PayoutProduct,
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
    scen,
    table,
)
from avk.products.common.case_shocks import ExpenseInflation, RateShocks
from avk.products.common.ledger import AccountLedger
from avk.products.common.payout import PayoutCashflows, PayoutLives, PayoutReserves
from avk.products.immediate_annuity.formulas import AnnuitantMortality


class DeferralDecrements(RateShocks):
    """The lives in deferral: deaths, surrenders and vesting."""

    REQUIRES = ("q", "policy_month")
    surrender_table = table(
        "surrender_rates_deferred_annuity",
        value="Surrender Rate",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    mad_lapse = by_basis(reserving=param("prudent_margin_lapse"), be=0.0)

    def policy_year(self, t):
        """Policy year, from 1."""
        return (self.policy_month(t) - 1) // 12 + 1

    def vesting_month(self, t):
        """The policy month at whose end the account vests: the deferral period's last."""
        return self.policy.Deferral_Months

    def vesting(self, t):
        """1 in the vesting month."""
        return self.policy_month(t) == self.vesting_month(t)

    def accumulating(self, t):
        """1 in a projected month of the deferral period, after issue."""
        return (
            (t > 0) * (self.policy_month(t) >= 1) * (self.policy_month(t) <= self.vesting_month(t))
        )

    def surrender_rate(self, t):
        """Annual surrender rate by policy year and channel, loaded by (1 + MAD): only in a
        deferral month before the vesting month."""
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
            * (self.policy_month(t) >= 1)
            * (self.policy_month(t) < self.vesting_month(t))
        )

    def w(self, t):
        """Monthly surrender rate; none at the valuation instant."""
        return (1 - (1 - min(self.surrender_rate(t), 1.0)) ** (1 / 12)) * (t > 0)

    def lives_begin(self, t):
        """Lives in deferral at the start of the month; at the valuation instant 1 for a
        policy not yet vested, 0 for one in payment."""
        return prev(self.lives_end, self.policy.Deferred)

    def deferral_deaths(self, t):
        """Deaths of lives in deferral, from issue."""
        return self.lives_begin(t) * self.q(t) * (self.policy_month(t) >= 1)

    def surrenders(self, t):
        """Surrenders from the survivors of death."""
        return (self.lives_begin(t) - self.deferral_deaths(t)) * self.w(t)

    def vestings(self, t):
        """Every remaining life vests at the end of the vesting month."""
        return (self.lives_begin(t) - self.deferral_deaths(t) - self.surrenders(t)) * self.vesting(
            t
        )

    def lives_end(self, t):
        """Lives in deferral at the end of the month, floored at zero."""
        return max(
            self.lives_begin(t) - self.deferral_deaths(t) - self.surrenders(t) - self.vestings(t),
            0.0,
        )


class DeferredAccount(Component):
    """The accumulation ledger's ports: premiums in, charges out, guaranteed crediting."""

    REQUIRES = ("policy_month", "accumulating", "account_begin")
    modal_factors = table(
        "premium_frequency_factors",
        axes=(keymap("Premium_Frequency", unknown="error", above="error"),),
    )
    management_charge = param("annual_management_charge")
    policy_fee = param("monthly_policy_fee")

    def modal_factor(self, t):
        """The loading of an instalment paid more often than yearly."""
        return self.modal_factors[self.policy.Premium_Frequency]

    def premium_due(self, t):
        """1 in a month an instalment falls due, from issue to the premium payment term."""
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
        """The instalment premium per life in deferral, before the payment indicator."""
        return self.policy.Premium_Amount * self.modal_factor(t)

    def opening_account(self, t):
        """The account at the valuation date, from the policy data."""
        return self.policy.Account_Value

    def account_deposit(self, t):
        """The instalment paid at the start of the month, deposited in full."""
        return self.premium_pp(t) * self.premium_due(t)

    def account_charge(self, t):
        """A twelfth of the annual management charge on the account after the deposit, plus
        the monthly policy fee, never more than the account; only in deferral."""
        return min(
            self.account_begin(t) + self.account_deposit(t),
            (self.account_begin(t) + self.account_deposit(t)) * self.management_charge / 12
            + self.policy_fee,
        ) * self.accumulating(t)

    def account_crediting_rate(self, t):
        """The policy's guaranteed annual crediting rate as a monthly rate, in deferral."""
        return ((1 + self.policy.Crediting_Rate) ** (1 / 12) - 1) * self.accumulating(t)

    def account_withdrawal(self, t):
        """No partial withdrawal is allowed."""
        return 0.0

    def premiums_paid(self, t):
        """Premiums paid to the end of the month: the death benefit's guaranteed minimum."""
        return prev(self.premiums_paid, self.policy.Premiums_Paid) + self.account_deposit(t)


class DeferralBenefits(Component):
    """Death and surrender benefits in deferral and the account converted at vesting."""

    REQUIRES = (
        "account_end",
        "premiums_paid",
        "policy_year",
        "deferral_deaths",
        "surrenders",
        "vestings",
    )
    surrender_charges = table(
        "surrender_charges_deferred_annuity",
        value="Surrender Charge",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )

    def surrender_charge(self, t):
        """The share of the account kept on surrender in the policy year."""
        return self.surrender_charges[self.policy_year(t), self.policy.Distribution_Channel]

    def surrender_value_pp(self, t):
        """The account less the surrender charge."""
        return self.account_end(t) * (1 - self.surrender_charge(t))

    def death_benefit_pp(self, t):
        """The larger of the account and the premiums paid."""
        return max(self.account_end(t), self.premiums_paid(t))

    def death_benefits(self, t):
        """The death benefit on each death in deferral."""
        return self.death_benefit_pp(t) * self.deferral_deaths(t) * (t > 0)

    def surrender_benefits(self, t):
        """The surrender value on each surrender."""
        return self.surrender_value_pp(t) * self.surrenders(t) * (t > 0)

    def vesting_proceeds(self, t):
        """The accounts converted at vesting: an internal transfer, not a payment."""
        return self.account_end(t) * self.vestings(t)


class ConversionIncome(RateShocks, ExpenseInflation):
    """The income bought at vesting and the payout contract's ports."""

    REQUIRES = ("account_end", "policy_month", "vesting_month")
    conversion = table(
        "annuity_factors_deferred_annuity",
        axes=(
            int_axis("vesting_age", below="error", above="error"),
            keymap("Guarantee_Months", unknown="error", above="error"),
        ),
    )
    expense_amount = param("expense_per_payment")
    mad_expense = by_basis(reserving=param("prudent_margin_expense"), be=0.0)
    valuation_rate = by_basis(reserving=scen("vroi"), be=scen("reference_forward"))
    # The curve the scenario generator reads for `vroi` and `reference_forward`.
    interest_curve = curve("interest_rates")

    def vesting_age(self, t):
        """The age at vesting: entry age plus the deferral years."""
        return self.policy.Age_at_Entry + self.vesting_month(t) // 12

    def annuity_factor(self, t):
        """The guaranteed price of an income of 1 a month at the vesting age, for the
        policy's guaranteed period."""
        return self.conversion[self.vesting_age(t), self.policy.Guarantee_Months]

    def monthly_income(self, t):
        """The income per contract in payment. Until vesting, what the account would buy;
        from vesting, the income it bought, carried forward; for a policy already in
        payment, the income in the policy data."""
        return if_(
            self.policy_month(t) <= self.vesting_month(t),
            self.account_end(t) / self.annuity_factor(t),
            prev(self.monthly_income, self.policy.Monthly_Income),
        )

    def initial_alive(self, t):
        """1 when the annuitant is in payment and alive at the valuation date."""
        return self.policy.Payout_Alive

    def initial_certain(self, t):
        """1 when only the guarantee continues at the valuation date."""
        return self.policy.Payout_Certain

    def guarantee_end_month(self, t):
        """The guarantee covers the payments of the months after vesting, to its length."""
        return self.vesting_month(t) + self.policy.Guarantee_Months

    def in_advance(self, t):
        """1 for payment at the start of each month, 0 for payment at its end."""
        return self.policy.Payment_Advance

    def payment_due(self, t):
        """A payment falls due in every projected month after the vesting month."""
        return (self.policy_month(t) > self.vesting_month(t)) * (t > 0)

    def payment_amount(self, t):
        """The income per contract in payment."""
        return self.monthly_income(t)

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


class DeferralCashflows(RateShocks, ExpenseInflation):
    """Premiums, commission, expenses and benefits in deferral, and their reserve."""

    REQUIRES = (
        "premium_pp",
        "premium_due",
        "lives_begin",
        "policy_year",
        "policy_month",
        "accumulating",
        "death_benefits",
        "surrender_benefits",
        "discount_rate",
    )
    commission = table(
        "commissions_deferred_annuity",
        value="Commission Rates",
        axes=(
            int_axis("policy_year", below="clamp", above="clamp"),
            keymap("Distribution_Channel", unknown="error", above="error"),
        ),
    )
    initial_amount = param("initial_expense")
    deferral_amount = param("deferral_expense")
    mad_expense = by_basis(reserving=param("prudent_margin_expense"), be=0.0)

    def premiums(self, t):
        """Instalments falling due, for the lives in deferral."""
        return self.premium_pp(t) * self.premium_due(t) * self.lives_begin(t)

    def commissions(self, t):
        """Commission on the premiums collected, by policy year and channel."""
        return (
            self.premiums(t)
            * self.commission[self.policy_year(t), self.policy.Distribution_Channel]
        )

    def initial_expense(self, t):
        """A fixed amount once, in policy month 1: never for policies already in force."""
        return (
            (self.initial_amount + self.expense_add[t])
            * self.expense_mult[t]
            * (self.policy_month(t) == 1)
            * self.lives_begin(t)
            * (t > 0)
        )

    def deferral_expenses(self, t):
        """The annual maintenance expense of a policy in deferral, spread monthly, inflated
        from the valuation date and loaded by the expense margin on the reserving basis."""
        return (
            (self.deferral_amount + self.expense_add[t])
            * self.expense_mult[t]
            / 12
            * self.inflation_factor(t)
            * (1 + self.mad_expense)
            * self.lives_begin(t)
            * self.accumulating(t)
        )

    def deferral_interest(self, t):
        """A month's interest on the start-of-month cashflow: premiums less commission and
        expenses."""
        return (
            self.premiums(t)
            - self.commissions(t)
            - self.initial_expense(t)
            - self.deferral_expenses(t)
        ) * self.discount_rate(t)

    def deferral_net_cashflows(self, t):
        """Deferral outgo less income at the end of the month, interest included: positive
        when the reserve pays."""
        return -(
            self.premiums(t)
            - self.commissions(t)
            - self.initial_expense(t)
            - self.deferral_expenses(t)
            - self.death_benefits(t)
            - self.surrender_benefits(t)
            + self.deferral_interest(t)
        ) * (t > 0)

    def pv_deferral_net_cashflows(self, t):
        """Present value at the start of month `t` of the deferral net cashflows from `t`."""
        return (nxt(self.pv_deferral_net_cashflows, 0.0) + self.deferral_net_cashflows(t)) / (
            1 + self.discount_rate(t)
        )

    def deferral_reserve(self, t):
        """The deferral reserve at the end of month `t`; at step 0 the value at the
        valuation date."""
        return nxt(self.pv_deferral_net_cashflows, 0.0)


class DeferredTotals(Component):
    """The whole contract: deferral and payout together."""

    REQUIRES = (
        "reserve",
        "deferral_reserve",
        "net_cashflows",
        "deferral_net_cashflows",
        "lives_end",
        "in_force_end",
    )

    def total_net_cashflows(self, t):
        """Deferral and payout net cashflows."""
        return self.deferral_net_cashflows(t) + self.net_cashflows(t)

    def total_reserve(self, t):
        """Deferral and payout reserves at the end of the month."""
        return self.deferral_reserve(t) + self.reserve(t)

    def total_in_force_end(self, t):
        """Contracts in deferral or with payments still to come at the end of the month."""
        return self.lives_end(t) + self.in_force_end(t)

    def total_reserve_pp(self, t):
        """The reserve per contract in deferral or in payment at the end of the month (zero
        once none is)."""
        return self.total_reserve(t) / max(self.total_in_force_end(t), 1e-6)


class DeferredAnnuity(
    AnnuitantMortality,
    DeferralDecrements,
    DeferredAccount,
    AccountLedger,
    DeferralBenefits,
    ConversionIncome,
    DeferralCashflows,
    PayoutLives,
    PayoutCashflows,
    PayoutReserves,
    DeferredTotals,
    PayoutProduct,
):
    """The deferred annuity: an accumulation ledger joined to the shared payout contract."""

    CODE, LABEL, BASES = ("DEFERRED_ANNUITY", "Deferred annuity", ("reserving", "be"))
    FIELDS = (
        "Age_at_Entry",
        "Gender_Code",
        "Duration_in_Months",
        "Distribution_Channel",
        "Deferral_Months",
        "Premium_Amount",
        "Premium_Frequency",
        "Premium_Payment_Term",
        "Crediting_Rate",
        "Account_Value",
        "Premiums_Paid",
        "Guarantee_Months",
        "Payment_Advance",
        "Monthly_Income",
        "Deferred",
        "Payout_Alive",
        "Payout_Certain",
    )

    @override
    def alive_end(self, t):
        """Annuitants alive at the end of the month, floored at zero, plus the lives that
        vest at its end."""
        return max(self.alive_begin(t) - self.deaths(t) - self.terminal_exits(t), 0.0) + (
            self.vestings(t)
        )

    @override
    def certain_begin(self, t):
        """Contracts paying only the guarantee at the start of the month; at the valuation
        instant 1 only for a vested contract whose annuitant has died within the guarantee
        (never for a policy in deferral)."""
        return prev(self.certain_end, self.initial_certain(t))

    @override
    def contract_exits(self, t):
        """Contracts with no payment left after the month, net of the lives that entered
        payment by vesting."""
        return (
            self.alive_begin(t)
            + self.certain_begin(t)
            + self.vestings(t)
            - self.alive_end(t)
            - self.certain_end(t)
        )

    def payment_outgo(self, t):
        """The payout family's payment port: the month's annuity payments."""
        return self.payments(t)

    def expense_outgo(self, t):
        """The payout family's expense port: the expenses of the month's payments."""
        return self.expenses(t)
