"""IMMEDIATE_ANNUITY codes, table names, labels and its run capabilities."""

from avk.products.capabilities import Capabilities

CODE = "IMMEDIATE_ANNUITY"
LABEL = "Single-premium immediate annuity"
POLICY_TABLE = "policies_immediate_annuity"
MORTALITY_TABLE = "annuitant_mortality"
# Mortality columns in code order: a sex code is its column's position.
SEX = ("Male", "Female")
GENDER_CODES = {"M": 0, "F": 1, "Male": 0, "Female": 1}
# Payment timing labels and the `Payment_Advance` field they prepare.
TIMING_CODES = {"Arrears": 0, "Advance": 1}
# Annuitant status labels and the `Annuitant_Alive` field they prepare.
STATUS_CODES = {"Alive": 1, "Deceased": 0}
TERMINAL_AGE = "annuity_terminal_age"
# Run modes and the bases each reports; every other mode fails during preflight.
CAPABILITIES = Capabilities(
    {"Valuation": ("reserving", "be"), "Cases": ("reserving", "be")},
    bases=("reserving", "be"),
    note=(
        "IMMEDIATE_ANNUITY values in-force annuities in payment: StressCapital and IFRS 17 "
        "need a capital and a measurement contract for longevity business first"
    ),
)
