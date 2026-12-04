# PARTICIPATING P2a engine log

## Merged-tree baseline

- Branch `par/p2a-engine` at `b344408`, with a clean tracked tree before the baseline.
- Initial `uv run pytest` reported 313 passed, 39 failed, 501 errors and 11 deselected.
  Pytest could not enumerate its default Windows temp directory inside the sandbox
  (WinError 5). This affected fixtures across product families. The retry uses an
  explicit workspace-local `--basetemp` via `PYTEST_ADDOPTS` and runs the same suite.
- Retry on the unchanged source and test tree: **853 passed, 11 deselected** in
  29m 24s. All existing PARTICIPATING tests and legacy saved-result regressions passed.

## P1 names and integration

| Plan concept | P1 contract |
|---|---|
| Policy years, mode, premium, sum assured | `Policy_Term`, `Premium_Payment_Term`, `Premium_Frequency`, `Annualised_Premium`, `Sum_Assured` |
| Entry age and individual mortality | `Age_at_Entry`, `Gender_Code`, `Smoker_Code`, `EMR`, `Flat_Extra`, `Flat_Extra_Term_Months` |
| Status and initial amounts | `Policy_Status`, `Is_Paid_Up`, `Is_Revived`, `Paid_Up_Sum_Assured`, `Premiums_Paid_To_Date`, `Instalments_Paid`, `Vested_Bonus`, `Opening_Asset_Share` |
| Prepared duration, terms and modal premium | `Duration_in_Months`, `Policy_Term_Months`, `Premium_Term_Months`, `Instalment_Premium`, `Instalment_Gap`, `Instalments_Payable` |
| Minimum death multiple | `Death_Benefit_Multiple`, selected using the age bands in the regime |
| Variant switches and bonus surrender scale | `V_interim_bonus_on`, `V_ssv_basis`, `V_bonus_sv_first_year`, `V_bonus_sv_start_rate`, `V_bonus_sv_maturity_rate` |
| Regime benefit and share factors | `R_death_premium_floor`, `R_paid_up_years`, `R_policyholder_share`, `R_shareholder_fraction`, `R_solvency_factor_reserve`, `R_solvency_factor_sum_at_risk`, `R_control_level` |
| GSV premium anchors | `R_gsv_prescribed_years`, the last prescribed `premium_rate` in `par_gsv_scales`, `R_gsv_final_rate`, `R_gsv_final_years`; lookup by `Regime_Id` |
| Terminal scales | `par_bonus_scales/terminal_in_force`, `par_bonus_scales/terminal_paid_up`; lookup by `Variant_Id` and completed policy year, clamped below the first row |
| Mortality | Shared `mortality` table by age and `Mortality_Column` (male column with female setback) |
| Lapse and commission | `lapse_rates_par` and `commissions_par`, field `rate`, with `Distribution_Channel` as the second axis |
| Bonus rates and mode | Variant fields `B_rate_reserving`, `B_rate_be`, `B_rate_mc`, `B_bonus_mode` from `par_bonus_rates` |
| Mortality multipliers and margins | `mortality_experience_pct`, `smoker_loading`, `female_setback_years`, `reserving_margin_mortality` |
| Lapse multipliers and margin | `paid_up_surrender_rate`, `cash_take_up`, `reserving_margin_lapse` |
| Expenses and margins | `acquisition_expense_fixed`, `acquisition_expense_pct_ap`, `maintenance_expense_pa`, `claim_expense`, `expense_inflation`, `reserving_margin_expense`, `reserving_margin_inflation` |
| Scalar rates | `valuation_rate`, `ssv_comparator_rate`, `tax_rate`, `hurdle_rate` |
| Fund mix | `F_equity_weight` and `F_expected_return` (gross), with `investment_expense` as a parameter |
| Economics | P1 supplies `par_spot_rates` with risk-free and IFRS 17 annual spot rates. Its generic `reference_forward` scenario link uses `interest_rates`. Assets use `par_fund_return` and `expense_inflation_add` from the scenario set. |
| Run parameters | `mortality_mult`, `mortality_add`, `lapse_mult`, `expense_mult` are monthly; `inflation_add` and `equity_fall` are scalar. |
| Existing clocks and flags | `policy_month`, `policy_year`, `completed_years`, `age`, `in_projection`, `premium_due`, `bonus_vests`, `maturity` |

Next: finish the baseline and run the clock tests before implementing the additional
clock columns.

## Task 1 — clocks and P1 integration

- Red: seven missing-column failures and one passing existing maturity check. Green:
  **21 passed** across the new clock cases and P1 skeleton integration.
- Preserved P1's whole-month convention and maturity rejection. The late limited-pay,
  paid-up, revived and four premium-mode cases include one month after maturity.
- The paid-up payment clock follows the recorded premium history. A zero instalment uses
  the validated historical instalment count to avoid division by zero.
- The CLI compile check verifies the product summary without fixing the column count at
  the P1 skeleton size.
- Next: bonus roll-forward and basis rates.

## Task 2 — bonus roll-forward

- Red: four expected failures for missing bonus outputs and mode 1 validation. Green:
  **51 passed** across bonus, table, format and preparation tests.
- Kept P1's three supplied variant rates. Added optional keyed `rate_be_derived`
  (prepared as `B_rate_be_derived`), required if any variant selects mode 1. Mode 0
  continues to accept the original file and reads `rate_be`. Switching modes changes
  only the best-estimate bonus rate. Calibration remains outside the projection.
- Completed year zero has no terminal rate, even if a variant starts paying in year one.
- Next: active and paid-up decrements and stocks.

## Task 3 — decrements and paid-up stock

- Red: five tests failed on missing projection columns. Green: **9 passed**, including
  the bonus regressions. The test for mode isolation checks the bonus component: the
  market-consistent paid-up stock deliberately takes the best-estimate bonus on conversion.
- Matched the workbook's step-zero paid-up payable amounts. The opening average at
  valuation comes from the inherited stock, with no step-zero exit or payment.
- The reserving margins and the best-estimate shocks use separate rate multipliers.
  Market-consistent populations use identical arithmetic and inputs to best estimate.
- Next: discounting, unit guarantee and surplus distribution.

## Task 4 — unit guarantee and declaration cost

- Red: four missing-column failures. Green: **17 passed** across the guarantee and
  skeleton integration tests. Independent exit sums reconcile with the backward unit
  values, and the 90:10 split and its diagnostic pass on all bases.
- Best-estimate discounting uses the net expected fund return and the parallel interest
  shift. Market-consistent discounting uses a deterministic interpolation of the P1
  `risk_free` spots in `par_spot_rates`. Its monthly forwards come from adjacent
  discount factors. All factors are evaluated from term and annual rate, as in the
  workbook. This avoids a basis override on a compiler-owned recurrence.
- The bonus surrender scale arrived in this task because the backward unit value reads
  it. The rest of the surrender engine follows in Task 5.
- Next: surrender scales, present-value comparator and binding diagnostics.

## Task 5 — surrender values

- Red: seven failures before completing the surrender components. Green:
  **11 passed** across surrender and guarantee tests.
- The last prescribed premium rate is the grading anchor. The grading length uses
  P1's prescribed and final-year counts. The comparator discounts a unit paid on
  death or maturity. The guarantee uses the best-estimate vested bonus on all bases.
- Tested the surrender switches, binding and first crossover with a controlled claim
  point. Task 6 composes the same formulas with the live ladder. The market-consistent
  switch applies at valuation as the phase plan specifies.
- Next: live claim point, surrender payments and the three asset-share ladders.

## Task 6 — asset share

- Red: four tests failed on missing live ladder columns. Green: **15 passed** across
  the asset-share, surrender and guarantee tests, including a hand calculation for
  two annual premiums and the first bonus declaration.
- The central path shares best-estimate benefits, transfer, expenses and decrements.
  The market-consistent path shares best-estimate expenses and decrements and uses
  market-consistent active benefits and transfer. Each path calculates surrender at
  its own claim point. The `par_fund_return` shock test preserves central and
  market-consistent grids bit for bit.
- The expense inflation scenario variable keeps P1's monthly units, converted to its
  annual equivalent before growing expenses. The parallel interest shift affects the
  discount curves independently of the selected asset-share return.
- Implemented the asset-share and guaranteed-benefit ports. The P1 composition
  remains on `Product` until P2b supplies the remaining cashflow and service ports.
- Next: independent oracle adapter and parity coverage.

## Task 7 — oracle wiring

- Red: the adapter and parity map were absent. Green: **2 passed** for full Basis
  argument coverage and diagnostic mapping coverage.
- The adapter reads P1 files and resolves variant, regime, channel, mortality and
  spot curve independently of kernel preparation. Separate synthetic inputs supply
  scenario fixtures and correlations for oracle fields outside the P1 file contract.
- The map covers the live oracle columns. It records named reasons for intermediate
  helpers, independent identities and the collapsed central and MC ladders.
- Next: monthly parity on the invented book, supplied paths and equity stress.

## Task 8 — synthetic monthly parity

- Red: the comparison harness was missing, then a coverage assertion showed the
  helpers omitted by the direct map. Green: **5 passed**, including the oracle
  adapter tests. Compared 27 invented policies on the central path, the equity-down
  and crash paths loaded from one supplied Parquet file, and the equity stress.
- The comparison applies `avk.testing.parity` to each diagnostic through one month
  after maturity. Where the oracle publishes aggregate quantities, the harness
  reconstructs intermediate rungs and helpers from its results and the input basis.
  The phase plan's MC surrender step-zero switch exception is tested by hand.
- On five of 27 synthetic central-path maturities, subtracting the conditional exits
  leaves a positive survivor fraction at floating-point precision. The workbook's
  reciprocal convention then produces a large spread and large intermediate rungs.
  The kernel matches the oracle's convention. Every closing asset share is exactly
  zero at maturity, and the intermediate rungs are excluded from investment and
  settlement by the maturity formulas. A forced zero spread would change these
  workbook diagnostics.
- Next: batch and thread invariance, JIT-off execution, the project checks and
  final private reconciliation.

## Task 9 — invariance and verification

- Focused PARTICIPATING suite: **157 passed**, including bitwise comparison at batch
  sizes 1, 7 and 40 and thread counts 1 and 4.
- `NUMBA_DISABLE_JIT=1` on the asset-share and guarantee tests: **8 passed**.
- The product page documents the core calculations and the three return paths. The
  changelog records that the new columns are available through diagnostics.
- Next: project-wide verification and private reconciliation.

- Cold `avk compile PARTICIPATING`: **357 columns, four passes, 15.11 s**.
- The slow suite was outside the phase's explicit test selections. The default suite
  and the focused P2a batch, thread and JIT-off tests cover this phase.

| Project check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | Passed. 109 resolved, 92 checked. |
| `uv run ruff check .` | Passed. |
| `uv run ruff format --check .` | Passed. 352 files. |
| `uv run mypy` | Passed. 170 files. |
| `uv run lint-imports` | Passed. 14 contracts kept. |
| `uv run python scripts/generate_reference.py --check` | Passed. Reference pages current. |
| `uv run python scripts/check_clean_install.py` | Passed. The runtime-only wheel checked and valued the TERM demo. |
| `uv build` | Passed. Both archives were inspected and contain no private or cache paths. |
| `git diff --stat -- tests/saved` | Empty. All 185 tracked saved-result files match the indexed bytes. |
| Final `uv run pytest` | Passed. 890 passed, 11 deselected in 17m 18s. |

## Final private reconciliation

- Ran `uv run python _private/reconcile_p2a.py` against the read-only P1 files.
- All 357 columns matched the oracle on the 19 eligible policies through one month
  past maturity. The 20th policy failed the expected entry-age and maturity-age rules.
- Relative maxima use nonzero oracle values. All zero-valued comparisons still
  contribute to absolute maxima and are included in the tolerance check.
- The largest private absolute difference was 65,536 in the market-consistent
  post-surrender rung at maturity. It comes from the reciprocal of the positive
  round-off remainder in the survivor fraction. The largest relative difference
  was 2 in a near-zero central maturity cost, with an absolute difference of
  5.58e-9. All three closing maturity asset shares are exactly zero.

| Column group | Columns | Synthetic policies | Max absolute | Max relative | Private policies | Max absolute | Max relative |
|---|---:|---:|---:|---:|---:|---:|---:|
| Asset share | 130 | 27 | 20480 | 1.2099746e-11 | 19 | 65536 | 2 |
| Guarantee and surrender | 58 | 27 | 2.514571e-08 | 5.0034052e-15 | 19 | 1.0244548e-08 | 3.3441679e-15 |
| Decrements and paid-up stock | 118 | 27 | 1.110223e-16 | 9.7375415e-13 | 19 | 1.110223e-16 | 2.8768041e-13 |
| Clocks and bonus | 51 | 27 | 0 | 0 | 19 | 0 | 0 |

<details>
<summary>Per-column parity maxima on all three bases</summary>

| Column | Synthetic absolute | Synthetic relative | Private absolute | Private relative |
|---|---:|---:|---:|---:|
| `active_before_maturity@be` | 0 | 0 | 0 | 0 |
| `active_before_maturity@mc` | 0 | 0 | 0 | 0 |
| `active_before_maturity@reserving` | 0 | 0 | 0 | 0 |
| `active_begin@be` | 0 | 0 | 0 | 0 |
| `active_begin@mc` | 0 | 0 | 0 | 0 |
| `active_begin@reserving` | 0 | 0 | 0 | 0 |
| `active_end@be` | 0 | 0 | 0 | 0 |
| `active_end@mc` | 0 | 0 | 0 | 0 |
| `active_end@reserving` | 0 | 0 | 0 | 0 |
| `active_share@be` | 0 | 0 | 0 | 0 |
| `active_share@mc` | 0 | 0 | 0 | 0 |
| `active_share@reserving` | 0 | 0 | 0 | 0 |
| `age` | 0 | 0 | 0 | 0 |
| `annual_discount_rate@be` | 0 | 0 | 1.3877788e-17 | 1.7792036e-16 |
| `annual_discount_rate@mc` | 0 | 0 | 0 | 0 |
| `annual_discount_rate@reserving` | 0 | 0 | 0 | 0 |
| `as_acquisition` | 0 | 0 | 0 | 0 |
| `as_active_share` | 0 | 0 | 0 | 0 |
| `as_after_acquisition@be` | 0 | 0 | 0 | 0 |
| `as_after_acquisition@mc` | 1.5832484e-08 | 3.8470953e-15 | 9.778887e-09 | 2.7345327e-15 |
| `as_after_acquisition@reserving` | 2.514571e-08 | 5.0029186e-15 | 1.0244548e-08 | 3.2546817e-15 |
| `as_after_claim_expense@be` | 0 | 0 | 0 | 0 |
| `as_after_claim_expense@mc` | 4096 | 1.0064692e-14 | 65536 | 2.4992118e-14 |
| `as_after_claim_expense@reserving` | 20480 | 2.0680278e-14 | 16384 | 9.2369237e-15 |
| `as_after_commission@be` | 0 | 0 | 0 | 0 |
| `as_after_commission@mc` | 1.5832484e-08 | 3.8470953e-15 | 9.778887e-09 | 2.7345327e-15 |
| `as_after_commission@reserving` | 2.514571e-08 | 5.0029186e-15 | 1.0244548e-08 | 3.2546817e-15 |
| `as_after_death@be` | 0 | 0 | 0 | 0 |
| `as_after_death@mc` | 4096 | 1.0321558e-14 | 40960 | 8.2311452e-15 |
| `as_after_death@reserving` | 20480 | 2.1170894e-14 | 16384 | 9.5172452e-15 |
| `as_after_lapse@be` | 0 | 0 | 0 | 0 |
| `as_after_lapse@mc` | 4096 | 1.0321558e-14 | 65536 | 2.5403339e-14 |
| `as_after_lapse@reserving` | 20480 | 2.1170894e-14 | 16384 | 9.5172452e-15 |
| `as_after_premium@be` | 0 | 0 | 0 | 0 |
| `as_after_premium@mc` | 1.5832484e-08 | 3.8468385e-15 | 9.778887e-09 | 2.7341777e-15 |
| `as_after_premium@reserving` | 2.514571e-08 | 5.0029186e-15 | 1.0244548e-08 | 3.2546817e-15 |
| `as_after_return@be` | 0 | 0 | 0 | 0 |
| `as_after_return@mc` | 1.6298145e-08 | 3.9390591e-15 | 9.778887e-09 | 2.7209647e-15 |
| `as_after_return@reserving` | 2.6077032e-08 | 5.136092e-15 | 1.0244548e-08 | 3.2668419e-15 |
| `as_after_surrender@be` | 0 | 0 | 0 | 0 |
| `as_after_surrender@mc` | 4096 | 1.0321558e-14 | 65536 | 2.5403339e-14 |
| `as_after_surrender@reserving` | 20480 | 2.1170894e-14 | 16384 | 9.5172452e-15 |
| `as_after_transfer@be` | 0 | 0 | 0 | 0 |
| `as_after_transfer@mc` | 8192 | 3.8470481e-15 | 65536 | 2.7350296e-15 |
| `as_after_transfer@reserving` | 16384 | 5.0034922e-15 | 16384 | 3.2548594e-15 |
| `as_before_return@be` | 0 | 0 | 0 | 0 |
| `as_before_return@mc` | 1.5832484e-08 | 3.8491676e-15 | 9.778887e-09 | 2.7366743e-15 |
| `as_before_return@reserving` | 2.6077032e-08 | 5.0062478e-15 | 9.778887e-09 | 3.1379279e-15 |
| `as_bonus_cost@be` | 1.4551915e-11 | 2.8953555e-16 | 1.4551915e-11 | 6.5310824e-16 |
| `as_bonus_cost@mc` | 1.4551915e-11 | 5.7602453e-16 | 7.2759576e-12 | 5.3721854e-16 |
| `as_bonus_cost@reserving` | 1.4551915e-11 | 2.8953555e-16 | 1.4551915e-11 | 6.5310824e-16 |
| `as_capital_proxy@be` | 0 | 0 | 0 | 0 |
| `as_capital_proxy@mc` | 9.6042641e-10 | 3.9193493e-15 | 6.4028427e-10 | 2.8487043e-15 |
| `as_capital_proxy@reserving` | 1.5716068e-09 | 5.0517498e-15 | 6.4028427e-10 | 3.3904786e-15 |
| `as_claim@be` | 0 | 0 | 0 | 0 |
| `as_claim@mc` | 1.5832484e-08 | 3.8472265e-15 | 9.778887e-09 | 2.7347561e-15 |
| `as_claim@reserving` | 2.514571e-08 | 5.0034052e-15 | 1.0244548e-08 | 3.2548594e-15 |
| `as_claim_expense` | 0 | 0 | 0 | 0 |
| `as_close@be` | 0 | 0 | 0 | 0 |
| `as_close@mc` | 1.5832484e-08 | 3.8532701e-15 | 9.778887e-09 | 2.7412941e-15 |
| `as_close@reserving` | 2.514571e-08 | 5.0029186e-15 | 1.0244548e-08 | 3.2546817e-15 |
| `as_commission` | 0 | 0 | 0 | 0 |
| `as_cost_death@be` | 0 | 0 | 0 | 0 |
| `as_cost_death@mc` | 6.8212103e-12 | 1.1007421e-11 | 1.0913936e-11 | 2.0859721e-13 |
| `as_cost_death@reserving` | 5.6843419e-12 | 1.2099746e-11 | 8.1854523e-12 | 4.2633595e-12 |
| `as_cost_lapse@be` | 0 | 0 | 0 | 0 |
| `as_cost_lapse@mc` | 1.4551915e-11 | 5.4272702e-16 | 1.8189894e-12 | 2.1936285e-16 |
| `as_cost_lapse@reserving` | 7.2759576e-12 | 7.8293332e-16 | 0 | 0 |
| `as_cost_maturity@be` | 0 | 0 | 0 | 0 |
| `as_cost_maturity@mc` | 1.4901161e-08 | 2.5140286e-14 | 8.8475645e-09 | 7.817468e-13 |
| `as_cost_maturity@reserving` | 2.514571e-08 | 1.6577708e-13 | 1.0244548e-08 | 2 |
| `as_cost_of_capital@be` | 0 | 0 | 0 | 0 |
| `as_cost_of_capital@mc` | 9.094947e-12 | 4.0182429e-15 | 6.3664629e-12 | 2.7885351e-15 |
| `as_cost_of_capital@reserving` | 1.4551915e-11 | 5.0815057e-15 | 6.3664629e-12 | 3.3712145e-15 |
| `as_cost_surrender@be` | 0 | 0 | 0 | 0 |
| `as_cost_surrender@mc` | 1.8189894e-11 | 1.9710193e-12 | 5.4569682e-11 | 1.9733805e-11 |
| `as_cost_surrender@reserving` | 3.8198777e-11 | 1.1237671e-12 | 6.5483619e-11 | 4.6340744e-12 |
| `as_death_benefit@be` | 0 | 0 | 0 | 0 |
| `as_death_benefit@mc` | 0 | 0 | 0 | 0 |
| `as_death_benefit@reserving` | 0 | 0 | 0 | 0 |
| `as_death_paid@be` | 0 | 0 | 0 | 0 |
| `as_death_paid@mc` | 0 | 0 | 0 | 0 |
| `as_death_paid@reserving` | 0 | 0 | 0 | 0 |
| `as_equity_loss` | 0 | 0 | 0 | 0 |
| `as_estate_absorbs@be` | 0 | 0 | 0 | 0 |
| `as_estate_absorbs@mc` | 1.4901161e-08 | 2.6792331e-14 | 8.8475645e-09 | 9.3304789e-12 |
| `as_estate_absorbs@reserving` | 2.514571e-08 | 1.331466e-13 | 1.0244548e-08 | 6.4968383e-13 |
| `as_expense_factor` | 0 | 0 | 0 | 0 |
| `as_fund_cost@be` | 1.4551915e-11 | 2.6058199e-16 | 2.1827873e-11 | 6.1574827e-16 |
| `as_fund_cost@mc` | 1.4551915e-11 | 6.2210649e-16 | 1.4551915e-11 | 4.8349669e-16 |
| `as_fund_cost@reserving` | 1.4551915e-11 | 2.6058199e-16 | 2.1827873e-11 | 6.1574827e-16 |
| `as_guarantee@be` | 0 | 0 | 0 | 0 |
| `as_guarantee@mc` | 0 | 0 | 0 | 0 |
| `as_guarantee@reserving` | 0 | 0 | 0 | 0 |
| `as_inflation` | 0 | 0 | 0 | 0 |
| `as_investment_income@be` | 0 | 0 | 0 | 0 |
| `as_investment_income@mc` | 1.0186341e-10 | 3.8844209e-15 | 5.8207661e-11 | 2.7773475e-15 |
| `as_investment_income@reserving` | 1.6007107e-10 | 5.1188363e-15 | 6.184564e-11 | 3.1608282e-15 |
| `as_maintenance` | 0 | 0 | 0 | 0 |
| `as_maturity_benefit@be` | 0 | 0 | 0 | 0 |
| `as_maturity_benefit@mc` | 0 | 0 | 0 | 0 |
| `as_maturity_benefit@reserving` | 0 | 0 | 0 | 0 |
| `as_maturity_payment@be` | 0 | 0 | 0 | 0 |
| `as_maturity_payment@mc` | 0 | 0 | 0 | 0 |
| `as_maturity_payment@reserving` | 0 | 0 | 0 | 0 |
| `as_open@be` | 0 | 0 | 0 | 0 |
| `as_open@mc` | 1.5832484e-08 | 3.8532701e-15 | 9.778887e-09 | 2.7412941e-15 |
| `as_open@reserving` | 2.514571e-08 | 5.0029186e-15 | 1.0244548e-08 | 3.2546817e-15 |
| `as_open_lives` | 0 | 0 | 0 | 0 |
| `as_premium` | 0 | 0 | 0 | 0 |
| `as_q_death` | 0 | 0 | 0 | 0 |
| `as_q_lapse` | 0 | 0 | 0 | 0 |
| `as_q_maturity` | 0 | 0 | 0 | 0 |
| `as_q_surrender` | 0 | 0 | 0 | 0 |
| `as_recon@be` | 0 | 0 | 0 | 0 |
| `as_recon@mc` | 1.8626451e-09 | 0 | 1.8626451e-09 | 0 |
| `as_recon@reserving` | 9.3132257e-10 | 0 | 9.3132257e-10 | 0 |
| `as_released_death@be` | 0 | 0 | 0 | 0 |
| `as_released_death@mc` | 6.8212103e-12 | 3.8620317e-15 | 1.0913936e-11 | 2.7344654e-15 |
| `as_released_death@reserving` | 5.6843419e-12 | 5.0253217e-15 | 8.1854523e-12 | 3.3945754e-15 |
| `as_released_lapse@be` | 0 | 0 | 0 | 0 |
| `as_released_lapse@mc` | 1.4551915e-11 | 5.4272702e-16 | 1.8189894e-12 | 2.1936285e-16 |
| `as_released_lapse@reserving` | 7.2759576e-12 | 7.8293332e-16 | 0 | 0 |
| `as_released_surrender@be` | 0 | 0 | 0 | 0 |
| `as_released_surrender@mc` | 8.3673513e-11 | 3.9654873e-15 | 1.0186341e-10 | 2.6997438e-15 |
| `as_released_surrender@reserving` | 1.2732926e-10 | 5.0764428e-15 | 6.5483619e-11 | 3.2001737e-15 |
| `as_sh_transfer@be` | 1.8189894e-12 | 3.2572749e-16 | 1.8189894e-12 | 7.3474676e-16 |
| `as_sh_transfer@mc` | 1.8189894e-12 | 6.4802759e-16 | 9.094947e-13 | 6.0437086e-16 |
| `as_sh_transfer@reserving` | 1.8189894e-12 | 3.2572749e-16 | 1.8189894e-12 | 7.3474676e-16 |
| `as_spread` | 0 | 0 | 0 | 0 |
| `as_surrender_paid@be` | 0 | 0 | 0 | 0 |
| `as_surrender_paid@mc` | 8.3673513e-11 | 3.9654873e-15 | 1.0186341e-10 | 2.6847333e-15 |
| `as_surrender_paid@reserving` | 1.2732926e-10 | 5.0764428e-15 | 4.3655746e-11 | 3.2001737e-15 |
| `as_surviving_fraction` | 0 | 0 | 0 | 0 |
| `as_tax@be` | 0 | 0 | 0 | 0 |
| `as_tax@mc` | 1.546141e-11 | 3.9840215e-15 | 8.6401997e-12 | 2.8612783e-15 |
| `as_tax@reserving` | 2.3646862e-11 | 5.1188363e-15 | 9.094947e-12 | 3.1924978e-15 |
| `as_total_cost@be` | 1.8189894e-12 | 2.6031617e-16 | 1.8189894e-12 | 5.3112763e-16 |
| `as_total_cost@mc` | 1.7280399e-11 | 6.6132903e-15 | 5.5933924e-11 | 2.7563785e-14 |
| `as_total_cost@reserving` | 3.6379788e-11 | 2.5518958e-14 | 6.2300387e-11 | 2.6957014e-14 |
| `asset_share@be` | 0 | 0 | 0 | 0 |
| `asset_share@mc` | 1.5832484e-08 | 3.8532701e-15 | 9.778887e-09 | 2.7412941e-15 |
| `asset_share@reserving` | 2.514571e-08 | 5.0029186e-15 | 1.0244548e-08 | 3.2546817e-15 |
| `before_paid_up_years` | 0 | 0 | 0 | 0 |
| `bonus_cost_pp@be` | 1.4551915e-11 | 2.110976e-16 | 2.910383e-11 | 6.6443814e-16 |
| `bonus_cost_pp@mc` | 1.4551915e-11 | 5.7009e-16 | 1.4551915e-11 | 5.1987896e-16 |
| `bonus_cost_pp@reserving` | 7.2759576e-12 | 2.1121661e-16 | 1.4551915e-11 | 5.6223468e-16 |
| `bonus_vests` | 0 | 0 | 0 | 0 |
| `completed_years` | 0 | 0 | 0 | 0 |
| `conversions@be` | 0 | 0 | 0 | 0 |
| `conversions@mc` | 0 | 0 | 0 | 0 |
| `conversions@reserving` | 0 | 0 | 0 | 0 |
| `death_benefit@be` | 0 | 0 | 0 | 0 |
| `death_benefit@mc` | 0 | 0 | 0 | 0 |
| `death_benefit@reserving` | 0 | 0 | 0 | 0 |
| `deaths_active@be` | 0 | 0 | 0 | 0 |
| `deaths_active@mc` | 0 | 0 | 0 | 0 |
| `deaths_active@reserving` | 0 | 0 | 0 | 0 |
| `deaths_paid_up@be` | 0 | 0 | 0 | 0 |
| `deaths_paid_up@mc` | 0 | 0 | 0 | 0 |
| `deaths_paid_up@reserving` | 0 | 0 | 0 | 0 |
| `declarations` | 0 | 0 | 0 | 0 |
| `decrement_identity@be` | 0 | 0 | 0 | 0 |
| `decrement_identity@mc` | 0 | 0 | 0 | 0 |
| `decrement_identity@reserving` | 0 | 0 | 0 | 0 |
| `disc_rate@be` | 0 | 0 | 0 | 0 |
| `disc_rate@mc` | 0 | 0 | 0 | 0 |
| `disc_rate@reserving` | 0 | 0 | 0 | 0 |
| `discontinuing@be` | 3.469447e-18 | 1.3271886e-16 | 6.9388939e-18 | 1.4387781e-16 |
| `discontinuing@mc` | 3.469447e-18 | 1.3271886e-16 | 6.9388939e-18 | 1.4387781e-16 |
| `discontinuing@reserving` | 3.469447e-18 | 1.3202548e-16 | 3.469447e-18 | 1.4382297e-16 |
| `discount_factor@be` | 0 | 0 | 0 | 0 |
| `discount_factor@mc` | 0 | 0 | 0 | 0 |
| `discount_factor@reserving` | 0 | 0 | 0 | 0 |
| `exits@be` | 1.110223e-16 | 9.7375415e-13 | 1.110223e-16 | 2.8768041e-13 |
| `exits@mc` | 1.110223e-16 | 9.7375415e-13 | 1.110223e-16 | 2.8768041e-13 |
| `exits@reserving` | 1.110223e-16 | 7.8546745e-13 | 1.110223e-16 | 1.1522232e-13 |
| `exits_cumulative@be` | 0 | 0 | 0 | 0 |
| `exits_cumulative@mc` | 0 | 0 | 0 | 0 |
| `exits_cumulative@reserving` | 0 | 0 | 0 | 0 |
| `fund_cost_pp@be` | 1.4551915e-11 | 1.8998784e-16 | 2.910383e-11 | 6.666301e-16 |
| `fund_cost_pp@mc` | 1.4551915e-11 | 5.5513506e-16 | 1.4551915e-11 | 6.2385476e-16 |
| `fund_cost_pp@reserving` | 1.4551915e-11 | 3.8018989e-16 | 2.1827873e-11 | 6.3791646e-16 |
| `fund_return@be` | 0 | 0 | 0 | 0 |
| `fund_return@mc` | 0 | 0 | 0 | 0 |
| `fund_return@reserving` | 0 | 0 | 0 | 0 |
| `gsv_bonus_scale` | 0 | 0 | 0 | 0 |
| `gsv_pp` | 0 | 0 | 0 | 0 |
| `gsv_premium_scale` | 0 | 0 | 0 | 0 |
| `gsv_prescribed_rate` | 0 | 0 | 0 | 0 |
| `gsv_prescribed_year` | 0 | 0 | 0 | 0 |
| `guaranteed_benefit@be` | 0 | 0 | 0 | 0 |
| `guaranteed_benefit@mc` | 0 | 0 | 0 | 0 |
| `guaranteed_benefit@reserving` | 0 | 0 | 0 | 0 |
| `in_force_end@be` | 0 | 0 | 0 | 0 |
| `in_force_end@mc` | 0 | 0 | 0 | 0 |
| `in_force_end@reserving` | 0 | 0 | 0 | 0 |
| `in_projection` | 0 | 0 | 0 | 0 |
| `instalments_paid` | 0 | 0 | 0 | 0 |
| `interim_bonus@be` | 0 | 0 | 0 | 0 |
| `interim_bonus@mc` | 0 | 0 | 0 | 0 |
| `interim_bonus@reserving` | 0 | 0 | 0 | 0 |
| `lapse_annual@be` | 0 | 0 | 0 | 0 |
| `lapse_annual@mc` | 0 | 0 | 0 | 0 |
| `lapse_annual@reserving` | 0 | 0 | 0 | 0 |
| `lapse_factor@be` | 0 | 0 | 0 | 0 |
| `lapse_factor@mc` | 0 | 0 | 0 | 0 |
| `lapse_factor@reserving` | 0 | 0 | 0 | 0 |
| `lapse_per_instalment@be` | 0 | 0 | 0 | 0 |
| `lapse_per_instalment@mc` | 0 | 0 | 0 | 0 |
| `lapse_per_instalment@reserving` | 0 | 0 | 0 | 0 |
| `lapses_nv@be` | 0 | 0 | 0 | 0 |
| `lapses_nv@mc` | 0 | 0 | 0 | 0 |
| `lapses_nv@reserving` | 0 | 0 | 0 | 0 |
| `maturities_active@be` | 0 | 0 | 0 | 0 |
| `maturities_active@mc` | 0 | 0 | 0 | 0 |
| `maturities_active@reserving` | 0 | 0 | 0 | 0 |
| `maturities_paid_up@be` | 0 | 0 | 0 | 0 |
| `maturities_paid_up@mc` | 0 | 0 | 0 | 0 |
| `maturities_paid_up@reserving` | 0 | 0 | 0 | 0 |
| `maturity` | 0 | 0 | 0 | 0 |
| `maturity_benefit@be` | 0 | 0 | 0 | 0 |
| `maturity_benefit@mc` | 0 | 0 | 0 | 0 |
| `maturity_benefit@reserving` | 0 | 0 | 0 | 0 |
| `mortality_age` | 0 | 0 | 0 | 0 |
| `net_fund_return_annual` | 0 | 0 | 1.3877788e-17 | 1.7792036e-16 |
| `paid_up_before_maturity@be` | 0 | 0 | 0 | 0 |
| `paid_up_before_maturity@mc` | 0 | 0 | 0 | 0 |
| `paid_up_before_maturity@reserving` | 0 | 0 | 0 | 0 |
| `paid_up_begin@be` | 0 | 0 | 0 | 0 |
| `paid_up_begin@mc` | 0 | 0 | 0 | 0 |
| `paid_up_begin@reserving` | 0 | 0 | 0 | 0 |
| `paid_up_benefit_pp` | 0 | 0 | 0 | 0 |
| `paid_up_end@be` | 0 | 0 | 0 | 0 |
| `paid_up_end@mc` | 0 | 0 | 0 | 0 |
| `paid_up_end@reserving` | 0 | 0 | 0 | 0 |
| `paid_up_proportion` | 0 | 0 | 0 | 0 |
| `paid_up_status` | 0 | 0 | 0 | 0 |
| `paid_up_sum_assured` | 0 | 0 | 0 | 0 |
| `policy_month` | 0 | 0 | 0 | 0 |
| `policy_year` | 0 | 0 | 0 | 0 |
| `ppt_months` | 0 | 0 | 0 | 0 |
| `premium_due` | 0 | 0 | 0 | 0 |
| `premiums_paid` | 0 | 0 | 0 | 0 |
| `pup_death_payable@be` | 0 | 0 | 0 | 0 |
| `pup_death_payable@mc` | 0 | 0 | 0 | 0 |
| `pup_death_payable@reserving` | 0 | 0 | 0 | 0 |
| `pup_entry_bonus@be` | 0 | 0 | 0 | 0 |
| `pup_entry_bonus@mc` | 0 | 0 | 0 | 0 |
| `pup_entry_bonus@reserving` | 0 | 0 | 0 | 0 |
| `pup_maturity_payable@be` | 0 | 0 | 0 | 0 |
| `pup_maturity_payable@mc` | 0 | 0 | 0 | 0 |
| `pup_maturity_payable@reserving` | 0 | 0 | 0 | 0 |
| `pup_open_fraction@be` | 0 | 0 | 0 | 0 |
| `pup_open_fraction@mc` | 0 | 0 | 0 | 0 |
| `pup_open_fraction@reserving` | 0 | 0 | 0 | 0 |
| `pup_premiums_open@be` | 0 | 0 | 0 | 0 |
| `pup_premiums_open@mc` | 0 | 0 | 0 | 0 |
| `pup_premiums_open@reserving` | 0 | 0 | 0 | 0 |
| `pup_rb_open@be` | 0 | 0 | 0 | 0 |
| `pup_rb_open@mc` | 0 | 0 | 0 | 0 |
| `pup_rb_open@reserving` | 0 | 0 | 0 | 0 |
| `pup_rb_pp@be` | 0 | 0 | 0 | 0 |
| `pup_rb_pp@mc` | 0 | 0 | 0 | 0 |
| `pup_rb_pp@reserving` | 0 | 0 | 0 | 0 |
| `pup_rb_stock@be` | 0 | 0 | 0 | 0 |
| `pup_rb_stock@mc` | 0 | 0 | 0 | 0 |
| `pup_rb_stock@reserving` | 0 | 0 | 0 | 0 |
| `pup_retention@be` | 0 | 0 | 0 | 0 |
| `pup_retention@mc` | 0 | 0 | 0 | 0 |
| `pup_retention@reserving` | 0 | 0 | 0 | 0 |
| `pup_sa_open@be` | 0 | 0 | 0 | 0 |
| `pup_sa_open@mc` | 0 | 0 | 0 | 0 |
| `pup_sa_open@reserving` | 0 | 0 | 0 | 0 |
| `pup_sa_pp@be` | 0 | 0 | 0 | 0 |
| `pup_sa_pp@mc` | 0 | 0 | 0 | 0 |
| `pup_sa_pp@reserving` | 0 | 0 | 0 | 0 |
| `pup_sa_stock@be` | 0 | 0 | 0 | 0 |
| `pup_sa_stock@mc` | 0 | 0 | 0 | 0 |
| `pup_sa_stock@reserving` | 0 | 0 | 0 | 0 |
| `pup_surrender_monthly@be` | 0 | 0 | 0 | 0 |
| `pup_surrender_monthly@mc` | 0 | 0 | 0 | 0 |
| `pup_surrender_monthly@reserving` | 0 | 0 | 0 | 0 |
| `pup_sv_payable@be` | 0 | 0 | 0 | 0 |
| `pup_sv_payable@mc` | 1.3038516e-08 | 3.9945649e-15 | 8.8475645e-09 | 2.5612451e-15 |
| `pup_sv_payable@reserving` | 1.1641532e-08 | 5.001557e-15 | 6.0535967e-09 | 3.3441679e-15 |
| `pup_tb_rate` | 0 | 0 | 0 | 0 |
| `q_annual@be` | 0 | 0 | 0 | 0 |
| `q_annual@mc` | 0 | 0 | 0 | 0 |
| `q_annual@reserving` | 0 | 0 | 0 | 0 |
| `q_base` | 0 | 0 | 0 | 0 |
| `q_monthly@be` | 0 | 0 | 0 | 0 |
| `q_monthly@mc` | 0 | 0 | 0 | 0 |
| `q_monthly@reserving` | 0 | 0 | 0 | 0 |
| `q_monthly_be` | 0 | 0 | 0 | 0 |
| `rb_closed_form@be` | 0 | 0 | 0 | 0 |
| `rb_closed_form@mc` | 0 | 0 | 0 | 0 |
| `rb_closed_form@reserving` | 0 | 0 | 0 | 0 |
| `rb_open@be` | 0 | 0 | 0 | 0 |
| `rb_open@mc` | 0 | 0 | 0 | 0 |
| `rb_open@reserving` | 0 | 0 | 0 | 0 |
| `rb_rate@be` | 0 | 0 | 0 | 0 |
| `rb_rate@mc` | 0 | 0 | 0 | 0 |
| `rb_rate@reserving` | 0 | 0 | 0 | 0 |
| `rb_rate_basis@be` | 0 | 0 | 0 | 0 |
| `rb_rate_basis@mc` | 0 | 0 | 0 | 0 |
| `rb_rate_basis@reserving` | 0 | 0 | 0 | 0 |
| `rb_vested@be` | 0 | 0 | 0 | 0 |
| `rb_vested@mc` | 0 | 0 | 0 | 0 |
| `rb_vested@reserving` | 0 | 0 | 0 | 0 |
| `rb_vesting@be` | 0 | 0 | 0 | 0 |
| `rb_vesting@mc` | 0 | 0 | 0 | 0 |
| `rb_vesting@reserving` | 0 | 0 | 0 | 0 |
| `sa_on_death` | 0 | 0 | 0 | 0 |
| `sh_transfer_pp@be` | 1.8189894e-12 | 2.374848e-16 | 3.6379788e-12 | 7.474929e-16 |
| `sh_transfer_pp@mc` | 1.8189894e-12 | 6.4135125e-16 | 1.8189894e-12 | 5.8486384e-16 |
| `sh_transfer_pp@reserving` | 9.094947e-13 | 2.3761868e-16 | 1.8189894e-12 | 6.3251402e-16 |
| `ssv_below_paid_up_pv@be` | 0 | 0 | 0 | 0 |
| `ssv_below_paid_up_pv@mc` | 0 | 0 | 0 | 0 |
| `ssv_below_paid_up_pv@reserving` | 0 | 0 | 0 | 0 |
| `ssv_comparator` | 0 | 0 | 0 | 0 |
| `ssv_first_special_step@be` | 0 | 0 | 0 | 0 |
| `ssv_first_special_step@mc` | 0 | 0 | 0 | 0 |
| `ssv_first_special_step@reserving` | 0 | 0 | 0 | 0 |
| `ssv_pp@be` | 0 | 0 | 0 | 0 |
| `ssv_pp@mc` | 1.5832484e-08 | 3.8472265e-15 | 9.778887e-09 | 2.7347561e-15 |
| `ssv_pp@reserving` | 2.514571e-08 | 5.0034052e-15 | 1.0244548e-08 | 3.2548594e-15 |
| `surrenders_active@be` | 0 | 0 | 0 | 0 |
| `surrenders_active@mc` | 0 | 0 | 0 | 0 |
| `surrenders_active@reserving` | 0 | 0 | 0 | 0 |
| `surrenders_paid_up@be` | 0 | 0 | 0 | 0 |
| `surrenders_paid_up@mc` | 0 | 0 | 0 | 0 |
| `surrenders_paid_up@reserving` | 0 | 0 | 0 | 0 |
| `sv_binding@be` | 0 | 0 | 0 | 0 |
| `sv_binding@mc` | 0 | 0 | 0 | 0 |
| `sv_binding@reserving` | 0 | 0 | 0 | 0 |
| `sv_pp@be` | 0 | 0 | 0 | 0 |
| `sv_pp@mc` | 1.5832484e-08 | 3.8472265e-15 | 9.778887e-09 | 2.6244056e-15 |
| `sv_pp@reserving` | 2.514571e-08 | 5.0034052e-15 | 9.778887e-09 | 3.1358639e-15 |
| `tb_rate` | 0 | 0 | 0 | 0 |
| `ten_pct_gap@be` | 0 | 0 | 1.8189894e-12 | 1.956319e-15 |
| `ten_pct_gap@mc` | 1.8189894e-12 | 1.9956297e-15 | 1.8189894e-12 | 1.9930634e-15 |
| `ten_pct_gap@reserving` | 1.8189894e-12 | 1.946759e-15 | 1.8189894e-12 | 2.1083801e-15 |
| `ten_pct_transfer@be` | 1.8189894e-12 | 2.63872e-16 | 2.7284841e-12 | 6.6443814e-16 |
| `ten_pct_transfer@mc` | 1.8189894e-12 | 5.9384375e-16 | 1.8189894e-12 | 6.4984871e-16 |
| `ten_pct_transfer@reserving` | 1.8189894e-12 | 3.1265925e-16 | 1.8189894e-12 | 4.685289e-16 |
| `term_months` | 0 | 0 | 0 | 0 |
| `terminal_bonus@be` | 0 | 0 | 0 | 0 |
| `terminal_bonus@mc` | 0 | 0 | 0 | 0 |
| `terminal_bonus@reserving` | 0 | 0 | 0 | 0 |
| `unit_pup_pv` | 0 | 0 | 0 | 0 |
| `unit_pv@be` | 1.110223e-16 | 1.2822661e-16 | 2.220446e-16 | 6.8072559e-16 |
| `unit_pv@mc` | 2.220446e-16 | 5.2982363e-16 | 2.220446e-16 | 4.2006396e-16 |
| `unit_pv@reserving` | 2.220446e-16 | 2.3129407e-16 | 2.220446e-16 | 5.8401346e-16 |
| `unit_pv_flow@be` | 0 | 0 | 0 | 0 |
| `unit_pv_flow@mc` | 0 | 0 | 0 | 0 |
| `unit_pv_flow@reserving` | 0 | 0 | 0 | 0 |

</details>

## Handoff

P2a provides the full diagnostic kernel on the assigned branch. Phase P2b supplies
the remaining family ports and valuation outputs. The oracle and all 185 tracked
saved-result files match the baseline. The changes are uncommitted for review.
