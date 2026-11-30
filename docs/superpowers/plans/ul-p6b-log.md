# UL P6b implementation log

## Decisions

- F has no loyalty, booster, guaranteed or residual additions and receives no return of charges.
- PFB requires Type I and is incompatible with single premium, pension and highest-NAV holdings.
- Settlement has deaths and scheduled instalments. Highest-NAV top-ups are paid in cash at maturity.
- Pension requires a vesting guarantee, RPU mode 1 and disabled partial withdrawals in every regime.
  The sum-at-risk factor capital is zero.
- Opening funded and settlement balances are outside scope. Policy Status retains its existing codes.
- Saved-table regeneration is approved subject to bit-identical existing columns and zero new columns
  for the original demo book. Compare all four UL modes and preserve other products' files.
- P5 is merged. Funded premiums are internal transfers, while PFB lump sums, F maturity benefits,
  settlement instalments and settlement death payments are external claims.
- The maintainer's model specification and the maintainer's product specification were read for
  scope. P6b uses the mechanics in the approved plan and its amendments.

## Task 1 — Fields and validation

- Added eight required variant fields to the catalogue and preparation contract. Added feature and
  horizon validation. The horizon is in years and includes the step-1 maturity payment when the
  policy term ended at valuation. The pension sum-assured exemption retains the nonnegative check.
- Updated the demo generator, its committed variants and scales, and the product guide.
- Files: `features.py`, `formulas.py`, `preparation.py`, `validation.py`,
  `src/avk/demo/unit_linked.py`, `examples/demo/basis/ul_{variants,charge_scales}.csv`,
  `docs/products/unit-linked.md`, `test_p6b_fields.py`, `test_demo_basis.py`.
- Red: `uv run --no-sync pytest -q tests/unit_linked/test_p6b_fields.py`: 23 failed,
  1 passed before the fields and compatibility rules.
- Green: `uv run --no-sync pytest -q tests/unit_linked/test_p6b_fields.py
  tests/unit_linked/test_validation.py tests/unit_linked/test_demo_basis.py`: 97 passed.
  `uv run --no-sync avk check .tmp/p6b-task1-book/valuation.json` passed on 10,000 policies.
- The seed-209 policy file hash before and after is
  `5079012c1ecabe56e0e0daef7a12a40e0d545a9115a5ff4372bef4e022fceeb6`.
- Baseline native compile: `uv run --no-sync avk compile UNIT_LINKED` in an empty isolated
  cache took 109.98 s, kernel `05ff7e6fec4be26c`, 1,276 columns and four passes.
  Captured SHA-256 per raw diagnostic column across 10,000 policies and three bases before edits
  in `.tmp/p6b-before-grid.json`. Baseline check, projection and hashing took 145.05 s.
- Next: generate the five funded and five settlement slot rolls.

## Task 2 — Slot generator

- Added generated F and S slot families and totals. Both use the same basis return and FMC as the
  other slots, with a separate settlement-period mask. Carried values use the slot equity factor.
- Files: `scripts/generate_ul_fund_slots.py`, generated `fund_slots.py`, and
  `test_fund_slots_generated.py`.
- `uv run --no-sync pytest -q tests/unit_linked/test_fund_slots_generated.py`: red 3 failed
  and 1 passed, green 4 passed.
- Next: compose the F and S slot families in Tasks 3 and 4. Those tasks exercise zero-value,
  zero-allocation slots in projection. Time the cold kernel once both families are composed.

## Task 3 — Premium funding

- Added eligible death transfers, gross funded premiums and F charge cashflows, premium history,
  maturity guarantee and mortality charge SAR based on the remaining modal schedule.
- Files: `premium_funding.py`, `formulas.py`, the slot generator and generated module,
  `pyproject.toml`, and `test_premium_funding.py`.
- `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q tests/unit_linked/test_premium_funding.py`:
  red missing funded death column. The first implementation run reproduced a missing
  generated-component REQUIRES port. With the generated dependencies declared, all 6 passed.
- Annual and monthly schedules, zero and nonzero SAR discount rates, unaffected RPU and DPF
  deaths, zero unused slots, F fund movements and exhaustive lives were verified on all bases.
- Next: settlement elections and instalments, then the native compile timing.

## Task 4 — Settlement

- Implemented A, R and F maturity elections, S mortality, FMC and instalments, and cash-only
  maturity top-ups. Subsequent instalments are scheduled from the actual maturity payment step,
  including step 1 for a policy whose term ended at valuation.
- Maturity unit columns include instalment 1. The instalment output reports the full schedule.
  The integrated claim total will add only later instalments to the maturity unit payments.
- Files: `settlement.py`, `benefits.py`, `premium_funding.py`, `formulas.py`, `pyproject.toml`,
  and `test_settlement.py`. The horizon check was covered in Task 1.
- Red: `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -xq tests/unit_linked/test_settlement.py`
  failed because maturity paid the full units immediately. Green: the settlement and premium
  funding modules passed all 11 tests. S unused slots stay zero and the last instalment clears S.
- Next: pension decrements and vesting. The final cold compile will time the complete composition
  with both slot families, ahead of the full native test runs.

## Task 5 — Pension

- Added the pension surrender restrictions, vesting cash split and zero Part 2 capital factor.
  The two factor branches were tested even though validation requires a guarantee for pension.
- Files: `pension.py`, `capital.py`, `formulas.py`, `pyproject.toml`, and `test_pension.py`.
- `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q tests/unit_linked/test_pension.py`:
  red observed an active surrender after lock-in, green 5 passed.
- Next: integrate the five states in cashflows, reserve lives and output schemas.

## Task 6 — Cashflows, reserves and schema

- Added F and S to funds and reserve lives, funded charges to start- and end-of-month columns,
  funded premiums to start-of-month general-fund transfers and both new unit rolls to unit
  profit. The existing per-life renewal expense applies to F and S, and the death claim expense
  applies to S deaths. A PFB lump sum retains the existing active death claim expense.
- Total maturities count exits after the election transfer and include final S instalments.
  The A, R and F maturities identify the original maturity cohorts.
- Files: `settlement.py`, `lives.py`, `pension.py`, `general_fund.py`, `profit.py`,
  `expenses.py`, `formulas.py`, `output_columns.py`, `factory.py`, generated output reference,
  and `conftest.py`, `test_p6b_integration.py`, `test_outputs.py`.
- Red: `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q tests/unit_linked/test_p6b_integration.py`
  failed on missing reserves and outputs. Green: 6 tests across integration and outputs.
- `uv run --no-sync python scripts/generate_reference.py` regenerated the reference pages.
- Next: P5 ports, then run the native neutral-grid comparison against the Task 1 capture.

## Task 7 — P5 ports

- IFRS 17 uses the integrated unit payout total and adds the F guarantee as an external claim.
  The PFB lump sum enters through the active non-unit death claim. Funded premiums are absent
  from external premiums and claims. Coverage is based on the full unit reserve.
- StressCapital includes the PFB lump sum and annuity for eligible active lives. The surrender
  value numerator remains attributable to active lives. Step-1 F and S transfers inherit
  the shocked source funds, with the equity factor also applied to each carried opening slot.
- Files: `ifrs17.py`, `stress_sources.py`, `mcev.py`, `test_ifrs17_vfa.py` and
  `test_p6b_stress.py`.
- Red: 3 failures plus 1 pass, with a strict BEL mismatch, missing PFB strain and omitted
  settlement opening lives. Green: `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q
  tests/unit_linked/test_p6b_stress.py tests/unit_linked/test_ifrs17_vfa.py::test_vfa_identity_with_each_p6b_feature
  tests/unit_linked/test_ifrs17_recognition.py`: 7 passed.
- The recognition error for a DPF-only new-business row passed unchanged.
- Next: reconcile the independent F, S and pension oracle and the feature-book checks.

## Native neutral-grid evidence

- The first cold build with both new slot families and P5 ports took 133.85 s
  (`5ac6f052e82f2062`, 1,746 columns and four passes), up 21.7% from 109.98 s.
- `uv run --no-sync python .tmp/p6b-grid.py` hashed the raw per-policy-month grids
  in 243.32 s on the original 10,000-policy book. All 1,276 pre-existing
  diagnostic columns, across all three bases, matched their baseline hashes.

## Task 8 — Scalar oracle and verification

- Extended the scalar model from the plan. The three policy cases exercise monthly
  premium funding, quarterly settlement in four instalments and pension with a vesting
  top-up. The same scalar cashflow model independently reconciles IFRS 17 measurement.
- Added `avk demo generate --product UNIT_LINKED --features`. The book uses all three
  feature variants, with four additional years and explicit curve data for settlement.
  The 20-policy cut reconciles five-state decrements, each fund, charges, maturity clearance
  and unit profit. Its grid and aggregate bits match across batch/thread settings.
- A boundary test identified that a run of `N` calendar months has steps 0 through
  `N - 1`. The settlement horizon check now rejects a last payment falling on step `N`.
  A rounding-boundary test identified a one-ULP vesting split discrepancy. The commutation
  calculation keeps the requested cash fraction where the split adds back exactly and
  uses the residual from the rounded annuity value at that boundary.
- Files: `oracle.py`, `test_oracle_p6b.py`, `test_spec_checks.py`, `test_p6b_fields.py`,
  `test_pension.py`, `pension.py`, `validation.py`, `avk/cli.py` and
  `avk/demo/{generate,unit_linked_book}.py`.
- Red: 3 failures plus 1 error, involving missing oracle columns and the demo flag, and the
  two boundary cases. With JIT disabled, the oracle, legacy oracle and IFRS oracle, field
  and pension tests passed (37 tests). The two example-book checks initially rejected the
  extended horizon because the demo interest curves had only 32 years. After extending the
  explicit curves, both feature-book checks passed (2 tests in 33.86 s).
- Next: saved-table verification and regeneration, documentation and the full check list.

## Task 9 — Saved results and repository checks

- The final cold kernel compiled in 147.27 s (`3a9d55c0fa499004`, 1,749 columns,
  four passes). The increase from the 109.98 s baseline is 33.9%, above the 30%
  reporting threshold. Verification continued.
- Final raw grid check: 1,276 out of 1,276 pre-existing columns had identical hashes
  across 10,000 policies and three bases. The final check, projection and hashing took 181.70 s.
- Seed-209 10k warm-kernel wall times from `run_record.json`: valuation 16.21 s
  (projection 5.60 s) and StressCapital 167.79 s.
- Updated the product guide, changelog and feature example README. The saved
  comparison script checks file inventory, legacy float bits including signed zeros,
  exact identifiers and text, new zero columns, and non-UL file bytes and manifest
  metadata.
- Ran `uv run --no-sync python -m avk.testing.demo .tmp/p6b-saved-candidate
  .tmp/p6b-saved-run --counts 10000 --products UNIT_LINKED` for all four modes.
  The first capture passed for valuation, capital and measurement. The bridge differed
  in nine columns. Two independent generations of the seed-209 opening book produced
  different CSM or loss component inputs for 20 of 240 groups, with maximum absolute
  difference 1.49e-8. The pre-P6b engine archived from HEAD also reproduced bit changes
  in its newly generated bridge (ten columns). The existing unordered demo aggregation
  can change the order of floating-point sums.
- Replayed P6b with the approved opening balances, read losslessly from the bridge's
  four opening columns and joined to the generated balance keys. Those columns copy
  the actual run inputs at the start of the bridge. The scratch replay
  `.tmp/p6b-replay-rf.py` ran the whole projection and captured eight reporting tables.
  The comparison retained its exact rule. The demo balance generator still uses the
  existing floating-point grouping.
- `uv run --no-sync python scripts/compare_ul_p6b_saved.py tests/saved/demo
  .tmp/p6b-saved-candidate --grids .tmp/p6b-before-grid.json .tmp/p6b-final-grid.json`
  reported:

```text
Other products: 170 byte-identical files and unchanged manifest entries
valuation: 1 tables; 210 existing columns bit-identical; 72 new columns exactly zero
capital: 2 tables; 33 existing columns bit-identical; 0 new columns exactly zero
measurement: 3 tables; 97 existing columns bit-identical; 0 new columns exactly zero
rollforward: 8 tables; 297 existing columns bit-identical; 0 new columns exactly zero
Diagnostic grids: 1276 existing column hashes matched across all bases
```

- Copied the verified tables and manifest into the working tree and reran the same
  comparison against the pre-P6b snapshot. The output matched. Only the valuation
  Parquet and the manifest differ from HEAD. The regenerated capital, measurement,
  and roll-forward files also retain their original bytes.
- The first mypy run found one missing list annotation in variant validation. Added
  the annotation without changing validation behavior.

| Check | Result |
|---|---|
| `uv run --no-sync ruff check .` | Passed |
| `uv run --no-sync ruff format --check .` | 295 files already formatted |
| `uv run --no-sync mypy` | Passed on retry, 152 source files |
| `uv run --no-sync lint-imports` | 14 contracts kept |
| `uv run --no-sync python scripts/generate_reference.py --check` | Current |
| `uv run --no-sync python scripts/generate_ul_fund_slots.py --check` | Current |
| `uv run --no-sync python scripts/check_clean_install.py` | Passed, isolated TERM smoke run completed |
| `uv build` | Source distribution and wheel built |

- First full `uv run --no-sync pytest` run had 726 passes, 4 failures and 11
  deselections in 2,095.07 s. All four failures were exact inventories for the
  variant fields, model-point field count, compliance variants and variants with
  a maturity guarantee. Updated the expected sets and counts in
  `test_catalogue.py`, `test_preparation.py`, `test_compliance_run.py` and
  `test_profit.py` to cover the new contract. Ruff and its format check passed
  again after these test-only changes.
- The focused native rerun of the four inventory assertions passed in 4.70 s.
  `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest` on the P6b tests and the
  20-policy feature book passed all 57 selected tests in 50.94 s.
