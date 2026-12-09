# Phase 3: bounded memory and ordered reduction (log)

Worker branch cut from `feature/phase3` at f4989cc and merged with
`feature/phase3` at a11505a.

## Goal

A multi-path (stochastic) Valuation whose memory and temporary disk depend on a
path tile and a bounded window of policy blocks, not on the number of paths or
policies, with files byte-identical to the earlier route. An actuary can ask for
aggregate path metrics only, and can declare memory and disk budgets that are
checked before projecting.

## What changed

- `avk.model.executor`
  - `LogicalBlock` / `logical_blocks`: the identity of each 1,024-policy block
    (global block number and policy range; a chunk keeps the book's numbers when
    its offset lies on a block boundary).
  - `PathTile` / `path_tiles`: consecutive paths projected together.
  - `OrderedReduction`: adds per-block partials into a path total in ascending
    block order whatever order the blocks complete in, holding waiting blocks
    (copied) only within a declared window; rejects duplicates and blocks outside
    the window.
  - `project` now runs the driver over at most `window` blocks at a time
    (default: as many as 64 MiB of partials hold, at least one), carries the
    partial of a block that a batch boundary splits into the next call, and
    feeds completed blocks to `OrderedReduction`. New keywords: `paths` (project
    one path tile), `window`, and `completion` (the order in which a call's
    completed blocks reach the reduction; used by the tests to shuffle).
    `Batch` and `Projection` carry the tile.
  - `reference_project` is the earlier route verbatim (partials of every block
    of the book held to the end), kept as the test oracle.
- `avk.model.emit`: unchanged on purpose. The driver's work items are already
  (scenario tile, block); the executor hands it C-contiguous slices of the
  policy fields starting on a block boundary, the tile's scenario rows and a
  window-sized partial buffer, so block and path identities are mapped outside
  the generated source. The kernel source and its identity are unchanged, so no
  cached kernel is invalidated.
- `avk.runs.valuation`: projects the paths tile by tile. After each tile it
  appends the tile's aggregate and seriatim rows, keeps the path scores the
  scenario summary needs, and releases the tile. A Parquet policy book is
  re-lowered chunk by chunk for each tile; its policy slices spill to one
  temporary file reused across tiles, created only when slices are requested.
  Products whose supplements, grid reports or extra slices read every path at
  once, and diagnostics runs, keep one tile.
- `avk.runs.resources` (new): `plan_resources` estimates memory (tile totals,
  partial window, slices, batch grids and formatted rows, scenario variables,
  fields, retained path scores counted separately, plus a fixed allowance) and
  temporary disk (spilled slices, detail fragments); it sizes the path tile and
  raises `ConfigError` before projecting when a declared budget cannot hold the
  request.
- `avk.runs.config`: optional `Output_Request` block with `Aggregate_Only`,
  `Memory_Budget_MiB` and `Disk_Budget_MiB`; allowed for Valuation and
  Sensitivities; `Aggregate_Only` requires `Output_seriatim_cf_flag: 0`.
- `avk.outputs.writers`: `append_aggregate` and `append_seriatim` write the rows
  of consecutive tiles to an open stream (the `write_*` functions wrap them, so
  their output is unchanged). `write_per_policy_month` builds one frame per path
  and, given a `PathStream`, sends each to its path.
- `avk.outputs.sinks`: `PathFragments` writes the current path's rows straight
  through and holds later paths' rows as ordered fragments of one lazily created
  temporary file, copied in path order when `complete` is called; it records its
  disk high-water mark.
- `avk.esg.supplied`: reads the key columns, then each variable for a range of
  scenario numbers at a time (about 64 MiB of rows), validating in the same order
  with the same messages; the file digest is computed once from a stream (it
  used to be computed twice, once by reading the whole file into memory).
- `scripts/measure_path_memory.py`: the measurement harness below.

## Decisions made (defaults chosen)

1. Emitted kernel source unchanged (see above).
2. Default window `PARTIAL_BYTES` = 64 MiB of partials (at least one block).
3. Default per-tile working set `DEFAULT_TILE_BYTES` = 1 GiB when no memory
   budget is declared; small and ordinary runs therefore keep one tile.
4. Fixed allowance `BASELINE_BYTES` = 512 MiB for the interpreter, compiled
   kernel and tables in the estimate: conservative, since a warm TERM run
   measured 170 to 190 MiB (see the measurements).
5. No budget is enforced unless the run file declares one, so existing run files
   behave as before.
6. `Aggregate_Only` skips the seriatim file, product supplements (for example
   the PARTICIPATING payout-band notes and supportability table) and grid
   reports, and adds a run note; it is rejected with diagnostics.
7. The per-policy-month file of a multi-path run is path-major at every batch
   size. Before, batches smaller than the book interleaved the paths batch by
   batch, so the bytes depended on `Batch_Size`. No saved table holds this file.
8. Retained scores for a scenario summary are every aggregate output of every
   path (`paths x outputs x months` float64), held in memory and reported
   separately in the estimate.
9. In a run of several tiles the aggregate and seriatim files are written tile
   by tile, so a failure in a later tile leaves partial files (the run record
   says failed). A one-tile run writes after projecting, as before.

## Decisions left for the maintainer

- The names `Output_Request`, `Aggregate_Only`, `Memory_Budget_MiB` and
  `Disk_Budget_MiB`.
- Default budget values (currently none), and the constants `DEFAULT_TILE_BYTES`,
  `PARTIAL_BYTES` and `BASELINE_BYTES`.
- Whether aggregate-only runs should still write supplements that need only path
  totals.
- When to remove `reference_project` (after the release proof accepts the new
  route).
- Accepting the path-major detail order as a fix (decision 7).

## Saved results

No file under `tests/saved/` changed. The new route reproduces the reference
route bit for bit, and the demo suite compares the saved tables unchanged.

## Status

Done: ordered reduction with a bounded window, block and path-tile identities, the
tiled valuation route, tile-aware supplied ingest and digest, path-major detail with
ordered fragments, `Output_Request` (aggregate-only and budgets), the resource
estimate, parity tests against `reference_project`, and the measurements below.

Not done: the 100,000-policy x 1,000-path x 372-month aggregate-only run itself (the
estimate is 1.44 GiB, one tile; at the measured rate it would take about 45 minutes
of projection on 8 threads, too long for the shared machine), and a tiled run on a
Parquet book at scale.

## Checks

- `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`,
  `uv run lint-imports` (15 contracts kept),
  `uv run python scripts/generate_reference.py --check`: all pass.
- New tests: `tests/runs/test_ordered_reduction.py` (16) and
  `tests/runs/test_path_tiles.py` (9) pass. They cover the reference route against
  `project` at 1 and 2 threads, batches of 1, 700, 1,023, 1,024, 1,025 and the whole
  book, windows of 1 and 2 blocks, 1,023 / 1,024 / 1,025 / 2,049 policies, one and
  three paths, path tiles of 1 and 2 (an uneven last tile), shuffled block completion
  on a book whose alternate blocks differ by 2**40 (a reversed sum differs, the
  ordered result does not), ratios reconciled with their numerators and
  denominators summed policy by policy, run outputs byte-identical across tiles,
  threads and batch sizes, two paths x two policies at batch one and two
  (in-memory and Parquet book), aggregate-only files equal to the full run's with
  no slices, grids or temporary file, budgets refused before projecting, path
  fragments, and path-range ingest equal to whole-file ingest with the same error.
- Targeted existing tests: `tests/runs/test_scenario_summary.py`,
  `tests/esg`, `tests/esg/test_supplied_values.py`,
  `tests/regression/test_parquet.py::test_parquet_streamed_policy_exports` pass.
- Full `pytest` at 189b543 through the lock: 1,130 passed, 11 deselected
  (37 min). `pytest -m slow`: 9 passed (23 min). Saved tables unchanged.

## Measurements

Host: the shared Windows 11 laptop (16 logical CPUs, 24 GB, about 4 GB free while
other workers ran), Python from `uv`, `NUMBA_NUM_THREADS=8`, warm kernel cache,
generated TERM book (seed 209), `Batch_Size` 8192, supplied Parquet paths with small
fixed-seed rate shifts, scenario summary requested for every multi-path case.
"Before" runs the same workload against the pre-change source (`git archive
a11505a src`, passed with `--source`). Memory is the child process's own peak
working set; temporary disk is the high-water size of the child's private temporary
folder sampled every 20 ms. The first series' parent-side RSS sampler watched the
virtual-environment launcher instead of the interpreter (4.7 MB in every case); it
now sums the process tree and agrees with the child's own peak within 5 MiB.
Every case ran as one path tile under the default tile size except the budgeted one.

Commands (each through `bash C:/avkwt/heavy.sh <label> ...`):

```sh
M="uv run python scripts/measure_path_memory.py --threads 8 --work <folder>"
$M --policies 10000 --paths 1 10 100 300 --modes aggregate seriatim
$M --policies 10000 --paths 1 10 100 300 --modes seriatim --source <before>/src
$M --policies 1000 10000 100000 --paths 10 --modes aggregate seriatim
$M --policies 1000 10000 100000 --paths 10 --modes seriatim --source <before>/src
$M --policies 100000 --paths 10 --modes aggregate seriatim --book parquet
$M --policies 100000 --paths 10 --modes seriatim --book parquet --source <before>/src
$M --policies 2000 --paths 4 --term 5 --modes detail          # and with --source
$M --policies 10000 --paths 1000 --modes aggregate
$M --policies 10000 --paths 300 --modes aggregate --memory-budget 640
```

Varying paths (10,000 policies, 372 months; peak MiB, projection seconds):

| Paths | Aggregate-only | Seriatim | Seriatim before | Projection agg / ser / before |
|---:|---:|---:|---:|---|
| 1 | 189.8 | 189.4 | 187.2 | 0.46 / 0.41 / 0.46 |
| 10 | 222.3 | 233.5 | 223.3 | 1.71 / 1.75 / 1.85 |
| 100 | 305.2 | 365.5 | 489.3 | 23.7 / 24.7 / 26.1 |
| 300 | 501.3 | 660.0 | 1,082.7 | 89.6 / 89.3 / 84.2 |
| 1,000 | 1,011.5 | | | 276.9 |
| 300, budget 640 MiB (18 tiles of 17) | 356.1 | | | 113.6 |

Varying policies (10 paths, 372 months):

| Policies | Aggregate-only | Seriatim | Seriatim before | Projection agg / ser / before |
|---:|---:|---:|---:|---|
| 1,000 | 185.8 | 186.2 | 182.0 | 0.43 / 0.43 / 0.44 |
| 10,000 | 224.5 | 231.8 | 223.5 | 1.71 / 1.91 / 1.61 |
| 100,000 | 332.1 | 395.7 | 555.9 | 16.5 / 17.1 / 16.8 |

Temporary disk:

| Case | Peak MiB | Temporary disk MiB | Report bytes |
|---|---:|---:|---:|
| 100,000 Parquet policies x 10 paths, aggregate-only | 264.4 | 32.5 | 7,514,614 |
| same, seriatim | 327.1 | 85.9 | 97,137,327 |
| same, seriatim, before | 319.0 | 85.9 | 97,137,327 |
| 2,000 policies x 4 paths x 60 months, detail | 619.1 | 415.4 | 582,174,496 |
| same, before | 1,007.3 | 0.0 | 582,174,496 |

Reading the numbers:

- Before, the partials grew with paths x blocks (1.08 GiB at 300 paths); now the
  window holds about 64 MiB of partials or one block, so a 300-path seriatim run
  peaks at 660 MiB and the aggregate-only run at 501 MiB. Peak memory barely moves
  with policies on the aggregate-only route (186 to 332 MiB from 1,000 to 100,000
  policies; the remainder is the in-memory CSV book).
- The 32.5 MiB left on the aggregate-only Parquet run is the prepared policy book
  that input checking stages in `avk-policies-*` (unchanged by this work); the
  53.4 MiB of spilled policy slices is gone.
- Detail: the 415 MiB is three of the four paths' rows held as fragments until the
  first path's rows are written (three quarters of the 582 MB file). Memory falls
  from 1,007 to 619 MiB because each path's rows are formatted separately; wall
  rises from 1.46 to 1.92 s for the copy.
- A memory budget trades time for memory: 18 tiles cut the 300-path peak from 501
  to 356 MiB and cost 27% more projection time (each tile recomputes the
  scenario-independent columns and has fewer work items).
- The planner's estimates run above the measured peaks by 280 to 430 MiB (792 vs
  501, 952 vs 660, 1,440 vs 1,011, 661 vs 396 MiB), mostly because the fixed
  allowance is 512 MiB against a measured TERM baseline of 170 to 190 MiB. For the
  planning target (100,000 policies x 1,000 paths x 372 months, aggregate-only, Parquet
  book) the estimate is 1.44 GiB in one tile.

Raw JSON lines are kept outside the repository with the worker's measurement files.

## Open problems

- Projection time is not bounded by this work: 1,000 paths x 10,000 policies took
  277 s of projection on 8 threads.
- The multi-tile route recomputes scenario-independent columns per tile; a cache of
  them per block would cut the cost of small tiles.
- Input staging of a Parquet policy book still spools the prepared book to a
  temporary folder (about 325 bytes per policy); it is outside the projection and
  output budget.
- The memory estimate is deliberately conservative for TERM; products with larger
  kernels and tables (UNIT_LINKED, PARTICIPATING) were not measured here.
