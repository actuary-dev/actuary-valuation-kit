"""United States annuity binding names: product codes, table names and run capabilities."""

from avk.products.capabilities import Capabilities

FIXED = "US_FIXED_ANNUITY"
INCOME = "US_INCOME_ANNUITY"
FIXED_POLICY_TABLE = "policies_us_fixed_annuity"
INCOME_POLICY_TABLE = "policies_us_income_annuity"

VALUATION_MORTALITY = "us_annuity_valuation_mortality"
MORTALITY_IMPROVEMENT = "us_annuity_mortality_improvement"
SURRENDER_RATES = "surrender_rates_us_fixed_annuity"
SURRENDER_CHARGES = "surrender_charges_us_fixed_annuity"
GUARANTEE_END_SURRENDERS = "guarantee_end_surrenders_us_fixed_annuity"
FIXED_VALUATION_RATES = "us_fixed_annuity_valuation_rates"
INCOME_VALUATION_RATES = "us_income_annuity_valuation_rates"
# The published rates of VM-V section 1.C.1, in order: four fields of one file, each its own table.
RATE_LETTERS = {
    f"{INCOME_VALUATION_RATES}{place}": f"Rate {letter}"
    for letter, place in (("A", ""), ("B", "/b"), ("C", "/c"), ("D", "/d"))
}
FUTURE_IMPROVEMENT = "future_mortality_improvement"

BASES = ("reserving", "be")
CAPABILITIES = Capabilities(
    {"Valuation": BASES, "Cases": BASES, "USAnnuityReserves": ("reserving",), "USGAAP": ("be",)},
    bases=BASES,
    note="IFRS 17 and StressCapital are not defined for the United States products",
)
