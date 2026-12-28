# Run times

How long whole runs take on one laptop, and how to repeat the measurement on yours. A whole
run goes from the run file to the last written file: reading, checking, projecting, measuring
and writing. For runs with many scenario paths, see [Performance](performance.md).

## Measured

| Run | Before | Step 1 | This version |
|---|---:|---:|---:|
| TERM, 100,000 policies, valuation | 4.34 s | 2.68 s | 0.57 s |
| UNIT_LINKED, 1,000 policies, valuation | 4.19 s | 1.80 s | 0.54 s |
| TERM, 10,000 policies, IFRS 17 measurement | 4.90 s | 0.91 s | 0.51 s |
| UNIT_LINKED, 1,000 policies, IFRS 17 measurement | 8.43 s | 1.34 s | 0.80 s |
| TERM, 1,000 policies, IFRS 17 roll-forward | 2.02 s | 0.81 s | 0.49 s |
| TERM, 10,000 policies, IFRS 17 roll-forward | 7.87 s | 1.90 s | 0.99 s |
| TERM, 100,000 policies, stress capital | 19.42 s | 9.42 s | 2.15 s |
| UNIT_LINKED, 1,000 policies, stress capital | 8.83 s | 5.09 s | 0.55 s |
| TERM, 10,000 policies, cases | 1.54 s | 0.68 s | 0.31 s |

The first run on a computer also compiles the product's kernel:

| First run, empty kernel cache | Before | Step 1 | This version |
|---|---:|---:|---:|
| TERM, 1,000 policies, valuation | 12.96 s | 12.36 s | 0.88 s |
| UNIT_LINKED, 1,000 policies, valuation | 117.34 s | 120.78 s | 5.78 s |

- *Before* is commit `37376d7`. *Step 1* reads, checks, measures and writes faster. *This version* also
  computes eight policies at once, with the vector instructions of the processor (the vector kernel).
- The figures were measured on 25 December 2026, just before the vector kernel was merged. They hold for
  the computer below. The vector kernel has never been run on a Mac.
- Each figure is the best of six runs: two processes for each version, taken in turn, with four
  runs each, of which the first does not count. The first-run figures are one run each.
- All versions wrote the same bytes in every file of every run.
- The computer: 13th Gen Intel Core i7-13620H (6 performance and 4 efficiency cores, 16
  threads), 24 GB of memory, Windows 11, Python 3.14. The books are generated demo books of
  invented data. Other programs were open, so expect other figures on another day.

## Many scenarios

| Run, aggregate results only | Before | This version | Peak memory |
|---|---:|---:|---:|
| TERM, 1,000 policies x 1,000 scenarios | 14.8 s | 4.3 s | 1.1 GB |
| TERM, 10,000 policies x 1,000 scenarios | 116.5 s | 30.4 s | 1.1 GB |
| UNIT_LINKED, 1,000 policies x 100 scenarios | 55.4 s | 6.3 s | 0.6 GB |
| UNIT_LINKED, 1,000 policies x 1,000 scenarios | | 51.4 s | 2.0 GB |
| UNIT_LINKED, 10,000 policies x 1,000 scenarios | | 451.5 s | 2.1 GB |
| PARTICIPATING, 1,000 policies x 100 scenarios | 16.2 s | 5.4 s | 0.5 GB |
| UNIVERSAL_LIFE guarantee cost, 1,000 policies x 1,000 scenarios | 50.1 s | 14.2 s | 1.0 GB |

Measured on 26 December 2026. *Before* is again commit `37376d7`, and an empty cell was not measured.
The runs with 10,000 policies and those of UNIT_LINKED ran once, the others twice, with the better
time shown.

## A large book

A TERM book read from a Parquet file, checked, projected and written, one scenario, on 26 December 2026:

| Policies | Time | Peak memory |
|---:|---:|---:|
| 1,000,000 | 10.1 s | 0.33 GB |
| 3,000,000 | 27.4 s | 0.51 GB |

The book is never held in memory as a whole. The peak lasts less than a second, in a check just
before the projection; during the projection the two runs hold 0.27 GB and 0.31 GB.

## Repeat it

From the project root, with the development environment installed:

```sh
uv run python scripts/measure_runs.py
```

This writes the books to a temporary folder, runs each of the nine kinds of the first table and
prints it. `scripts/measure_release.py` measures runs with many scenarios.
To compare with an earlier version, check it out beside this one and name both source folders:

```sh
git worktree add ../earlier 37376d7
uv run python scripts/measure_runs.py --source before=../earlier/src --source now=src --first
```

The script stops if two versions write different files. `--first` adds the runs with an empty
kernel cache, `--only "roll-forward"` keeps the runs whose name contains that text, and
`--work FOLDER` keeps the books for the next time. Close other programs first,
because a build or a test run in the background slows every figure.
