"""Public output names of the United States life products and the columns they read."""

EXITS = (
    ("num_alive_begin", "lives_begin"),
    ("num_deaths", "deaths"),
    ("num_lapses", "lapses"),
    ("num_maturities", "maturities"),
    ("num_alive_end", "lives_end"),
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
    "net_cashflows",
    "gross_reserve_amount",
    "gross_reserve_pp",
    "gross_premium_value",
    "net_premium_reserve",
    "deferred_premium",
)
# The reserve of one policy in force, step by step, in the policy file and the monthly file.
RESERVE_STEPS = (
    ("NPR_BEFORE_FLOORS", "reserve_before_floors"),
    ("NPR_INSURANCE_COST_FLOOR", "insurance_cost_floor"),
    ("NPR_CASH_VALUE", "cash_value_pp"),
    ("NPR", "net_premium_reserve_pp"),
    ("NPR_DEFERRED_PREMIUM", "deferred_premium_pp"),
)
