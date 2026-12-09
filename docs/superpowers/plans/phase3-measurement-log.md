# Phase 3: shared measurement and technical provisions (log)

Branch `claude/phase3-measurement-eecdaa`, cut from `feature/phase3` a11505a.

## Plan

1. Extract shared measurement components from the IFRS 17, roll-forward and stress-capital
   runs. Start with a parallel copy of the original code that keeps every output byte for
   byte, then switch the runs onto the components.
2. Without monthly detail or diagnostics, have IFRS 17 request only what it writes. Measure
   the effect.
3. Instrument the runs by stage and count projections and kernels. Then trial reuse where
   the dates, assumptions, basis, product and outputs all match.
4. Add an illustrative technical-provisions run on the shared components.
5. Add independent checks, record 10k and 100k measurements, and write the docs and
   changelog.

## What was built

- `avk.runs.measurement` holds the shared components:
  - `Declaration`, `declare` and `declare_run` record the framework, eligible products,
    group keys, currency, as-of date, scenario IDs and basis version. They go in the run
    record under `measurements`.
  - `curves` and `period_growth` give the current and locked-in rates.
  - `Snapshot` and `snapshot_fingerprint` describe an assumption snapshot and its identity.
  - `group_sum` does the logical grouping.
  - `MOVEMENT_STEPS` and `movement_residuals` hold the ordered movement steps and the
    opening + movements = closing check.
  - `risk_capital` computes per-policy stress capital by risk.
- IFRS 17 (`runs/ifrs17.py`), the roll-forward (`runs/ifrs17_rollforward.py`) and stress
  capital (`runs/stress_capital.py`) now use these components. Their reports are unchanged.
- `avk.runs.stages` provides exclusive stage seconds (`stage_validation`,
  `stage_case_setup`, `stage_lowering`, `stage_projection`, `stage_measurement`,
  `stage_grouping`, `stage_writing`). It also counts projection calls, projected
  policies, kernel identities and reused snapshots (`count_*`). IFRS 17, StressCapital
  and TechnicalProvisions add these to `RunResult.timings`, so they appear in
  `run_record.json`.
- IFRS 17 work reduction. None of these changes moves a number:
  - Without monthly detail or diagnostics, the kernel is restricted. It computes only the
    measurement grids, the aggregate output columns (with book-ratio numerators and
    denominators) and the seriatim slices. Detail or diagnostics use the whole kernel.
  - With a ratio risk adjustment, a recognition snapshot values only the policies issued
    in its month. A cost-of-capital risk adjustment may diversify over the whole book, so
    it keeps every policy.
  - The closing case of a roll-forward no longer prepares recognition snapshots that it
    never used (it reuses the prior-assumptions case's).
  - A case whose snapshot fingerprint matches an earlier case reuses that case's results
    and copies its files. The fingerprint covers the dates, settings, input fingerprints,
    prepared policy data, assumption parameters, scenario variables, measurement settings
    and run parameters. In the demo roll-forward, the prior-assumptions case equals the
    closing case. Reuse never applies to capital-based risk adjustments or with
    diagnostics.
- `Run_Type: TechnicalProvisions` (`runs/technical_provisions.py`,
  `model/measures/technical_provisions.py`) reports gross best estimate, reinsurance
  recoverables and a cost-of-capital risk margin, each as a separate row by group. It
  also writes the projected capital by group and month, and a diversification table
  comparing standalone and pooled margins. See `docs/technical-provisions.md`.

## Decisions made (default chosen)

- **Location of shared components:** the run layer (`avk.runs.measurement`), because
  curves and snapshots read checked reports. Pure arithmetic stays in `avk.model.measures`.
  `MOVEMENT_STEPS` lives next to the roll-forward measure that defines the order.
- **Adapter first:** before each switch, outputs were frozen from the original code
  (a11505a) and from the refactored code, and every CSV was compared byte for byte (see
  checks).
- **Detail switch:** "detail" means `Output_seriatim_cf_flag = 1`. Diagnostics also
  request the whole kernel, following the stress-capital precedent.
- **Reuse:** on by default, with an exact fingerprint. The module switches
  `avk.runs.ifrs17.REUSE_SNAPSHOTS` and `ISSUE_MONTH_SNAPSHOTS` exist so tests can compare
  each intermediate case against a full recompute. Capital-based risk adjustments are
  always recomputed, as their stress cases are not in the fingerprint.
- **Declaration currency:** IFRS 17 and stress-capital run files carry no currency. The
  record states the policy data's `Currency` where the product has one, otherwise
  `not declared`. Technical provisions require `Currency`.
- **Technical provisions:**
  - Eligible products are the general-measurement products (TERM, CREDIT_LIFE, three
    riders). UNIT_LINKED and PARTICIPATING are refused.
  - The best estimate uses the IFRS 17 measurement cashflows and timing, so it equals
    `bel_current` on the same curve.
  - Capital is projected from the stress set on the stress-capital basis and run
    parameters, so pooled capital equals the StressCapital run's capital.
  - The margin uses the existing `cost_and_pv` convention: capital from month 1, charged
    at each month end.
  - `Settings.Discount_Curve` must equal `Current_Curve`.
  - Groups are the product split by an optional `Group_Field`. The demo uses
    `IFRS_Profitability` (onerous and other).
  - `Capital_Pooling` defaults to `group` (no diversification between groups). `pooled`
    allocates the pooled margin by standalone margins.
  - Stress modules are refused. Market and counterparty risks are not included. No
    future capital amount is supplied.
- **Stage names:** the brief's six stages plus `measurement`, for the float measures on
  the grids. Validation nested inside case setup (recognition snapshots) is charged to
  validation.

## Decisions left for the maintainer

- The current curve for technical provisions, and whether it may differ from the stress
  discount curve.
- Capital projection: the product's best-estimate basis and its stress set, or a
  reference-undertaking basis. Also whether some future capital amounts should be
  supplied (counterparty, market), and how.
- Discount timing of the margin. The current convention charges capital from month 1 and
  pays at each month end. A Solvency II style margin would charge capital from month 0
  and pay one period later.
- Diversification between groups: the default and the allocation key for pooled margins.
- Terminology on the docs page and output items. Also any later named preset, with its
  own source, version and effective date.
- Whether `REUSE_SNAPSHOTS` should stay on by default. It is exact by construction and
  tested, but it trusts the fingerprint's coverage.
- The run-file key `Technical_Provisions` and run type name. The runfiles worker owns
  run-file versions and may want them registered in its versioned schema.

## Status (2026-12-08)

Done: shared components, runs switched onto them, stage instrumentation, IFRS 17 work
reduction and reuse, the technical-provisions run, independent checks, docs, changelog and
measurements. As the orchestrator asked, the full suite is left to its combined run on
`feature/phase3`.

## Measurements

The host is the development laptop: Windows 11, 16 logical processors, default Numba
threads, kernels warm in the disk cache. Other workers were idle or queued behind the
shared heavy lock, so timings are indicative. "Before" is the original code at a11505a;
"after" is this branch. Every heavy run went through `C:/avkwt/heavy.sh`.

### 10,000 policies, 372 months, one fresh process per run

Peak RSS is the process peak working set. Projected policies counts every policy pushed
through a kernel, including stressed and recognition projections.

| Product | Run | Wall before (s) | Wall after (s) | Peak RSS before (MiB) | Peak RSS after (MiB) | Projected policies after |
|---|---|---:|---:|---:|---:|---:|
| TERM | measurement | 7.2 | 4.7 | 372 | 366 | 12,021 |
| TERM | rollforward | 14.4 | 7.9 | 413 | 401 | 22,021 |
| TERM | capital | 3.2 | 3.1 | 572 | 592 | 60,000 |
| CREDIT_LIFE | measurement | 7.0 | 4.8 | 453 | 494 | 12,041 |
| CREDIT_LIFE | rollforward | 15.0 | 8.5 | 571 | 547 | 22,041 |
| CREDIT_LIFE | capital | 3.3 | 3.3 | 641 | 665 | 60,000 |
| ACCIDENTAL_DEATH_RIDER | measurement | 7.1 | 5.0 | 380 | 375 | 12,012 |
| ACCIDENTAL_DEATH_RIDER | rollforward | 15.6 | 8.4 | 418 | 406 | 22,012 |
| ACCIDENTAL_DEATH_RIDER | capital | 3.8 | 3.9 | 613 | 637 | 70,000 |
| DISABILITY_RIDER | measurement | 7.2 | 5.1 | 393 | 386 | 12,022 |
| DISABILITY_RIDER | rollforward | 16.8 | 8.7 | 428 | 416 | 22,022 |
| DISABILITY_RIDER | capital | 4.0 | 4.1 | 643 | 668 | 70,000 |
| CRITICAL_ILLNESS_RIDER | measurement | 7.3 | 5.2 | 391 | 383 | 11,991 |
| CRITICAL_ILLNESS_RIDER | rollforward | 16.0 | 8.6 | 434 | 416 | 21,991 |
| CRITICAL_ILLNESS_RIDER | capital | 4.1 | 4.0 | 643 | 668 | 70,000 |
| UNIT_LINKED | measurement | 31.8 | 20.7 | 532 | 523 | 10,300 |
| UNIT_LINKED | rollforward | 79.6 | 39.3 | 595 | 579 | 20,321 |
| UNIT_LINKED | capital | 29.9 | 29.6 | 819 | 819 | 100,000 |
| PARTICIPATING | measurement | 9.3 | 8.7 | 397 | 399 | 10,000 |
| PARTICIPATING | capital | 7.5 | 7.7 | 781 | 809 | 100,000 |

The roll-forward runs take about half the time (14-17 s down to 8-9 s, and 80 s down to
39 s for UNIT_LINKED). The general-measurement runs take about 30% less. Stress capital is
unchanged within noise: its peak RSS is 20-28 MiB higher, which looks like module-import
overhead (the registry now also imports the technical-provisions run). Neither its work
nor its outputs changed.

### 100,000 policies, TERM, by stage (after)

| Run | Wall before (s) | Wall after (s) | Validation | Case setup | Lowering | Projection | Measurement | Grouping | Writing | Projections | Projected policies | Kernels | Reused |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| StressCapital | 19.9 | 18.9 | 1.19 | 0.00 | 0.10 | 12.20 | 3.47 | 0.00 | 0.02 | 48 | 600,000 | 1 | 0 |
| IFRS 17 roll-forward | 138.2 | 70.7 | 0.98 | 0.01 | 0.16 | 43.14 | 19.84 | 0.12 | 5.28 | 216 | 220,055 | 1 | 1 |
| IFRS 17 measurement | 59.5 | 38.5 | 0.58 | 0.01 | 0.08 | 23.42 | 10.70 | 0.02 | 2.78 | 118 | 120,055 | 1 | 0 |

Stage seconds are exclusive. Validation nested in case setup (recognition snapshots)
counts as validation. Peak RSS at 100k fell from 815 to 766 MiB (roll-forward) and from
524 to 487 MiB (measurement). Stress capital stayed at about 1.3 GB. All 22 output CSVs of
the three 100k runs were byte-identical before and after.

Where the time went before: each recognition snapshot projected the whole book. There is
one snapshot per new-business issue month, six per case, for the closing, prior and
opening cases. The closing case's snapshots were prepared but never used, and the
prior-assumptions case repeated the closing case exactly. Afterwards a recognition
snapshot projects only that month's issues. In the 100k measurement run the six snapshots
together project 20,055 policies, where before each projected the whole 100k book. The closing case
prepares none, and the prior-assumptions case is reused. 100k stress capital
spends 65% of its time projecting (base plus five revaluation stresses) and nothing in
case setup. No reuse applies, because no two of its cases share parameters.

### Effect of requesting only what is written (detail off)

TERM 10k measurement, same code, restricted against whole kernel, two warm runs each:

| Kernel | Columns | Total (s) | Projection (s) |
|---|---:|---:|---:|
| Restricted | 149 | 5.65, 5.14 | 2.98, 2.78 |
| Whole | 159 | 5.19, 5.53 | 2.95, 3.10 |

The outputs were byte-identical. The effect is within noise, because the IFRS 17
aggregate output writes almost every column the kernel computes. Each block already
returns only the measurement grids, the aggregates and the slices, never the full grid.
The measured gains come from the recognition snapshots and the reuse. Restricting the
kernel matters only if the aggregate output schema becomes optional.

## Checks

- Byte comparisons of every CSV against frozen outputs of the original code a11505a.
  Measurement, roll-forward and capital for all seven products:
  - After the component switch (35e6b5e): 162 files at 10k and 1,100 policies match, and
    144 files with monthly detail on (1,100 policies).
  - After the work reduction (3bc7495 and later): 140 files at 1,100 policies (detail
    off), 144 with detail on, and 140 files at 10k in fresh processes match.
  - At 100k (TERM): 22 files match.
- Detail on and off: the 119 files written by both are byte-identical. Detail on adds the
  25 per-policy-month files.
- New tests: `tests/runs/test_measurement_components.py` covers independent discounting,
  the two-period cost-of-capital margin, zero risk, pooling, and two-group movements with
  an onerous group and changed assumptions, plus risk capital, the stage clock,
  declarations and settings. `tests/runs/test_measurement_paths.py` covers detail on and
  off, every roll-forward case with reuse and issue-month snapshots off, and movement
  reconciliation on the run output. `tests/runs/test_technical_provisions.py` checks the
  two-group run against the IFRS 17 BEL and the stress-capital run. All 22 pass.
- `tests/unit_linked/test_ifrs17_vfa.py` imported the removed private `_rates`. It now
  uses `avk.runs.measurement.curves`. That test and the unit-linked recognition,
  stress-capital, restricted-kernel and measurement-seam tests pass (23).
- Static checks pass: `ruff check`, `ruff format --check`, `mypy`, `lint-imports` and
  `generate_reference.py --check` (the run-file reference was regenerated for
  `Technical_Provisions`).
- Saved tables, through the lock: `tests/regression/test_demo_suite.py -k "measurement or
  rollforward or capital"` passed. That is the GMM, roll-forward and capital reproduction
  of every saved 10k table for the five original products, plus UNIT_LINKED and
  PARTICIPATING (74 passed with the other files below). The targeted IFRS 17, roll-forward,
  capital, unit-linked, participating, documentation and `tests/runs` files passed without
  a filter (109 passed).
- The full `pytest` and `pytest -m slow` were not run here, as the orchestrator asked. It
  runs one combined suite after merging into `feature/phase3`.

## Open problems

- None blocking.
- The demo's measurement reinsurance cashflows are negligible, so recoverables are close
  to zero in the example.
