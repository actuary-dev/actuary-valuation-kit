# Performance and the supported envelope

This page lists the largest multi-path (stochastic) valuations measured on the reference
laptop, what they cost in time, memory and disk, and how to reproduce the measurements.
The figures describe one machine, measured while other work shared it. They are not a
guarantee for another computer. Treat them as an upper bound on what is known to finish,
and rerun the harness on your own hardware before relying on them.

## Check repeated paths

For aggregate totals, AVK can calculate one path when every path in a tile has
identical values for all inputs the formulas read. Each path keeps its own starting
total and receives additions in block order. A tile with two equal paths and one
different path still calculates all three. Policy detail and block exports also
calculate every path. The measurements below do not establish a general speed gain.

To time a full valuation, run
`python scripts/measure_release.py --paths 3 --modes aggregate --pattern identical`.
Repeat with `mixed` and `distinct` on the same machine. Compare warm runs.

With `--policies 3072 --term 5 --threads 3`, the median of three warm TERM
valuations was 3.66 seconds for identical paths, 2.83 seconds for mixed paths
and 2.70 seconds for distinct paths. Other work ran at the same time, including
another valuation during the identical case. These times include writing totals
and scenario summaries. Repeat on an idle machine before drawing conclusions.

## Reference machine and workload

- 13th Gen Intel Core i7-13620H (6 performance and 4 efficiency cores, 16 threads),
  24 GB of memory, Windows 11, on mains power. About 7 GB of memory was free during the
  large runs. Other processes shared the machine, so speed sign-off needs a rerun on an
  idle machine.
- Python 3.14.3 with Polars 1.44.2, NumPy 2.5.3 and Numba 0.67.0 (llvmlite 0.49.0).
- `NUMBA_NUM_THREADS=8`, `Batch_Size` 8,192, 372 projection months (31 years).
- Books are generated demo books (invented data, seed 209), held as CSV. Paths are a
  supplied Parquet file of equally weighted paths: path 1 is the product's deterministic
  scenario, and the others shift its rates (and, for UNIT_LINKED, its large-cap equity
  returns) by small fixed-seed amounts. UNIT_LINKED funds grow with each path's returns.
- Every multi-path run also writes a scenario summary (mean, 50th and 99.5th percentiles,
  CTE 90).
- *Aggregate-only* means `Output_Request: {Aggregate_Only: true}`, which writes the
  aggregate output and the scenario summary. *Standard* also writes the per-policy
  summary (one row per policy and path).
- Times are seconds from reading the run file to the last written file, measured inside
  a fresh process. They are the best of two warm runs unless a single run is noted.
  Memory is the process's own peak working set. Temporary disk is the high-water size of
  the run's temporary folder.

## Supported envelope

| Product | Policies | Paths | Output | Time | Peak memory | Temporary disk | Written |
|---|---:|---:|---|---:|---:|---:|---:|
| TERM | 100,000 | 1,000 | aggregate-only | 6.7 min (one run) | 1.10 GiB | 0 | 473 MB |
| TERM | 10,000 | 1,000 | standard | 47 s (one run) | 1.37 GiB | 0 | 1.38 GB |
| TERM | 10,000 | 1,000 | aggregate-only | 40 s (one run) | 1.04 GiB | 0 | 474 MB |
| TERM | 100,000 | 10 | standard | 5.9 s | 409 MiB | 0 | 97 MB |
| UNIT_LINKED | 1,000 | 1,000 | aggregate-only | 92 s (one run) | 1.98 GiB | 0 | 1.35 GB |
| UNIT_LINKED | 1,000 | 100 | standard | 11.9 s | 587 MiB | 0 | 157 MB |
| UNIT_LINKED | 10,000 | 10 | standard | 18.8 s (one run) | 431 MiB | 0 | 36 MB |

The first row is the planning target for this release: 100,000 policies, 1,000 paths and
372 months in aggregate-only mode within 4 GiB of memory. It finished in about a quarter
of that memory.

A first run on a computer, or after an upgrade, also compiles the product's kernel: about
0.6 s for TERM, 1.1 s for PARTICIPATING and 3.3 s for UNIT_LINKED. The compiled kernel is
cached on disk. A product's first run with several paths compiles a second form of its
kernel, which takes about as long and is not covered by `avk compile`.

An IFRS 17 or capital run reads fewer columns, so it compiles a kernel of its own. Build
exactly what one run file needs ahead of time:

```sh
avk compile --run run.json
```

## Estimate a run before starting it

```sh
avk estimate run.json --history runs
```

`--history` names the folders that hold earlier outputs. Each run writes its size and its
stage seconds to `run_record.json`. The estimate uses completed runs with the same run type,
products, term, options, batch size, formulas, thread count and processor type. Policies,
paths, rates, dates and file names may differ. Split jobs are left out. It gives a
range and says how many runs it rests on. The range comes from predicting each recorded run
from the others, using the larger of predicted-to-actual and actual-to-predicted ratios.
History must match the engine version and come from runs without diagnostics. The range
is wide when there are fewer than three runs or one size. When no such
run is on record the command gives no time. Compiling is reported apart from running. The
command checks the inputs first, as a run does. It treats a cached driver it cannot
open for reading as unavailable. Other work on the computer is not allowed for.

Checked on one Windows laptop with nine demo runs of 16 to 65 seconds, each larger than the
three recorded runs it was estimated from:

| Run | Times the largest recorded run | Actual time above the estimate |
|---|---|---|
| PARTICIPATING | 1.5 to 2.5 | 1% to 3% |
| UNIT_LINKED | 1.5 to 3.8 | 8% to 11% |
| TERM with a row per policy and month | 1.4 to 3.3 | 18%, 31% and 46% |

Every run stayed inside its range, and every one took longer than its estimate. For a run well
above the recorded sizes, above all one that writes policy months, plan with the high figure.

## How cost grows

- **Time** grows with policies times paths. A TERM policy-path costs about 4
  microseconds over 372 months on 8 threads (40 s for 10,000 x 1,000, 402 s for
  100,000 x 1,000). A UNIT_LINKED policy-path costs about 90 to 190 microseconds (92 s
  for 1,000 x 1,000, 19 s for 10,000 x 10): with few paths, checking the book and the work
  that all paths share weigh more. Projection is 83% or more of the runs with 1,000 paths.
- **Memory** depends on the book, the output columns, the months and the paths held
  together. Before projecting, Valuation and Sensitivities check every product and case.
  The plan counts shared inputs once, adds the arrays and output frames held together
  and takes the highest estimate across sequential stages. Scenario summaries retain
  scores for all paths. A streamed book uses whole blocks of 1,024 policies for parallel
  work when space permits. The last block can be shorter. `Batch_Size` still controls
  reporting and diagnostics.
- **Limits** come from `Memory_Budget_MiB` when specified, otherwise from total physical
  memory and any detected Linux cgroup limit. Low available memory produces a warning
  in `run_record.json` only. AVK reduces path tiles and streamed chunks where possible.
  A request that cannot fit, including one that needs too many open files, stops before
  projection. A split checks the largest shard of each product and the combine separately.
  Local workers also check their combined memory before starting several processes.
- **Temporary disk** includes the prepared Arrow copy of a Parquet book (about 325 bytes
  per policy in these measurements). Free space is sampled after staging. The declared
  `Disk_Budget_MiB` covers additional scratch space for slices and monthly rows waiting
  for earlier paths. Typed jobs also hold those rows in Arrow form. Output files accumulate
  across cases and products. When both folders share a drive, AVK adds the output and
  scratch requirements. It refuses for free space only if the low estimate exceeds it.
- **Checking the estimate** is possible in the run record under `resources`. Sizes are
  in bytes. The record includes limits, stages, tile and chunk sizes, warnings and the
  process peak working set where available. The peak can include earlier work in the
  same process. `excess` shows how far it exceeded the estimate. Compression, formatting,
  paging and supplemental reports can change actual usage.
- **Written bytes** grow with paths: the aggregate output is one row per path and month,
  and the per-policy summary one row per policy and path (about 89 bytes for TERM and
  134 bytes for UNIT_LINKED). The scenario summary does not grow with paths.

| Product | Policies | Aggregate output per path | Per-policy summary per path | Scenario summary |
|---|---:|---:|---:|---:|
| TERM | 10,000 | 471 KB | 894 KB | 2.8 MB in all |
| UNIT_LINKED | 1,000 | 1.34 MB | 134 KB | 9.4 MB in all |

Writing the per-policy summary took 6% of a 10,000-policy, 1,000-path TERM run (2.9 s of
47 s) and less elsewhere, so aggregate-only mainly saves disk and memory, not time.

## Choosing settings

- Ask for `Aggregate_Only` when you need portfolio results only. For 10,000 TERM policies
  and 1,000 paths the files are a third of the size and peak memory a quarter lower.
- `Memory_Budget_MiB` splits the paths into tiles when the estimate exceeds the budget;
  each tile repeats the scenario-independent work, so a smaller budget costs time.
- PARTICIPATING runs, grid reports and diagnostics keep every path in one tile.
- Results do not depend on the number of threads, the batch size or the tiles. Only
  8 threads were measured here.

## What changed in this release

The projection now computes eight policies at once with the processor's vector
instructions. It used to compute one policy at a time, so a run with one path used no vector
instructions at all. The formulas, their order and the order in which policies are added are
the same, and the earlier scalar kernel stays in the code as the test reference. The
Valuation, Cases, StressCapital and IFRS 17 runs of all 11 demo products, 1,000 policies
each, wrote 131 files with the earlier code and the same bytes with this one. NaN values now
always have the same bits, whichever code produced them.

One path, 16 threads, best of six warm runs taken in turn with the earlier code. The
projection is timed inside the run:

| Run | Projection before | Projection after | Factor | Whole run before | Whole run after | Factor |
|---|---:|---:|---:|---:|---:|---:|
| TERM, 10,000 policies | 0.40 s | 0.06 s | 6.5 | 0.88 s | 0.55 s | 1.6 |
| TERM, 100,000 policies | 3.11 s | 0.51 s | 6.1 | 3.74 s | 1.13 s | 3.3 |
| UNIT_LINKED, 1,000 policies | 1.58 s | 0.24 s | 6.5 | 3.78 s | 2.37 s | 1.6 |

Checking the inputs took longer than projecting them in the two smaller runs: 0.37 s for TERM and
1.6 s for UNIT_LINKED, before and after. That step has become faster since, so whole runs now take less
than in this table: see [run times](run-times.md).

The first run, with an empty kernel cache:

| Run | Before | After | Factor |
|---|---:|---:|---:|
| TERM, 10,000 policies | 13.9 s | 1.4 s | 9.9 |
| PARTICIPATING, 1,000 policies | 33.4 s | 2.2 s | 15 |
| UNIT_LINKED, 1,000 policies | 116.3 s | 5.7 s | 20 |

Many paths, 8 threads, both versions measured on the same day:

| Run | Before | After | Factor |
|---|---:|---:|---:|
| TERM, 10,000 policies x 1,000 paths, aggregate-only | 148.5 s | 40.4 s | 3.7 |
| TERM, 100,000 policies x 10 paths, standard | 17.3 s | 5.9 s | 2.9 |
| UNIT_LINKED, 1,000 policies x 100 paths, standard | 71.4 s | 11.9 s | 6.0 |
| UNIT_LINKED, 10,000 policies x 10 paths, standard | 77.5 s | 18.8 s | 4.1 |

Three further ideas were measured and left out:

- **Stopping a policy when its cover has ended.** Eight policies run together, so they stop
  with the last of them. In input order that leaves 88% of the TERM months and 68% of the
  UNIT_LINKED months, so the projection could be at most 1.1 and 1.5 times faster.
- **Sharing work between cases.** A mortality or lapse stress changes 80% to 89% of the
  columns of the four products examined, so little is left to share.
- **Computing only the columns a Valuation writes.** Its outputs need almost every column: TERM
  gained nothing, UNIT_LINKED 8% and PARTICIPATING 20%. Capital, IFRS 17 and
  technical-provision runs already compute only what they read.

## Reproduce

From the project root, with the development environment installed:

```sh
uv run python scripts/measure_release.py --product TERM --threads 8 \
    --policies 10000 --paths 1 10 100 1000 --modes standard aggregate --repeats 3 --cold
uv run python scripts/measure_release.py --product TERM --threads 8 \
    --policies 100000 --paths 1000 --modes aggregate --repeats 1
uv run python scripts/measure_release.py --product UNIT_LINKED --threads 8 \
    --policies 1000 --paths 1 10 100 --modes standard aggregate --repeats 3 --cold
uv run python scripts/measure_release.py --product TERM --threads 8 \
    --policies 10000 --paths 100 --modes aggregate --repeats 1 --split
```

Each line of output is one JSON record: the host, then one record per run with its stage
seconds (`stage_validation`, `stage_compile`, `stage_lowering`, `stage_projection`,
`stage_measurement`, `stage_writing`), the seconds spent reading and hashing inputs and
formatting the per-policy summary, peak memory, temporary disk and bytes written. `--split`
also divides projection time into scenario-independent work, scenario-dependent work and
the reduction into path totals. `--source <checkout>/src` measures another version of the
code on the same workload. Run the large cases one at a time, with nothing else heavy
running, and check that the free memory exceeds the expected peak first.
