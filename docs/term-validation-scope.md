# Term validation scope (S02) and the book-wide currency rule (S03)

Status: integrated on `p0/integration` (first written on `claude/p0-term-validation`),
based on the integrated revision `32a23bb`. It covers findings F01, F02, F03 and F05 of the engineering review for TERM, and
F04 for PARTICIPATING and UNIT_LINKED. Every example below is synthetic (seed 209 demo
books, edited in a temporary folder). Saved results in `tests/saved` are unchanged.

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
same field rules and the same pre-issue gate. Their own decrements and claim-stock runoff
are out of scope; see "Exclusions".

## Timing (F01)

Premium timing is unchanged for an issued policy. Policy month 1 is the start month, the
first premium falls due in policy month 1, and the last premium falls due in the maturity
month when the payment term equals the policy term. The maturity month also closes every
remaining life. The change adds one condition: no premium falls due before policy month 1.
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

Before the change, the monthly case collected 100 at each of steps 1–3. The quarterly case
collected 300 at step 1. The annual case 13 months ahead collected 1,200 at step 1. Each
pre-issue premium also paid commission. Every premium, expense, benefit, reinsurance and net
cash flow is now zero before issue.

Term has no paid-to date. Premiums are treated as paid up to the valuation date, and the
next instalment falls due on the policy's own schedule. Premium arrears and advance
payments are not modelled. A paid-to column, if supplied, is ignored like any other
unrecognised column.

The saved demo is unaffected. Demo premiums are annual, and no demo start is more than two
months after the valuation date. An annual instalment could fall due before issue only for
a start at least 12 months ahead.

## Decrement domain (F02)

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

Reproduction: annual lapse of 0.95 everywhere and `prudent_margin_lapse` of +0.20. This
used to pass the check and project a lapse probability of 1.14. It is now rejected with
`TERM: reserving lapse probability exceeds 1 after margins and shocks (largest 1.14 for
channel 0, policy year 1: lapse_rates_term 0.95, x (1 + prudent_margin_lapse 0.2)) ...`.

## Runoff (F03)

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
- Reproduction: 20-year policy issued in Dec 2025, age 45, M/NS, channel 0, sum assured
  100,000, premium 50. Step-1 net reserve is 75.83 at 1 year (now labelled truncated) and
  1,742.63 at 20 or 21 years. The required term is 20 years.
- The tail method is unchanged: there is still zero continuation after the last step, and
  no terminal value is used. See D3.

## Book-wide currency (F04, first S03 rule)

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

Before the change, INR, INR, USD, USD in Parquet passed at batch sizes 1 and 2 and failed
at 4 for both products. CSV failed at every batch size.

## Owner decisions (not changed in this patch)

| ID | Decision needed | Current behaviour and evidence |
| --- | --- | --- |
| D1 | Term status vocabulary: which codes exist (lapsed, paid-up, claim, waiver) and how each is projected | Only 1 or blank is accepted. Every other code stops the run with a remedy. No mapping has been invented. |
| D2 | Capital and stocks before issue for future starts | Cash flows are zero before issue. Sum at risk, required solvency capital, cost of capital, reserves and IFRS BEL are still held from step 1. Minimal case (1 Apr 2026, sum assured 80,000, monthly): required capital is 180 at steps 1–3 and cost of capital is 180 at step 1. In the 10,000-policy saved demo, 2,027 policies start on 1 Feb 2026 and are affected at step 1. Changing this alters approved outputs, so it needs a separate, quantified rebaseline. IFRS 17 coverage units before issue fall under the same decision. |
| D3 | An approved terminal method (tail) for governed results that need a shorter horizon | There is none. Governed jobs require the full runoff, and research runs are labelled as truncated. |
| D4 | Date convention for ambiguous slash and dash dates (`04/01/2026` is read day first) | Unchanged. Not validated for ambiguity. |
| D5 | Whether the lapse domain should match shock windows to policy years exactly | It is conservative across shock months, so a valid run can be refused but an invalid one is never accepted. |

## Exclusions and remaining S02/S03 work

- Rider decrements, rider claim-stock runoff, and credit life (`X/X` sex and smoker
  mapping, F05) are not covered. Non-participating savings runoff (seed 209, 0 against
  8,294.45, F03) is also not covered.
- Governed refusal happens when the job runs (the job fails with the message). It does not
  happen at submission, because governance checks only the assumption set before
  submitting. Moving it before submission belongs with the frozen run scope in S06.
- In a streamed Parquet book, row rules report rows relative to the batch. Book rules
  report rows relative to the book. The S03 diagnostic contract (severity, location,
  masked sample and remedy as structured fields for UI, CLI and agent) is still open.
- A book with more than one problem can report a different first error for CSV and
  Parquet, although both are rejected.
- Other book-wide invariants, such as one legal entity, have not been added.

## Evidence

Focused tests, all new:

- `tests/regression/test_term_input_domain.py` (F05)
- `tests/regression/test_term_future_start.py` (F01)
- `tests/regression/test_term_decrement_domain.py` (F02)
- `tests/regression/test_term_runoff.py` (F03)
- `tests/runs/test_book_currency.py` (F04)

Results on 17–18 Dec 2026 (Windows, Python 3.14, warm kernel cache):

| Check | Result |
| --- | --- |
| New tests against the base source (only `src/` stashed) | Term files: 27 failed, 14 passed (documented forms and controls), and `test_term_runoff.py` stopped at collection because `complete_runoff` does not exist yet. `test_book_currency.py` stopped at collection (no `SingleValueRule`). |
| New tests with the patch | 50 passed (Term) and 14 passed (currency) |
| `uv run --no-sync pytest -k "not zz_no_such_test"` | 1,810 passed, 14 deselected (slow, perf, gpu, sql, excel markers), 0 failed, 32 min. This includes the 10k saved-demo parity for every product and mode, and the Parquet byte comparisons. |
| `uv run --no-sync pytest tests/regression/test_demo_suite.py -m slow -k "TERM or RIDER or batch_thread"` | 5 passed: Term and three riders at 100k against saved results, plus batch 1024/1 thread against 8192/4 threads byte-identical |
| `ruff check`, `ruff format --check`, `mypy`, `lint-imports` | Clean; 16 import contracts kept |
| `git diff --check`; `git status -- tests/saved` | Clean; saved results untouched |

The `-k` filter is a no-op. It is needed because `tests/heavy_tests.txt` at `32a23bb` still
lists `tests/operations/test_ui.py::test_the_app_runs_headless`, which the Studio change
removed. A bare `uv run pytest` therefore stops at collection, at the base revision as
well. That listing was left alone.
