# UNIT_LINKED P5 implementation log

Branch `ul/p5-ifrs17`. The orchestrator owns Git operations.

## Task 1 — Run-layer seams

- Files `products/registry.py`, `model/{regimes,measures/ifrs17}.py`,
  `runs/{cases,check,ifrs17,ifrs17_settings,ifrs17_rollforward,ifrs17_rollforward_settings,stress_capital}.py`
  under `src/avk`, and `tests/runs/test_measurement_seams.py`.
- `uv run --no-sync pytest -q tests/runs/test_measurement_seams.py` passed 7 tests
  including the frozen GMM comparison. The first run failed on the missing VFA regime.
- GMM continues to use its cohort curves and original PV expressions. VFA broadcasts
  the current curve. Capital source substitutions are resolved at the factory.
- Existing demo and Parquet regression `uv run --no-sync pytest -q tests/regression/test_demo_suite.py tests/regression/test_parquet.py`
  is running. Next: test the equity shock through the unit engine.

## Task 4 — VFA settings and groups

- Files `src/avk/products/unit_linked/{factory,preparation}.py`,
  `src/avk/runs/{ifrs17,ifrs17_settings}.py`, and
  `tests/unit_linked/test_ifrs17_settings.py`.
- `uv run --no-sync pytest -q tests/unit_linked/test_ifrs17_settings.py`
  passed 5 as part of the no-JIT combined run. The red test required cohort curves
  for the new product. Converting the prepared UL start field through the shared
  date parser was also necessary for grouping CSV rows.
- VFA requires certainty-equivalent MC and reference_forward, excludes market
  shocks from cost-of-capital RA, and groups on Portfolio, Issue Cohort and the
  mapped profitability class. The run records the in-force transition simplification.
- Next: reconcile the VFA adapter with P2b's valuation liability (Task 5).

## Task 5 — Blocked by existing addition timing

- Files `src/avk/products/unit_linked/{factory,ifrs17}.py`, `src/avk/runs/{check,ifrs17}.py`,
  `src/avk/demo/unit_linked.py`, the demo product parameters, formula contracts in
  `pyproject.toml`, and `tests/unit_linked/test_ifrs17_vfa.py`.
- The adapter expresses external cashflows with their planned timing, including
  highest-NAV maturity payouts from merged P6a. The coverage override belongs on
  `IfrsUnitLinked`, the class derived from both owners.
- `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q tests/unit_linked/test_ifrs17_settings.py "tests/unit_linked/test_ifrs17_vfa.py::test_vfa_identity[20]"`
  returned 5 passed and 1 failed (49.41 s). The unchanged parity check found 1,302
  policy-month differences in BEL. For seed 209 the largest gap was INR 769.8075126
  (UL0000014, step 25). Thirteen of 20 policies had an addition timing difference.
- An independent diagnostic identified the difference as the PV of the month's
  market-consistent interest on each addition. The unit roll grows additions for the
  full month. The general fund's start-timed cashflow excludes additions and its
  general fund BEL treats their outgo as end-timed. Subtracting the predicted timing
  difference left a maximum residual of INR 1.13e-8. Both required sides of the
  identity are independently specified. Correcting the general fund timing changes
  the approved valuation numbers, and adjusting external IFRS cashflows would
  change their classification. The strict identity test remains in place.
- Tasks 6 and 7 and IFRS parts of Tasks 8 and 9 depend on a reconciled measurement.
  They are stopped pending resolution of the timing basis. Continue StressCapital.

## Task 2 — Equity shock

- Files `scripts/generate_ul_fund_slots.py`, generated `fund_slots.py`, `dpf.py`,
  `src/avk/runs/cases.py`, and `tests/unit_linked/test_equity_shock.py`.
- `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q tests/unit_linked/test_equity_shock.py`
  passed all 11 tests in the joint oracle run. The parser's original four invalid
  inputs failed red. The generator currency check passed.
- At step 1 the marked-down active and paid-up balances precede premiums. The
  shock also travels with tagged top-up balances and NAV. Annual rebalancing
  redistributes the stressed total. A direct DPF return shock raises the cost
  of its credit floor. The zero-shock kernel columns compare by raw float bits.
- Next: confirm the non-unit revaluation against the capital output.

## Task 3 — StressCapital

- Files `src/avk/products/unit_linked/{stress_sources,formulas,factory,preparation}.py`,
  `src/avk/presets/solvency_ii_unit_linked{,_ifrs}.yaml`, preset README,
  import/type contracts in `pyproject.toml` and `tests/unit_linked/test_stress_capital.py`.
- The base sourcing tests passed in the no-JIT run with the capital oracle
  (3 passed, 1 deselected in 248.72 s). The original small-book check rejected
  StressCapital. The 1,000-policy capital run and physical-batch comparison
  are still under verification.
- Life and financial stresses revalue the market-consistent non-unit BEL per
  eligible policy. The operational charge uses the total liability. Mass lapse
  and analytic catastrophe use the non-unit strain. No lapse case changes the
  partial-withdrawal rates. Interest leaves the carried valuation-date unit
  balances intact and changes their projected growth thereafter.
- Next: capture the approved 10k capital results after the full capital check.

## Task 8 — Demo capital configuration

- Files `src/avk/demo/unit_linked_book.py`, `src/avk/testing/demo.py`,
  `tests/unit_linked/test_skeleton_run.py`. The existing 10k UL regression
  parametrization picks up the new capital mode.
- `uv run --no-sync pytest -q tests/unit_linked/test_skeleton_run.py -k "declares_capital or sensitivities_rejected"`
  passed 2 tests (11.02 s). The red test failed because capital.json was absent.
- Only capital is enabled for capture until the IFRS timing decision. The new
  `--modes capital` capture selection leaves the approved valuation files alone.

## Task 9 — Scalar oracle

- Files `tests/unit_linked/{oracle,test_oracle_capital,test_oracle_ifrs17}.py`
  and `src/avk/runs/stress_capital.py` (binary UTF-8 diagnostics stream on Windows).
- `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q tests/unit_linked/test_oracle_capital.py tests/unit_linked/test_stress_capital.py -k "not stress_capital_run"`
  passed 3 tests (including all nine capital-risk grids for six mixed policies
  through the repository parity comparator). The red test found the missing
  scalar implementation and then the Windows diagnostics encoding error.
- The in-force IFRS oracle separately values the external cashflows and coverage
  units. The recognition and CSM reconciliation is pending the Task 5 decision.

### Task 5 follow-up — Valuation-month maturity

The 1,000-policy no-JIT identity also failed. Three contracts had already reached
their policy term at valuation. The contractual payouts are projected at step 1
from the carried unit balances with no month's growth. IFRS discounts that payment
for a month while the held unit reserve at step 0 is the full balance. The largest
gap of INR 46,218.012417 (UL0000169) equals the discount on its INR 14,893,867.170014
unit balance. The same calculation explains all three maturity rows exactly within
floating-point precision. This is independent of the anniversary-addition issue.

### Task 9 follow-up — In-force measurement oracle

`NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q tests/unit_linked/test_oracle_ifrs17.py`
passed 1 test (16.18 s). Six policies reconcile on every streamed month for
the external cashflows, their PVs, ratio RA, underlying items, entity share,
variable fee and PV of coverage units. The tests leave the separate valuation
identity strict. The in-force oracle reproduces the IFRS cashflow rules.

## Task 10 — Documentation and check execution

- Files `docs/products/unit-linked.md`, `docs/how-tos.md`, and `CHANGELOG.md`.
- Ruff check and format, mypy (148 source files), lint-imports (14 contracts),
  reference and fund-slot currency checks, the isolated wheel install, and both
  distribution builds passed.
- Full default and slow pytest were started. The slow TERM roll-forward hit a
  247 MiB allocation failure. The default guard subprocesses also hit their
  existing 10-second limits during concurrent runs. Results and any recovered
  checks are recorded below.
- P6b: add settlement and funded-state payouts to external IFRS claims.
  Cover the funded-premium transfer and P3 residual additions explicitly in
  the reconciliation tests. Pension variants have zero factor capital on sum
  at risk under the revised valuation methodology.

### Task 1 follow-up — Legacy byte replay

Compared all 85 legacy 10k reporting tables. The fresh data matched the saved
float bits in 82 tables. Three capital aggregates had floating-point differences
against the older reference files in the installed toolchain. A read-only archive
of HEAD regenerated those three products' capital runs. Every file in each
capital run, including the seriatim output and case impacts, matched the P5
output byte for byte. These differences also occur before P5. Saved files retain
their checked-in bytes.

## End-of-turn verification

| Check | Result |
| --- | --- |
| Ruff check and format | Passed, 275 files formatted |
| mypy | Passed, 148 source files |
| Import Linter | Passed, 14 contracts |
| Generated reference and fund-slot checks | Passed |
| Clean wheel install and TERM smoke run | Passed |
| sdist and wheel build | Passed, including the final build |
| Focused no-JIT suite | 32 passed in 92.67 s. Seams, equity, IFRS settings, both new oracles and legacy demo guards |
| Existing no-JIT valuation oracle | 3 passed in 9.60 s |
| Combined VFA/equity no-JIT run | 13 passed, 3 failed. Both strict BEL identity failures reproduced. The original 1,000-policy output test also entered the pending recognition path. Its fixture now selects in-force contracts for the stand-alone output verification |
| Full default and slow pytest | Started and exited without completed summaries. Slow TERM roll-forward recorded a 247 MiB allocation failure. The legacy 10-second subprocess guard failures passed in the focused retry |

The 1,000-policy native capital run did not reach a result. Retried the native
compilation with isolated caches and reduced optimization. The last attempt ran
for over 20 minutes and observed over 12 GiB of private memory during compilation.
The native test, including the batch and thread comparison, could not be verified.
The 10k capture was conditional on that test. No new tables or manifest entries
were added, and every checked-in saved file is byte-identical to HEAD. Capital
compile/run timings at 10k and native IFRS compile timing are unavailable.

The stress configuration and capture command are implemented in the worktree.
The IFRS settings, in-force cashflow adapter and generic seams are implemented.
Recognition, roll-forward and their public demo captures are stopped at the two
timing differences recorded above. The strict identity checks remain enabled.
No commits or Git staging changes were made.

## Post-merge resumption (2026-11-29)

### Task 3 follow-up — Native StressCapital

- The merged compiler split allowed a cold native UNIT_LINKED compile in
  107.119 s (kernel `05ff7e6fec4be26c5`). Default optimization was used.
- `uv run --no-sync pytest -q tests/unit_linked/test_stress_capital.py` passed
  3 tests in 129.20 s. The 1,000-policy stress run took 12.42 s at one thread
  with configured batch size 8,192.
  The same book took 12.69 s at four threads with batch size 253. Each emitted
  table matched the initial run byte for byte.
- `uv run --no-sync python -m avk.testing.demo tests/saved/demo .tmp/p5-capture-capital --counts 10000 --products UNIT_LINKED --modes capital`
  captured the two reporting tables in 123.05 s run wall time with the warm
  kernel. Only the capital directory and its manifest entries were written.
- Next: complete issue recognition and the roll-forward before capturing
  the two IFRS modes.

### Tasks 6 and 9 — Recognition and scalar reconciliation

- Files `products/{registry,unit_linked/{factory,preparation,validation}}.py`,
  `runs/{check,ifrs17}.py` and `tests/unit_linked/test_ifrs17_recognition.py`.
- `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q tests/unit_linked/test_ifrs17_recognition.py`
  passed all 3 tests in 5.44 s. The red run rejected both required snapshots
  because the policy valuation date and status date came from closing.
  The focused native run also passed all three recognition tests. The oracle
  independently values nil-fund issue cashflows, BEL, RA, CSM, loss and interest.
- Cold native `IfrsUnitLinked` compile took 108.097 s (kernel `277463c4b0006c6d`).
- Ruling: project the issue-month rows only, preserving their IDs and order.
  Rewinding other rows in a closing book can require unknown prior fund balances
  or allocations, particularly for DPF records. In a portfolio cost-of-capital
  RA recognition snapshot, only that month's new UNIT_LINKED cohort contributes
  its exposures. Reconstruct the issue state from the supplied selectable
  fund elections. Fail explicitly if a new-business row is reported wholly in
  the DPF. The internal snapshot validator permits only next-month starts and
  matching fund-entry dates. The snapshot flag lives in the internal check
  report, with snapshot-specific factory validation. Duration follows from the
  validated dates. Ordinary input validation stays strict.
- Next: apply the VFA future-service movements and capture the IFRS modes.

### Task 7 — Roll-forward

- Files `runs/{ifrs17,ifrs17_rollforward,ifrs17_rollforward_settings,overrides}.py`,
  `demo/unit_linked_book.py` and `tests/unit_linked/test_ifrs17_rollforward.py`.
- `uv run --no-sync pytest -q tests/unit_linked/test_ifrs17_recognition.py tests/unit_linked/test_ifrs17_rollforward.py tests/unit_linked/test_oracle_ifrs17.py tests/unit_linked/test_ifrs17_vfa.py`
  passed 13 tests in 28.65 s. The red roll-forward initially lacked a demo
  configuration. With the configuration in place, the native investment test
  showed an INR 59,911.66 decrease in CSM with funds at 110% of expectation.
  With the VFA movement based on fulfilment cashflows net of underlying items,
  CSM increased by INR 2,123.51 and reconciled to the scalar calculation.
- Opening sources require both policy and fund tables. The six-month 200-policy
  bridge reconciles CSM, loss, interest and the two release fractions.
- The invented IFRS book retains fund elections for 2025 issues and uses
  independently generated opening histories and illustrative carry-in balances.
  The valuation and capital configs use the original book.
- The in-force IFRS oracle now forces a nonzero RIY credit and checks the
  external cashflows against the scalar projection, with the credit internal.
- Next: capture the 10,000-policy measurement and roll-forward and run the
  complete repository checks.

### Task 8 — Saved reporting tables

- Captured only the three approved 10,000-policy UNIT_LINKED modes with
  `uv run --no-sync python -m avk.testing.demo` and the `--products UNIT_LINKED`,
  `--counts 10000` and `--modes` selectors. The 10k regression consumes each
  mode from `PRODUCT_MODES`.
- Verified all 171 pre-existing saved files by Git blob hash,
  including the merged UNIT_LINKED valuation. Each existing manifest entry
  equals HEAD. Added 13 entries.
- Warm-kernel run wall times on the local Windows host
  - Valuation 12.65 s (default regression replay)
  - StressCapital 123.05 s
  - Measurement 25.01 s
  - Roll-forward 63.27 s

| New table (relative to the 10k UNIT_LINKED directory) | Rows | Columns |
| --- | ---: | ---: |
| `capital/UNIT_LINKED_StressCapital_aggregate_output.parquet` | 372 | 16 |
| `capital/cases_impact.parquet` | 2 | 17 |
| `measurement/UNIT_LINKED_Base_aggregate_output.parquet` | 372 | 29 |
| `measurement/UNIT_LINKED_IFRS17_group_output.parquet` | 240 | 42 |
| `measurement/cases_impact.parquet` | 1 | 26 |
| `rollforward/IFRS17_rollforward.parquet` | 240 | 42 |
| `rollforward/Opening/UNIT_LINKED_Base_aggregate_output.parquet` | 372 | 29 |
| `rollforward/Opening/UNIT_LINKED_IFRS17_group_output.parquet` | 240 | 50 |
| `rollforward/Prior assumptions/UNIT_LINKED_Base_aggregate_output.parquet` | 372 | 29 |
| `rollforward/Prior assumptions/UNIT_LINKED_IFRS17_group_output.parquet` | 240 | 46 |
| `rollforward/UNIT_LINKED_Base_aggregate_output.parquet` | 372 | 29 |
| `rollforward/UNIT_LINKED_IFRS17_group_output.parquet` | 240 | 46 |
| `rollforward/cases_impact.parquet` | 3 | 26 |

Capital by risk in INR.

| Measure | Step 0 | Step 1 |
| --- | ---: | ---: |
| capital_mortality | 7,748,387.50 | 7,662,150.65 |
| capital_lapse up | 161,703,516.66 | 160,501,769.38 |
| capital_lapse down | 4,498,232.89 | 4,517,784.60 |
| capital_mass lapse | 520,451,297.96 | 512,197,159.68 |
| capital_expense | 34,192,666.96 | 33,967,798.21 |
| capital_life catastrophe | 15,027,587.92 | 13,695,564.79 |
| capital_equity | 379,276,939.44 | 316,027,111.16 |
| capital_interest | 21,006,585.32 | 20,665,433.63 |
| capital_lapse | 522,886,457.97 | 514,667,757.62 |
| combined_capital | 751,953,063.63 | 700,351,292.85 |
| total_capital | 751,953,063.63 | 700,351,292.85 |

Valuation-date amounts by group, in INR. Measurement reports recognition
balances and the bridge adds closing balances. A dash denotes a group
absent from that output.

| Portfolio | Cohort | Profitability | BEL | RA | Entity share | Recognition CSM | Recognition loss | Closing CSM | Closing loss |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| UL_GUARANTEED | 2006 | no_significant_possibility | 42,724,396.11 | 15,302.71 | 1,837,141.93 | 0.00 | 0.00 | 3,021,028.32 | 0.00 |
| UL_GUARANTEED | 2006 | onerous | 24,526,659.38 | 19,177.81 | 1,726,519.07 | 0.00 | 0.00 | 0.00 | 6,085,565.92 |
| UL_GUARANTEED | 2006 | other | 77,543,506.44 | 39,877.13 | 4,785,691.51 | 0.00 | 0.00 | 5,790,049.67 | 0.00 |
| UL_GUARANTEED | 2007 | no_significant_possibility | 59,922,331.85 | 35,166.50 | 4,474,258.71 | 0.00 | 0.00 | 4,569,600.58 | 0.00 |
| UL_GUARANTEED | 2007 | onerous | 33,102,312.99 | 28,210.68 | 3,963,440.71 | 0.00 | 0.00 | 0.00 | 8,777,661.89 |
| UL_GUARANTEED | 2007 | other | 164,461,341.48 | 119,442.20 | 14,785,043.90 | 0.00 | 0.00 | 13,110,351.48 | 0.00 |
| UL_GUARANTEED | 2008 | no_significant_possibility | 83,828,573.25 | 66,833.98 | 8,815,556.54 | 0.00 | 0.00 | 6,835,902.51 | 0.00 |
| UL_GUARANTEED | 2008 | onerous | 43,215,583.16 | 31,110.95 | 3,773,231.43 | 0.00 | 0.00 | 0.00 | 10,581,145.72 |
| UL_GUARANTEED | 2008 | other | 154,380,489.11 | 114,914.97 | 14,526,924.48 | 0.00 | 0.00 | 12,333,172.58 | 0.00 |
| UL_GUARANTEED | 2009 | no_significant_possibility | 90,851,534.52 | 82,728.99 | 10,155,463.79 | 0.00 | 0.00 | 7,515,508.32 | 0.00 |
| UL_GUARANTEED | 2009 | onerous | 29,207,574.49 | 25,814.50 | 3,219,422.94 | 0.00 | 0.00 | 0.00 | 7,150,136.34 |
| UL_GUARANTEED | 2009 | other | 164,788,236.67 | 126,176.50 | 15,780,972.82 | 0.00 | 0.00 | 13,238,397.18 | 0.00 |
| UL_GUARANTEED | 2010 | no_significant_possibility | 103,293,687.04 | 47,333.29 | 5,599,686.79 | 0.00 | 0.00 | 7,506,008.62 | 0.00 |
| UL_GUARANTEED | 2010 | onerous | 26,677,789.98 | 33,745.40 | 3,986,368.82 | 0.00 | 0.00 | 0.00 | 6,980,257.76 |
| UL_GUARANTEED | 2010 | other | 168,492,637.26 | 137,239.63 | 17,134,542.87 | 0.00 | 0.00 | 13,647,436.40 | 0.00 |
| UL_GUARANTEED | 2011 | no_significant_possibility | 77,631,687.88 | 50,589.64 | 6,252,097.15 | 0.00 | 0.00 | 5,972,516.70 | 0.00 |
| UL_GUARANTEED | 2011 | onerous | 25,941,305.68 | 32,855.45 | 3,881,731.13 | 0.00 | 0.00 | 0.00 | 6,905,756.17 |
| UL_GUARANTEED | 2011 | other | 144,079,497.76 | 91,648.48 | 11,540,598.07 | 0.00 | 0.00 | 11,155,613.46 | 0.00 |
| UL_GUARANTEED | 2012 | no_significant_possibility | 74,213,880.18 | 88,757.12 | 10,782,224.42 | 0.00 | 0.00 | 6,398,912.12 | 0.00 |
| UL_GUARANTEED | 2012 | onerous | 21,844,460.64 | 13,779.00 | 1,367,297.76 | 0.00 | 0.00 | 0.00 | 5,257,891.94 |
| UL_GUARANTEED | 2012 | other | 169,320,545.11 | 164,400.14 | 20,875,861.56 | 0.00 | 0.00 | 14,156,383.15 | 0.00 |
| UL_GUARANTEED | 2013 | no_significant_possibility | 51,625,554.80 | 61,333.24 | 6,902,428.19 | 0.00 | 0.00 | 4,377,764.97 | 0.00 |
| UL_GUARANTEED | 2013 | onerous | 31,015,759.12 | 35,593.31 | 4,250,832.43 | 0.00 | 0.00 | 0.00 | 7,947,489.43 |
| UL_GUARANTEED | 2013 | other | 133,236,534.70 | 118,983.81 | 13,674,575.28 | 0.00 | 0.00 | 10,806,965.53 | 0.00 |
| UL_GUARANTEED | 2014 | no_significant_possibility | 88,108,054.68 | 77,716.31 | 9,430,211.59 | 0.00 | 0.00 | 7,091,841.26 | 0.00 |
| UL_GUARANTEED | 2014 | onerous | 19,933,005.12 | 15,416.20 | 1,820,123.32 | 0.00 | 0.00 | 0.00 | 5,092,447.76 |
| UL_GUARANTEED | 2014 | other | 153,916,505.12 | 167,919.49 | 20,072,718.60 | 0.00 | 0.00 | 12,991,519.53 | 0.00 |
| UL_GUARANTEED | 2015 | no_significant_possibility | 67,088,328.53 | 82,376.45 | 10,833,137.20 | 0.00 | 0.00 | 5,848,594.48 | 0.00 |
| UL_GUARANTEED | 2015 | onerous | 18,597,214.62 | 21,984.38 | 2,631,584.89 | 0.00 | 0.00 | 0.00 | 4,703,489.98 |
| UL_GUARANTEED | 2015 | other | 127,776,979.06 | 164,300.89 | 18,391,168.42 | 0.00 | 0.00 | 10,972,405.67 | 0.00 |
| UL_GUARANTEED | 2016 | no_significant_possibility | 42,927,489.15 | 72,342.57 | 8,381,224.11 | 0.00 | 0.00 | 3,926,969.82 | 0.00 |
| UL_GUARANTEED | 2016 | onerous | 28,919,082.75 | 24,181.19 | 2,703,138.65 | 0.00 | 0.00 | 0.00 | 6,939,399.18 |
| UL_GUARANTEED | 2016 | other | 147,892,449.34 | 225,665.28 | 26,744,171.72 | 0.00 | 0.00 | 13,425,899.05 | 0.00 |
| UL_GUARANTEED | 2017 | no_significant_possibility | 29,911,879.96 | 45,907.95 | 4,768,777.58 | 0.00 | 0.00 | 2,627,148.26 | 0.00 |
| UL_GUARANTEED | 2017 | onerous | 19,551,686.38 | 33,603.06 | 4,207,252.03 | 0.00 | 0.00 | 0.00 | 5,146,967.28 |
| UL_GUARANTEED | 2017 | other | 128,881,869.73 | 217,135.91 | 25,010,144.29 | 0.00 | 0.00 | 11,774,436.00 | 0.00 |
| UL_GUARANTEED | 2018 | no_significant_possibility | 63,362,547.02 | 112,010.08 | 12,891,763.47 | 0.00 | 0.00 | 5,869,818.24 | 0.00 |
| UL_GUARANTEED | 2018 | onerous | 22,217,182.97 | 30,801.17 | 3,532,915.25 | 0.00 | 0.00 | 0.00 | 5,621,585.66 |
| UL_GUARANTEED | 2018 | other | 138,938,337.04 | 224,456.09 | 25,913,623.44 | 0.00 | 0.00 | 12,607,086.46 | 0.00 |
| UL_GUARANTEED | 2019 | no_significant_possibility | 45,744,861.50 | 84,302.10 | 9,397,473.71 | 0.00 | 0.00 | 4,249,578.21 | 0.00 |
| UL_GUARANTEED | 2019 | onerous | 14,674,350.31 | 24,916.82 | 2,622,915.19 | 0.00 | 0.00 | 0.00 | 3,693,421.04 |
| UL_GUARANTEED | 2019 | other | 77,467,478.36 | 151,647.17 | 16,765,969.54 | 0.00 | 0.00 | 7,190,392.76 | 0.00 |
| UL_GUARANTEED | 2020 | no_significant_possibility | 26,987,011.38 | 61,869.88 | 6,914,947.20 | 0.00 | 0.00 | 2,619,874.22 | 0.00 |
| UL_GUARANTEED | 2020 | onerous | 10,281,935.12 | 21,432.77 | 2,686,938.59 | 0.00 | 0.00 | 0.00 | 2,659,602.50 |
| UL_GUARANTEED | 2020 | other | 65,428,915.41 | 174,015.74 | 19,649,456.14 | 0.00 | 0.00 | 6,762,232.69 | 0.00 |
| UL_GUARANTEED | 2021 | no_significant_possibility | 18,338,819.48 | 47,442.70 | 4,929,521.91 | 0.00 | 0.00 | 1,823,130.60 | 0.00 |
| UL_GUARANTEED | 2021 | onerous | 15,864,279.03 | 47,773.33 | 5,472,043.31 | 0.00 | 0.00 | 0.00 | 4,324,596.80 |
| UL_GUARANTEED | 2021 | other | 56,961,074.81 | 177,796.28 | 19,459,236.57 | 0.00 | 0.00 | 6,080,776.79 | 0.00 |
| UL_GUARANTEED | 2022 | no_significant_possibility | 16,621,844.69 | 68,291.24 | 6,984,422.83 | 0.00 | 0.00 | 1,689,101.39 | 0.00 |
| UL_GUARANTEED | 2022 | onerous | 3,090,119.82 | 17,410.27 | 1,814,097.21 | 0.00 | 0.00 | 0.00 | 940,329.69 |
| UL_GUARANTEED | 2022 | other | 33,409,651.10 | 137,903.33 | 14,169,431.54 | 0.00 | 0.00 | 3,373,237.64 | 0.00 |
| UL_GUARANTEED | 2023 | no_significant_possibility | 10,207,917.70 | 71,049.26 | 7,845,479.38 | 0.00 | 0.00 | 1,310,336.78 | 0.00 |
| UL_GUARANTEED | 2023 | onerous | 5,352,090.39 | 28,067.96 | 3,021,990.02 | 0.00 | 0.00 | 0.00 | 1,484,105.05 |
| UL_GUARANTEED | 2023 | other | 18,639,503.38 | 144,646.51 | 15,922,661.02 | 0.00 | 0.00 | 2,502,002.22 | 0.00 |
| UL_GUARANTEED | 2024 | no_significant_possibility | 4,074,941.62 | 73,971.64 | 7,267,521.12 | 0.00 | 0.00 | 789,183.10 | 0.00 |
| UL_GUARANTEED | 2024 | onerous | 977,690.25 | 7,534.51 | 650,885.04 | 0.00 | 0.00 | 0.00 | 220,621.22 |
| UL_GUARANTEED | 2024 | other | 8,307,293.34 | 149,566.69 | 15,227,980.10 | 0.00 | 0.00 | 1,562,002.38 | 0.00 |
| UL_GUARANTEED | 2025 | no_significant_possibility | -1,120,536.57 | 67,085.50 | 6,834,417.07 | 2,335,878.42 | 0.00 | 2,575,992.13 | 0.00 |
| UL_GUARANTEED | 2025 | onerous | -40,579.99 | 18,648.73 | 1,931,422.66 | 0.00 | 0.00 | 0.00 | 167,489.07 |
| UL_GUARANTEED | 2025 | other | -3,236,268.21 | 146,899.84 | 14,200,215.77 | 5,492,440.02 | 0.00 | 5,898,202.77 | 0.00 |
| UL_LIMITED | 2006 | no_significant_possibility | 36,241,167.15 | 18,860.30 | 1,639,176.24 | 0.00 | 0.00 | 2,575,174.18 | 0.00 |
| UL_LIMITED | 2006 | onerous | 850,285.63 | 126.82 | 11,915.90 | 0.00 | 0.00 | 0.00 | 181,653.02 |
| UL_LIMITED | 2006 | other | 49,962,632.23 | 33,613.81 | 2,847,287.60 | 0.00 | 0.00 | 3,708,556.56 | 0.00 |
| UL_LIMITED | 2007 | no_significant_possibility | 31,279,908.60 | 34,714.92 | 2,739,195.61 | 0.00 | 0.00 | 2,410,777.46 | 0.00 |
| UL_LIMITED | 2007 | onerous | 19,577,152.80 | 17,301.15 | 1,299,311.33 | 0.00 | 0.00 | 0.00 | 4,632,404.01 |
| UL_LIMITED | 2007 | other | 66,384,744.21 | 44,987.97 | 4,074,838.79 | 0.00 | 0.00 | 4,917,392.53 | 0.00 |
| UL_LIMITED | 2008 | no_significant_possibility | 24,642,268.29 | 24,967.44 | 2,077,165.27 | 0.00 | 0.00 | 1,917,717.53 | 0.00 |
| UL_LIMITED | 2008 | onerous | 20,299,490.07 | 8,674.16 | 757,877.03 | 0.00 | 0.00 | 0.00 | 4,912,963.46 |
| UL_LIMITED | 2008 | other | 75,256,864.53 | 50,315.63 | 3,932,329.76 | 0.00 | 0.00 | 5,312,798.80 | 0.00 |
| UL_LIMITED | 2009 | no_significant_possibility | 38,372,517.32 | 19,769.99 | 1,785,709.55 | 0.00 | 0.00 | 2,671,992.00 | 0.00 |
| UL_LIMITED | 2009 | onerous | 2,098,543.41 | 846.98 | 56,740.25 | 0.00 | 0.00 | 0.00 | 491,616.85 |
| UL_LIMITED | 2009 | other | 109,087,395.60 | 75,597.84 | 5,640,668.36 | 0.00 | 0.00 | 7,985,523.71 | 0.00 |
| UL_LIMITED | 2010 | no_significant_possibility | 40,608,254.81 | 28,295.68 | 2,444,032.25 | 0.00 | 0.00 | 2,984,667.00 | 0.00 |
| UL_LIMITED | 2010 | onerous | 14,527,852.65 | 12,512.28 | 1,177,845.23 | 0.00 | 0.00 | 0.00 | 3,645,588.73 |
| UL_LIMITED | 2010 | other | 107,346,095.25 | 81,483.50 | 6,964,818.37 | 0.00 | 0.00 | 8,087,879.93 | 0.00 |
| UL_LIMITED | 2011 | no_significant_possibility | 24,048,403.24 | 26,950.58 | 1,894,098.96 | 0.00 | 0.00 | 1,848,951.56 | 0.00 |
| UL_LIMITED | 2011 | onerous | 7,574,606.77 | 5,839.50 | 384,294.34 | 0.00 | 0.00 | 0.00 | 1,841,034.37 |
| UL_LIMITED | 2011 | other | 60,218,362.43 | 47,191.40 | 3,891,228.34 | 0.00 | 0.00 | 4,500,681.35 | 0.00 |
| UL_LIMITED | 2012 | no_significant_possibility | 13,428,507.45 | 18,788.68 | 1,548,424.28 | 0.00 | 0.00 | 1,108,307.83 | 0.00 |
| UL_LIMITED | 2012 | onerous | 8,243,290.52 | 7,367.50 | 631,099.61 | 0.00 | 0.00 | 0.00 | 2,048,664.07 |
| UL_LIMITED | 2012 | other | 136,464,957.47 | 116,156.92 | 9,573,239.44 | 0.00 | 0.00 | 10,401,557.86 | 0.00 |
| UL_LIMITED | 2013 | no_significant_possibility | 41,025,562.86 | 39,670.65 | 3,043,163.20 | 0.00 | 0.00 | 3,126,068.59 | 0.00 |
| UL_LIMITED | 2013 | onerous | 13,942,791.93 | 16,316.40 | 1,172,054.38 | 0.00 | 0.00 | 0.00 | 3,525,091.45 |
| UL_LIMITED | 2013 | other | 101,991,450.16 | 102,963.33 | 8,423,498.50 | 0.00 | 0.00 | 7,948,554.19 | 0.00 |
| UL_LIMITED | 2014 | no_significant_possibility | 42,255,564.81 | 54,181.53 | 4,254,994.19 | 0.00 | 0.00 | 3,420,218.88 | 0.00 |
| UL_LIMITED | 2014 | onerous | 15,559,563.38 | 17,247.71 | 1,303,054.68 | 0.00 | 0.00 | 0.00 | 3,877,380.92 |
| UL_LIMITED | 2014 | other | 88,746,343.96 | 96,416.87 | 7,586,777.29 | 0.00 | 0.00 | 6,941,969.10 | 0.00 |
| UL_LIMITED | 2015 | no_significant_possibility | 30,082,475.24 | 38,044.46 | 2,949,281.90 | 0.00 | 0.00 | 2,385,305.29 | 0.00 |
| UL_LIMITED | 2015 | onerous | 3,789,473.37 | 5,873.19 | 456,501.74 | 0.00 | 0.00 | 0.00 | 962,174.70 |
| UL_LIMITED | 2015 | other | 103,453,345.85 | 103,103.19 | 8,478,497.89 | 0.00 | 0.00 | 8,027,716.01 | 0.00 |
| UL_LIMITED | 2016 | no_significant_possibility | 57,809,395.91 | 42,435.15 | 3,077,308.44 | 0.00 | 0.00 | 3,984,904.74 | 0.00 |
| UL_LIMITED | 2016 | onerous | 18,248,927.25 | 18,131.66 | 1,303,820.46 | 0.00 | 0.00 | 0.00 | 4,075,664.48 |
| UL_LIMITED | 2016 | other | 82,052,880.02 | 90,436.02 | 6,988,277.11 | 0.00 | 0.00 | 6,232,912.52 | 0.00 |
| UL_LIMITED | 2017 | no_significant_possibility | 30,463,957.94 | 32,512.76 | 2,565,271.43 | 0.00 | 0.00 | 2,309,115.52 | 0.00 |
| UL_LIMITED | 2017 | onerous | 14,955,094.38 | 20,589.06 | 1,675,372.83 | 0.00 | 0.00 | 0.00 | 3,648,262.62 |
| UL_LIMITED | 2017 | other | 76,520,879.61 | 106,289.30 | 8,266,925.84 | 0.00 | 0.00 | 6,267,121.42 | 0.00 |
| UL_LIMITED | 2018 | no_significant_possibility | 49,078,562.38 | 52,681.45 | 4,060,445.25 | 0.00 | 0.00 | 3,718,055.63 | 0.00 |
| UL_LIMITED | 2018 | onerous | 10,372,943.74 | 22,543.93 | 1,604,523.21 | 0.00 | 0.00 | 0.00 | 2,633,560.11 |
| UL_LIMITED | 2018 | other | 87,841,765.65 | 140,875.82 | 10,692,428.46 | 0.00 | 0.00 | 7,172,466.61 | 0.00 |
| UL_LIMITED | 2019 | no_significant_possibility | 43,973,044.99 | 70,783.06 | 5,228,487.20 | 0.00 | 0.00 | 3,482,967.10 | 0.00 |
| UL_LIMITED | 2019 | onerous | 11,263,340.85 | 17,458.40 | 1,243,311.55 | 0.00 | 0.00 | 0.00 | 2,602,343.27 |
| UL_LIMITED | 2019 | other | 67,431,286.48 | 106,244.55 | 8,078,257.67 | 0.00 | 0.00 | 5,337,941.92 | 0.00 |
| UL_LIMITED | 2020 | no_significant_possibility | 27,783,264.18 | 54,291.41 | 3,837,276.96 | 0.00 | 0.00 | 2,305,112.86 | 0.00 |
| UL_LIMITED | 2020 | onerous | 8,203,474.91 | 14,130.10 | 1,244,026.08 | 0.00 | 0.00 | 0.00 | 1,952,789.14 |
| UL_LIMITED | 2020 | other | 76,405,214.39 | 133,441.92 | 10,243,187.95 | 0.00 | 0.00 | 6,032,167.50 | 0.00 |
| UL_LIMITED | 2021 | no_significant_possibility | 27,941,552.84 | 65,593.54 | 4,410,596.02 | 0.00 | 0.00 | 2,227,068.58 | 0.00 |
| UL_LIMITED | 2021 | onerous | 11,067,394.21 | 24,754.54 | 1,759,414.18 | 0.00 | 0.00 | 0.00 | 2,776,528.11 |
| UL_LIMITED | 2021 | other | 68,532,892.74 | 136,946.49 | 10,089,114.71 | 0.00 | 0.00 | 5,454,035.49 | 0.00 |
| UL_LIMITED | 2022 | no_significant_possibility | 24,969,596.24 | 86,793.43 | 6,355,454.56 | 0.00 | 0.00 | 2,127,305.41 | 0.00 |
| UL_LIMITED | 2022 | onerous | 3,471,360.92 | 11,808.72 | 823,076.71 | 0.00 | 0.00 | 0.00 | 838,078.70 |
| UL_LIMITED | 2022 | other | 43,368,482.53 | 140,794.74 | 10,057,820.67 | 0.00 | 0.00 | 3,591,956.79 | 0.00 |
| UL_LIMITED | 2023 | no_significant_possibility | 10,902,315.72 | 51,244.60 | 3,904,469.87 | 0.00 | 0.00 | 956,650.71 | 0.00 |
| UL_LIMITED | 2023 | onerous | 2,591,780.03 | 12,308.87 | 890,614.25 | 0.00 | 0.00 | 0.00 | 605,701.63 |
| UL_LIMITED | 2023 | other | 23,915,331.69 | 116,738.36 | 8,419,440.49 | 0.00 | 0.00 | 2,006,032.57 | 0.00 |
| UL_LIMITED | 2024 | no_significant_possibility | 7,755,789.82 | 58,263.38 | 4,679,309.96 | 0.00 | 0.00 | 755,424.21 | 0.00 |
| UL_LIMITED | 2024 | onerous | 1,855,811.09 | 18,171.81 | 1,433,635.55 | 0.00 | 0.00 | 0.00 | 399,642.19 |
| UL_LIMITED | 2024 | other | 11,510,294.56 | 87,748.90 | 6,795,840.65 | 0.00 | 0.00 | 1,110,740.49 | 0.00 |
| UL_LIMITED | 2025 | no_significant_possibility | 1,573,165.47 | 69,270.62 | 5,606,194.01 | 1,266,564.71 | 0.00 | 1,510,543.10 | 0.00 |
| UL_LIMITED | 2025 | onerous | 164,742.06 | 5,681.86 | 416,434.39 | 0.00 | 0.00 | 0.00 | 40,839.99 |
| UL_LIMITED | 2025 | other | 1,815,165.60 | 109,786.62 | 8,912,256.41 | 1,751,355.23 | 0.00 | 2,088,494.28 | 0.00 |
| UL_REGULAR | 2006 | no_significant_possibility | 345,259,694.97 | 212,405.41 | 18,972,481.93 | 0.00 | 0.00 | 25,028,668.47 | 0.00 |
| UL_REGULAR | 2006 | onerous | 114,344,871.70 | 70,988.24 | 5,727,571.46 | 0.00 | 0.00 | 0.00 | 27,494,813.75 |
| UL_REGULAR | 2006 | other | 398,575,399.89 | 212,620.81 | 17,365,931.30 | 0.00 | 0.00 | 27,850,058.35 | 0.00 |
| UL_REGULAR | 2007 | no_significant_possibility | 242,527,953.14 | 195,996.95 | 15,232,679.78 | 0.00 | 0.00 | 17,865,791.96 | 0.00 |
| UL_REGULAR | 2007 | onerous | 104,163,899.70 | 68,993.92 | 6,077,179.63 | 0.00 | 0.00 | 0.00 | 25,274,574.55 |
| UL_REGULAR | 2007 | other | 545,559,912.31 | 363,527.78 | 28,684,083.23 | 0.00 | 0.00 | 39,377,228.83 | 0.00 |
| UL_REGULAR | 2008 | no_significant_possibility | 301,015,089.42 | 204,625.94 | 17,415,048.47 | 0.00 | 0.00 | 22,077,460.25 | 0.00 |
| UL_REGULAR | 2008 | onerous | 92,150,954.51 | 80,347.25 | 5,534,384.57 | 0.00 | 0.00 | 0.00 | 22,366,729.73 |
| UL_REGULAR | 2008 | other | 464,127,867.08 | 363,235.70 | 29,123,336.44 | 0.00 | 0.00 | 34,222,041.50 | 0.00 |
| UL_REGULAR | 2009 | no_significant_possibility | 307,071,147.46 | 233,078.72 | 18,935,170.46 | 0.00 | 0.00 | 22,628,937.81 | 0.00 |
| UL_REGULAR | 2009 | onerous | 90,431,647.10 | 71,548.65 | 6,583,503.57 | 0.00 | 0.00 | 0.00 | 22,001,525.95 |
| UL_REGULAR | 2009 | other | 627,248,768.88 | 510,465.65 | 41,317,019.51 | 0.00 | 0.00 | 46,582,522.30 | 0.00 |
| UL_REGULAR | 2010 | no_significant_possibility | 285,747,401.87 | 230,718.28 | 19,403,938.60 | 0.00 | 0.00 | 21,299,548.20 | 0.00 |
| UL_REGULAR | 2010 | onerous | 98,667,022.44 | 90,800.16 | 7,359,408.10 | 0.00 | 0.00 | 0.00 | 23,955,771.65 |
| UL_REGULAR | 2010 | other | 606,809,261.17 | 477,303.02 | 37,638,508.52 | 0.00 | 0.00 | 44,740,830.49 | 0.00 |
| UL_REGULAR | 2011 | no_significant_possibility | 322,668,574.10 | 293,628.48 | 23,005,487.70 | 0.00 | 0.00 | 23,975,078.39 | 0.00 |
| UL_REGULAR | 2011 | onerous | 101,172,701.40 | 68,955.33 | 5,611,371.04 | 0.00 | 0.00 | 0.00 | 23,910,111.73 |
| UL_REGULAR | 2011 | other | 597,040,573.56 | 503,751.04 | 41,635,064.49 | 0.00 | 0.00 | 44,222,815.55 | 0.00 |
| UL_REGULAR | 2012 | no_significant_possibility | 274,971,574.00 | 275,621.22 | 21,808,421.84 | 0.00 | 0.00 | 20,713,496.32 | 0.00 |
| UL_REGULAR | 2012 | onerous | 85,203,965.35 | 58,547.80 | 4,803,410.85 | 0.00 | 0.00 | 0.00 | 20,237,465.01 |
| UL_REGULAR | 2012 | other | 559,143,932.11 | 522,464.16 | 40,396,521.90 | 0.00 | 0.00 | 41,780,942.79 | 0.00 |
| UL_REGULAR | 2013 | no_significant_possibility | 195,945,142.45 | 209,764.34 | 15,466,420.44 | 0.00 | 0.00 | 14,771,893.88 | 0.00 |
| UL_REGULAR | 2013 | onerous | 61,289,747.64 | 76,555.49 | 5,708,081.11 | 0.00 | 0.00 | 0.00 | 14,948,775.64 |
| UL_REGULAR | 2013 | other | 514,233,029.45 | 564,714.14 | 44,278,585.94 | 0.00 | 0.00 | 39,116,328.74 | 0.00 |
| UL_REGULAR | 2014 | no_significant_possibility | 221,704,790.46 | 279,453.44 | 21,974,328.95 | 0.00 | 0.00 | 17,142,157.50 | 0.00 |
| UL_REGULAR | 2014 | onerous | 83,349,668.13 | 89,794.95 | 7,215,664.88 | 0.00 | 0.00 | 0.00 | 20,629,850.14 |
| UL_REGULAR | 2014 | other | 480,009,572.48 | 576,606.18 | 45,632,278.60 | 0.00 | 0.00 | 36,825,728.43 | 0.00 |
| UL_REGULAR | 2015 | no_significant_possibility | 292,667,450.80 | 392,641.23 | 28,292,035.65 | 0.00 | 0.00 | 22,498,823.31 | 0.00 |
| UL_REGULAR | 2015 | onerous | 66,060,884.10 | 127,635.98 | 8,715,962.94 | 0.00 | 0.00 | 0.00 | 16,236,234.49 |
| UL_REGULAR | 2015 | other | 510,190,010.86 | 624,592.37 | 46,722,889.52 | 0.00 | 0.00 | 39,017,430.40 | 0.00 |
| UL_REGULAR | 2016 | no_significant_possibility | 253,588,133.49 | 395,330.06 | 29,525,694.51 | 0.00 | 0.00 | 19,777,082.67 | 0.00 |
| UL_REGULAR | 2016 | onerous | 44,900,393.93 | 59,394.92 | 4,151,239.91 | 0.00 | 0.00 | 0.00 | 10,723,133.64 |
| UL_REGULAR | 2016 | other | 506,621,099.47 | 705,453.40 | 54,227,589.08 | 0.00 | 0.00 | 39,314,405.97 | 0.00 |
| UL_REGULAR | 2017 | no_significant_possibility | 175,838,046.10 | 304,570.04 | 23,047,229.22 | 0.00 | 0.00 | 14,087,540.95 | 0.00 |
| UL_REGULAR | 2017 | onerous | 83,013,703.63 | 137,515.58 | 10,393,806.64 | 0.00 | 0.00 | 0.00 | 19,997,920.37 |
| UL_REGULAR | 2017 | other | 369,083,130.48 | 631,053.27 | 48,559,229.28 | 0.00 | 0.00 | 29,313,076.54 | 0.00 |
| UL_REGULAR | 2018 | no_significant_possibility | 166,887,182.47 | 293,474.23 | 22,645,164.60 | 0.00 | 0.00 | 13,447,966.35 | 0.00 |
| UL_REGULAR | 2018 | onerous | 56,872,135.99 | 118,852.08 | 8,374,794.45 | 0.00 | 0.00 | 0.00 | 13,871,040.21 |
| UL_REGULAR | 2018 | other | 317,383,296.21 | 625,804.54 | 45,356,599.14 | 0.00 | 0.00 | 25,416,662.25 | 0.00 |
| UL_REGULAR | 2019 | no_significant_possibility | 142,431,086.36 | 315,583.17 | 23,717,284.21 | 0.00 | 0.00 | 11,822,648.42 | 0.00 |
| UL_REGULAR | 2019 | onerous | 41,111,129.80 | 76,382.64 | 6,234,244.79 | 0.00 | 0.00 | 0.00 | 9,966,704.89 |
| UL_REGULAR | 2019 | other | 255,634,103.16 | 526,877.44 | 39,045,845.08 | 0.00 | 0.00 | 20,948,905.47 | 0.00 |
| UL_REGULAR | 2020 | no_significant_possibility | 133,733,067.02 | 351,484.86 | 25,495,032.84 | 0.00 | 0.00 | 11,316,219.48 | 0.00 |
| UL_REGULAR | 2020 | onerous | 40,703,211.42 | 105,804.76 | 8,900,592.94 | 0.00 | 0.00 | 0.00 | 9,955,147.61 |
| UL_REGULAR | 2020 | other | 244,695,192.50 | 604,977.04 | 45,132,592.57 | 0.00 | 0.00 | 20,546,313.18 | 0.00 |
| UL_REGULAR | 2021 | no_significant_possibility | 88,008,781.00 | 243,415.73 | 17,867,698.55 | 0.00 | 0.00 | 7,421,111.36 | 0.00 |
| UL_REGULAR | 2021 | onerous | 34,984,130.16 | 95,509.14 | 6,648,300.85 | 0.00 | 0.00 | 0.00 | 8,547,123.15 |
| UL_REGULAR | 2021 | other | 182,885,936.02 | 555,625.80 | 41,218,123.63 | 0.00 | 0.00 | 15,510,944.42 | 0.00 |
| UL_REGULAR | 2022 | no_significant_possibility | 70,644,255.79 | 273,118.66 | 19,072,148.17 | 0.00 | 0.00 | 5,838,864.98 | 0.00 |
| UL_REGULAR | 2022 | onerous | 13,676,320.85 | 38,524.76 | 2,475,634.73 | 0.00 | 0.00 | 0.00 | 3,167,779.42 |
| UL_REGULAR | 2022 | other | 161,391,211.10 | 631,420.20 | 46,454,473.03 | 0.00 | 0.00 | 13,410,610.66 | 0.00 |
| UL_REGULAR | 2023 | no_significant_possibility | 42,594,912.27 | 262,690.83 | 17,977,902.72 | 0.00 | 0.00 | 3,664,489.98 | 0.00 |
| UL_REGULAR | 2023 | onerous | 14,492,765.25 | 85,932.97 | 6,244,363.60 | 0.00 | 0.00 | 0.00 | 3,680,182.29 |
| UL_REGULAR | 2023 | other | 90,369,489.58 | 498,254.26 | 35,883,327.82 | 0.00 | 0.00 | 7,772,655.47 | 0.00 |
| UL_REGULAR | 2024 | no_significant_possibility | 19,373,068.86 | 217,684.92 | 15,062,800.84 | 0.00 | 0.00 | 1,852,271.72 | 0.00 |
| UL_REGULAR | 2024 | onerous | 7,802,179.84 | 75,898.01 | 5,325,391.84 | 0.00 | 0.00 | 0.00 | 1,862,271.11 |
| UL_REGULAR | 2024 | other | 44,332,568.60 | 529,206.45 | 36,356,492.73 | 0.00 | 0.00 | 4,334,404.04 | 0.00 |
| UL_REGULAR | 2025 | no_significant_possibility | 3,749,091.95 | 319,145.74 | 23,583,764.29 | 4,492,583.50 | 0.00 | 5,377,974.86 | 0.00 |
| UL_REGULAR | 2025 | onerous | 3,107,505.53 | 89,760.52 | 6,402,530.38 | 0.00 | 68,829.85 | 0.00 | 559,341.88 |
| UL_REGULAR | 2025 | other | 7,014,306.57 | 676,090.18 | 50,424,130.23 | 9,660,212.99 | 0.00 | 11,349,018.03 | 0.00 |
| UL_SINGLE | 2006 | no_significant_possibility | 19,615,516.20 | 14,310.55 | 1,113,581.28 | 0.00 | 0.00 | 1,486,424.31 | 0.00 |
| UL_SINGLE | 2006 | onerous | 3,190,294.04 | 3,338.09 | 182,908.24 | 0.00 | 0.00 | 0.00 | 808,140.36 |
| UL_SINGLE | 2006 | other | 22,733,626.58 | 15,711.97 | 959,879.09 | 0.00 | 0.00 | 1,658,534.95 | 0.00 |
| UL_SINGLE | 2007 | no_significant_possibility | 8,816,075.62 | 9,230.97 | 585,227.97 | 0.00 | 0.00 | 680,507.62 | 0.00 |
| UL_SINGLE | 2007 | onerous | 5,926,018.03 | 3,871.82 | 216,454.98 | 0.00 | 0.00 | 0.00 | 1,480,456.42 |
| UL_SINGLE | 2007 | other | 20,845,402.96 | 12,150.65 | 749,005.37 | 0.00 | 0.00 | 1,479,299.55 | 0.00 |
| UL_SINGLE | 2008 | no_significant_possibility | 16,080,358.39 | 13,011.21 | 796,218.53 | 0.00 | 0.00 | 1,187,981.76 | 0.00 |
| UL_SINGLE | 2008 | onerous | 5,249,147.62 | 5,670.80 | 415,035.58 | 0.00 | 0.00 | 0.00 | 1,353,251.45 |
| UL_SINGLE | 2008 | other | 36,920,993.44 | 25,430.40 | 1,743,922.87 | 0.00 | 0.00 | 2,715,093.04 | 0.00 |
| UL_SINGLE | 2009 | no_significant_possibility | 6,558,455.86 | 5,633.46 | 301,455.65 | 0.00 | 0.00 | 483,152.47 | 0.00 |
| UL_SINGLE | 2009 | onerous | 4,827,875.19 | 5,263.73 | 337,820.17 | 0.00 | 0.00 | 0.00 | 1,232,010.58 |
| UL_SINGLE | 2009 | other | 30,038,227.07 | 37,210.17 | 2,291,156.88 | 0.00 | 0.00 | 2,417,260.15 | 0.00 |
| UL_SINGLE | 2010 | no_significant_possibility | 16,461,379.26 | 18,064.34 | 1,051,899.64 | 0.00 | 0.00 | 1,269,342.58 | 0.00 |
| UL_SINGLE | 2010 | onerous | 4,542,708.40 | 4,528.00 | 384,506.00 | 0.00 | 0.00 | 0.00 | 1,173,181.78 |
| UL_SINGLE | 2010 | other | 32,718,663.42 | 37,721.82 | 2,370,997.90 | 0.00 | 0.00 | 2,580,997.46 | 0.00 |
| UL_SINGLE | 2011 | no_significant_possibility | 12,885,267.59 | 12,884.00 | 609,704.27 | 0.00 | 0.00 | 948,500.63 | 0.00 |
| UL_SINGLE | 2011 | onerous | 2,637,516.43 | 527.22 | 42,735.57 | 0.00 | 0.00 | 0.00 | 649,832.77 |
| UL_SINGLE | 2011 | other | 35,135,141.40 | 44,961.70 | 2,711,183.09 | 0.00 | 0.00 | 2,800,573.64 | 0.00 |
| UL_SINGLE | 2012 | no_significant_possibility | 18,380,743.27 | 22,028.61 | 1,411,838.80 | 0.00 | 0.00 | 1,471,255.47 | 0.00 |
| UL_SINGLE | 2012 | onerous | 8,390,138.11 | 6,151.22 | 449,855.47 | 0.00 | 0.00 | 0.00 | 2,117,769.28 |
| UL_SINGLE | 2012 | other | 47,386,054.61 | 45,498.11 | 2,868,339.15 | 0.00 | 0.00 | 3,643,631.34 | 0.00 |
| UL_SINGLE | 2013 | no_significant_possibility | 21,600,627.71 | 22,908.62 | 1,479,444.36 | 0.00 | 0.00 | 1,692,401.92 | 0.00 |
| UL_SINGLE | 2013 | onerous | 2,168,566.40 | 4,986.58 | 256,743.24 | 0.00 | 0.00 | 0.00 | 567,487.21 |
| UL_SINGLE | 2013 | other | 27,695,974.56 | 33,350.42 | 2,108,869.31 | 0.00 | 0.00 | 2,198,248.50 | 0.00 |
| UL_SINGLE | 2014 | no_significant_possibility | 21,475,786.58 | 27,477.90 | 1,721,222.50 | 0.00 | 0.00 | 1,724,213.03 | 0.00 |
| UL_SINGLE | 2014 | onerous | 9,839,649.65 | 9,135.16 | 597,193.67 | 0.00 | 0.00 | 0.00 | 2,498,319.61 |
| UL_SINGLE | 2014 | other | 33,732,073.93 | 47,557.11 | 2,548,240.14 | 0.00 | 0.00 | 2,670,809.48 | 0.00 |
| UL_SINGLE | 2015 | no_significant_possibility | 21,837,791.20 | 30,956.24 | 2,064,679.25 | 0.00 | 0.00 | 1,805,415.99 | 0.00 |
| UL_SINGLE | 2015 | onerous | 5,650,655.71 | 6,626.64 | 403,704.30 | 0.00 | 0.00 | 0.00 | 1,430,358.82 |
| UL_SINGLE | 2015 | other | 30,659,341.68 | 49,412.08 | 2,830,363.81 | 0.00 | 0.00 | 2,515,851.41 | 0.00 |
| UL_SINGLE | 2016 | no_significant_possibility | 13,756,818.35 | 20,629.26 | 1,123,721.87 | 0.00 | 0.00 | 1,112,604.39 | 0.00 |
| UL_SINGLE | 2016 | onerous | 5,643,431.11 | 8,272.85 | 377,900.21 | 0.00 | 0.00 | 0.00 | 1,410,559.00 |
| UL_SINGLE | 2016 | other | 50,531,299.66 | 72,871.42 | 4,348,946.94 | 0.00 | 0.00 | 4,125,039.93 | 0.00 |
| UL_SINGLE | 2017 | no_significant_possibility | 14,906,708.11 | 22,549.09 | 1,318,878.31 | 0.00 | 0.00 | 1,226,731.17 | 0.00 |
| UL_SINGLE | 2017 | onerous | 12,274,141.30 | 14,843.40 | 914,897.90 | 0.00 | 0.00 | 0.00 | 3,074,842.35 |
| UL_SINGLE | 2017 | other | 50,275,198.74 | 78,324.67 | 4,684,396.16 | 0.00 | 0.00 | 4,175,339.11 | 0.00 |
| UL_SINGLE | 2018 | no_significant_possibility | 14,335,577.66 | 22,247.49 | 1,297,101.97 | 0.00 | 0.00 | 1,180,575.39 | 0.00 |
| UL_SINGLE | 2018 | onerous | 9,418,966.99 | 17,990.96 | 1,006,649.41 | 0.00 | 0.00 | 0.00 | 2,387,897.68 |
| UL_SINGLE | 2018 | other | 36,093,384.09 | 66,339.66 | 3,342,260.09 | 0.00 | 0.00 | 2,993,554.53 | 0.00 |
| UL_SINGLE | 2019 | no_significant_possibility | 15,365,726.34 | 27,230.45 | 1,433,063.58 | 0.00 | 0.00 | 1,277,742.27 | 0.00 |
| UL_SINGLE | 2019 | onerous | 4,018,326.22 | 8,527.22 | 423,853.75 | 0.00 | 0.00 | 0.00 | 1,008,915.79 |
| UL_SINGLE | 2019 | other | 26,700,722.19 | 56,631.69 | 3,092,113.27 | 0.00 | 0.00 | 2,314,507.83 | 0.00 |
| UL_SINGLE | 2020 | no_significant_possibility | 18,273,193.76 | 32,556.29 | 1,780,713.18 | 0.00 | 0.00 | 1,542,703.49 | 0.00 |
| UL_SINGLE | 2020 | onerous | 5,296,623.82 | 8,931.90 | 540,045.40 | 0.00 | 0.00 | 0.00 | 1,321,622.37 |
| UL_SINGLE | 2020 | other | 27,998,497.75 | 54,040.58 | 2,947,523.07 | 0.00 | 0.00 | 2,390,393.95 | 0.00 |
| UL_SINGLE | 2021 | no_significant_possibility | 14,273,152.15 | 30,514.82 | 1,562,752.77 | 0.00 | 0.00 | 1,218,880.52 | 0.00 |
| UL_SINGLE | 2021 | onerous | 5,842,430.76 | 9,602.88 | 453,092.64 | 0.00 | 0.00 | 0.00 | 1,442,985.53 |
| UL_SINGLE | 2021 | other | 42,772,656.96 | 81,644.89 | 4,356,177.81 | 0.00 | 0.00 | 3,647,178.79 | 0.00 |
| UL_SINGLE | 2022 | no_significant_possibility | 11,484,121.70 | 22,027.64 | 1,046,826.77 | 0.00 | 0.00 | 929,893.33 | 0.00 |
| UL_SINGLE | 2022 | onerous | 5,641,607.82 | 12,092.63 | 695,111.43 | 0.00 | 0.00 | 0.00 | 1,491,279.96 |
| UL_SINGLE | 2022 | other | 41,082,703.62 | 79,251.47 | 4,219,976.32 | 0.00 | 0.00 | 3,423,532.89 | 0.00 |
| UL_SINGLE | 2023 | no_significant_possibility | 16,974,023.54 | 39,164.43 | 2,024,105.61 | 0.00 | 0.00 | 1,454,064.85 | 0.00 |
| UL_SINGLE | 2023 | onerous | 4,195,535.64 | 9,298.73 | 521,659.87 | 0.00 | 0.00 | 0.00 | 1,093,531.16 |
| UL_SINGLE | 2023 | other | 38,924,300.29 | 84,412.69 | 4,104,987.48 | 0.00 | 0.00 | 3,270,541.12 | 0.00 |
| UL_SINGLE | 2024 | no_significant_possibility | 15,967,093.55 | 38,334.61 | 2,036,844.62 | 0.00 | 0.00 | 1,397,805.09 | 0.00 |
| UL_SINGLE | 2024 | onerous | 4,964,500.54 | 9,523.93 | 527,540.61 | 0.00 | 0.00 | 0.00 | 1,288,589.32 |
| UL_SINGLE | 2024 | other | 34,245,839.51 | 75,962.40 | 4,158,608.54 | 0.00 | 0.00 | 2,979,345.66 | 0.00 |
| UL_SINGLE | 2025 | no_significant_possibility | 5,533,027.73 | 16,748.24 | 747,141.89 | 0.00 | 0.00 | 488,733.10 | 0.00 |
| UL_SINGLE | 2025 | onerous | 24,711,544.14 | 62,227.16 | 3,362,757.46 | 0.00 | 3,135,839.23 | 0.00 | 3,782,786.23 |
| UL_SINGLE | 2025 | other | 14,824,911.53 | 39,579.81 | 1,928,030.44 | 0.00 | 0.00 | 1,298,704.92 | 0.00 |

### Task 10 — Repository verification

- Updated the UNIT_LINKED guide, how-tos, analysis settings, generated output
  reference and changelog. The whole-diff review was performed inline.
- The initial default run selected 675 tests. It produced 673 passes and two
  inventory assertion failures in 1,925.71 s. Added the existing
  `ifrs_coverage_units_basis` input to the declared UNIT_LINKED parameters and
  updated the exact demo file list for the seven IFRS17 files. Both module
  suites passed on retry, 17 tests in 30.50 s. The parameter list change is
  declarative. The kernel formulas and existing saved files kept their bytes.
- All four 10k UNIT_LINKED regression replays and 34 Parquet regression tests
  passed in the default suite. An additional bit-level comparison of the
  85 legacy 10k reporting tables found the same three capital aggregate
  differences recorded in the earlier baseline audit and matched the saved
  bits in the other 82 tables.
- Static verification passed for Ruff check and format, mypy, 14 import
  contracts, both generators, isolated wheel installation and the TERM
  smoke run, and the source and wheel distributions.
- `uv run --no-sync pytest -m slow` passed all 9 tests. That includes the 100k
  product replays, TERM and UNIT_LINKED batch/thread comparisons, and the
  UNIT_LINKED unit and life reconciliation. Pytest reported 5,783.96 s wall
  time, including a host clock gap during the accidental-death rider case.
- `NUMBA_DISABLE_JIT=1 uv run --no-sync pytest -q tests/unit_linked/test_ifrs17_vfa.py tests/unit_linked/test_equity_shock.py`
  passed all 16 tests in 531.99 s.
- Final `uv run --no-sync pytest` replay on the fixed tree passed all 675
  selected tests, with 11 deselected. Pytest's elapsed time includes a host
  suspension. The compile and 10k timings above were measured separately.
- The final Ruff check and format, mypy, Import Linter, reference and fund-slot
  currency checks, isolated wheel install and TERM smoke run, and build
  all exited successfully. Ruff checked 282 formatted files, mypy checked
  149 source files and Import Linter kept all 14 contracts.

### P6b handoff

Add settlement benefits and funded-state payouts to the IFRS17 external claims
and scalar oracle. Model funded premiums as internal transfers and verify the
strict BEL identity with the new states. The residual-addition exclusion
already has a nonzero-credit oracle case. Apply the revised zero sum-at-risk
factor for pension variants. Recognition of a DPF-only new-business row
requires its original fund elections.
