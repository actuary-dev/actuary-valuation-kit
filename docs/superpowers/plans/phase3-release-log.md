# Phase 3: stochastic CPU release (log)

Branch `claude/phase3-release-8adc5b`, cut from `feature/phase3` at 175d8c5.

## Goal

Name the largest stochastic valuation a user can finish on the reference laptop, with
evidence, and remove the largest measured cost without moving a bit of any output.

## Plan

1. Instrument a multi-path valuation by stage and build a harness that measures it from
   run-file load to written files: cold and warm, peak memory, temporary disk, bytes.
2. Measure TERM and UNIT_LINKED over a path ladder (1, 10, 100, 1,000) at a fixed book and
   a policy ladder (1k, 10k, 100k) at fixed paths, standard output against aggregate-only.
3. Split projection time into scenario-independent work, scenario-dependent work and the
   reduction into path totals; optimize the largest, keeping the earlier route as an
   oracle; test parity; rerun the saved suites of the affected products.
4. Publish the supported envelope (`docs/performance.md`) and the changelog entry.

## What was built

- `avk.runs.stages`: a `compile` stage; `product_kernel` charges kernel compilation (or
  loading from the cache) to it in every run type.
- `avk.runs.valuation`: Valuation and Sensitivities open a stage clock. Their timings keep
  `gate`, `compile`, `overhead` and `project` and add `stage_validation`, `stage_compile`,
  `stage_lowering`, `stage_projection`, `stage_measurement` (scenario statistics),
  `stage_writing` and the `count_*` keys, so they reach `run_record.json`.
- `scripts/measure_release.py`: the release harness. One fresh child per run, its own
  temporary folder sampled every 20 ms, the child's own peak working set, cold runs on an
  empty kernel cache, read-and-hash seconds and per-policy-summary formatting seconds
  timed inside the child, bytes written, `--split` (projection divided by ablation),
  `--driver reference` and `--source <before>/src` for before-and-after comparisons.
- `avk.model.emit.numba_cpu`: a new default driver (`local`). Each work item adds its
  policies into its own buffer laid out like the scenario-dependent scratch
  (`(column, month, scenario)`), reads the partials into it first and writes them back
  last, so the innermost loop runs over adjacent scenarios on both sides. A
  scenario-independent output column is added once per policy and copied to every path.
  The earlier driver is still emitted with `driver="reference"`; its source and kernel
  identity are exactly the earlier ones (`TERM-f795c6926930010e` in the cache), so the
  parity tests compare against the earlier kernel itself.
- `avk.model.executor`: `default_scenario_tile` sizes the scenario tile so the dependent
  scratch and the work item's buffer fit in 2 MiB per thread (`TILE_BYTES`), where it used
  to fit the dependent scratch alone in 4 MiB. `reference_project` keeps the earlier size.

## Early findings (exploration scripts, before the harness)

Projection split at 10,000 TERM policies x 100 paths x 372 months, 8 threads (scratch
exploration before the harness, best of two):

| Request | Seconds |
|---|---:|
| Aggregates as written (77 columns, 25 of them scenario-independent) | 27.5 |
| Same projection, no aggregate columns | 9.8 |
| No aggregates, one scenario per tile | 25.5 |
| No aggregates, all 100 scenarios in one tile | 20.6 |

The reduction into path totals was 64% of projection time. Each policy adds
`paths x 77 x 372` values; with tiles of 18 scenarios each thread's working set (4 MiB of
dependent scratch and 4 MiB of partials) exceeds its cache, so the additions wait on
memory.

Scenario tile sweep, same book, 100 paths, aggregates and per-policy slices requested
(best of two, all bitwise equal to the reference driver):

| Driver | Scenarios per tile | Seconds |
|---|---:|---:|
| reference | 18 (default then) | 26.5 |
| local | 18 | 26.4 |
| local | 1 | 32.2 |
| local | 2 | 19.7 |
| local | 4 | 12.0 |
| local | 8 | 15.6 |

The buffer layout alone gains little (26.5 to 26.4 s); fitting the working set in cache
gains 2.2x. Tiles of one scenario repeat the scenario-independent work for every path.

## Decisions made (defaults chosen)

1. Keep the earlier driver emitted on request (`driver="reference"`) as the parity oracle,
   like `reference_project`, rather than deleting it. The emitter version string is
   unchanged so that the reference source keeps the earlier identity.
2. A NaN adds `-0.0` in the new driver's scenario-dependent loop, which leaves every
   float64 unchanged (including `-0.0` and NaN partials), so the loop has no branch.
3. Scenario-independent output columns are added once per policy. This relies on every
   path's partial of such a column being equal on entry, which holds because partials
   start at zero and only this driver adds into them; documented in the driver.
4. `TILE_BYTES` is 2 MiB of dependent scratch plus aggregate buffer per thread (the
   laptop's performance cores have 2 MB of L2 each). No tile changes a number.

## Decisions left for the maintainer

- The published envelope (`docs/performance.md`): its rows, and whether the planning
  budget (4 GiB for 100,000 TERM policies x 1,000 paths x 372 months aggregate-only) is
  the release claim. Measured: 18.5 min and 1.08 GiB.
- Which optimizations to keep: the `local` driver and the 2 MiB tile. Both are exact; the
  tile size is tuned to this laptop's 2 MB L2 and may want a different value elsewhere
  (it never changes a number).
- When to drop the `reference` driver (kept as the test oracle, like `reference_project`).
- Speed sign-off needs an idle laptop on mains power: every figure here was measured while
  other workers shared the machine (about 6 to 7 GB of memory free).
- Whether to pursue maturity-aware projection (below): it needs a per-column statement
  that values vanish after a policy's last month, which the formula language does not
  have today.

## Measurements

Host: 13th Gen Intel Core i7-13620H (10 cores, 16 threads), 24 GB, Windows 11, mains power,
other workers running (about 6 to 7 GB free). Python 3.14.3, Polars 1.44.2, Numba 0.67.0, llvmlite 0.49.0,
NumPy 2.5.3. `NUMBA_NUM_THREADS=8`, `Batch_Size` 8,192, 372 months, seed 209,
CSV books, supplied Parquet paths labelled `real_world` (path 1 the deterministic
scenario, the others shifted rates; UNIT_LINKED also shifted large-cap equity returns and
`mc_fund_return_source` 1), scenario summary on every multi-path run. "before" is the base
commit 175d8c5 (`git archive 175d8c5 src`, passed with `--source`). Kernels warm in the
cache except cold runs. Times are the run's own wall time (run file to last file), best
and median of three warm runs unless marked (1 run). Memory is the child's own peak
working set; temporary disk was 0 in every run (CSV books, no detail file). Raw JSON lines
are kept outside the repository (`C:\avkwt\release-work\results`).

Commands (each through `bash C:/avkwt/heavy.sh release ...`):

```sh
M="uv run python scripts/measure_release.py --threads 8 --work <folder>"
$M --product TERM --policies 10000 --paths 1 10 100 --modes standard aggregate --repeats 3 --cold
$M --product TERM --policies 10000 --paths 1 10 100 --modes standard aggregate --repeats 2 --source <before>/src
$M --product TERM --policies 1000 100000 --paths 10 --modes standard aggregate --repeats 3
$M --product TERM --policies 1000 100000 --paths 10 --modes standard aggregate --repeats 1 --source <before>/src
$M --product TERM --policies 10000 --paths 1000 --modes aggregate --repeats 2
$M --product TERM --policies 10000 --paths 1000 --modes standard --repeats 1
$M --product TERM --policies 10000 --paths 1000 --modes aggregate --repeats 1 --source <before>/src
$M --product TERM --policies 100000 --paths 1000 --modes aggregate --repeats 1
$M --product TERM --policies 10000 --paths 10 100 --modes aggregate --repeats 1 --split
$M --product TERM --policies 10000 --paths 100 --modes aggregate --repeats 1 --split --driver reference
$M --product UNIT_LINKED --policies 1000 --paths 1 10 100 --modes standard aggregate --repeats 3 --cold
$M --product UNIT_LINKED --policies 1000 --paths 1 10 100 --modes standard aggregate --repeats 1 --source <before>/src
$M --product UNIT_LINKED --policies 10000 --paths 10 --modes standard aggregate --repeats 2
$M --product UNIT_LINKED --policies 10000 --paths 10 --modes standard aggregate --repeats 1 --source <before>/src
$M --product UNIT_LINKED --policies 1000 --paths 1000 --modes aggregate --repeats 1
$M --product UNIT_LINKED --policies 1000 --paths 10 --modes aggregate --repeats 1 --split
$M --product TERM --policies 10000 --paths 1 --modes standard --repeats 0 --cold --source <before>/src
$M --product UNIT_LINKED --policies 1000 --paths 1 --modes standard --repeats 0 --cold --source <before>/src
```

### TERM, 10,000 policies, by paths (after)

Stage seconds of the median run. Validation includes reading and hashing (0.03 to
0.09 s); lowering is under 0.01 s; warm compile (loading the cached kernel) 0.4 s.

| Paths | Output | Best / median (s) | Validation | Projection | Measurement | Writing (per-policy part) | Peak MiB | Report bytes | Bytes per path |
|---:|---|---|---:|---:|---:|---|---:|---:|---:|
| 1 | aggregate | 1.37 / 1.39 | 0.36 | 0.44 | 0.00 | 0.01 | 193 | 472,657 | 472,657 |
| 1 | standard | 1.38 / 1.40 | 0.36 | 0.45 | 0.00 | 0.01 (0.00) | 196 | 1,357,687 | 1,357,687 |
| 10 | aggregate | 2.22 / 2.23 | 0.35 | 1.26 | 0.02 | 0.03 | 222 | 7,525,246 | 752,525 |
| 10 | standard | 2.33 / 2.34 | 0.34 | 1.33 | 0.02 | 0.08 (0.04) | 232 | 16,383,573 | 1,638,357 |
| 100 | aggregate | 11.20 / 11.68 | 0.35 | 10.59 | 0.09 | 0.08 | 308 | 49,892,933 | 498,929 |
| 100 | standard | 13.12 / 13.22 | 0.35 | 11.86 | 0.08 | 0.36 (0.26) | 364 | 139,300,848 | 1,393,008 |
| 1,000 | aggregate | 98.94 / 100.23 | 0.39 | 95.91 | 1.57 | 0.44 | 1,027 | 473,898,745 | 473,899 |
| 1,000 | standard (1 run) | 104.28 | 0.40 | 97.93 | 1.43 | 3.84 (3.40) | 1,354 | 1,377,616,121 | 1,377,616 |

Bytes per path fall from 1 to 100 paths because the scenario summary (2.8 MB) does not
grow with paths. Serializing the per-policy summary is 2.0% of the 100-path standard run
and 3.3% of the 1,000-path run.

### TERM by policies, 10 paths

| Policies | Output | After best / median (s) | Before (s, 1 run) | Projection after / before | Peak MiB after / before | Report bytes |
|---:|---|---|---:|---|---|---:|
| 1,000 | aggregate | 1.16 / 1.18 | 1.33 | 0.27 / 0.45 | 188 / 187 | 7,554,585 |
| 1,000 | standard | 1.17 / 1.19 | 1.45 | 0.25 / 0.47 | 188 / 188 | 8,426,259 |
| 10,000 | aggregate | 2.22 / 2.23 | 3.03 (best of 2) | 1.26 / 2.05 | 222 / 222 | 7,525,246 |
| 10,000 | standard | 2.33 / 2.34 | 2.79 (best of 2) | 1.33 / 1.82 | 232 / 233 | 16,383,573 |
| 100,000 | aggregate | 12.45 / 12.46 | 14.51 | 11.39 / 13.48 | 334 / 335 | 7,514,428 |
| 100,000 | standard | 12.05 / 12.10 | 14.18 | 10.91 / 13.05 | 395 / 391 | 97,114,961 |

### Before and after, aggregate-only

| Run | Before (s) | After (s) | Projection before / after | Peak MiB before / after |
|---|---:|---:|---|---|
| TERM 10,000 x 1 (best of 2 before) | 1.61 | 1.37 | 0.51 / 0.44 | 188 / 193 |
| TERM 10,000 x 10 (best of 2 before) | 3.03 | 2.22 | 2.05 / 1.26 | 222 / 222 |
| TERM 10,000 x 100 (best of 2 before) | 25.24 | 11.20 | 24.04 / 10.59 | 306 / 308 |
| TERM 10,000 x 1,000 (1 run before) | 250.51 | 98.94 | 247.67 / 95.91 | 1,035 / 1,027 |
| TERM 100,000 x 10 | 14.51 | 12.45 | 13.48 / 11.39 | 335 / 334 |
| UNIT_LINKED 1,000 x 100 | 46.60 | 47.16 | 43.34 / 44.49 | 580 / 583 |
| UNIT_LINKED 10,000 x 10 | 56.66 | 55.93 | 46.13 / 45.68 | 459 / 471 |

Every "after" output file has the same size as "before" (the byte comparison is in the
tests and the saved suites).

### Planning target and the 1,000-path non-TERM point

| Run | Wall | Projection | Peak | Temporary disk | Written |
|---|---:|---:|---:|---:|---:|
| TERM 100,000 x 1,000 x 372, aggregate-only (1 run) | 1,110.9 s | 1,107.8 s | 1,104 MiB | 0 | 473,176,611 |
| UNIT_LINKED 1,000 x 1,000 x 372, aggregate-only (1 run) | 538.3 s | 525.9 s | 1,986 MiB | 0 | 1,351,707,254 |

The target fits the 4 GiB planning budget with room to spare. Memory is driven by paths x
aggregate columns x months (path totals and the values the scenario summary keeps), not
by policies: 1,027 MiB at 10,000 policies and 1,104 MiB at 100,000.

### UNIT_LINKED (after)

| Policies | Paths | Output | Best / median (s) | Validation | Projection | Peak MiB | Report bytes |
|---:|---:|---|---|---:|---:|---:|---:|
| 1,000 | 1 | aggregate | 4.21 / 4.27 | 1.57 | 1.57 | 234 | 1,351,482 |
| 1,000 | 1 | standard | 4.32 / 4.35 | 1.60 | 1.62 | 234 | 1,484,856 |
| 1,000 | 10 | aggregate | 7.58 / 8.04 | 1.67 | 5.11 | 296 | 22,828,820 |
| 1,000 | 10 | standard | 7.73 / 7.75 | 1.60 | 4.88 | 294 | 24,161,895 |
| 1,000 | 100 | aggregate | 47.16 / 47.81 | 1.66 | 44.49 | 583 | 143,600,643 |
| 1,000 | 100 | standard | 47.89 / 48.38 | 1.65 | 44.97 | 592 | 157,012,470 |
| 10,000 | 10 | aggregate | 55.93 / 56.07 | 9.24 | 45.68 | 471 | 23,108,889 |
| 10,000 | 10 | standard | 55.42 / 55.79 | 9.62 | 45.21 | 483 | 36,403,706 |

### Cold runs (empty kernel cache)

| Run | Code | Wall | Compile stage | Peak MiB |
|---|---|---:|---:|---:|
| TERM 10,000 x 1, standard | after | 26.1 s | 13.3 s | 357 |
| TERM 10,000 x 1, standard | before | 26.0 s | 12.6 s | 358 |
| UNIT_LINKED 1,000 x 1, standard | after | 219.0 s | 108.5 s | 1,157 |
| UNIT_LINKED 1,000 x 1, standard | before | 235.2 s | 115.2 s | 1,170 |

The new driver does not lengthen compilation. Outside the compile stage a cold run spends
another 12 s (TERM) or 106 s (UNIT_LINKED) in its first projection while Numba loads and
links the driver's cached functions for the first time.

### Projection split (`--split`, best of two)

`--split` projects the lowered book again inside the measuring child: with the valuation's
aggregate columns (full), with none (no reduction), and a kernel restricted to the
scenario-independent columns run over the same scenario tiles (independent). Shares are
of the full time.

| Product | Driver, scenarios per tile | Policies x paths | Full (s) | Independent | Dependent | Reduction |
|---|---|---|---:|---:|---:|---:|
| TERM | reference, 18 (before, exploration) | 10,000 x 100 | 27.5 | 9.8 together | (with independent) | 17.7 (64%) |
| TERM | reference, 4 | 10,000 x 100 | 14.29 | 4.99 (35%) | 1.58 (11%) | 7.72 (54%) |
| TERM | local, 4 | 10,000 x 100 | 12.34 | 4.81 (39%) | 2.01 (16%) | 5.52 (45%) |
| TERM | local, 4 | 10,000 x 10 | 1.45 | 0.64 (44%) | 0.58 (40%) | 0.22 (15%) |
| UNIT_LINKED | local, 1 | 1,000 x 10 | 4.77 | 0.35 (7%) | 3.78 (79%) | 0.64 (13%) |

Most of the TERM gain is the tile (the reference driver at 4 scenarios per tile takes
14.3 s against 27.5 s at 18); the work-item buffer and adding independent columns once
take the reduction from 7.7 to 5.5 s at the same tile. At 100 paths TERM now spends 45%
in the reduction and 39% repeating its scenario-independent work once per tile of 4
scenarios: a larger tile repeats less of it but no longer fits the cache. Removing that
trade-off would need the reduction fused into the scenario-dependent stage (adding each
value while it is still in cache), an emitter change left for later.

## Experiments

Accepted:

- Work-item buffer and scenario-independent columns added once (the `local` driver), and
  the 2 MiB scenario tile. TERM 10,000 x 1,000 aggregate-only from 250.5 to 98.9 s.

Rejected or deferred:

- Buffer layout alone at the earlier 4 MiB tile: 26.5 to 26.4 s at 10,000 x 100; within
  noise, because the working set still exceeded the cache.
- Scenario tiles of 1, 2 and 8 at 10,000 x 100: 32.2, 19.7 and 15.6 s against 12.0 s for 4.
  One scenario per tile repeats the scenario-independent work for every path.
- Requested-column closure (restricting the kernel to the columns the outputs need): a
  valuation's aggregates and slices need 139 of TERM's 150 columns (68 of 77
  scenario-dependent) and 1,661 of UNIT_LINKED's 1,749 (1,558 of 1,643). At most 12% of
  TERM's and 5% of UNIT_LINKED's dependent work, for a second kernel per request shape
  (a cold UNIT_LINKED compile is 108 s). Not built.
- Maturity-aware loops (deferred, the next bottleneck): only 61% of TERM's and 34% of
  UNIT_LINKED's projected policy-months fall between issue and the end of the policy's
  term in these books; the rest are computed and add zeros. Skipping them could cut
  UNIT_LINKED projection by up to about 3x, but it is exact only if every requested column
  is exactly zero after the policy's last month and no backward pass reads a month past
  it with a non-zero value. The formula language has no such statement today, so this
  needs a per-column declaration (or proof) and its own parity tests (pre-issue policies,
  maturity benefits, backward reserves, tails after maturity).

## Checks

- Driver parity, `tests/runs/test_local_driver.py` (13 passed): TERM and NONPAR_SAVINGS
  books of 2,049 policies x 3 paths, including policies starting after the valuation
  date, maturity benefits inside the horizon, the months after the last maturity, and a
  backward-pass reserve among the aggregates. Aggregates, slices and grids are bitwise
  equal to the `reference` driver at 1 and 2 threads, batches of 700, 1,024 and the whole
  book, a window of one block, scenario tiles of 1, 2 and the default, path tiles of 2 and
  1, and with NaN and negative-zero fields. The reference source is the earlier source
  (same text before the driver). A complete three-path TERM valuation writes
  byte-identical files with either driver.
- Earlier oracles: `tests/runs/test_ordered_reduction.py`, `test_path_tiles.py`,
  `test_restricted_kernel.py` pass with the new driver and tile.
- Saved tables, 10k (`tests/regression/test_demo_suite.py`, every product, with the three
  files above): 82 passed. Saved tables, 100k (`-m slow`, TERM, the three riders,
  CREDIT_LIFE and the batch/thread byte check): 6 passed. No file under `tests/saved/`
  changed.
- Exploration at 10,000 TERM policies x 1, 10 and 100 paths: aggregates and slices bitwise
  equal between drivers at every scenario tile tried.
- `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`,
  `uv run lint-imports` (15 contracts kept), `uv run python scripts/generate_reference.py
  --check`: all pass. Copy scan against the private notes: clean.
- Full `pytest` not run here, as asked; the orchestrator runs the combined suite.

## Open problems

- UNIT_LINKED projection is unchanged: its scenario-dependent formulas take about 80% of
  projection (split above). Maturity-aware projection is the candidate (deferred above).
- TERM at 100 paths now spends 45% of projection in the reduction and 39% repeating its
  scenario-independent work once per tile; fusing the reduction into the dependent stage
  is the candidate (split above).
- UNIT_LINKED validation grows with policies (1.6 s at 1,000, 9.2 s at 10,000; 17% of a
  10-path run at 10,000 policies).
- The first cold projection after compiling spends as long again as the compile stage
  (TERM 12 s, UNIT_LINKED 106 s); the compile stage alone understates a cold start.
- Memory at 1,000 paths is mostly path totals and the scenario summary's retained values
  (paths x aggregate columns x months each); a product with many output columns at many
  paths should use `Memory_Budget_MiB` or drop the summary.
- Not measured: PARTICIPATING at many paths (it keeps one tile), Parquet books at
  100,000 x 1,000, per-policy-month detail at many paths, more than 8 threads.
