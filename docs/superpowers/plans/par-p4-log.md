# PARTICIPATING P4 implementation log

Branch `par/p4-ifrs17-stress`, clean at `59d381c` at start. Changes stay uncommitted.

## Implementation decisions

- Use the live calculation for IFRS 17 and embedded value. Coverage basis 1 uses
  the maturity benefit. Keep the valuation rate fixed under the interest stress.
- Use the existing `ifrs17_coc_rate`, `ifrs17_ra_discount_rate` and variant
  `coverage_unit_basis` inputs. Add separate default non-financial capital
  parameters and set the recognition threshold at 1% of sum assured.
- Apply the oracle's timing and presentation where they differ from the plan's
  column sketch. Remaining coverage units exclude the current month. Claims and
  expenses include death, maturity, surrender, maintenance and settlement
  expenses. Finance expense is FCF unwind plus RA unwind. The fund-return
  accretion is reported as the variable fee change.

## Task 1 — IFRS 17 kernel

- Red: the three-month test reached the projection and failed on the missing
  risk adjustment rate column. Green: all 3 IFRS 17 kernel tests passed.
  The short policy tests exercise both service bases. The book tests cover
  P13 and P22–P26 and both onerous and low-risk recognition.
- New opening columns are appended to the valuation seriatim schema.
  The aggregate schema is preserved. Older bases can omit the new parameters
  and use the explicit defaults of 0 flat, 5% driver ratio and 1% of sum assured.
- Next: monthly oracle parity in ratio form and with absolute capital.

## Task 2 — Monthly IFRS 17 oracle parity

- Red: the shared harness had no IFRS 17 comparison path. Green: 2 passed,
  one per coverage basis. All 27 policies passed through one month past
  maturity. Both the default-capital ratios and the one-policy runs with
  the oracle's absolute capital passed.
- The maximum absolute difference was 3.26e-9 on the independent FCF sum
  for each basis. Maximum relative differences in the ratio comparison
  were 4.79e-14 for both bases. Absolute-capital relative maxima were
  4.49e-14 on basis 0 and 1.27e-13 on basis 1.
- Next: expose kernel measurement through the IFRS17 run and test grouping.

## Task 3 — Projected VFA measurement

- Red: the measure ignored the end-timed cashflow and the product rejected
  IFRS17 runs. Green: 9 passed, including the frozen generic measure, existing
  VFA ports and the public participating run.
- The product supplies its grid sources through a factory hook. Its
  `Current_Curve` and `RA_Method` are both `projected`, using the risk-free
  forwards and live kernel risk adjustment. Initial balances are the live
  valuation-date snapshot. Duration-zero policies are classified on the
  recognition margin, and in-force policies use their supplied grouping.
- The group floors one net margin. Accretion in the kernel and opening
  roll-forward uses the best-estimate fund return.
- Next: combined stress capital, absolute two-stage parity and export.

## Task 4 — StressCapital and two-stage capital

- Red: the demo had no capital configuration. Green: 8 tests passed across
  stress capital, companion validation, group parity and the IFRS17 run.
- Revalue the BE liability per policy in nine cases. Aggregate those increases
  under the stress rows' `Module` and `Module_Rule` settings before correlating
  modules. The demo uses policy aggregation, a synthetic 0.25 off-diagonal
  correlation, and named non-hedgeable and non-financial module subsets.
- The PAR seriatim capital report uses step 0. The two non-market scope values
  are the step-one capital amounts for the separate runoff projection.
  The export option writes `par_policy_capital.csv` from those seriatim values.
- `stress_capital_source=0` preserves flat plus ratio inputs and does not read
  the companion. Source 1 requires finite nonnegative amounts keyed to every
  policy. An export round-trip and an independent table filled with oracle
  capital both passed absolute parity for RA, CRNHR, VIF and MCEV.
- The group comparison aligns the input cohort and in-force profitability labels
  to the oracle's live groups. A separate run test uses the demo's own labels.
- Next: batch and thread invariance, JIT-disabled execution and timings.

## Task 5 — Invariance and timings

- The measurement and capital CSVs, including the CLI capital export, matched
  byte for byte at batch sizes 1, 7 and 40 and thread counts 1 and 4.
  The focused invariance test passed.
- `NUMBA_DISABLE_JIT=1` ran all 3 hand and identity tests successfully.
- Cold compile reported 627 columns in 7 passes in 26.96 seconds.
  With four threads and warmed kernels, the 1,000-policy demo took 1.481 seconds
  for IFRS17 and 1.719 seconds for StressCapital.
- With the final run-layer changes, a warm repeat took 1.290 seconds for IFRS17
  and 1.891 seconds for StressCapital.
- Next: stage the three 10,000-policy captures and verify the existing results.

## Task 6 — Seed-209 saved demo at 10,000 policies

- Captured 3 capital and 5 measurement tables. Appended 6 IFRS 17 fields
  to the valuation seriatim table. Earlier values matched by float64 bit
  pattern and exact non-float comparison (10,000 by 31 seriatim, 372 by 204
  aggregate). The valuation aggregate file and its manifest entry were retained.
- All 184 protected payloads matched their HEAD Git blob IDs. Saved entries
  await orchestrator review.

### Profitability totals

Amounts are in INR million. Net fulfilment cashflows are positive here because
on this in-force-heavy book the discounted future benefit and expense outgo
exceeds the remaining premium inflow. The risk adjustment is a positive cost
of capital. CSM floors a credit margin at zero and loss floors a deficit at
zero, after summing margins within individual groups. A profitability label
carried on in-force policies can therefore contain groups with either sign.

| Profitability | Policies | FCF | RA | CSM | Loss |
|---|---:|---:|---:|---:|---:|
| no_significant_possibility | 3,319 | 6,999.563 | 245.143 | 30.172 | 7,274.877 |
| onerous | 3,299 | 7,132.034 | 248.397 | 22.710 | 7,403.142 |
| other | 3,382 | 7,249.971 | 245.614 | 21.967 | 7,517.552 |

<details>
<summary>Cohort and profitability groups, INR million</summary>

| Cohort | Profitability | Policies | FCF | RA | CSM | Loss |
|---:|---|---:|---:|---:|---:|---:|
| 2000 | no_significant_possibility | 22 | 231.737 | 1.958 | 0.000 | 233.695 |
| 2000 | onerous | 11 | 85.483 | 0.547 | 0.000 | 86.030 |
| 2000 | other | 22 | 260.188 | 1.542 | 0.000 | 261.731 |
| 2001 | no_significant_possibility | 27 | 228.340 | 1.867 | 0.000 | 230.207 |
| 2001 | onerous | 30 | 310.659 | 2.702 | 0.000 | 313.361 |
| 2001 | other | 18 | 141.001 | 1.111 | 0.000 | 142.112 |
| 2002 | no_significant_possibility | 33 | 253.918 | 2.133 | 0.000 | 256.050 |
| 2002 | onerous | 28 | 209.987 | 2.170 | 0.000 | 212.156 |
| 2002 | other | 22 | 230.996 | 2.219 | 0.000 | 233.215 |
| 2003 | no_significant_possibility | 34 | 262.714 | 2.788 | 0.000 | 265.501 |
| 2003 | onerous | 44 | 316.421 | 3.932 | 0.000 | 320.353 |
| 2003 | other | 34 | 251.656 | 2.445 | 0.000 | 254.101 |
| 2004 | no_significant_possibility | 33 | 238.718 | 2.799 | 0.000 | 241.517 |
| 2004 | onerous | 31 | 180.318 | 2.488 | 0.000 | 182.805 |
| 2004 | other | 53 | 319.357 | 3.687 | 0.000 | 323.044 |
| 2005 | no_significant_possibility | 38 | 242.022 | 3.201 | 0.000 | 245.223 |
| 2005 | onerous | 50 | 317.578 | 4.313 | 0.000 | 321.891 |
| 2005 | other | 55 | 337.901 | 3.553 | 0.000 | 341.454 |
| 2006 | no_significant_possibility | 49 | 269.933 | 3.763 | 0.000 | 273.696 |
| 2006 | onerous | 60 | 338.247 | 4.420 | 0.000 | 342.667 |
| 2006 | other | 64 | 341.841 | 5.019 | 0.000 | 346.859 |
| 2007 | no_significant_possibility | 68 | 295.604 | 4.148 | 0.000 | 299.751 |
| 2007 | onerous | 69 | 441.632 | 7.138 | 0.000 | 448.770 |
| 2007 | other | 54 | 273.178 | 4.120 | 0.000 | 277.298 |
| 2008 | no_significant_possibility | 89 | 423.741 | 6.310 | 0.000 | 430.050 |
| 2008 | onerous | 80 | 332.137 | 5.478 | 0.000 | 337.615 |
| 2008 | other | 80 | 401.707 | 7.321 | 0.000 | 409.028 |
| 2009 | no_significant_possibility | 101 | 475.418 | 9.722 | 0.000 | 485.140 |
| 2009 | onerous | 99 | 400.544 | 9.394 | 0.000 | 409.937 |
| 2009 | other | 87 | 379.638 | 6.447 | 0.000 | 386.085 |
| 2010 | no_significant_possibility | 88 | 314.034 | 5.406 | 0.000 | 319.440 |
| 2010 | onerous | 98 | 411.062 | 8.805 | 0.000 | 419.868 |
| 2010 | other | 118 | 440.995 | 8.255 | 0.000 | 449.249 |
| 2011 | no_significant_possibility | 127 | 491.522 | 11.345 | 0.000 | 502.867 |
| 2011 | onerous | 127 | 497.885 | 11.504 | 0.000 | 509.390 |
| 2011 | other | 115 | 439.782 | 10.277 | 0.000 | 450.059 |
| 2012 | no_significant_possibility | 124 | 369.287 | 8.961 | 0.000 | 378.247 |
| 2012 | onerous | 122 | 404.760 | 8.803 | 0.000 | 413.562 |
| 2012 | other | 144 | 478.143 | 9.621 | 0.000 | 487.764 |
| 2013 | no_significant_possibility | 135 | 415.823 | 9.602 | 0.000 | 425.425 |
| 2013 | onerous | 144 | 442.636 | 11.412 | 0.000 | 454.049 |
| 2013 | other | 135 | 418.434 | 10.133 | 0.000 | 428.567 |
| 2014 | no_significant_possibility | 175 | 458.668 | 12.541 | 0.000 | 471.209 |
| 2014 | onerous | 168 | 487.575 | 11.488 | 0.000 | 499.063 |
| 2014 | other | 167 | 434.415 | 11.174 | 0.000 | 445.589 |
| 2015 | no_significant_possibility | 177 | 430.738 | 14.670 | 0.000 | 445.408 |
| 2015 | onerous | 176 | 412.021 | 12.474 | 0.000 | 424.495 |
| 2015 | other | 176 | 404.242 | 12.588 | 0.000 | 416.830 |
| 2016 | no_significant_possibility | 173 | 358.693 | 10.783 | 0.000 | 369.476 |
| 2016 | onerous | 173 | 343.444 | 11.182 | 0.000 | 354.626 |
| 2016 | other | 217 | 421.569 | 14.339 | 0.000 | 435.908 |
| 2017 | no_significant_possibility | 214 | 368.467 | 15.924 | 0.000 | 384.392 |
| 2017 | onerous | 202 | 331.843 | 14.758 | 0.000 | 346.601 |
| 2017 | other | 220 | 363.995 | 15.474 | 0.000 | 379.469 |
| 2018 | no_significant_possibility | 187 | 259.960 | 12.327 | 0.000 | 272.287 |
| 2018 | onerous | 201 | 275.104 | 13.991 | 0.000 | 289.095 |
| 2018 | other | 204 | 295.386 | 14.613 | 0.000 | 309.999 |
| 2019 | no_significant_possibility | 220 | 249.014 | 16.238 | 0.000 | 265.252 |
| 2019 | onerous | 189 | 226.950 | 13.587 | 0.000 | 240.537 |
| 2019 | other | 201 | 241.733 | 14.264 | 0.000 | 255.997 |
| 2020 | no_significant_possibility | 195 | 170.560 | 14.225 | 0.000 | 184.786 |
| 2020 | onerous | 184 | 165.965 | 13.994 | 0.000 | 179.959 |
| 2020 | other | 183 | 153.929 | 13.611 | 0.000 | 167.540 |
| 2021 | no_significant_possibility | 215 | 135.637 | 15.521 | 0.000 | 151.159 |
| 2021 | onerous | 196 | 126.508 | 14.669 | 0.000 | 141.177 |
| 2021 | other | 221 | 141.503 | 16.347 | 0.000 | 157.850 |
| 2022 | no_significant_possibility | 184 | 76.451 | 13.654 | 0.000 | 90.105 |
| 2022 | onerous | 212 | 76.111 | 16.888 | 0.000 | 92.999 |
| 2022 | other | 199 | 85.554 | 14.926 | 0.000 | 100.480 |
| 2023 | no_significant_possibility | 180 | 34.996 | 13.209 | 0.000 | 48.205 |
| 2023 | onerous | 207 | 37.550 | 14.222 | 0.000 | 51.772 |
| 2023 | other | 184 | 35.388 | 14.103 | 0.000 | 49.491 |
| 2024 | no_significant_possibility | 208 | -10.864 | 16.652 | 0.000 | 5.788 |
| 2024 | onerous | 218 | -4.798 | 15.159 | 0.000 | 10.361 |
| 2024 | other | 192 | -6.231 | 14.062 | 0.000 | 7.831 |
| 2025 | no_significant_possibility | 223 | -45.567 | 15.395 | 30.172 | 0.000 |
| 2025 | onerous | 180 | -35.591 | 12.880 | 22.710 | 0.000 |
| 2025 | other | 217 | -36.327 | 14.360 | 21.967 | 0.000 |

</details>

### Step-0 stress capital

Positive entries are per-policy liability increases, floored at zero before
aggregation. Under the equity fall the lower claim-point asset share reduces
projected surrender payouts on this basis. Interest reductions raise the
discounted cost of the long-dated benefits for most policies. Mortality
increases accelerated death outgo, and the expense stresses increased cost.
Lapse increases and decreases each bind on different contracts. The module
rules and correlations produce positive diversification benefits.

| Stress or module | Capital, INR million |
|---|---:|
| mortality_level | 18.463 |
| mortality_catastrophe | 22.891 |
| lapse_up | 90.638 |
| lapse_down | 70.070 |
| expense_level | 8.071 |
| expense_inflation | 4.759 |
| equity | 0.001 |
| interest_up | 0.000 |
| interest_down | 1,523.838 |
| module_mortality | 31.124 |
| module_discontinuance | 160.214 |
| module_expense | 12.829 |
| module_equity | 0.001 |
| module_interest | 1,523.838 |

| Scope | Undiversified | Diversified | Diversification benefit |
|---|---:|---:|---:|
| full | 1,728.006 | 1,588.901 | 139.105 |
| nonhedgeable | 204.168 | 178.049 | 26.119 |
| nonfinancial | 204.167 | 178.049 | 26.119 |

Next: product documentation, final repository checks and private reconciliation.

## Task 7 — Documentation and verification

- Documented the projected VFA cashflow timing, risk adjustment, maturity-only
  coverage basis and grouping. Documented the capital modules, fixed reserving
  rate in the interest stress, and the CLI and Python two-stage workflow.
- Fixed the PVFP docstring and regenerated the public reference pages.
- The broad focused run found six outdated assertions for the replaced service
  proxy, the diagnostic catalogue, prepared fields and supported run types.
  After updating those checks to the new contracts, the targeted rerun passed
  21 tests, including the public CSM fund-return roll-forward.
- The run omits ordinary policy-month grid copies when the monthly policy CSV
  is disabled. Aggregate and seriatim values still come from the same projection
  requests.
- Compared 48 measurement and capital CSVs from the six other products against
  runs of the HEAD source on the same 24-policy books. All matched byte for byte.
- The final targeted capital and invariance selection passed 8 tests. It checks
  raw IEEE bits for the participating IFRS 17 grids in all six batch/thread
  combinations and also compares the live eight-path TVOG, VIF and MCEV with
  the oracle after loading per-policy capital.

| Public parity book comparison | Largest absolute difference |
|---|---:|
| Monthly IFRS 17, both coverage bases and absolute capital | 3.260e-9 |
| Base and nine stressed liabilities | 1.164e-10 |
| Stress increases, five modules and three scope requirements | 1.164e-10 |
| Diversification benefit | 7.276e-12 |
| Group CSM and loss | 4.657e-10 |
| Eight-path TVOG | 0 |
| Eight-path VIF and MCEV after TVOG | 2.910e-10 |

| Repository check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | Passed, 109 resolved and 92 checked |
| `uv run ruff check .` | Passed |
| `uv run ruff format --check .` | Passed, 394 files |
| `uv run mypy` | Passed, 183 source files |
| `uv run lint-imports` | Passed, 14 contracts kept |
| `uv run python scripts/generate_reference.py --check` | Passed |
| `uv run python scripts/check_clean_install.py` | Runtime-only wheel built, installed, checked and valued the TERM smoke book |
| `uv build` | Passed, 220 entries in each archive and no private or scratch paths |
| `git diff --check` | Passed |
| `uv run pytest` | Passed, 956 passed and 11 deselected in 25m 43s |
| `uv run pytest -m slow` | Passed, 9 passed and 958 deselected in 20m 52s |

Both suites ran sequentially with four Numba threads and a workspace-local
pytest base temp.

## Final private reconciliation

`uv run --with openpyxl python _private/reconcile_p4.py` passed on all 19
eligible workbook-basis policies. The first check found that the older input
snapshot omitted the P2b `nh_capital_flat` and `nh_capital_ratio` inputs.
A private copy supplies the P2b defaults for base preparation. The two-stage
checks then use the exported StressCapital amounts and an independently
populated oracle feed. The original reconciliation inputs are read-only.

The group check uses the oracle's live cohort and profitability labels in the
private policy copy. The eight-path valuation uses cached workbook fund-return
paths with the workbook's zero expense-inflation addition. It compares TVOG
and both values after the AVK TVOG deduction. Every comparison used the
existing project tolerances. Relative maxima exclude zero oracle values.

| Column group | Largest absolute difference | Largest relative difference |
|---|---:|---:|
| Base and nine stressed liabilities | 1.164e-10 | 8.813e-16 |
| Stress increases | 0 | 0 |
| Five capital modules | 1.819e-12 | 2.040e-16 |
| Three scopes and diversification | 1.455e-11 | 1.550e-15 |
| Group CSM and loss | 0 | 0 |
| IFRS 17 cashflows and coverage, either feed | 1.863e-9 | 2.211e-12 |
| RA requirement, charge, balance, release and unwind, exported feed | 3.638e-11 | 1.636e-14 |
| RA requirement, charge, balance, release and unwind, oracle feed | 3.638e-11 | 1.235e-14 |
| Recognition margin and presentation, either feed | 4.657e-10 | 1.288e-14 |
| CRNHR and pre-TVOG embedded values, either feed | 2.910e-11 | 8.264e-15 |
| Eight-path TVOG, VIF and MCEV after TVOG | 4.424e-9 | 3.178e-13 |

All P4 work remains uncommitted on `par/p4-ifrs17-stress`. The eight new
reporting tables and the expanded valuation seriatim reference await
orchestrator review.

## Orchestrator review edits

- In-force contracts are measured as if first recognised at the valuation date, as
  in the workbook, so long-standing contracts carry a loss component close to their
  FCF plus RA (about INR 22 billion on the seed-209 demo, against a CSM of about
  INR 75 million on the 2025 issues). No transition balance is modelled. The IFRS17
  run now adds a transition-simplification note for products with projected
  measurement sources (as it already did for UNIT_LINKED), the product page says so,
  and IFRS 17 transition balances are listed under "Not modelled". Numbers unchanged.
- The Stress_Set shape error names the new optional `Scopes` key.
