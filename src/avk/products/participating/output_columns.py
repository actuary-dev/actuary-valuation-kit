"""Public output labels of the skeleton product and their columns (phase P2b extends them)."""

# Aggregate entries: (output name, column), basis-independent in P1. The aggregate is the
# number of policies with the flag set in the month; the seriatim file holds step 1.
FLAGS = (
    ("time_in_projection", "in_projection"),
    ("time_premium_due", "premium_due"),
    ("time_bonus_vests", "bonus_vests"),
    ("time_maturity", "maturity"),
)
SERIATIM_STEP = 1
