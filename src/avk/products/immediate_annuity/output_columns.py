"""Public output labels and their product-column bindings."""

# Contract states, as `decrements_<name>_<layer>`.
STATES = (
    ("annuitants_begin", "alive_begin"),
    ("deaths", "deaths"),
    ("terminal_exits", "terminal_exits"),
    ("annuitants_end", "alive_end"),
    ("guarantee_begin", "certain_begin"),
    ("guarantee_end", "certain_end"),
    ("contract_exits", "contract_exits"),
    ("in_force_end", "in_force_end"),
    ("paid_lives", "paid_lives"),
)
# Cashflows and reserves, as `cashflows_<name>_<layer>`.
CASHFLOWS = (
    ("payments", "payments"),
    ("expenses", "expenses"),
    ("interest_on_cashflows", "interest_on_cashflows"),
    ("net_cashflows", "net_cashflows"),
    ("reserve", "reserve"),
    ("reserve_pp", "reserve_pp"),
)
