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
| 8 | IFRS 17 aggregate per-policy columns are sums | fix committed; tables next | (this commit) |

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
