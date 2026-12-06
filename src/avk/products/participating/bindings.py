"""Participating constants: product code, table names, status codes, regimes and fields."""

CODE = "PARTICIPATING"
LABEL = "Participating endowment"
BASES = ("reserving", "be", "mc")

POLICY_TABLE = "policies_par"
POLICY_CAPITAL_TABLE = "par_policy_capital"
POLICY_CAPITAL_FIELDS = ("Nonfinancial_Capital", "Nonhedgeable_Capital")

# Policy Status codes.
STATUS_IN_FORCE, STATUS_PAID_UP, STATUS_REVIVED = 0, 1, 2
STATUSES = (STATUS_IN_FORCE, STATUS_PAID_UP, STATUS_REVIVED)

# Regimes: the code is the key of `par_regulation`.
REGIME_IRDAI_2024 = "IRDAI_2024"

PREMIUM_FREQUENCIES = (1, 2, 4, 12)
# Variant field suffix of each premium frequency (modal factors and minimum premiums).
MODES = {1: "annual", 2: "half_yearly", 4: "quarterly", 12: "monthly"}
GENDER_CODES = {"M": 0, "F": 1}
SMOKER_CODES = {"NS": 0, "S": 1}
MEASUREMENT_MODELS = ("VFA",)
LIMITED_TERM_SLOTS = 4

# Logical assumption tables.
VARIANTS_TABLE = "par_variants"
BONUS_RATES_TABLE = "par_bonus_rates"
REGULATION_TABLE = "par_regulation"
FUND_MIX_TABLE = "par_fund_mix"
BONUS_SCALES_TABLE = "par_bonus_scales"
GSV_SCALES_TABLE = "par_gsv_scales"
DECLARED_RATES_TABLE = "par_declared_rates"
FUND_CURVES_TABLE = "par_fund_curves"
SPOT_RATES_TABLE = "par_spot_rates"
LAPSE_TABLE = "lapse_rates_par"
COMMISSIONS_TABLE = "commissions_par"
KEYED_TABLES = (VARIANTS_TABLE, BONUS_RATES_TABLE, REGULATION_TABLE, FUND_MIX_TABLE)
YEAR_KEY_TABLES = (BONUS_SCALES_TABLE, GSV_SCALES_TABLE)
TABLES = (
    *KEYED_TABLES,
    *YEAR_KEY_TABLES,
    DECLARED_RATES_TABLE,
    FUND_CURVES_TABLE,
    SPOT_RATES_TABLE,
    LAPSE_TABLE,
    COMMISSIONS_TABLE,
)

# Curve fields.
FUND_CURVE_FIELDS = ("par_fund_return", "expense_inflation_add")
SPOT_FIELDS = ("risk_free", "ifrs17")

# Policy table columns by group (design 5.2); every column is required.
KEY_COLUMNS = ("Policy Number", "Product Code", "Product Variant", "Valuation Date")
CONTRACT_COLUMNS = (
    "Policy Start Date",
    "Policy Term (Years)",
    "Premium Payment Term (Years)",
    "Premium Frequency",
    "Annualised Premium",
    "Sum Assured",
    "Distribution Channel",
    "Currency",
)
LIFE_COLUMNS = (
    "Date of Birth",
    "Age at Policy Start",
    "Gender",
    "Smoking Status",
    "Underwriting Class",
    "EMR",
    "Flat Extra",
    "Flat Extra Term (Years)",
)
STATUS_COLUMNS = ("Policy Status", "Status Date", "Revival Date", "Paid Up Sum Assured")
HISTORY_COLUMNS = (
    "Premiums Paid To Date",
    "Instalments Paid",
    "Vested Reversionary Bonus",
    "Opening Asset Share",
    "Asset Share Scaling",
)
IFRS_COLUMNS = (
    "Portfolio",
    "Issue Cohort",
    "Profitability Group",
    "Transition Approach",
    "Measurement Model",
    "Legal Entity",
)
POLICY_COLUMNS = (
    *KEY_COLUMNS,
    *CONTRACT_COLUMNS,
    *LIFE_COLUMNS,
    *STATUS_COLUMNS,
    *HISTORY_COLUMNS,
    *IFRS_COLUMNS,
)
# The only column that may be empty (required for revived policies only).
OPTIONAL_VALUE_COLUMNS = ("Revival Date",)

# Product parameters (column PARTICIPATING of `product_parameters`).
DYNAMIC_LAPSE_PARAMETERS = (
    "dyn_lapse_cut_slope",
    "dyn_lapse_rise_slope",
    "dyn_lapse_mult_floor",
    "dyn_lapse_mult_cap",
)
PARAMETERS = (
    "mortality_experience_pct",
    "female_setback_years",
    "smoker_loading",
    "reserving_margin_mortality",
    "paid_up_surrender_rate",
    *DYNAMIC_LAPSE_PARAMETERS,
    "cash_take_up",
    "reserving_margin_lapse",
    "acquisition_expense_fixed",
    "acquisition_expense_pct_ap",
    "maintenance_expense_pa",
    "claim_expense",
    "expense_inflation",
    "pricing_expense_uplift",
    "reserving_margin_expense",
    "reserving_margin_inflation",
    "valuation_rate",
    "investment_expense",
    "tax_rate",
    "hurdle_rate",
    "ifrs17_coc_rate",
    "ifrs17_ra_discount_rate",
    "contingency_rate",
    "ssv_comparator_rate",
    "opening_estate_per_policy",
    "opening_estate_pct_reserve",
    "nh_capital_flat",
    "nh_capital_ratio",
    "nf_capital_flat",
    "nf_capital_ratio",
    "nsp_threshold",
    "stress_capital_source",
    "historic_fund_return",
    "stress_mortality_level",
    "stress_mortality_catastrophe",
    "stress_lapse_up",
    "stress_lapse_down",
    "stress_expense_level",
    "stress_expense_inflation",
    "stress_equity",
    "stress_interest_up",
    "stress_interest_down",
)

# Explicit defaults keep bases prepared before IFRS 17 support usable.
PARAMETER_DEFAULTS = {
    "nf_capital_flat": 0.0,
    "nf_capital_ratio": 0.05,
    "nsp_threshold": 0.01,
    "stress_capital_source": 0.0,
}
