# Performance and the supported envelope

This page lists the largest multi-path (stochastic) valuations measured on the reference
laptop, what they cost in time, memory and disk, and how to reproduce the measurements.
The figures describe one machine, measured while other work shared it. They are not a
guarantee for another computer. Treat them as an upper bound on what is known to finish,
and rerun the harness on your own hardware before relying on them.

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
  a fresh process. They are the best of three warm runs unless a single run is noted.
  Memory is the process's own peak working set. Temporary disk is the high-water size of
  the run's temporary folder.

## Supported envelope

| Product | Policies | Paths | Output | Time | Peak memory | Temporary disk | Written |
|---|---:|---:|---|---:|---:|---:|---:|
| TERM | 100,000 | 1,000 | aggregate-only | 18.5 min (one run) | 1.08 GiB | 0 | 473 MB |
| TERM | 10,000 | 1,000 | standard | 104 s (one run) | 1.32 GiB | 0 | 1.38 GB |
| TERM | 10,000 | 1,000 | aggregate-only | 99 s | 1.00 GiB | 0 | 474 MB |
| TERM | 100,000 | 10 | standard | 12.1 s | 395 MiB | 0 | 97 MB |
| UNIT_LINKED | 1,000 | 1,000 | aggregate-only | 9.0 min (one run) | 1.94 GiB | 0 | 1.35 GB |
| UNIT_LINKED | 1,000 | 100 | standard | 48 s | 592 MiB | 0 | 157 MB |
| UNIT_LINKED | 10,000 | 10 | standard | 55 s | 483 MiB | 0 | 36 MB |

The first row is the planning target for this release: 100,000 policies, 1,000 paths and
372 months in aggregate-only mode within 4 GiB of memory. It finished in about a quarter
of that memory.

A first run on a computer, or after an upgrade, also compiles the product's kernel: about
26 s in total for TERM and 3.7 min for UNIT_LINKED before the first projection starts. The
compiled kernel is cached on disk, so later runs start in under half a second.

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

- **Time** grows with policies times paths. A TERM policy-path costs about 10 to
  11 microseconds over 372 months on 8 threads (99 s for 10,000 x 1,000, 1,111 s for
  100,000 x 1,000). A UNIT_LINKED policy-path costs about 470 to 560 microseconds (47 s
  for 1,000 x 100, 56 s for 10,000 x 10). Projection is 95% or more of a large run;
  reading, checking and writing take a few seconds.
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

Writing the per-policy summary took 3.3% of a 10,000-policy, 1,000-path TERM run (3.4 s of
104 s) and less elsewhere, so aggregate-only mainly saves disk and memory, not time.

## Choosing settings

- Ask for `Aggregate_Only` when you need portfolio results only. For 10,000 TERM policies
  and 1,000 paths the files are a third of the size and peak memory a quarter lower.
- `Memory_Budget_MiB` splits the paths into tiles when the estimate exceeds the budget;
  each tile repeats the scenario-independent work, so a smaller budget costs time.
- PARTICIPATING runs, grid reports and diagnostics keep every path in one tile.
- Results do not depend on the number of threads, the batch size or the tiles. Only
  8 threads were measured here.

## What changed in this release

Multi-path projection used to spend most of its time adding each policy's values into
the path totals, because each thread's working set (its scenario scratch and its share of
the partial sums) was larger than its cache. Each thread now adds into a buffer laid out
like its scratch, scenario-independent columns are added once per policy for every path,
and the number of scenarios computed together is chosen so that scratch and buffer stay
in cache. Every output is bit-for-bit what the earlier code wrote; the tests compare
against the earlier kernel.

| Run (aggregate-only) | Before | After |
|---|---:|---:|
| TERM, 10,000 policies x 1,000 paths | 250.5 s | 98.9 s |
| TERM, 10,000 policies x 100 paths | 25.2 s | 11.2 s |
| TERM, 100,000 policies x 10 paths | 14.5 s | 12.5 s |
| UNIT_LINKED, 1,000 policies x 100 paths | 46.6 s | 47.2 s |

UNIT_LINKED gains nothing yet: most of its time goes to computing its 1,643
scenario-dependent columns, not to adding them up. Two thirds of its projected
policy-months fall after the policy has ended; skipping them exactly is the next
candidate.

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
