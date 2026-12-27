# Term validation scope and one currency in a book

What a Term valuation accepts, what it refuses before it projects, and what is still open.
The riders share most of these rules. The last section covers the single currency of a
participating or unit-linked book. All examples use the synthetic demo books.

## Supported TERM template

| Field | Accepted | Rejected before any cast |
| --- | --- | --- |
| Age at Policy Start | Whole years at or above 0, also written `31.0` | `31.9` (it would become 31), negative, blank, `nan`, `inf` |
| Policy Term (Years), Premium Payment Term | Whole years above 0, payment term not above the policy term | Fractional terms, a payment term above the policy term (10 on 5) |
| Premium Frequency | 1, 2, 3, 4, 6 or 12 instalments a year, with a modal factor in the basis | 0, 12.5, 5 or any other value, even with a modal factor (timing counts 12 / frequency whole months) |
| Distribution Channel | Whole numbers keyed in the lapse and commission tables | `0.5` (validation), unknown channels (preparation) |
| Policy Status | `1` (or `1.0`) or blank (empty cell, empty quoted text, spaces; every row blank is accepted) | Any other code, including `0`, `2`, `999` and text |
| Sum Assured, Premium Amount | Nonnegative numbers, with or without comma thousands groups (`140,000`, `1,234.50`); zero premium warns | `1,5` or `12,00` (ambiguous digit grouping), negative, non-numeric, non-finite |
| Policy Start Date | Dates in the existing formats, including starts after the valuation date | Unparseable dates, policies that matured before the valuation date |

A single premium is one annual instalment: Premium Frequency 1 and Premium Payment Term 1.

The formulas read no Policy Status: every row is projected as in force and premium-paying.
The demo writes 1, so 1 and blank keep their behaviour. No mapping of other codes has been
invented; see owner decision D1.

Each message names the rule and the column, counts the affected rows and gives the first
data row and a remedy. It does not repeat policy numbers or raw values.

Riders reuse the Term validator and the Term premium timing. They therefore receive the
same field rules and the same premium gate before issue. Their decrement probabilities are
checked too; see "Decrement probabilities".

## Timing

Policy month 1 is the start month. The first premium falls due in policy month 1, and no
premium falls due before it. The last premium falls due in the maturity month when the
payment term equals the policy term. The maturity month also closes every remaining life.
Commission and annualised premium follow the premium.

Hand-calculated reference for a valuation on 31 Dec 2025, an annual premium of 1,200, and
modal factors of 1 / frequency:

| Start | Mode | Steps before issue | First instalment |
| --- | --- | --- | --- |
| 1 Apr 2026 | Monthly | 1–3 have no cash flow | Step 4: 100, commission 10 |
| 1 Apr 2026 | Quarterly | 1–3 have no cash flow | Step 4: 300, then steps 7, 10, ... |
| 1 Apr 2026 | Half-yearly | 1–3 have no cash flow | Step 4: 600 |
| 1 Jan 2027 | Annual | 1–12 have no cash flow | Step 13: 1,200 |
| 1 Feb 2026 (demo start) | Annual | Step 1 has no cash flow | Step 2: 1,200 |

Every premium, expense, benefit, reinsurance and net cash flow of a Term policy is zero
before issue.

Lapses are taken in the last month of each period an instalment paid for: every month for
a monthly premium, and policy months 12, 24, ... for an annual one. With an annual premium
the first lapses therefore fall in policy month 12, and lapses of the maturity month are
taken before the remaining lives mature.

Term has no paid-to date. Premiums are treated as paid up to the valuation date, and the
next instalment falls due on the policy's own schedule. Premium arrears and advance
payments are not modelled. A paid-to column, if supplied, is ignored like any other
unrecognised column.

## Decrement probabilities

Validation runs on every basis, after the basis margin, and again for each projection: the
base, each case, each stress, and each IFRS 17 risk-adjustment stress composed with an
outer case.

- Lapse: `clip((rate + add) x mult, max(0, rate - maximum decrease), 1) x (1 + MAD)` must
  lie in [0, 1]. Exactly 1 is valid. Nothing is capped. A value outside the range is
  rejected, and the message names the basis, channel, policy year, table rate, shock and
  margin.
- Mortality: the formula's documented cap at 1 remains. A negative EMR is already rejected
  by the loading band table. Only a margin below -1 can make the probability negative, and
  validation rejects it.
- Reachability: only table cells that a policy in the book can reach within the projection
  are checked: its channel, and policy years from its first month on risk to its last
  projected month. When `lapses_after_payment_term` is 0, the payment term also ends the
  reachable years. A high rate in an unused channel or in an earlier policy year does not
  block the run. Shock months are not matched to policy years, so a windowed shock is
  checked against every reachable cell. This is conservative.
- Conservation: when both probabilities are in [0, 1], deaths come from the opening lives,
  lapses come from the survivors and maturity takes the remainder. The closing lives
  therefore close without the floor at zero, and all decrement outputs stay finite. With a
  final lapse of exactly 1, a test checks deaths + lapses + maturities + closing =
  opening at every step on both bases.

For example, an annual lapse of 0.95 everywhere with `prudent_margin_lapse` +0.20 is rejected
with `TERM: reserving lapse probability exceeds 1 after margins and shocks (largest 1.14 for
channel 0, policy year 1: lapse_rates_term 0.95, x (1 + prudent_margin_lapse 0.2)) ...`.

The three riders follow the same rules, with these additions:

- Mortality is multiplied by `Qx Mortality Proportion`; a negative proportion is rejected.
- Morbidity: `clip((rate + add) x mult, 0, 1) x (1 + MAD)` must lie in [0, 1].
- Lapses start in policy month 2.
- `Reinsurance Retention Limit proportion`, the ceded share of the cover above the retention,
  must lie in [0, 1], and `Reinsurance Retention Limit abs` must not be below 0. Term and credit
  life have the same rules. `Int rate to calculate PV of WOP` must
  be above -1.
- Incidence starts in policy month 1, with the premiums; there is no claim before issue, and no
  unearned premium. The present value of the future amounts is still held.
- The unearned premium is the part of the last instalment that pays for cover still to come,
  with half of the current month. Nothing is held once the premium payment term is over.
  Critical illness and disability hold none for a life that has claimed.
- A rate above 1 has no monthly equivalent, and the undefined value spreads to every reserve
  of the policy, even from a month in which nobody is alive. The morbidity rate is therefore
  checked at the attained age of every projected month, including the valuation instant,
  months before issue and months after the term. The lapse rate of critical illness and
  disability is checked over the same months, because claimants stay on the books.
- The reinsurance morbidity rate has no margin and is capped, so it needs no rule.

Credit life has no surrender value and no unearned premium before issue. It uses the lapse rule
above with its own lapse table. It reads the rate in every
projected month, before the loan starts and after it ends included, and also when lapses after
the payment term are switched off. An undefined rate would count as no lapse at all. The rate in
the month of the valuation date is checked with the shocks of the later months; no Valuation
result uses the lapse of that month.

## Runoff

Term pays each death in the month it occurs and holds no claim stock, so its runoff ends
at the maturity month. That month is step `Policy_Term x 12 - Duration_in_Months` (later
for future starts). A complete projection reaches it:
`Projection_Term >= ceil((maturity step + 1) / 12)`.

- Research use: a shorter projection still runs. Check, preflight and the run notes each
  carry `TERM: truncated projection: Projection_Term N years ends before the maturity of K
  of M policies (first at data row R) ... not a complete reserve. Set Projection_Term to at
  least Y years`.
- Governed use: a governed job (`avk job submit --governed` or `submit_governed_job`)
  fails with the same message and the remedy. A research job runs and keeps its `research`
  label. The `complete_runoff()` context applies the same refusal to any caller.
- There is zero continuation after the last step, and
  no terminal value is used. See D3.

Every other product says the same for its own policies: see [projection horizon](projection-horizon.md).

## One currency in a book

PARTICIPATING and UNIT_LINKED require one Currency per run, checked across the whole book.
`SingleValueRule` reads every batch in a single pass and keeps bounded state: the first
row's value, the row and mismatch counts, the first mismatching data row, and at most 16
distinct values. It decides after the last batch. Streamed Parquet observes each batch once,
and nothing is read or materialised a second time. A CSV book and a direct `validate_at`
call on a whole frame apply the same rule to the single frame.

The result does not depend on the source. CSV and Parquet, batch sizes 1, 2, 4 and 8,192,
either row order, and row groups of 1 or 3 give the same accept or reject result and the
same message: `policies_ul: a run holds a single Currency; 2 of 4 row(s) differ from the
Currency of data row 1, first at data row 3; the book holds 2 distinct values. Split the
book by Currency and value each currency in its own run`. A single-currency book passes.
`check`, `preflight` and `run` return the same text, and the error is still an
`InputError` whose message starts with the previous wording.

A folder of Parquet files (a partitioned source) is not supported as a policy location. It
is refused as unreadable and never partly read. A sharded job validates the whole book in
every process, so sharding cannot change the result.

## Open decisions

These need a decision by the model owner. The current behaviour stays until then.

| ID | Decision needed | Current behaviour and evidence |
| --- | --- | --- |
| D1 | Term status vocabulary: which codes exist (lapsed, paid-up, claim, waiver) and how each is projected | Only 1 or blank is accepted. Every other code stops the run with a remedy. No mapping has been invented. |
| D2 | Capital and stocks before issue for future starts | Cash flows are zero before issue. Sum at risk, required solvency capital, cost of capital, reserves and IFRS BEL are still held from step 1. Minimal case (1 Apr 2026, sum assured 80,000, monthly): required capital is 180 at steps 1–3 and cost of capital is 180 at step 1. In the 10,000-policy saved demo, 2,027 policies start on 1 Feb 2026 and are affected at step 1. Changing this alters approved outputs, so it needs a separate, quantified change of the saved results. IFRS 17 coverage units before issue fall under the same decision. |
| D3 | An approved terminal method (tail) for governed results that need a shorter horizon | There is none. Governed jobs require the full runoff, and research runs are labelled as truncated. |
| D4 | Date convention for ambiguous slash and dash dates (`04/01/2026` is read day first) | Unchanged. Not validated for ambiguity. |
| D5 | Whether the lapse domain should match shock windows to policy years exactly | It is conservative across shock months, so a valid run can be refused but an invalid one is never accepted. The riders and credit life use the same rule. |

## Not covered

- A governed job is refused when it runs, not when it is submitted.
- A book with more than one problem can report a different first error for CSV and Parquet.
  Both are refused.
- A run holds one legal entity by convention only; nothing checks it.
- The rules for probabilities cover Term and the riders. For savings, credit life and
  universal life, a margin that takes a lapse rate above 1 is not refused yet.

## Tests

| Subject | File |
| --- | --- |
| Field rules | `tests/regression/test_term_input_domain.py` |
| Start after the valuation date | `tests/regression/test_term_future_start.py` |
| Probabilities | `tests/regression/test_term_decrement_domain.py`, `test_rider_decrement_domain.py` |
| Runoff, for Term and for every product | `tests/regression/test_term_runoff.py`, `tests/runs/test_projection_horizon.py` |
| One currency | `tests/runs/test_book_currency.py` |
| Independent calculation | `tests/regression/test_term_hand_calculated.py` |

The independent calculation values one policy from its inputs in plain Python, without any
engine formula. It covers a new and an older policy, monthly and annual premiums, margins of
-1, 0 and the largest valid one, the maturity month, and a projection that ends with the
policy or a year later. Lives, cash flows and reserves agree within the usual tolerances.
