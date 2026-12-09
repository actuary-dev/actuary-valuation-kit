"""Public output labels and their product-column bindings for UNIVERSAL_LIFE."""

from avk.products.savings.output_columns import BE_LAYER as BE_LAYER
from avk.products.savings.output_columns import LEDGER_IN_FORCE as SAVINGS_LEDGER_IN_FORCE
from avk.products.savings.output_columns import LEDGER_PER_POLICY as LEDGER_PER_POLICY
from avk.products.savings.output_columns import PRESENT_VALUES as PRESENT_VALUES

EXITS = (
    ("lives_so_begin", "lives_begin"),
    ("deaths", "deaths"),
    ("surrenders", "surrenders"),
    ("depletion_lapses", "depletion_lapses"),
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

# The account in force on each basis, with the interest the floor adds to it.
LEDGER_IN_FORCE = (*SAVINGS_LEDGER_IN_FORCE, "floor_credit_in_force")

# The contract's charges, crediting and grace state per policy (shared by both bases): the
# per-policy-month file reports them for each policy.
CONTRACT = (
    "premium_load_charge",
    "policy_fee_charge",
    "net_amount_at_risk",
    "coi_rate",
    "coi_charge",
    "charges_due",
    "charge_shortfall",
    "grace_months",
    "declared_rate",
    "credited_rate",
    "floor_binds",
    "floor_credit",
    "death_benefit_pp",
    "surrender_value_pp",
)
