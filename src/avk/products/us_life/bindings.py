"""United States life binding names: product codes, table names and run capabilities."""

from avk.products.capabilities import Capabilities

LEVEL_TERM = "US_TERM"
WHOLE_LIFE = "US_WHOLE_LIFE"
TERM_POLICY_TABLE = "policies_us_term"
WHOLE_LIFE_POLICY_TABLE = "policies_us_whole_life"

# Every rate by age has one column for each sex and smoking status, in risk class order.
RISK_CLASSES = ("Male Nonsmoker", "Female Nonsmoker", "Male Smoker", "Female Smoker")
INSURED_MORTALITY = "us_mortality"
VALUATION_MORTALITY = "us_valuation_mortality"
VALUATION_RATES = "us_valuation_rates"
# Keys of the published statutory rates: guarantees of up to 10 years, up to 20, and longer.
GUARANTEE_BANDS = (10, 20, 30)

RENEWAL_PREMIUMS = "renewal_premiums_us_term"
LEVEL_END_LAPSES = "level_end_lapses_us_term"
LEVEL_END_MORTALITY = "level_end_mortality_us_term"
TERM_LAPSES = "lapse_rates_us_term"
TERM_COMMISSIONS = "commissions_us_term"
TERM_EXPENSES = "expenses_us_term"
WHOLE_LIFE_LAPSES = "surrender_rates_us_whole_life"
WHOLE_LIFE_COMMISSIONS = "commissions_us_whole_life"
WHOLE_LIFE_EXPENSES = "expenses_us_whole_life"

WHOLE_LIFE_AGE = 121  # a person who reaches it is paid the sum assured
CASH_VALUE_RATE_FLOOR = "cash_value_interest_floor"

BASES = ("reserving", "be")
CAPABILITIES = Capabilities(
    {"Valuation": BASES, "Cases": BASES, "USReserves": ("reserving",), "USGAAP": ("be",)},
    bases=BASES,
    note="IFRS 17 and StressCapital are not defined for the United States products",
)
