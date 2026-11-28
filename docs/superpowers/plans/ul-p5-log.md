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
