"""Public output labels and their product-column bindings."""

# Contracts, as `DECREMENTS_<name>_<layer>`.
FIXED_STATES = (
    ("contracts_begin", "lives_begin"),
    ("deaths", "deaths"),
    ("surrenders", "surrenders"),
    ("contract_ends", "contract_ends"),
    ("contracts_end", "lives_end"),
)
# The outgo and the reserves of both products, as `CASHFLOWS_<name>_<layer>`.
GROUP_CASHFLOWS = (
    ("outgo_at_start", "outgo_at_start"),
    ("outgo_at_end", "outgo_at_end"),
    ("benefits", "benefits"),
    ("surrender_value", "surrender_value"),
    ("formula_reserve", "formula_reserve"),
    ("reserve", "reserve"),
)
FIXED_CASHFLOWS = (
    ("death_benefits", "death_benefits"),
    ("surrender_benefits", "surrender_benefits"),
    ("maturity_benefits", "maturity_benefits"),
    ("expenses", "expenses"),
    ("account", "account_end_in_force"),
)
INCOME_CASHFLOWS = (("payments", "payments"), ("expenses", "expenses"))
