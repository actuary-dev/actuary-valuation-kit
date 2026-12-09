"""Savings family binding names: product codes, table names and run capabilities."""

from avk.products.capabilities import Capabilities

ENDOWMENT = "NONPAR_SAVINGS"
ENDOWMENT_POLICY_TABLE = "policies_nonpar_savings"
SURRENDER_RATES = "surrender_rates_nonpar_savings"
SURRENDER_VALUES = "surrender_values_nonpar_savings"
COMMISSIONS = "commissions_nonpar_savings"
EXPENSES = "expenses_nonpar_savings"

BASES = ("reserving", "be")
# Run modes and the bases each reports; every other mode fails during preflight.
ENDOWMENT_CAPABILITIES = Capabilities(
    {"Valuation": BASES, "Cases": BASES},
    bases=BASES,
    note="StressCapital and IFRS 17 need a capital and a measurement contract for savings first",
)

DEFERRED = "DEFERRED_ANNUITY"
DEFERRED_POLICY_TABLE = "policies_deferred_annuity"
DEFERRED_SURRENDER_RATES = "surrender_rates_deferred_annuity"
DEFERRED_SURRENDER_CHARGES = "surrender_charges_deferred_annuity"
DEFERRED_COMMISSIONS = "commissions_deferred_annuity"
ANNUITY_FACTORS = "annuity_factors_deferred_annuity"
# Policy status labels and the (Deferred, Payout_Alive, Payout_Certain) fields they prepare.
DEFERRED_STATUS = {
    "Deferred": (1, 0, 0),
    "In Payment": (0, 1, 0),
    "Guarantee Only": (0, 0, 1),
}
DEFERRED_CAPABILITIES = Capabilities(
    {"Valuation": BASES, "Cases": BASES},
    bases=BASES,
    note=(
        "StressCapital and IFRS 17 need a capital and a measurement contract for savings and "
        "longevity business first"
    ),
)
