"""UNIVERSAL_LIFE codes, table names, labels, the floor switch and its run capabilities."""

from avk.products.capabilities import Capabilities

CODE = "UNIVERSAL_LIFE"
LABEL = "Universal life with a minimum crediting guarantee"
POLICY_TABLE = "policies_universal_life"
COI_RATES = "coi_rates_universal_life"
SURRENDER_RATES = "surrender_rates_universal_life"
SURRENDER_CHARGES = "surrender_charges_universal_life"
COMMISSIONS = "commissions_universal_life"
PREMIUM_PATTERNS = "premium_patterns_universal_life"
EXPENSES = "expenses_universal_life"
# Death benefit option labels and the `Death_Benefit_Option` field they prepare: level face
# (the larger of the face and the account) or face plus account.
OPTION_CODES = {"Level": 0, "Increasing": 1}
# The product parameter that switches the contractual crediting floor on (1) or off (0). The
# paired guarantee cost (`avk.runs.guarantee_cost`) projects the same run with each value.
FLOOR_SWITCH = "crediting_floor_applies"
GRACE_PERIOD = "grace_period_months"
# Run modes and the bases each reports; every other mode fails during preflight.
CAPABILITIES = Capabilities(
    {"Valuation": ("reserving", "be"), "Cases": ("reserving", "be")},
    bases=("reserving", "be"),
    note=(
        "UNIVERSAL_LIFE values the policy account and its crediting floor on deterministic or "
        "stochastic rate paths: StressCapital and IFRS 17 need a capital and a measurement "
        "contract for account-based business first"
    ),
)
