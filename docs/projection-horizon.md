# How far to project each policy

Reserves and present values work backwards from a zero value after the last projected
month. If the book still has policies in force then, the calculation omits later premiums,
claims, expenses and benefits. The effect can go either way.

Step zero is the valuation month. A projection of Y years covers steps 0 through 12Y - 1.
If the latest possible final step in the book is L, the required whole years are
ceil((L + 1) / 12), with a minimum of zero. A policy ending before step 1 adds no
future requirement. For a December valuation, step 11 is the following November.
A payment at step 12 needs a second projection year.

## Contract rules

D is the duration in months prepared by the product. A future issue can have a negative
D, extending the required horizon. T is the term in months. A is 12 times the difference
between the terminal age in the basis and the age at entry. G is the guarantee in months
and V is the deferral in months. These are contractual limits, even when projected
survivors become very small.

| Product | Last step and included payments | Short research run | Short governed run |
| --- | --- | --- | --- |
| Term | T - D. Death claims are paid in the month of death. | Warn | Refuse |
| Accidental death rider | T - D using day-adjusted D. The event benefit ends with cover. | Warn | Refuse |
| Critical illness rider | T - D using day-adjusted D. Claimant eligibility stops at term and waiver requires a premium still due. | Warn | Refuse |
| Disability rider | T - D using day-adjusted D. Claim stock and waiver cannot extend cover. | Warn | Refuse |
| Credit life | Floor the loan term in years times 12, then subtract D. | Warn | Refuse |
| Non-participating savings | T - D, including the maturity benefit. | Warn | Refuse |
| Immediate annuity | max(A, G) - D for a living annuitant, G - D for guarantee only. | Refuse | Refuse |
| Deferred annuity | max(A, V + G) - D, or V + G - D for guarantee only. Guaranteed payments start after vesting. | Refuse | Refuse |
| Universal life | T - D, including the final account benefit. | Refuse | Refuse |
| Unit-linked | M = max(1, T - D) for active, funded and paid-up lives. Revival exits run within the term. A discontinued fund releases at max(1, min(T, lock-in months) - D). | Warn | Refuse |
| Unit-linked settlement | The first instalment is at M. Add (instalments - 1) * 12 / annual frequency for the last one. | Refuse | Refuse |
| Participating | T - D using the prepared term in months. Active, revived and paid-up lives exit by maturity. | Warn | Refuse |

The product check reports the latest calendar month, required and selected projection
years, policy count, truncated count and whether runoff is complete. The first affected
rows show each policy's own last month. A warning marks a research result as incomplete.
There is no approved terminal method for valuing the omitted tail in a governed run.

## A measured reserve difference

For one synthetic NONPAR_SAVINGS policy generated with seed 209 at 31 December 2025,
the 17-year term and 28 months of duration give step 176 (August 2040). Fifteen years
cover that payment. The base aggregate output column
`CASHFLOWS_NET_RESERVE_PP_RESERVING` at step 1 was **0.00** over one year and
**8,330.34** over 15 years, a difference of **8,330.34** in policy currency.

Reproduce both readings from the repository root with

```sh
.venv/Scripts/python -m pytest tests/runs/test_projection_horizon.py::test_reserve -q -s
```
