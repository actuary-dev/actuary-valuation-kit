# Performance review: tests, engine and environment (2026-11-30)

Branch `claude/ul-perf-review-bd472e`, cut from `feature/unit-linked` at e2829ed.
Commits: d6ef7df (shared 10k test runs), 8422060 (engine). Measured on the 16-thread,
23.6 GB laptop between 20:00 and 01:00, partly while the P6b worker and the orchestrator
were active. Every number below comes from this machine unless the source says
otherwise.

## Summary

- **Implemented, committed, byte-identical:**
  - StressCapital projects several 1,024-policy blocks per call (#1).
  - The regression tests share one set of 10k CSV runs (#2).
  - StressCapital compiles a kernel restricted to its capital sources (#3).
  - Kernels compile one parallel driver instead of two (#4).
- **Biggest measured savings, all paired runs:**
  - UNIT_LINKED 10k capital is 5.6× faster (182 s → 33 s).
  - Shared 10k runs save about 7 minutes per default suite (TERM's 7 cases: 201 s → 93 s).
  - Every cold compile is 13% shorter (whole UNIT_LINKED: 162.5 s → 141.0 s).
- **Expected default suite:** about 9 minutes less than the 32-minute P5 run. Not yet
  measured as a whole suite.
- **Largest open opportunity:** the same multi-block projection in the IFRS 17 runs
  (proposal P1, for `ifrs17.py`). TERM measurement and roll-forward spend 57–60% of their
  time in one-block calls. UNIT_LINKED measurement and roll-forward should roughly halve.
- **Found in passing:** the UNIT_LINKED demo generator writes a different `balances.csv`
  on every generation, so its roll-forward cannot be byte-compared. A one-line fix is
  proposed.
- **Environment:** the worktree's location does not change run time. Background load
  makes absolute timings drift by up to 2× over an evening, so every comparison here is
  paired.

## Rules followed

- `tests/saved` is untouched. No tolerance changed. Formulas still compile to float64 IEEE
  code without fastmath, and measures still reduce in logical blocks of 1,024 policies.
- No edits to `src/avk/products/unit_linked/*`, `scripts/generate_ul_fund_slots.py`,
  `tests/unit_linked/*` or `src/avk/runs/ifrs17*.py`. The proposals for them are below.
- One measurement process at a time, under a watchdog (`guard.py` in the session
  scratchpad). It starts a run only with at least 4.5 GiB available and kills it below
  2 GiB. UNIT_LINKED compiles start only while no `C:\avkwt\p6b` Python process is alive.
  This follows the orchestrator's revised thresholds. The original 6 GB rule could not be
  met: available RAM stayed at 4.3–5.0 GiB even while the worker ran no Python. See
  "Memory on this laptop".
- No subagents, no `superpowers:*` skills, no Windows or OneDrive setting changed.

## Ranked opportunities

Savings are per default-suite run unless stated. "Implemented" means committed on this
branch, with the evidence listed.

| # | Opportunity | Evidence (measured) | Expected saving | Risk | Status |
|---|---|---|---|---|---|
| 1 | StressCapital projects many 1,024-policy blocks per call instead of one | A one-block call runs on one thread: 60 calls took 6.4 s of a 8.2 s 10k TERM capital run. Multi-block calls: 1.19 s → 0.49 s per projection, grids identical. TERM capital 10.2 s → 2.4 s; UNIT_LINKED 10k capital 123 s → 27.1 s (with #3). Paired and warm: UNIT_LINKED 189.8 s and 174.5 s → 31.5 s and 34.0 s (5.6×); TERM pytest case 9.6 s → 2.5 s | Suite: about 95 s on `test_public_10k_unit_linked[capital]` and about 7 s on each of 15 traditional capital runs (≈ 105 s). Production: 4–6× on every capital run | Low: grids are per policy, every reduction still runs block by block; diagnostics keep one block per call | Implemented |
| 2 | Share the 10k CSV runs between `test_public_10k` and `test_parquet_product_bytes` | The Parquet test re-ran the same 5 CSV runs per product and batch size: 50 of 125 complete 10k runs were duplicates. P5 log: 10 Parquet cases took 71–86 s each (about 800 s), half of it CSV runs. Paired, back to back: the 7 TERM cases of both modules took 93 s on this branch and 201 s at e2829ed; each Parquet case 32 s instead of 74–75 s | About 7 min of 32 (TERM 87 s, five traditional products) | Low: same runs, same comparisons; each batch size writes its own Parquet folder | Implemented |
| 3 | Restricted kernels for StressCapital | Capital sources need 416 of 1,276 UNIT_LINKED columns and 71 of 150 TERM columns. TERM capital 10.2 s → 7.7 s on restriction alone | Included in #1 for UNIT_LINKED. Costs one extra cold compile per product and identity: UNIT_LINKED 60 s with two drivers at 21:09, of which #4 removes the 14.4 s `run_aggregate` share; TERM 10.2 s | Low: kept columns are emitted from the same formulas in the same order; outputs byte-identical | Implemented |
| 4 | One compiled driver instead of two | Numba re-optimizes the linked stage code for each top-level function. Restricted UNIT_LINKED compile: `run_aggregate` 14.4 s + `run_rows` 14.2 s of 60 s. TERM cold compile 15.9 s → 13.7 s. Whole UNIT_LINKED kernel, paired (base, new, new, base): 164.3 s and 160.7 s with two drivers, 139.5 s and 142.5 s with one; `run_aggregate` was 25–26 s of it | About 13% of every cold UNIT_LINKED compile: about 14 s per kernel at the brief's 107 s, two kernels per formula change. 2.2 s per traditional kernel | Low: the aggregate path runs the same accumulation code; every kernel identity changes once | Implemented |
| 5 | IFRS 17 runs project one block per call (same pattern as #1) | 10k TERM measurement: 20 one-block calls take 4.6 s of 8.1 s; roll-forward: 46 calls take 11.6 s of 19.4 s | About 2.5 s and 6.5 s per traditional run (≈ 30 runs in the suite, ≈ 4 min); UNIT_LINKED measurement 25 s and roll-forward 63 s should drop by half or more | Low (same argument as #1) | Proposed (`ifrs17.py` is off-limits) |
| 6 | Restricted kernel for IFRS 17 runs | `IfrsUnitLinked` measurement reads 440 of 1,289 columns (34%). Traditional products read 85–90%, so little gain there | UNIT_LINKED measurement and roll-forward projection about 2–3× cheaper on top of #5 | Low | Proposed |
| 7 | Keep virtual environments out of OneDrive | 5 worktree `.venv` folders inside OneDrive: 93,000 files, 4.2 GB. OneDrive.exe had used 10,052 CPU-seconds. Listing them took over 2 minutes. Files of the newest venv were still unsynced after an hour. Import time is unaffected: 2.57 s from OneDrive vs 2.46 s locally (median of 6). Same commit, 10k TERM, all five modes, alternating: 57.9 s and 62.1 s from OneDrive, 61.3 s and 60.4 s from `C:\avkwt` | None measurable per run. The cost is background CPU: `OneDrive.Sync.Service` averaged 0.37 cores over ten hours | None to results | Proposed (user setting) |
| 8 | Defender exclusions for kernel cache and temp folders | MsMpEng held 536 MB; exclusions could not be read without admin rights | Not measured | Security trade-off: user decision | Proposed |
| 9 | Record per-test durations in every suite run | The orchestrator's suite runs `pytest -q` without `--durations`; the only durations available are the top 12 in old worker logs | None directly; it makes the next review cheap | None | Proposed |
| 10 | Faster `pv` in IFRS 17 measures | `pv` takes 1.4 s of 10k TERM measurement and 3.4 s of roll-forward. A transposed numpy version and a Numba loop are bit-identical, but the transpose is 1.6× slower and the Numba loop 1.1× slower with shared rates (2× faster with per-policy rates). Division throughput bounds it | None worth the code | — | Rejected after measuring |

## Details and evidence

### 1. StressCapital multi-block projection (implemented)

`StressCapital._product` looped over logical blocks and called `project` once per block for
the base and once per revaluation stress. The drivers parallelise over (scenario tile,
logical block), so a one-block call runs on one thread. cProfile of a 10k TERM capital
run (baseline code): 60 `project` calls, 6.38 s of 8.24 s.

The change projects a chunk of whole blocks per call: base sources and each revaluation's
`bel_pp`. Then it runs the unchanged per-block body on row slices of those grids, so
every `np.nansum`, slice and diagnostic append happens block by block in the same order.
The chunk is `min(threads, CHUNK_BYTES // per-block grid bytes)` blocks, with
`CHUNK_BYTES` = 512 MiB. Diagnostic runs keep one block per call, because their batches
carry every kernel column.

| Run (10k, warm kernel) | Before | After |
|---|---|---|
| TERM capital | 10.2 s | 2.4 s (3.1 s first run in a process) |
| UNIT_LINKED capital | 123 s (orchestrator, P5 log) | 27.1 s |
| UNIT_LINKED capital, paired (base, new, base, new, 00:50–00:58) | 189.8 s, 174.5 s | 31.5 s, 34.0 s |

Both sides of the paired runs were exactly equal to the saved capital tables.

Peak private memory of the TERM capital run fell from 1.71 GiB to 1.11 GiB.

### 2. Shared 10k runs in the regression tests (implemented)

`tests/regression/conftest.py` adds a session fixture, `demo_runs`. It generates each
product's 10,000-policy book (seed 209) once and runs each mode at most once.
`test_public_10k` and `test_public_10k_unit_linked` verify those outputs against the
saved tables. `test_parquet_product_bytes` compares its Parquet runs with the same
outputs.

Paired TERM selection (`test_public_10k` and `test_parquet_product_bytes`, `-k TERM`), run
back to back at 22:34:

| Test | e2829ed | This branch |
|---|---|---|
| `test_parquet_product_bytes[3073-TERM]` | 73.9 s | 32.4 s |
| `test_parquet_product_bytes[8192-TERM]` | 75.0 s | 31.3 s |
| `test_public_10k[TERM-capital]` | 9.6 s | 2.5 s |
| The other four `test_public_10k[TERM-*]` | 29.4 s | 26.8 s |
| Session | 200.9 s | 93.1 s |

About 21 s of the 108 s saved comes from #1 (one capital run in `test_public_10k` and
one Parquet capital run per batch size). The other 87 s comes from sharing. Over the
five traditional products that is about 7 minutes per default suite. UNIT_LINKED has no
Parquet case, so for it only the shared book counts: three fewer book generations,
under 2 s.

### 3. Restricted kernels (implemented)

`avk.model.compiler.restrict(ir, roots)` keeps the roots and every column they read, at
any month offset. Passes keep their order and direction and members keep their order.
Bindings and the manifest are kept whole, so the restricted kernel takes exactly the
whole kernel's inputs (same fields, tables, keymaps, parameters, scenario variables and
curves). Each kept column is emitted from the same formula text over the same values.
`compile_product`, `emit_product` and `product_kernel` take `outputs=`.

| Product | Columns, whole → capital | Generated lines |
|---|---|---|
| TERM | 150 → 71 | 959 → 667 |
| ACCIDENTAL_DEATH_RIDER | 165 → 79 | 1109 → 718 |
| CRITICAL_ILLNESS_RIDER, DISABILITY_RIDER | 179 → 96 | 1137 → 823 |
| CREDIT_LIFE | 155 → 72 | 1055 → 735 |
| UNIT_LINKED | 1276 → 416 | 5911 → 2471 |

The run record of a StressCapital run now lists the restricted kernel's identity. With
diagnostics requested it lists the whole kernel's identity, and the outputs are the same
bytes (tested).

### 4. One compiled driver (implemented)

Cold compile breakdown (Numba compile events, exclusive time per function, fresh cache):

| Kernel | Stage functions | `run_aggregate` | `run_rows` | `project_one` | Total |
|---|---|---|---|---|---|
| TERM whole, two drivers | 8.4 s | 2.6 s | 3.2 s | 0.6 s | 15.9 s |
| TERM whole, one driver | 8.8 s | — | 3.2 s | 0.7 s | 13.7 s |
| UNIT_LINKED capital (416 columns), two drivers | 27.7 s | 14.4 s | 14.2 s | 2.2 s | 60.0 s, peak 0.91 GiB |
| UNIT_LINKED capital, one driver (00:29, slow window) | 44.1 s | — | 25.6 s | 3.6 s | 74.9 s, peak 0.95 GiB |
| UNIT_LINKED whole (1,276 columns), two drivers, e2829ed, paired | 104.7 / 101.0 s | 26.5 / 25.2 s | 25.2 / 26.5 s | 5.7 / 5.9 s | 164.3 / 160.7 s, peak 1.15 GiB |
| UNIT_LINKED whole, one driver, paired | 105.4 / 108.0 s | — | 26.5 / 26.9 s | 6.0 / 6.0 s | 139.5 / 142.5 s, peak 1.14 GiB |
| UNIT_LINKED whole, one driver (22:38, fast window) | 72.9 s | — | 17.5 s | 4.1 s | 95.9 s, peak 1.10 GiB |

The paired rows ran back to back between 00:31 and 00:41 in the order base, new, new,
base, each in a fresh cache. One driver saves 21.5 s of 162.5 s on average (13%). The
same compile took 95.9 s at 22:38, so absolute times swing by half with the drift
described under "Environment". The 13% is the number to use.

Generated source: the whole TERM kernel at e2829ed and on this branch are identical
apart from the removed `run_aggregate` function and its `njit` line, so per-call
projection cost is unchanged.

Aggregate-only projections now call `run_rows` with empty grid and slice rows. The
accumulation code is the one both drivers shared. `EMITTER` is now `avk-emitter-3`.

### 5–6. IFRS 17 (proposals, see the off-limits section)

### 7. Environment

**Project location.** Same commit (8422060), 10k TERM, all five modes, run alternately
from the OneDrive worktree and from `C:\avkwt\perf`:

| Round | OneDrive | `C:\avkwt` |
|---|---|---|
| 1 | 57.9 s | 61.3 s |
| 2 | 62.1 s | 60.4 s |

There is no difference beyond noise. Imports took 2.57 s vs 2.46 s, and `uv sync` 20.6 s
vs 24.5 s. Where the worktree lives does not slow a run.

**Background load.** OneDrive keeps five worktree `.venv` folders in sync: about 93,000
files and 4.2 GB. `OneDrive.Sync.Service` used 13,820 CPU-seconds between 14:14 and
00:35 (0.37 cores on average). `OneDrive.exe` has used 14,177 CPU-seconds since
27 November, 4,125 of them since my first reading this evening.
`LightStudio-background` has used 15,458 CPU-seconds since 27 November. The laptop runs
the Balanced power plan on mains power.

**Drift.** The same code ran up to twice as slowly later in the evening:

- `test_parquet_product_bytes[3073-TERM]` took 32.4 s at 22:34 and 63.5 s at about 23:40.
- The 10k TERM roll-forward took 16.7 s at 22:34 and 32–35 s after 23:45.
- The restricted UNIT_LINKED compile took 60.0 s at 21:09 and 74.9 s at 00:29. Its stage
  functions, which the driver change does not touch, took 1.6× as long.

I could not tie the drift to one process. Every before/after number in this report is
therefore a paired run: back to back, base and new alternating. Absolute numbers from
different hours are not comparable, including the brief's.

**Recommendations** (user decisions; nothing was changed):

1. Keep worktree virtual environments out of OneDrive. For example, set
   `UV_PROJECT_ENVIRONMENT` to a folder under `C:\avkvenv`, or exclude `.venv` from sync.
   This removes the sync load. No run-time change is expected.
2. Pause OneDrive syncing while a suite is being timed.
3. Defender exclusions for `%LOCALAPPDATA%\avk\Cache` and the pytest temp root would stop
   on-access scans of generated kernels and 10k outputs. This was not measured (it needs
   admin rights), and it is a security trade-off.

### Memory on this laptop

Available memory with the worker idle was 4.3–5.0 GiB of 23.6 GB. Top private memory:
Firefox about 3.2 GB across its processes, Claude desktop processes about 3.2 GB, Steam's
`steamwebhelper` 1.2 GB, OneDrive 0.7 GB, Defender 0.56 GB, and memory compression
1.8 GB working set. Commit charge was 33 GB of a 68.6 GB limit. The measured runs peaked
at 1.1–2.2 GiB (10k traditional runs), 0.95 GiB (restricted UNIT_LINKED compile),
1.10–1.15 GiB (whole UNIT_LINKED compile, either driver count), 2.72 GiB (UNIT_LINKED
pytest selection) and 2.79 GiB (regression, runs and esg modules).
Closing Steam and Firefox during long builds would give the worker about 4 GB more.

## Equivalence evidence

`git diff e2829ed -- tests/saved` is empty.

| Check | Result |
|---|---|
| All five traditional products, all five modes, e2829ed vs this branch (29 CSV files each, 145 in all) | Byte-identical |
| 10k TERM capital at 1 and at 16 Numba threads, vs e2829ed | Byte-identical both times (11.5 s and 5.5 s) |
| UNIT_LINKED valuation, capital and measurement vs the saved tables, exact frame equality (no tolerance) | Exactly equal: 1 of 1, 2 of 2 and 3 of 3 tables |
| UNIT_LINKED roll-forward vs the saved tables, exact | 7 of 8 exactly equal. `IFRS17_rollforward.csv` differs in the last bits only, because each demo generation writes a different `balances.csv` (see "Finding outside the brief") |
| Generated whole TERM kernel source, e2829ed vs this branch | Identical apart from the removed `run_aggregate` |
| `tests/runs/test_restricted_kernel.py` | 3 passed |
| `test_public_10k` + `test_parquet_product_bytes`, `-k TERM` | 7 passed |
| `tests/unit_linked/test_stress_capital.py` + `test_public_10k_unit_linked` | 7 passed |
| `tests/regression tests/runs tests/esg -k "not unit_linked"` | 260 passed, 11 deselected |

## Test changes

Nothing was removed, merged, shrunk or moved to `slow`.

| Test | Change | Reason | Claims |
|---|---|---|---|
| `tests/regression/test_parquet.py::test_parquet_product_bytes[*]` (10 cases) | Reads the session's shared CSV runs instead of running them twice per product (once per batch size); each batch size writes its own `<mode>-parquet-<batch>` folder | The CSV runs were the same as `test_public_10k`'s | All kept: bytes equal per mode, batch counts, rows per batch |
| `tests/regression/test_demo_suite.py::test_public_10k[*]` (25 cases) | Product is a parametrize argument; the run comes from the shared fixture; IDs and order unchanged | Sharing with the Parquet test | All kept: audit files, inputs' hashes, saved-table parity |
| `tests/regression/test_demo_suite.py::test_public_10k_unit_linked[*]` (4 cases) | One shared book for the four modes instead of four generated books | Same book, seed and count | All kept |
| `tests/regression/test_parquet.py::parquet_config` | Optional output suffix (default unchanged) | Two batch sizes in one book folder | — |
| `tests/runs/test_restricted_kernel.py` (new, 3 tests) | Restriction keeps the closure in order with the same inputs; restricted columns equal the whole kernel's bit for bit; a StressCapital run equals the whole-kernel (diagnostics) run byte for byte | Cover the engine change | New claims |

## Proposals for the off-limits files

### P1. `src/avk/runs/ifrs17.py`: project chunks of whole blocks (opportunity #5)

`_assess` and `_portfolio_ra` call `_project_block` once per 1,024-policy block, and
`_risk_grids` calls `_grids` once per block and stress. Each call runs on one thread.
Use the same pattern as `StressCapital._product` (commit 8422060):

1. Pick `chunk = BLOCK * _blocks_per_call(len(labels), months)` (import the helper and
   `CHUNK_BYTES` from `avk.runs.stress_capital`; diagnostics keep one block per call).
2. For each chunk, call `project(kernel, inputs, request, on_batch=receive,
   aggregate=running)` once. `running` is one writable `(1, len(schema.entries), M)`
   array kept across chunks. The executor adds each logical block to it in order, so the
   totals keep the current summation order exactly. Today the code adds
   `projected.aggregate[0, i]` block by block into a zero start; passing `running`
   reproduces that sequence. Do not add a chunk's own aggregate to a running total: that
   reorders the additions.
3. Loop over the chunk's blocks with the unchanged body on row slices: `grid[name][rows]`,
   `projected.slices[0, i][lo - start:hi - start]`, `_rates(..., lo, hi)`, the
   per-block `np.nansum` and the seriatim and diagnostic streams.
4. In `_risk_grids`, project each revaluation stress once per chunk as StressCapital now
   does.

Measured basis: 10k TERM measurement spends 4.6 s of 8.1 s in 20 one-block calls, and
roll-forward 11.6 s of 19.4 s in 46. Multi-block calls are 2.4× faster on TERM, and about
4.5× faster on UNIT_LINKED capital. Expected: TERM measurement about 5.5 s and
roll-forward about 12.5 s. UNIT_LINKED measurement (25 s) and roll-forward (63 s) should
fall to roughly half or less. Verify with the saved `measurement` and `rollforward`
tables (byte comparison of the CSVs against a run at e2829ed), plus a 1-thread vs
16-thread byte comparison.

### P2. `src/avk/runs/ifrs17.py`: restricted kernel (opportunity #6)

Without diagnostics, compile `product_kernel(definition, device=..., outputs=roots)`.
`roots` resolves, like `_label` (own basis, else shared), every column the run reads:
`_measurement_names` ports, the IFRS17 output schema's entries, keys and seriatim
columns, and the capital sources when a cost-of-capital RA is configured. For
`IfrsUnitLinked` that is 24 root columns whose closure is 440 of 1,289. The kernels identity in the
run record becomes the restricted kernel's, as for StressCapital. Traditional products'
IFRS 17 runs read 135–162 of 150–179 columns, so restrict only when the closure is well
below the whole kernel (for example under 70%), to avoid an extra cold compile for little
gain.

### P3. `src/avk/runs/ifrs17.py`: portfolio cost-of-capital RA computes the risks twice

With `Aggregation: portfolio`, `_portfolio_ra` projects every block under every
revaluation stress, and then `_assess` projects them all again only to get each
policy's undiversified capital for the RA weights. Keep the per-block
`np.nansum(risk_stack, axis=-1)` from the first pass (10k × 480 months × 8 bytes ≈ 38 MB
per snapshot) and reuse it in `_assess`. The values are the same arrays, so the result
is bit-identical, and the stressed projections halve. The demo uses the ratio RA, so no
saved table exercises this; the saving applies to users of the cost-of-capital RA.

### P4. `tests/unit_linked/*`

- No test needs changing for the engine work. `test_stress_capital_run` builds its
  expected grids with the whole kernel and compares with `pytest.approx`; the restricted
  kernel gives the same values bit for bit. The UNIT_LINKED `test_stress_capital_run`
  also compares 1 thread / batch 8,192 with 4 threads / batch 253 byte for byte, which
  covers the new chunking at a second chunk size.
- The 75 s `test_topups...[month-future...]` in the P5 log was that session's first
  cold UNIT_LINKED compile on a one-policy book, not test work. Every pytest session
  after a formula change pays two cold compiles, `UnitLinked` and `IfrsUnitLinked`,
  wherever they fall. #4 shortens both.
- Run worker and orchestrator suites with `--durations=50`. Without it only the top 12
  durations of old logs exist, which hides the UNIT_LINKED tail.

### P5. `src/avk/products/unit_linked/*` and `scripts/generate_ul_fund_slots.py`

No change proposed. The compile cost is generic (see #4 and "Not pursued"). The
capital-source closure (416 columns) is already small. A product-level change would only
help if `capital_sources` named fewer columns, and all nine are read.

## Finding outside the brief: the UNIT_LINKED demo book is not reproducible

`src/avk/demo/unit_linked_book.py` builds `balances.csv` with
`opening.join(opening_amounts, on="Policy Number")` and then sums fund values per group.
A polars join does not keep row order unless asked to, so each generation adds the same
numbers in a different order:

- Four generations in one process gave four different `balances.csv` files. The policy
  files were identical every time.
- The 10k roll-forward's CSM and loss-component columns then differ in the last bits:
  at most 1.5e-8 on a CSM of 4.9e7 (2 ulp).
- Two runs of this branch on two generated books differ from each other in the same way.
  Every policy-level output and every other table is byte-identical between those runs.

The parity test passes, so CI is unaffected. But no one can byte-compare the UNIT_LINKED
roll-forward today. This is why that one table is not exactly equal to saved (see the
equivalence evidence).

Fix, not applied here because it is outside the performance brief: pass
`maintain_order="left"` to the join and `maintain_order=True` to both `group_by` calls.
Replicating the balances step 20 times on the same generated inputs gave 19 differing
repeats as the code stands, and none with these arguments. The saved table stays within
tolerance either way, so no saved result changes.

## Not pursued

- **Caching emitted source.** Emitting a product takes 0.36 s, which is noise next to a
  compile.
- **Lower Numba optimisation for tests (`NUMBA_OPT`).** This would shorten compiles.
  But Numba's cache index ignores `NUMBA_OPT`, so a test-compiled kernel could be loaded
  by a production run. Doing it safely needs the opt level in the kernel identity and a
  check that results stay bit-identical. Worth a separate experiment.
- **`MAX_STAGE_COLUMNS` (160).** Stage functions are 73 s of a 96 s whole UNIT_LINKED
  compile. Another split size might compile faster without changing results. Not tried:
  under the memory rules, whole-kernel compiles were allowed only late in the session.
- **Sharing kernels across clones.** Already done. The default cache
  (`%LOCALAPPDATA%\avk\Cache`) is per user and content-addressed, so every clone and
  worktree reuses the same kernels.
- **Moving tests to `slow`.** The longest default tests outside the 10k books are the
  tutorial and notebook subprocess tests (7 tests, 20–71 s each in the slow late-evening
  window, with cold kernels after the emitter change) and the wheel install (33 s). Each
  guards a published claim, so I left them in the default suite. Moving them is a
  maintainer decision.

## Aborts and stops

No run was killed for memory. The lowest available memory during my runs was 2.93 GiB
(UNIT_LINKED pytest, 22:40–22:54).

| Time | Run | What happened |
|---|---|---|
| Before 20:09 | First guarded run | The guard failed to launch (relative venv path). No process started; fixed with absolute paths |
| 20:09 | 10k TERM baseline | Not started: 4.14 GiB available. Started at 20:15 |
| 20:30 | UNIT_LINKED restricted capital run | A `C:\avkwt\p6b` Python process started 29 s into the run. The run finished (lowest 3.24 GiB). The guard now aborts in that case |
| 21:19 | Products comparison (CRITICAL_ILLNESS_RIDER new, DISABILITY_RIDER) | Stopped by me when the orchestrator started its full suite. Repeated from the start after the suites (22:57–23:22) |
| 21:19–22:33 | All pytest runs and UNIT_LINKED compiles | Held until the orchestrator's suites finished (71 minutes) |
| 23:03–23:19 | CREDIT_LIFE, this branch | Waited 16 minutes for 4.5 GiB |
| 00:29 | Whole UNIT_LINKED compile at e2829ed | Exit 1 after 2.7 s: my script passed `outputs=` to the old API. Fixed and rerun |

## What still needs a full-suite run

1. **The full default suite on this branch:** `uv run pytest --durations=50`. I ran 267
   of its 678 tests: the regression, runs and esg modules without UNIT_LINKED, plus the
   UNIT_LINKED StressCapital and 10k demo tests. The rest of `tests/unit_linked` and
   `tests/perf` was not run here.
2. **`uv run pytest -m slow`:** CLAUDE.md asks for it because projection code changed.
3. **Timing:** run the default suite at e2829ed and on this branch back to back on an
   idle machine to confirm the expected 9 minutes. On this laptop, runs hours apart can
   differ by 2×.
4. **Remaining CLAUDE.md checks:** `scripts/check_clean_install.py` and `uv build` were
   not run here. Ruff check, ruff format, mypy, lint-imports and
   `generate_reference.py --check` pass.
5. **First session after the merge:** every kernel identity changes (`avk-emitter-3`),
   so every kernel compiles cold once.
