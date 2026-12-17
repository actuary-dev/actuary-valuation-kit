"""The kinds of output measure, how each may be combined, and which add across policies.

A kind says what one value of an output column is: a flow in the month, an opening or
closing stock, a present value, a book ratio, a value per policy, a contractual amount or a
descriptive attribute. The output dictionary assigns one kind to every output column; the
comparison, the trace and Studio read `summable` to decide whether policy values may be
added to a book amount.
"""

KEY = "key"
FLOW = "flow"
OPENING = "opening stock"
CLOSING = "closing stock"
PRESENT_VALUE = "present value"
BOOK_RATIO = "book ratio"
PER_POLICY = "per-policy value"
CONTRACT = "contract amount"
ATTRIBUTE = "policy attribute"
KINDS = (KEY, FLOW, OPENING, CLOSING, PRESENT_VALUE, BOOK_RATIO, PER_POLICY, CONTRACT, ATTRIBUTE)

AGGREGATION = {
    KEY: "identifies rows; never summed",
    FLOW: "additive: sum over policies, products and steps (arises in month t)",
    OPENING: "stock at the start of month t: sum over policies at one step, never over steps",
    CLOSING: "stock at the end of month t: sum over policies at one step, never over steps",
    PRESENT_VALUE: (
        "value at the end of month t of later cashflows: sum over policies at one step, "
        "never over steps"
    ),
    BOOK_RATIO: (
        "ratio: sum the numerator and the denominator over the group, then divide; "
        "never sum or average the ratio"
    ),
    PER_POLICY: (
        "per-survivor value: combine with exposure (lives) weights, as numerator over "
        "denominator; never sum"
    ),
    CONTRACT: (
        "contractual amount of each policy, not weighted by survival: sum over policies at "
        "one step for a control total, never over steps"
    ),
    ATTRIBUTE: (
        "descriptive value of a policy (a time, code, indicator, factor or rate): never "
        "summed; compare policy by policy"
    ),
}

# Values of separate policies at one step add up to a book amount for these kinds only.
SUMMABLE = frozenset({FLOW, OPENING, CLOSING, PRESENT_VALUE, CONTRACT})


def summable(kind: str | None) -> bool:
    """True when policy values of this kind add up to a book amount at one step."""
    return kind in SUMMABLE
