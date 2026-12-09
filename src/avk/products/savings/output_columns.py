"""Public output labels and their product-column bindings for the savings family."""

from avk.products.term.output_columns import BE_LAYER as TERM_BE_LAYER
from avk.products.term.output_columns import PRESENT_VALUES as TERM_PRESENT_VALUES

EXITS = (
    ("lives_so_begin", "lives_begin"),
    ("deaths", "deaths"),
    ("surrenders", "lapses"),
    ("maturities", "maturities"),
    ("lives_so_end", "lives_end"),
)

CASHFLOWS = (
    "premiums",
    "commissions",
    "initial_expense",
    "renewal_expenses",
    "claim_expenses",
    "death_benefits",
    "surrender_benefits",
    "maturity_benefits",
    "interest_on_cashflows",
    "net_cashflows",
    "discounted_net_cf",
    "gross_reserve_pp",
    "net_reserve_pp",
)

# The policy account per policy in force (shared by both bases) and its average in the
# aggregate file: the in-force amount over the lives it belongs to.
LEDGER_PER_POLICY = (
    ("account_begin", "account_begin_in_force", "lives_begin"),
    ("account_deposit", "account_deposit_in_force", "lives_begin"),
    ("account_credit", "account_credit_in_force", "lives_begin"),
    ("account_charge", "account_charge_in_force", "lives_begin"),
    ("account_withdrawal", "account_withdrawal_in_force", "lives_begin"),
    ("account_end", "account_end_in_force", "lives_end"),
)

# The account of the expected lives in force, on each basis.
LEDGER_IN_FORCE = (
    "account_begin_in_force",
    "account_deposit_in_force",
    "account_credit_in_force",
    "account_charge_in_force",
    "account_withdrawal_in_force",
    "account_exits_in_force",
    "account_end_in_force",
)

# The best-estimate profit chain and present values, as for TERM, without reinsurance and
# without the IFRS 17 BEL group.
BE_LAYER = tuple(
    (name, column)
    for name, column in TERM_BE_LAYER
    if column not in ("reins_premiums", "reins_recoveries")
)
PRESENT_VALUES = tuple(
    (name, column)
    for name, column in TERM_PRESENT_VALUES
    if column not in ("ifrs_bel", "ifrs_bel_pp", "ifrs_expense_capital")
)

# The deferred annuity: lives in deferral, then the payout contract's states.
DEFERRED_STATES = (
    ("lives_so_begin", "lives_begin"),
    ("deferral_deaths", "deferral_deaths"),
    ("surrenders", "surrenders"),
    ("vestings", "vestings"),
    ("lives_so_end", "lives_end"),
    ("annuitants_begin", "alive_begin"),
    ("annuitant_deaths", "deaths"),
    ("terminal_exits", "terminal_exits"),
    ("annuitants_end", "alive_end"),
    ("guarantee_begin", "certain_begin"),
    ("guarantee_end", "certain_end"),
    ("paid_lives", "paid_lives"),
    ("in_payment_end", "in_force_end"),
    ("in_force_end", "total_in_force_end"),
)
DEFERRED_CASHFLOWS = (
    ("premiums", "premiums"),
    ("commissions", "commissions"),
    ("initial_expense", "initial_expense"),
    ("deferral_expenses", "deferral_expenses"),
    ("death_benefits", "death_benefits"),
    ("surrender_benefits", "surrender_benefits"),
    ("vesting_proceeds", "vesting_proceeds"),
    ("payments", "payments"),
    ("payment_expenses", "expenses"),
    ("deferral_interest", "deferral_interest"),
    ("deferral_net_cashflows", "deferral_net_cashflows"),
    ("payout_interest", "interest_on_cashflows"),
    ("payout_net_cashflows", "net_cashflows"),
    ("net_cashflows", "total_net_cashflows"),
    ("deferral_reserve", "deferral_reserve"),
    ("payout_reserve", "reserve"),
    ("reserve", "total_reserve"),
    ("reserve_pp", "total_reserve_pp"),
)
