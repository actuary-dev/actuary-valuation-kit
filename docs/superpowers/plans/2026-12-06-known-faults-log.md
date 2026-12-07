# Known faults: fixes, moved results and progress log

Branch `fix/known-faults`, cut from `origin/main` at 3c94882. Eight faults are fixed in
order, one commit each. Each fix has a check that fails before it and passes after it.
A fix that moves saved results has a second commit holding only the regenerated tables.

## Progress

| # | Fault | State | Commit |
|---|---|---|---|
| 1 | Comparator reads CSV identifiers as numbers; prefixed coverage units use the money floor | done | 15b5fc2 |
| 2 | Rejected run-file values leak into the exception and audit files | done | 65b46be |
| 3 | CSV policy numbers lose leading zeros | done | 345f864 |
| 4 | Supplied scenario values are not type- or range-checked | done | 2efc549 |
| 5 | Fractional premium payment terms are truncated | done | 8eece80 |
| 6 | Unit-linked benefit illustration ignores three variants | done | e3d4c4d |
| 7 | Credit-life outstanding loan stops replaying at the horizon | done | 95ffd2f |
| 8 | IFRS 17 aggregate per-policy columns are sums | done; saved tables moved, approved by the maintainer on 2026-12-07 | 6d5381c, f2e7ab0 |
| - | Main merged (PARTICIPATING); fixes 3 and 8 carried to it | done | 7630f4f, adfe830, 6a9055e |
| - | Exact comparison of typed numeric identifiers restored (follow-up to fix 1) | done | 20575ff |

## 1. Comparator

- `avk.testing.parity` reads identifier and text columns of a CSV as text and compares
  every exact column by its written spelling. A typed Parquet reference still matches,
  because its integers are compared in their CSV spelling.
- A "value" column named after a non-monetary column with any prefix, for example
  `IFRS17_coverage_units`, `IFRS17_pv_coverage_units`, `nb_coverage_units`,
  `leaver_coverage_units` and `survivor_coverage_units`, no longer gets the 1e-5 money
  floor. No tolerance was relaxed.
- Saved results: none moved. In every saved table the five newly strict columns are
  large enough that the 1e-5 floor never exceeded the ordinary allowance on any row, so
  the stricter rule cannot reject a result the old rule accepted. All twelve 10,000-policy
  measurement and roll-forward regressions pass.

## 2. Rejected run-file values

- Every settings model now hides its input in validation errors (`hide_input_in_errors`
  on the shared base model). The error still names the field, for example
  `Inputs.Connections.warehouse.Password`, and the reason.
- The failure audit no longer copies the raw run file into `run_record.json`. It
  records an empty settings map and the run file's SHA-256 fingerprint.
- The audit writer renders any validation error without its input, so a plug-in model
  that does not hide its input still cannot leak through `error.log` or `run_record.json`.
- The earlier test that expected the rejected `Batch_Size` value in the record now
  expects an empty settings map.
- Saved results: none moved.

## 3. Policy numbers in CSV books

- The input layer names the policy identifier columns (`Policy Number`, and `Policy ID`
  for credit life). Every CSV table read for a run keeps those columns as written text,
  so type inference can no longer turn `000123` into 123 or merge `0001` and `1`. This
  covers policy, companion and roll-forward books without touching the product registry
  or the run check, which the participating build also edits.
- Preparation casts the identifier to text for every source, so a Parquet book with
  integer numbers and a CSV book give the same prepared identifiers and outputs.
- Checks cover TERM, ACCIDENTAL_DEATH_RIDER, CREDIT_LIFE and UNIT_LINKED (policy and
  fund-holding tables), a TERM roll-forward (opening and closing books joined on the
  numbers) and byte-identical CSV and Parquet outputs.
- Saved results: none moved. The demo books use text numbers such as `DEMO17`; the
  CSV-versus-Parquet byte comparisons for all products and modes pass.

## 4. Supplied scenario values

- Each scenario variable declares an exclusive lower bound, default -1: every built-in
  variable (`roi`, `vroi`, `reference_forward`, the IFRS 17 rates and the unit-linked
  asset returns) is a monthly rate or return that formulas apply as `1 + value`.
- The supplied-file reader rejects a non-numeric column (Boolean, text) and any missing,
  non-finite or out-of-range value. The message names the file, variable, scenario and
  month of the first failing row. Preflight and run call the same reader, so they agree.
- Checks: -1, -1.5, a single bad month, a missing value, Booleans and text are rejected
  by both preflight and run; 0, -0.01 and -0.999 are valued with a finite BEL.
- Saved results: none moved (no saved run reads a supplied file).

## 5. Fractional terms

- Probe on a one-policy TERM book starting 2025-12-01, monthly premiums, five-year
  horizon. Premium payment term 2.75 gives exactly the projection of term 2: premiums
  stop after projection step 23. Term 3 pays to step 34.
- Policy term has a related fault. TERM and rider formulas mature a policy in the month
  equal to `Policy_Term * 12`. A 2.7-year term (32.4 months) never reaches that month,
  so the policy stays in force to the end of the projection (lives 0.8957 at step 40,
  where a 3-year term has none after step 35). A term that is a whole number of months,
  such as 2.75, happened to mature correctly.
- Fix (the default, no numbers move): the shared TERM and rider validator rejects a
  `Premium Payment Term` or `Policy Term (Years)` that is not a whole number of years,
  naming the column, the row count and the first data row. `3.0` is accepted.
- Decision for the user: the policy-term rejection goes one step beyond the request.
  It also rejects terms such as 2.5 years, which previously valued correctly. The
  alternative is month-accurate terms for both columns.
- Other products: UNIT_LINKED already requires whole-year terms. CREDIT_LIFE has no
  premium payment term and floors `Policy Term (Years) * 12` to whole months by design.
- Saved results: none moved (every demo term is a whole number of years).

## 6. Unit-linked benefit illustration

- Today (before the fix), on the seeded 24-policy feature demo: `ul_illustration` accepts
  policy UL0000001 (ULIP_CHILD_PFB), UL0000002 (ULIP_SETTLEMENT) and UL0000003
  (ULIP_PENSION). The case it projects is identical with the variant's switch off: the
  illustration input has no `pfb_on`, `settlement_on` or `pension_on`. So it shows a
  plain policy: no funded premiums after death, a lump-sum maturity value instead of
  settlement instalments, no vesting split, and for the pension policy a year-10
  surrender value of 1,394,647.73 at 4% although the pension variant allows no
  surrender after its 60-month lock-in.
- Fix (the default): the illustration rejects these three variants with the same
  message as top-ups, strategies and highest-NAV guarantees, now listing all six.
- `ul_compliance` and `ul_residual_additions`: not affected, and they still cover the
  three variants. Their RIY basis excludes risk charges; the premium funding cost is
  carried in the mortality charge (its sum at risk includes the funded premiums), so it
  is outside the basis. The basis ends at maturity, before settlement instalments or the
  pension vesting split begin. Charges before maturity are the same as for a plain
  policy of the variant. A test confirms both reports still include the variants.
- Saved results: none moved.

## 7. Credit-life outstanding loan

- Cause: preparation built the loan schedule only for the projection's months and read
  the valuation-date balance at `min(elapsed months, horizon months - 1)`. A loan older
  than the horizon stopped repaying early, so the opening cover was too high.
- Fix: the recursion now runs to the largest elapsed month, keeping each policy's
  balance at its own elapsed month. Every step is the same fused multiply-subtract as
  before, so a policy younger than the horizon gets bit-for-bit the same balance. The
  exported `Loan_Schedule` still covers the horizon's months.
- Worked example (one policy, start 2023-12-01, valuation 2025-12-31, so 25 elapsed
  months; loan 100,000; EMI 1,000; no interest; no holiday; ten-year term):

  | Horizon | Opening cover before | After | Hand calculation |
  |---|---:|---:|---:|
  | 1 year | 89,000 | 75,000 | 100,000 - 25 x 1,000 = 75,000 |
  | 2 years | 77,000 | 75,000 | 75,000 |
  | 3 years | 75,000 | 75,000 | 75,000 |

  Before, only the three-year run (36 months > 25) replayed all 25 payments; the
  one-year run stopped after 11 (100,000 - 11,000 = 89,000).
- Second example, 9% a year accruing monthly (0.75% a month), EMI 1,500, six-month
  holiday (no payment in months 1 to 5): 100,000 x 1.0075^5 = 103,806.673459; then
  20 payments: 103,806.673459 x 1.0075^20 - 1,500 x 21.4912189738 = 88,301.834626.
  The model gives 88,301.83462566712 at every horizon (before: 99,395.99 at one year,
  89,958.64 at two). A loan of 20,000 paid off after 20 months opens at 0 (before: 9,000).
- Saved results: none moved. Every saved CREDIT_LIFE run projects 372 months and its
  oldest loan has 40 elapsed months. Regenerating the 10,000- and 100,000-policy
  CREDIT_LIFE tables for all five modes left every saved file byte-identical
  (`git status` clean after `python -m avk.testing.demo ... --products CREDIT_LIFE`).

## 8. IFRS 17 aggregate per-policy columns

- Cause: `runs/ifrs17.py::_assess` summed every aggregate column over policies, including
  the per-policy reserve and BEL columns. Ordinary valuation divides the summed held
  amount by the summed eligible lives (`aggregate_ratios`).
- Fix: each projection block also totals each ratio's numerator and denominator as
  declared by the run factory's `aggregate_ratios`; the written column is
  `sign x total numerator / total denominator`, the same expression as valuation. The
  IFRS 17 measurement table and the roll-forward closing, `Opening` and
  `Prior assumptions` tables all pass through this code.
- Columns: `cashflows_gross_reserve_pp_reserving`, `cashflows_net_reserve_pp_reserving`,
  `MCEV_bel_pp_BE` (numerator `-bel`) and `MCEV_ifrs_bel_pp_BE`. UNIT_LINKED: its IFRS 17
  output schema has no aggregate entries, so it has no such column and nothing moves.
- Checks: on an 8-policy book the measurement ratios equal ordinary valuation's for every
  step from 1 (TERM, ACCIDENTAL_DEATH_RIDER, CREDIT_LIFE); duplicating every policy leaves
  the ratios unchanged and doubles `MCEV_bel_BE` in measurement (TERM, CREDIT_LIFE) and in
  all three roll-forward tables (TERM, DISABILITY_RIDER). Where no life is eligible the
  ratio is undefined and written blank, as in valuation (previously 0).

### Worked examples (two-policy demo books, measurement, step 1)

Gross reserve per policy, reserving basis. Held amounts and eligible lives per policy come
from the ordinary valuation's diagnostic dump of the same book and date
(`gross_reserve_amount` and `eligible_reserve_lives`, reserving basis). The hand ratio is
the sum of the amounts over the sum of the lives.

| Product | Policy | Held amount | Eligible lives | Own ratio |
|---|---|---:|---:|---:|
| TERM | DEMO0 | 0.000000 | 0.9414374412 | 0.000000 |
| TERM | DEMO1 | 1,786.566783 | 0.9999444346 | 1,786.666060 |
| ACCIDENTAL_DEATH_RIDER | DEMO0 | 4.707293 | 0.9414586896 | 5.000000 |
| ACCIDENTAL_DEATH_RIDER | DEMO1 | 1,376.932298 | 0.9999508335 | 1,377.000000 |
| CRITICAL_ILLNESS_RIDER | DEMO0 | 40.000000 | 1.0000000000 | 40.000000 |
| CRITICAL_ILLNESS_RIDER | DEMO1 | 1,679.939557 | 0.9999640222 | 1,680.000000 |
| DISABILITY_RIDER | DEMO0 | 149.996417 | 0.9999761120 | 150.000000 |
| DISABILITY_RIDER | DEMO1 | 125.993135 | 0.9999455179 | 126.000000 |
| CREDIT_LIFE | DEMO0 | 4,408.749110 | 0.9944177884 | 4,433.497833 |
| CREDIT_LIFE | DEMO1 | 1,193.510412 | 0.9945920097 | 1,200.000000 |

| Product | Hand calculation | After fix | Before (sum of own ratios) |
|---|---|---:|---:|
| TERM | 1,786.566783 / 1.9413818758 = 920.255209 | 920.255209 | 1,786.666060 |
| ACCIDENTAL_DEATH_RIDER | 1,381.639591 / 1.9414095230 = 711.668288 | 711.668288 | 1,382.000000 |
| CRITICAL_ILLNESS_RIDER | 1,719.939557 / 1.9999640222 = 859.985249 | 859.985249 | 1,720.000000 |
| DISABILITY_RIDER | 275.989552 / 1.9999216299 = 138.000184 | 138.000184 | 276.000000 |
| CREDIT_LIFE | 5,602.259521 / 1.9890097981 = 2,816.607302 | 2,816.607302 | 5,633.497833 |

The rider eligible lives include claimants (critical illness and disability claim stock),
which is why their lives are not just the closing and maturing lives.

### Saved results moved by fault 8 (approved by the maintainer on 2026-12-07)

Regenerated with `python -m avk.testing.demo tests/saved/demo SCRATCH --counts 10000`
and `--counts 100000`, all products and modes. `MANIFEST.json` and the file inventory
are unchanged.

- Changed: 40 of 185 saved files. For each of TERM, ACCIDENTAL_DEATH_RIDER,
  CRITICAL_ILLNESS_RIDER, DISABILITY_RIDER and CREDIT_LIFE, in both the 10,000- and
  100,000-policy books: `measurement/<P>_Base_aggregate_output.parquet` and
  `rollforward/<P>_Base_aggregate_output.parquet`, plus the same file under
  `rollforward/Opening` and `rollforward/Prior assumptions`.
- Columns: only the four per-policy ratios named above. Every other column of these 40
  files is bit-identical, and the other 145 files are byte-identical.
- UNIT_LINKED: nothing moved (no ratio column in its IFRS 17 table).
- Blank cells: where no life is eligible (after every policy has matured or exited), the
  ratio is now blank instead of 0, as in valuation. That is 224 cells per product and
  book across the four files, 2,144 for CREDIT_LIFE (more months after the last loan
  ends).
- A relative change slightly above 1 in a few rows means the sign changed. This is
  expected where policies' own ratios have mixed signs: the old sum of own ratios and
  the book ratio need not share a sign.
- Independent check: from step 1 on, the regenerated measurement ratios equal the saved
  ordinary valuation ratios exactly (relative difference 0) for all five products and
  both books.

Largest change per product (measurement table; the roll-forward tables move the same way):

| Book | Product | Column | Step | Before | After |
|---|---|---|---:|---:|---:|
| 10,000 | TERM | `MCEV_ifrs_bel_pp_BE` | 1 | -56,799,258.25 | -5,669.72 |
| 10,000 | ACCIDENTAL_DEATH_RIDER | `MCEV_ifrs_bel_pp_BE` | 1 | -14,628,040.50 | -1,459.94 |
| 10,000 | CRITICAL_ILLNESS_RIDER | `cashflows_gross_reserve_pp_reserving` | 99 | 28,269,135.52 | 2,912.60 |
| 10,000 | DISABILITY_RIDER | `MCEV_ifrs_bel_pp_BE` | 1 | -22,317,009.36 | -2,226.58 |
| 10,000 | CREDIT_LIFE | `cashflows_gross_reserve_pp_reserving` | 1 | 20,546,791.19 | 2,054.43 |
| 100,000 | TERM | `MCEV_ifrs_bel_pp_BE` | 1 | -561,131,780.23 | -5,601.33 |
| 100,000 | ACCIDENTAL_DEATH_RIDER | `MCEV_ifrs_bel_pp_BE` | 1 | -146,213,315.33 | -1,459.58 |
| 100,000 | CRITICAL_ILLNESS_RIDER | `cashflows_gross_reserve_pp_reserving` | 99 | 280,255,364.69 | 2,891.86 |
| 100,000 | DISABILITY_RIDER | `MCEV_ifrs_bel_pp_BE` | 1 | -223,186,034.70 | -2,226.71 |
| 100,000 | CREDIT_LIFE | `cashflows_gross_reserve_pp_reserving` | 1 | 207,647,119.39 | 2,076.22 |

The old figures are roughly the policy count times the new ones, which is the sum of
own ratios the fault produced. For example, the 10,000-policy TERM gross reserve per
policy at step 1 was 3,971,770.68 and is now 397.6966537, the same as the saved
valuation table.

Proof that nothing else moved:

```sh
git archive 6d5381c tests/saved/demo | tar -x -C BEFORE
uv run python scripts/compare_known_faults_saved.py BEFORE/tests/saved/demo tests/saved/demo
```

It stops with an error if the inventory or manifest changes, if any file outside the
IFRS 17 aggregate tables changes, or if any column other than the four ratios changes
by even one bit. Output: `145 files byte-identical; 40 files changed`, then the largest
change per file and column (160 lines).

Not committed, and not caused by this branch:

- Regenerating on this machine also changed 8 StressCapital tables by about 1 ulp
  (1e-16 relative). Regenerating them from `origin/main` code gives the same
  difference, so it is this machine's floating-point environment, not the fix.
- The UNIT_LINKED `IFRS17_rollforward.parquet` differs between two regenerations of the
  same code. That nondeterminism is already recorded in the unit-linked performance
  review handover note.

Those 9 files were restored to their saved bytes before committing.

### Interaction with the participating build (PR #4)

- `git merge-tree` of this branch with `feature/participating` (11321a0) is clean.
- PARTICIPATING declares `aggregate_ratios` for seven per-policy columns, so this fix
  applies to it too. Its saved
  `10000/PARTICIPATING/measurement/PARTICIPATING_Base_aggregate_output.parquet` has the
  fault: at step 1 each of those columns is about 9,950 times the saved valuation
  figure (for example `cashflows_reserve_pp_reserving` 25,607,738,526.23 against
  2,573,732.13).
- Whichever branch merges second must regenerate that one table, and check it with the
  same comparison: only those seven columns may move. No other PARTICIPATING saved file
  is an IFRS 17 aggregate table.

### After merging main (PARTICIPATING merged first)

- Merge 7630f4f had no conflicts.
- Fix 3: PARTICIPATING preparation now keeps `Policy Number` as text for every source
  (adfe830), and the CSV policy-number test covers it. The other fixes needed no
  PARTICIPATING change. Its validator already rejects fractional terms. Its scenario
  variables are monthly rates and returns, so the -1 bound applies. The rejected-value
  and comparator fixes are shared code.
- Fix 8: regenerated `10000/PARTICIPATING` (all modes) into a copy of the saved results
  (6a9055e). `scripts/compare_known_faults_saved.py` against the merged saved results
  gave `194 files byte-identical; 1 files changed`. Only the seven ratio columns of the
  measurement aggregate table moved, and `MANIFEST.json` is unchanged. From step 1 on,
  the regenerated ratios equal the saved PARTICIPATING valuation ratios exactly. At
  step 1, `cashflows_reserve_pp_reserving` moved from 25,607,738,526.23 to
  2,573,732.13, and `cashflows_liability_pp_BE` from 20,441,617,192.28 to 2,055,161.35.
  The ratios are blank in the 12 months where no life is in force.
- Fix 1 follow-up (20575ff): comparing every exact-class column as text made an
  integer code `1` differ from a float `1.0`. Five PARTICIPATING oracle tests compare
  float kernel grids with integer reference codes (`profitability_code`) and failed.
  Two typed numeric columns now compare by value again. CSV identifiers are read as
  text, so `001` and `1` still differ.
- To check every saved move against main, compare a snapshot of `origin/main`'s
  `tests/saved/demo` with this branch's: 41 files change, only in the ratio columns.

## Checks (2026-12-06, at af70118)

| Check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | pass |
| `uv run ruff check .` | pass |
| `uv run ruff format --check .` | pass |
| `uv run mypy` | pass (153 source files) |
| `uv run lint-imports` | pass (14 contracts kept) |
| `uv run python scripts/generate_reference.py --check` | pass |
| `uv run python scripts/check_clean_install.py` | pass |
| `uv build` | pass |
| New and changed tests (9 files) | 88 passed |
| `uv run pytest` | 809 passed (at 089d228, run 2026-12-07) |
| `uv run pytest -m slow` | 9 passed (at 089d228, run 2026-12-07) |
| `git merge-tree` with `feature/participating` | clean |

## Checks after merging main (2026-12-07, at 20575ff)

| Check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | pass |
| `uv run ruff check .` | pass |
| `uv run ruff format --check .` | pass |
| `uv run mypy` | pass (187 source files) |
| `uv run lint-imports` | pass |
| `uv run python scripts/generate_reference.py --check` | pass |
| `uv run python scripts/check_clean_install.py` | pass |
| `uv build` | pass |
| `uv run pytest` | 1,105 passed (one earlier run timed out a 10-second subprocess test under load from other sessions; it passes alone and in this rerun) |
| `uv run pytest -m slow` | 9 passed |
