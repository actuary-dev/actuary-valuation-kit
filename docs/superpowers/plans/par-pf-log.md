# PARTICIPATING final integration review

Worktree `C:/avkwt/par-pf`, branch `par/pf-final`, starting at `f6bc3c6`.
The clone has no local `main` ref. Review and saved-file comparisons use
`origin/main` (`3c94882`). Changes remain uncommitted for the orchestrator.

## Task 1 — Product hooks

Use factory hooks for case impact and supplemental valuation tables and notes.
Keep scenario metadata handling in the supplied loader, independent of the variables.

Done. Case impact defaults to the existing metrics and row 1. PARTICIPATING
uses its four existing metrics and row 0. The supplemental slice/report hooks
carry the P10 notes and marked-central-path supportability file through the
same CSV sink. The scenario statistics reduction is shared at the output
layer. Import-linter now guards the three shared modules against direct
imports from either product family. Both metadata tests failed as expected
before the change. Focused scenario, supportability and sensitivity tests
passed, 29 in 109.02 s.

Next implement the actions view from kernel grids, with yearly contributions
summed in 1024-policy blocks and without changing the kernel column catalogue.

## Task 2 — Annual management actions

Done. After the missing-file test failed as expected, the generated seed-209
200-policy demo passed the static absence check, the crash-path year-1
reconciliation of all eight figures and CSV byte comparisons across batch 1
and 8192 with 1 and 4 threads (1 passed in 9.25 s).

The ordered schema is `Scenario`, `Projection_Year`, `be_lives_in_force`,
`base_bonus_rate`, `held_bonus_rate`, `contracts_below_base`,
`contracts_above_base`, `investment_experience`, `lapse_multiplier`,
`be_vested_bonus`. The book includes all configured variants. Rates and
counts use closing active lives within the premium term, including its final
month. Anniversary experience uses the opening guarantee on each anniversary
with positive opening active lives. Opening active plus paid-up lives weight
the lapse multiplier month by month. Closing vested bonus includes the
paid-up stock. Zero exposure gives a blank average. The final year uses its
available projection months.

The generic grid-report hook defaults to no report. The participating report
uses one logical block of per-policy annual contributions and reduces blocks
in input order. Projection requests cap the extra grid batch to 1024 unless
another requested output already requires grids. No kernel formulas or saved
tables were changed.

Next review the integrated sources and wheel demo.

## Task 3 — Integration review

Reviewed the three-dot diff against `origin/main`, including the family assembly,
product inputs and demo, shared run entry points, reporting definitions and
documentation. Compared the family hooks and preparation with UNIT_LINKED.

### Fixed

- IFRS 17 silently selected the first supplied path even when a deterministic
  file contained several paths. The input gate now reports that IFRS 17 and
  StressCapital require one scenario path. StressCapital previously rejected
  the same file with a generic Cases error. Both tests failed before the fix.
- Removed the shadowed coverage-unit implementation in the cashflow component.
  The final formula already uses the basis switch. The kernel identity is still
  `5b1aeba104936222e28ee99a48f42479be17dcc21bc25e41f4bfd39d820aaada`.
- Moved the participating scenario generator into its own run module and kept
  the existing scenario function import. The shared scenario module no longer
  imports the participating definitions directly. The import contract covers
  this module as well.
- Corrected the capital-export help to say valuation-date policy capital,
  matched coverage-unit descriptions to the actual maturity-benefit basis,
  removed an obsolete phase reference, and reused the product-code constant
  in the sensitivity output reader.
- Updated the product overview, output and scenario guides, README product
  status, saved-demo coverage and changelog. Added an isolated runtime-only
  eight-policy PARTICIPATING demo generation, check and Valuation to the
  existing wheel smoke script.
- Documented the static BE bonus source for reserving and MC surrender values,
  and distinguished demo-only parameter uses from live projection inputs.

Focused checks for IFRS 17, StressCapital, validation and actions passed
(12 in 46.36 s). The full set and isolated installed-wheel run are below.

### Open for the pull request

- Named inflation cases can carry a multiplier and a month window. The
  participating price index currently reads only the additive shock and
  applies it from the valuation date. Implementing the full case contract
  changes projections on such cases and needs a numerical specification.
- The supplied scenario loader checks finite values and dimensions. It does
  not validate the participating effective expense inflation after combining
  the scenario, case and basis inputs. That validation needs to be
  coordinated with the inflation-case semantics.
- The prepared `Paid_Up_Proportion` is an audit value. The projected
  proportion uses live instalments. Keep the prepared field for diagnostic
  consumers until its removal is agreed.
- `pricing_expense_uplift` has no projection consumer. Historical fund return
  and stress magnitudes are demo-generator inputs carried in the basis schema.
  Removing the required fields needs a compatibility decision.
- IFRS 17 recognises in-force business at the valuation date with no transition
  balance. The private Excel checks and the remaining arithmetic exceptions are
  recorded in the status tracker. IFRS 17 roll-forward has no Excel reference.
- The status tracker records generated pytest files removed from the tip of
  the feature branch but still present in its history. Use a squash merge
  to keep that history out of `main`.

Next finish the warmed-cache measurements and run all repository checks
sequentially.

## Task 4 — Performance

Windows 11, Python 3.14.8, seed 209, 372 monthly steps, four Numba threads,
configured batch size 8192. Each case ran in a fresh Python process with no
other test or benchmark running. Wall time covers the Python API run,
including validation and CSV output, after imports. Peak MiB is the Windows
process peak working set. Compile rows use an empty product cache; other rows
use a warmed disk cache including the projection driver's actual signature.

| Product and run | Policies | Paths | Wall s | Compile or project s | Peak MiB |
|---|---:|---:|---:|---:|---:|
| PARTICIPATING cold compile, 758 columns | — | — | 29.53 | 29.37 compile | 353 |
| PARTICIPATING central Valuation | 10,000 | 1 | 3.68 | 2.48 project | 243 |
| PARTICIPATING static Valuation | 1,000 | 8 | 2.67 | 1.36 project | 213 |
| PARTICIPATING dynamic Valuation and actions report | 1,000 | 8 | 2.70 | 1.47 project | 557 |
| PARTICIPATING StressCapital, nine stresses | 1,000 | 1 | 2.90 | — | 304 |
| PARTICIPATING IFRS17 | 1,000 | 1 | 1.94 | — | 271 |
| UNIT_LINKED central Valuation | 10,000 | 1 | 16.07 | 6.64 project | 357 |
| UNIT_LINKED cold compile, 1,749 columns | — | — | 108.86 | 108.40 compile | 754 |

The first central valuations after precompile took 33.42 s (PARTICIPATING) and
126.34 s (UNIT_LINKED), despite reporting a cache hit. The Numba cache gained a
second driver specialization during those calls. Kernel precompile declares
writable curve arrays, whereas lowering passes read-only curve schedules.
The table uses fresh-process repeats after both signatures were cached.
Aligning the signatures is an open shared-engine improvement. PF leaves the
compiled arithmetic and cache identity unchanged.

The actions report increases peak working set by about 344 MiB in the
eight-path 1,000-policy run, chiefly for the requested grids. The file stays
batch bounded. A smaller grid-memory budget for much larger scenario sets is
an open performance improvement.

Verified a second dynamic demo with 1,100 policies across the 1024-policy
boundary. All four reporting CSVs were byte-identical for batch 8192 with one
thread and batch 197 with four threads.

## Task 5 — Saved files and final checks

`git diff --stat origin/main...HEAD -- tests/saved` lists ten added
PARTICIPATING payloads and the corresponding `tests/saved/demo/MANIFEST.json`
additions. Relative to `tests/saved/demo/10000/PARTICIPATING`, the payloads are:

- `capital/PARTICIPATING_StressCapital_aggregate_output.parquet`
- `capital/PARTICIPATING_StressCapital_seriatim_output.parquet`
- `capital/cases_impact.parquet`
- `measurement/PARTICIPATING_Base_aggregate_output.parquet`
- `measurement/PARTICIPATING_Base_seriatim_output.parquet`
- `measurement/PARTICIPATING_IFRS17_group_output.parquet`
- `measurement/PARTICIPATING_IFRS17_policy_output.parquet`
- `measurement/cases_impact.parquet`
- `valuation/PARTICIPATING_Base_aggregate_output.parquet`
- `valuation/PARTICIPATING_Base_seriatim_output.parquet`

The previous 184 manifest entries match `origin/main` exactly. Both the
working-tree saved diff against `HEAD` and the saved-file status are empty.
The grep for participating product imports and product codes in the shared run
and supplied-scenario modules returned no matches.
The initial pytest and Ruff caches were moved into `.tmp`. Final checks use
scratch, tool-cache and build output paths under `.tmp`.

| Check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | Passed |
| `uv run ruff check .` | Passed |
| `uv run ruff format --check .` | 411 files already formatted |
| `uv run mypy` | Passed, 187 source files |
| `uv run lint-imports` | 15 contracts kept, 0 broken |
| `uv run python scripts/generate_reference.py --check` | Reference pages current |
| `uv run pytest` | 1021 passed, 11 deselected in 1962.57 s |
| `uv run pytest -m slow` | 9 passed in 1857.81 s (orchestrator) |
| `uv run python scripts/check_clean_install.py` | Passed, including the PARTICIPATING demo (orchestrator) |
| `uv build` | Passed (orchestrator) |

## Remaining work

- [x] Check the hooks with existing cases and scenario supportability tests.
- [x] Build and verify the annual management-actions report.
- [x] Review the integrated diff and exercise the installed demo.
- [x] Benchmark the requested runs sequentially.
- [x] Run the repository checks and verify the saved-file diff.

## Orchestrator review

Codex stopped at its usage limit while the slow suite was running. The
orchestrator reviewed the changes, made the fix below and ran the remaining
checks.

- The actions report kept a block buffer of 11 totals x paths x years x 1,024
  policies, and the run fixed its grid batch at 1,024 policies whatever the
  number of paths. A 1,000-path dynamic valuation would therefore need about
  2.8 GB for the buffer and about 46 GB for one batch of grids. The report now
  adds each policy's contribution in input order within its logical block
  (`np.cumsum` adds sequentially), so its state is one value per path, year and
  total. The run picks the grid batch with `report_batch_size`: at most one
  block, and few enough policies that the report's grids fit in 256 MiB
  (`REPORT_GRID_BYTES`). For the eight-path demo that is 749 policies; for
  1,000 paths, 5. New tests feed the report the same policies split at
  different points, across block boundaries, and expect identical bytes, and
  check the batch sizes against the memory budget.
- Reviewed the hooks, the single-path gate for IFRS 17 and StressCapital
  (IFRS 17 already required deterministic curves; StressCapital already
  rejected several paths, with a less clear message), the scenario-module
  split, the documentation and the clean-install addition. No other changes.
- Copy scan of every changed file against the private material: 0 hits.
- After the fix: static checks passed; `tests/participating` 287 passed in
  274.85 s; the slow suite, the clean-install check and `uv build` passed. The
  default suite ran before the fix (1,021 passed); the fix touches only the
  actions report and the batch choice when that report is requested, which
  `tests/participating` covers. CI runs the full suite on Linux and Windows
  before the merge.
