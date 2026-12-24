"""Term binding names and strict parameter requirements."""

# Mortality columns in code order: a sex code is its column's position (validation.py).
SEX = ("Male", "Female", "Transgender")
INITIAL = ("SA", "% of Prem", "Fixed", "% of SA")
RENEWAL = ("Fixed expenses", "Claim expenses", "% of Prem")
# The IFRS 17 renewal schedules (curves of `common/ifrs_bel.py`) and their column of
# `ifrs17_renewal_expenses_term`, in `RENEWAL` order.
IFRS_SCHEDULES = {
    "ifrs17_renewal_fixed": "Fixed expenses",
    "ifrs17_renewal_claim": "Claim expenses",
    "ifrs17_renewal_premium": "% of Prem",
}
