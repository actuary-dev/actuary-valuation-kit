# M0 evidence: foundations

This records how milestone M0 of `AGENTIC_ECOSYSTEM_PLAN.md` (§11) was checked, rebaselined on
the current engine (work package WP1). All data is the engine's invented demo
(`tests/saved/demo/10000`, seed 209). No real policy or assumption data was used.

## Engine baseline

The M0 baseline was the head of PR #5 (`fix/known-faults`, `bbe67af`), which had not merged
(decision D10). PR #5 has since merged into `main` (`8d3ccdd`), followed by the Excel replica
(PR #6), phase 3 with four new products (PR #8), the Valuation Studio (PR #7) and the CI tier
(PR #9). That baseline was the engine source at `db90f79`, and the next two the source at
`d043f21` and at `e7d5f2b`. It is now the engine source at `54e6b82`, the last commit that
changed `src/` on the branch the agent layer is built on.

Between the last two, result files began to name their values in capitals. The saved tables were
written before that and are kept byte for byte, so `src/avk/testing/parity.py` now matches column
names whatever their capitals. Its tolerances are unchanged, and so are the saved tables, the
manifest and every kernel identity.

Four kernel identities changed between `d043f21` and `e7d5f2b`: the three riders and CREDIT_LIFE.
Their formulas now pay and hold nothing for a policy before it starts, apart from the reserve
that its expected cash flows need. The riders' unearned premium is now the unearned part of the
last instalment only, and a life that has already claimed brings none. `CHANGELOG.md` and
`docs/term-validation-scope.md` in the engine explain both corrections.

These corrections change results, so 114 of the 136 saved tables of the four products (all book
sizes) were replaced. The other 22 still pass parity and were kept, as were the saved tables of
every other product. The other seven kernel identities did not change. The reproduction was run
again in full on the present baseline: of 129 tables, 101 are bitwise equal, 28 are within
tolerance and none differ. All but two of the 28 belong to the riders. Their saved tables were
written just before the last step of the correction, which moves them by less than the
tolerances, or are among those kept.

`catalog/engine_build.py` records the baseline (`BASELINE`), and `scripts/rebaseline.py`
writes it. Its values are reproduced in the generated section below. The tests in
`tests/test_project.py` apply this policy:

| What differs from the baseline | Result | Why |
|---|---|---|
| Saved tables, their manifest, or `src/avk/testing/parity.py` | Hard failure | The numerical reference itself moved, which needs maintainer approval (`CLAUDE.md`). |
| A product's Valuation kernel identity, from `avk.api.compile([], listing=True)` | Hard failure: run `scripts/rebaseline.py`, then re-run the reproduction | The generated arithmetic changed, so results can change. |
| The wheel, the engine version, the `src` tree or the installed build | `EngineBaselineWarning` | Unrelated engine merges change these without changing a number. |

Two facts shaped this policy:

- **Kernel identities depend on the machine.** The engine hashes the generated source, the
  emitter and Numba versions and the target `cpu-<machine>` (`src/avk/model/kernel.py`). The
  same source gives other identities on Windows (`AMD64`) and Linux (`x86_64`). Identities are
  therefore recorded per machine. A machine with none recorded gets a warning until someone
  runs `scripts/rebaseline.py` on it. Recording keeps other machines' identities only while
  this machine's are unchanged.
- **The wheel digest depends on line endings.** A Windows checkout with `core.autocrlf=true`
  packs CRLF sources into the wheel, so its SHA-256 differs from a Linux build of the same
  commit. `uv_build` wheels are still reproducible for a given checkout. `RunRef.engine_build`
  stays the wheel digest (G11), and `BASELINE.wheel_recorded_on` says which kind of checkout it
  came from. `parity.py` is hashed with LF line endings, so its digest is the same everywhere.

The old assertion that `git diff` of `src/`, `tests/`, `uv.lock` and `pyproject.toml` against
the baseline commit is empty is removed. It failed on every unrelated engine merge.

## What changed since the old baseline

| Item | Old baseline (PR #5 head) | Now |
|---|---|---|
| Products | 7 | 11: UNIVERSAL_LIFE, NONPAR_SAVINGS, DEFERRED_ANNUITY and IMMEDIATE_ANNUITY are new |
| Saved demo runs (`10000/`) | 32 | 40: each new product has a Valuation run and a Cases run |
| Saved tables (`10000/`) | 109 | 129 |
| The 109 old saved tables | | Byte-identical, except those of the three riders and CREDIT_LIFE replaced with the corrections above; the manifest entries (classes and row counts) are unchanged |
| `src/avk/testing/parity.py` | | Matches column names in any capitals; every tolerance is unchanged |
| Run types | Valuation, Sensitivities, StressCapital, IFRS17 | Also `TechnicalProvisions`, for TERM, CREDIT_LIFE and the three riders |
| Engine capability API | none | `avk.api.capabilities()`; the four new products declare Valuation and Cases only |
| Reproduction of the old 32 runs (109 tables) | 70 bitwise, 39 within tolerance, 0 different (macOS) | 81 bitwise, 28 within tolerance, 0 different (Windows); the 20 new tables are all bitwise |
| Largest reproduction difference | 4.6e-9 absolute in a UL column whose largest magnitude is 3.5e-7 | 1.3e-7 of the column's largest magnitude (`cost_of_capital`, accidental death capital) |

The expected numbers of runs and tables are no longer constants in the tests. They come from
`tests/saved/demo/MANIFEST.json`.

## Exit criteria

| Criterion | Result | Evidence |
|---|---|---|
| The saved demo runs ingest | Every saved run in the manifest (40 runs, 129 tables) is catalogued as `SavedRunRef`. Each table follows its mode's layout, has a queryable view with the manifest's row count, and reproduces the saved table bit for bit. | `tests/test_catalog.py::test_every_saved_run_is_catalogued`, `::test_saved_tables_follow_the_known_layouts`, `::test_stored_tables_reproduce_the_saved_references` |
| ... and reproduce under `avk.testing.parity` | Every mode was re-run through `avk.api.run` on regenerated books, then ingested and compared: of 129 tables, 101 are bitwise equal, 28 are within tolerance and none differ (generated table below). | `scripts/reproduce_demo.py run`, `verify`, `report` |
| The roll-forward closes through `get_rollforward` | All four balances close for all six products that have a roll-forward, on the saved and the reproduced runs. The UL CSM has 240 rows; the largest per-row residual, exactly rounded, is 5.59e-9 (7.45e-9 summed left to right, as the plan measured it). Release is stored negative on every row. | `tests/test_exit_criteria.py::test_ul_csm_rollforward_closes_with_release_negative`, `::test_every_saved_rollforward_closes`; generated tables below |
| Identities hold | UL: total = unit + non-unit, and non-unit = gf_reserve_held + revival_provision, at step 1. New products: annuity reserve = deferral + payout stream, net = gross reserve ratio (unreinsured), and the policy account ledger closes. Every identity holds on every saved run and case it applies to. | `tests/test_exit_criteria.py::test_every_identity_closes_on_the_saved_demo`; generated tables below |
| The capability matrix matches the engine | All 11 products, in process against `avk.api.capabilities()`, the kernel listing, the output dictionary and the saved demo; by `avk.api.check` probes on 24-policy books; and, opt-in, by running every run type of every product. | `tests/test_capabilities_contract.py` |
| Every analytics function has tests | Hand-calculated tests for all 18 registered functions. The tolerance rule agrees with `parity.compare` at the exact float boundary for every class. | `tests/analytics/` |
| Ruff, mypy and lint-imports pass in `agentic/` | Pass. | see "Checks" below |

## Reproduction

Commands, with the shared kernel cache. The run phase takes the engine lock around each run,
never around the batch, so other engine users interleave:

```sh
export AVK_CACHE_DIR=$HOME/avk-work/kernel-cache NUMBA_CACHE_DIR=$HOME/avk-work/kernel-cache/numba
uv run python scripts/reproduce_demo.py run $HOME/avk-work/wp1-demo --lock $HOME/avk-work/engine.lock
uv run python scripts/reproduce_demo.py verify $HOME/avk-work/wp1-demo
uv run python scripts/reproduce_demo.py report $HOME/avk-work/wp1-demo --evidence docs/m0-evidence.md
```

Everything between the markers below is written by the `report` phase from the verify report
and the run phase's timings. Do not edit it by hand.

"Within tolerance" means parity passed, but at least one value differed from the saved value.
Run ids are content-addressed on the engine build, the normalised settings and the input
digests. They depend on the wheel digest, so another engine build (or a checkout with other
line endings) gives other ids.

<!-- BEGIN REPRODUCTION (scripts/reproduce_demo.py report; do not edit) -->

### Engine baseline

| Item | Value |
|---|---|
| Source commit (last change to `src/`) | `c95ea38bae7d07c458db0725b320af002f1f3ff3` |
| Source tree (`git rev-parse HEAD:src`) | `0ce29b36356ac5edf8aacf57718d643f6328e841` |
| Engine version | `0.1.0` |
| Wheel SHA-256 (windows, crlf sources) | `c07c5c32f151eb6e840fa61e885614e4795831a8339a55a252b7251c5dd16073` |
| Saved-demo manifest SHA-256 | `2a0b8b0436831035dab29bbe92c5ea790b2d3e103d13f377ab4effa876eca8ce` |
| Saved tables SHA-256 (every manifest file) | `a0048eacba0b6e035d64591c37919dd028782103f4c6067d1a40f5426b9fd81f` |
| `src/avk/testing/parity.py` SHA-256 (LF) | `05fe35028ccd1525e4385ffac14595e8955b11c5a3dabb620759fdd984c957b7` |

Valuation kernel identities on `AMD64`:

| Product | Kernel identity |
|---|---|
| ACCIDENTAL_DEATH_RIDER | `54afcaa33a2200e06320353d17b51e23d25ee13215284f83e49fee6600ba2d32` |
| CREDIT_LIFE | `75f65105805cf5b10dc52968181fa21c6e2211493f71895dc53ac053014929df` |
| CRITICAL_ILLNESS_RIDER | `4a93e2a48326b058736e9bfbadcc00b394db29f4587fcba568f8ad7f0fbb2312` |
| DEFERRED_ANNUITY | `961c48bac286f3d4e53e35b3e2b2ba0f9b48960380d4e531acc5970102b182c8` |
| DISABILITY_RIDER | `89088c8009397fe91d8b59b8e9627ea00cc57d89bc8e2c4b90f8563784b3e543` |
| IMMEDIATE_ANNUITY | `bb694ceaf75c215e4ba00b4d213d65095920200875c53eb8179585960da5aa4d` |
| NONPAR_SAVINGS | `cb8c85f938e12b34462be181038072f765fe968dc568d173b66d18effbbbbc80` |
| PARTICIPATING | `62098f4e9c2a3522c0c425dbd9577aa78901f20e9f74a453291ea1df88d767a2` |
| TERM | `94213e6d3c3c59d323452dd45a5bf8c8ccfce82d0ecfbbaeb7e0765f09f41aaa` |
| UNIT_LINKED | `48a8acf54bee491ea28898d34324d9d58d89e01e72e97e866dd24a6adb47b6a2` |
| UNIVERSAL_LIFE | `7e9516ef5cdea53f7b768f73d844d590951454bdbcd983d96edc7d5035abcd6a` |
| US_FIXED_ANNUITY | `bd07ba2293d1884443e7558dc11e4f2fc0eaf25d44cb39c812a971546e2ff22a` |
| US_INCOME_ANNUITY | `9f1118742f8ae4a0e6c6f8d3b6452da54650bb0266f51c44f411cab83027acc3` |
| US_TERM | `93eb02ae90dbfe27998eb6a6bb5872a0dd392fcdc1ee6283380c07ca54e16dd0` |
| US_UNIVERSAL_LIFE | `21dd53203822d62f860ebbf8fe8d4a527ffd46ed299f8a3a0483bac462a00457` |
| US_WHOLE_LIFE | `b2c78671a74c5f96e4155c4561b7b62860143c39083ea874300122b21217d430` |

### Reproduction of the saved demo

Engine build: version `0.1.0`, wheel SHA-256 `c07c5c32f151eb6e840fa61e885614e4795831a8339a55a252b7251c5dd16073`, commit `a521239ee720e945a4e0acfe1279a0f59601f0cd`. Books: 10,000 invented policies per product, seed 209.

Across the 40 runs and 129 tables: 80 tables are bitwise equal, 49 are within tolerance and 0 differ.
The run phase took 73 s of engine time for these runs.

| Product | Mode | Run id | Seconds | Tables | Bitwise | Within tolerance | Different |
|---|---|---|---:|---:|---:|---:|---:|
| ACCIDENTAL_DEATH_RIDER | capital | `run_4bcde6f629c63da7` | 11.1 | 2 | 1 | 1 | 0 |
| ACCIDENTAL_DEATH_RIDER | cases | `run_47c1cd303450a599` | 0.7 | 3 | 3 | 0 | 0 |
| ACCIDENTAL_DEATH_RIDER | measurement | `run_fe0f462daf3481e0` | 1.4 | 3 | 1 | 2 | 0 |
| ACCIDENTAL_DEATH_RIDER | rollforward | `run_9bf81666ff01a3c2` | 2.4 | 8 | 3 | 5 | 0 |
| ACCIDENTAL_DEATH_RIDER | valuation | `run_d835fb451ff15561` | 0.4 | 1 | 1 | 0 | 0 |
| CREDIT_LIFE | capital | `run_b298c959c22cf025` | 1.5 | 2 | 2 | 0 | 0 |
| CREDIT_LIFE | cases | `run_392e4ec3aeb26fc8` | 0.8 | 3 | 3 | 0 | 0 |
| CREDIT_LIFE | measurement | `run_4eb48d1ac00994f0` | 1.7 | 3 | 1 | 2 | 0 |
| CREDIT_LIFE | rollforward | `run_dc4a22bbe7a0cea1` | 2.8 | 8 | 3 | 5 | 0 |
| CREDIT_LIFE | valuation | `run_483a7d08b1f57da3` | 0.5 | 1 | 1 | 0 | 0 |
| CRITICAL_ILLNESS_RIDER | capital | `run_5ec85bb8d71a65be` | 1.3 | 2 | 1 | 1 | 0 |
| CRITICAL_ILLNESS_RIDER | cases | `run_dcaea4625151bcf5` | 0.7 | 3 | 2 | 1 | 0 |
| CRITICAL_ILLNESS_RIDER | measurement | `run_8b856941ddf53dd2` | 1.4 | 3 | 1 | 2 | 0 |
| CRITICAL_ILLNESS_RIDER | rollforward | `run_58c6f05096d556d1` | 2.3 | 8 | 3 | 5 | 0 |
| CRITICAL_ILLNESS_RIDER | valuation | `run_bba46dca80bfe1ac` | 0.4 | 1 | 1 | 0 | 0 |
| DEFERRED_ANNUITY | cases | `run_47ed3f0e08680faf` | 1.1 | 4 | 4 | 0 | 0 |
| DEFERRED_ANNUITY | valuation | `run_9fa32af73801efbb` | 0.4 | 1 | 1 | 0 | 0 |
| DISABILITY_RIDER | capital | `run_f384a841fc385200` | 1.4 | 2 | 1 | 1 | 0 |
| DISABILITY_RIDER | cases | `run_25d3c4dd75d94d94` | 0.8 | 3 | 2 | 1 | 0 |
| DISABILITY_RIDER | measurement | `run_e5a68af4708e1a31` | 1.5 | 3 | 1 | 2 | 0 |
| DISABILITY_RIDER | rollforward | `run_56ea7df5f8c8439b` | 2.5 | 8 | 3 | 5 | 0 |
| DISABILITY_RIDER | valuation | `run_9f0ae0284c42cea0` | 0.4 | 1 | 1 | 0 | 0 |
| IMMEDIATE_ANNUITY | cases | `run_78013da863344043` | 0.6 | 4 | 4 | 0 | 0 |
| IMMEDIATE_ANNUITY | valuation | `run_82da197a7c76d2c2` | 0.3 | 1 | 1 | 0 | 0 |
| NONPAR_SAVINGS | cases | `run_966951483911b6f9` | 1.0 | 4 | 4 | 0 | 0 |
| NONPAR_SAVINGS | valuation | `run_0faa2d4f3d6df745` | 0.3 | 1 | 1 | 0 | 0 |
| PARTICIPATING | capital | `run_9f36b590c28e9237` | 2.5 | 3 | 3 | 0 | 0 |
| PARTICIPATING | measurement | `run_c784d8c9cc54686a` | 2.1 | 5 | 3 | 2 | 0 |
| PARTICIPATING | valuation | `run_28c52fd6f2a0a763` | 1.6 | 2 | 2 | 0 | 0 |
| TERM | capital | `run_ca464b0c5205dd24` | 1.0 | 2 | 2 | 0 | 0 |
| TERM | cases | `run_dfa2e8bffc866da6` | 0.6 | 3 | 3 | 0 | 0 |
| TERM | measurement | `run_b641d2a5901252c6` | 1.2 | 3 | 1 | 2 | 0 |
| TERM | rollforward | `run_c86baecf9174f17d` | 2.0 | 8 | 3 | 5 | 0 |
| TERM | valuation | `run_538eab57f00d45d1` | 0.4 | 1 | 1 | 0 | 0 |
| UNIT_LINKED | capital | `run_f1e68b053bb25a98` | 7.4 | 2 | 2 | 0 | 0 |
| UNIT_LINKED | measurement | `run_e0cc5febc139af76` | 4.3 | 3 | 1 | 2 | 0 |
| UNIT_LINKED | rollforward | `run_a18e1cf7bb6e8307` | 7.1 | 8 | 3 | 5 | 0 |
| UNIT_LINKED | valuation | `run_b479dd3073a7e408` | 2.1 | 1 | 1 | 0 | 0 |
| UNIVERSAL_LIFE | cases | `run_8b9384cc40711b93` | 1.0 | 4 | 4 | 0 | 0 |
| UNIVERSAL_LIFE | valuation | `run_be023f29ad8a9f88` | 0.4 | 1 | 1 | 0 | 0 |

Largest differences among the tables within tolerance (relative to the saved value, and scaled by the column's largest magnitude):

| Product | Mode | Table | Column | Max relative | Max scaled |
|---|---|---|---|---:|---:|
| DISABILITY_RIDER | capital | `DISABILITY_RIDER_StressCapital_aggregate_output.parquet` | `capital_life catastrophe` | 0.000197 | 1.28e-17 |
| CRITICAL_ILLNESS_RIDER | capital | `CRITICAL_ILLNESS_RIDER_StressCapital_aggregate_output.parquet` | `capital_life catastrophe` | 8.8e-05 | 2.62e-16 |
| ACCIDENTAL_DEATH_RIDER | capital | `cases_impact.parquet` | `cost_of_capital_change` | 1.31e-07 | 1.31e-07 |
| ACCIDENTAL_DEATH_RIDER | capital | `cases_impact.parquet` | `cost_of_capital` | 1.31e-07 | 1.31e-07 |
| ACCIDENTAL_DEATH_RIDER | capital | `cases_impact.parquet` | `total_capital_change` | 1.31e-07 | 1.31e-07 |

IFRS 17 roll-forwards, saved runs (opening + movements = closing, per row and per product, value class):

| Product | Balance | Rows | Max row residual | Max product residual | Allowed | Closes | Release sign holds |
|---|---|---:|---:|---:|---:|---|---|
| ACCIDENTAL_DEATH_RIDER | csm | 8 | 1.02e-10 | 2.69e-10 | 3.83 | True | True |
| ACCIDENTAL_DEATH_RIDER | loss_component | 8 | 7.96e-12 | 1.82e-12 | 0.188 | True | True |
| ACCIDENTAL_DEATH_RIDER | ri_csm | 8 | 6.03e-12 | 6.65e-12 | 0.0385 | True | True |
| ACCIDENTAL_DEATH_RIDER | loss_recovery_component | 8 | 3.69e-13 | 3.41e-12 | 0.0619 | True | True |
| CREDIT_LIFE | csm | 8 | 5.82e-11 | 3.78e-10 | 4.58 | True | True |
| CREDIT_LIFE | loss_component | 8 | 7.28e-12 | 2.73e-11 | 0.628 | True | True |
| CREDIT_LIFE | ri_csm | 8 | 1.82e-11 | 1.64e-11 | 0.193 | True | True |
| CREDIT_LIFE | loss_recovery_component | 8 | 7.73e-12 | 1.5e-11 | 0.158 | True | True |
| CRITICAL_ILLNESS_RIDER | csm | 8 | 3.35e-10 | 4.22e-10 | 6.13 | True | True |
| CRITICAL_ILLNESS_RIDER | loss_component | 8 | 4e-11 | 1.82e-11 | 1.59 | True | True |
| CRITICAL_ILLNESS_RIDER | ri_csm | 8 | 3.09e-11 | 1.55e-11 | 0.521 | True | True |
| CRITICAL_ILLNESS_RIDER | loss_recovery_component | 8 | 4e-11 | 6.18e-11 | 0.706 | True | True |
| DISABILITY_RIDER | csm | 8 | 2.62e-10 | 1.46e-10 | 6.33 | True | True |
| DISABILITY_RIDER | loss_component | 8 | 2.1e-12 | 5.09e-11 | 0.694 | True | True |
| DISABILITY_RIDER | ri_csm | 8 | 1.14e-11 | 1.36e-12 | 0.206 | True | True |
| DISABILITY_RIDER | loss_recovery_component | 8 | 2.82e-11 | 9.09e-13 | 0.299 | True | True |
| TERM | csm | 8 | 7.57e-10 | 1.43e-09 | 14.9 | True | True |
| TERM | loss_component | 8 | 6.37e-11 | 9.82e-11 | 0.771 | True | True |
| TERM | ri_csm | 8 | 9.09e-12 | 1.05e-11 | 0.192 | True | True |
| TERM | loss_recovery_component | 8 | 8.64e-12 | 5e-12 | 0.309 | True | True |
| UNIT_LINKED | csm | 240 | 5.59e-09 | 5.59e-08 | 1.42e+03 | True | True |
| UNIT_LINKED | loss_component | 240 | 3.38e-09 | 1.3e-08 | 482 | True | True |
| UNIT_LINKED | ri_csm | 240 | 0 | 0 | 1e-05 | True | True |
| UNIT_LINKED | loss_recovery_component | 240 | 0 | 0 | 1e-05 | True | True |

Identities of the semantic layer, saved runs (Base case of each run, value class; the largest residual over the product's runs, and whether all hold):

| Product | Measure | Step | Runs | Largest residual | Allowed there | Holds |
|---|---|---:|---:|---:|---:|---|
| ACCIDENTAL_DEATH_RIDER | `capital.total` | 1 | 1 | 0 | 6.38 | True |
| CREDIT_LIFE | `capital.total` | 1 | 1 | 0 | 5.69 | True |
| CRITICAL_ILLNESS_RIDER | `capital.total` | 1 | 1 | 0 | 14.1 | True |
| DEFERRED_ANNUITY | `account.end_in_force` | 1 | 2 | -3.88e-08 | 490 | True |
| DEFERRED_ANNUITY | `deferred_annuity.be_reserve` | 0 | 2 | 3.28e-07 | 578 | True |
| DEFERRED_ANNUITY | `deferred_annuity.reserve` | 0 | 2 | -2.09e-07 | 651 | True |
| DISABILITY_RIDER | `capital.total` | 1 | 1 | 0 | 11.4 | True |
| NONPAR_SAVINGS | `account.end_in_force` | 1 | 2 | -1.21e-08 | 1.35e+03 | True |
| NONPAR_SAVINGS | `nonpar_savings.net_reserve_pp` | 1 | 2 | 0 | 0.137 | True |
| PARTICIPATING | `capital.total` | 0 | 1 | 0 | 1.6e+03 | True |
| PARTICIPATING | `capital.undiversified` | 0 | 1 | -9.34e-07 | 1.75e+03 | True |
| PARTICIPATING | `participating.mc_ev_before_tvog` | 1 | 1 | -5.96e-08 | 1.1e+03 | True |
| PARTICIPATING | `participating.reserve` | 1 | 1 | -1.19e-06 | 2.58e+04 | True |
| TERM | `capital.total` | 1 | 1 | 0 | 25.4 | True |
| UNIT_LINKED | `capital.total` | 1 | 1 | 0 | 707 | True |
| UNIT_LINKED | `ul.non_unit_reserve` | 1 | 1 | 2.61e-08 | 38.5 | True |
| UNIT_LINKED | `ul.total_reserve` | 1 | 1 | 2.07e-06 | 2.08e+04 | True |
| UNIVERSAL_LIFE | `account.end_in_force` | 1 | 2 | -2.07e-07 | 352 | True |
| UNIVERSAL_LIFE | `universal_life.net_reserve_pp` | 1 | 2 | 0 | 0.0326 | True |

IFRS 17 roll-forwards, reproduced runs (opening + movements = closing, per row and per product, value class):

| Product | Balance | Rows | Max row residual | Max product residual | Allowed | Closes | Release sign holds |
|---|---|---:|---:|---:|---:|---|---|
| ACCIDENTAL_DEATH_RIDER | csm | 8 | 5.09e-11 | 1.02e-10 | 3.83 | True | True |
| ACCIDENTAL_DEATH_RIDER | loss_component | 8 | 2.5e-12 | 1.09e-11 | 0.188 | True | True |
| ACCIDENTAL_DEATH_RIDER | ri_csm | 8 | 3.52e-12 | 3.41e-13 | 0.0385 | True | True |
| ACCIDENTAL_DEATH_RIDER | loss_recovery_component | 8 | 3.07e-12 | 3.41e-13 | 0.0619 | True | True |
| CREDIT_LIFE | csm | 8 | 4.37e-11 | 4.8e-10 | 4.58 | True | True |
| CREDIT_LIFE | loss_component | 8 | 1.55e-11 | 1e-11 | 0.628 | True | True |
| CREDIT_LIFE | ri_csm | 8 | 3.37e-11 | 2.14e-11 | 0.193 | True | True |
| CREDIT_LIFE | loss_recovery_component | 8 | 8.87e-12 | 1.25e-11 | 0.158 | True | True |
| CRITICAL_ILLNESS_RIDER | csm | 8 | 4.8e-10 | 1.89e-10 | 6.13 | True | True |
| CRITICAL_ILLNESS_RIDER | loss_component | 8 | 8.13e-12 | 7.28e-11 | 1.59 | True | True |
| CRITICAL_ILLNESS_RIDER | ri_csm | 8 | 3.27e-11 | 5.18e-11 | 0.521 | True | True |
| CRITICAL_ILLNESS_RIDER | loss_recovery_component | 8 | 4.55e-11 | 4.18e-11 | 0.706 | True | True |
| DISABILITY_RIDER | csm | 8 | 4.8e-10 | 7.28e-11 | 6.33 | True | True |
| DISABILITY_RIDER | loss_component | 8 | 1.46e-11 | 7.09e-11 | 0.694 | True | True |
| DISABILITY_RIDER | ri_csm | 8 | 1.55e-11 | 9.09e-13 | 0.206 | True | True |
| DISABILITY_RIDER | loss_recovery_component | 8 | 2.41e-11 | 5.91e-12 | 0.299 | True | True |
| TERM | csm | 8 | 1.16e-10 | 4.37e-10 | 14.9 | True | True |
| TERM | loss_component | 8 | 2e-11 | 2.55e-11 | 0.771 | True | True |
| TERM | ri_csm | 8 | 8.64e-12 | 4.55e-12 | 0.192 | True | True |
| TERM | loss_recovery_component | 8 | 7.28e-12 | 1.64e-11 | 0.309 | True | True |
| UNIT_LINKED | csm | 240 | 5.82e-09 | 1.27e-07 | 1.42e+03 | True | True |
| UNIT_LINKED | loss_component | 240 | 3.61e-09 | 1.86e-08 | 482 | True | True |
| UNIT_LINKED | ri_csm | 240 | 0 | 0 | 1e-05 | True | True |
| UNIT_LINKED | loss_recovery_component | 240 | 0 | 0 | 1e-05 | True | True |

Identities of the semantic layer, reproduced runs (Base case of each run, value class; the largest residual over the product's runs, and whether all hold):

| Product | Measure | Step | Runs | Largest residual | Allowed there | Holds |
|---|---|---:|---:|---:|---:|---|
| ACCIDENTAL_DEATH_RIDER | `capital.total` | 1 | 1 | 0 | 6.38 | True |
| CREDIT_LIFE | `capital.total` | 1 | 1 | 0 | 5.69 | True |
| CRITICAL_ILLNESS_RIDER | `capital.total` | 1 | 1 | 0 | 14.1 | True |
| DEFERRED_ANNUITY | `account.end_in_force` | 1 | 2 | -3.88e-08 | 490 | True |
| DEFERRED_ANNUITY | `deferred_annuity.be_reserve` | 0 | 2 | 3.28e-07 | 578 | True |
| DEFERRED_ANNUITY | `deferred_annuity.reserve` | 0 | 2 | -2.09e-07 | 651 | True |
| DISABILITY_RIDER | `capital.total` | 1 | 1 | 0 | 11.4 | True |
| NONPAR_SAVINGS | `account.end_in_force` | 1 | 2 | -1.21e-08 | 1.35e+03 | True |
| NONPAR_SAVINGS | `nonpar_savings.net_reserve_pp` | 1 | 2 | 0 | 0.137 | True |
| PARTICIPATING | `capital.total` | 0 | 1 | 0 | 1.6e+03 | True |
| PARTICIPATING | `capital.undiversified` | 0 | 1 | -9.34e-07 | 1.75e+03 | True |
| PARTICIPATING | `participating.mc_ev_before_tvog` | 1 | 1 | -5.96e-08 | 1.1e+03 | True |
| PARTICIPATING | `participating.reserve` | 1 | 1 | -1.19e-06 | 2.58e+04 | True |
| TERM | `capital.total` | 1 | 1 | 0 | 25.4 | True |
| UNIT_LINKED | `capital.total` | 1 | 1 | 0 | 707 | True |
| UNIT_LINKED | `ul.non_unit_reserve` | 1 | 1 | 2.61e-08 | 38.5 | True |
| UNIT_LINKED | `ul.total_reserve` | 1 | 1 | 2.07e-06 | 2.08e+04 | True |
| UNIVERSAL_LIFE | `account.end_in_force` | 1 | 2 | -2.07e-07 | 352 | True |
| UNIVERSAL_LIFE | `universal_life.net_reserve_pp` | 1 | 2 | 0 | 0.0326 | True |

<!-- END REPRODUCTION -->

## Engine behaviour that differs from the plan

Findings 1 to 13 were made at the old baseline. Those the tests or this rebaseline exercise
(1, 2, 3, 9, 10, 11, 12 and 13) were re-checked on the current engine; 4 and 5 were not.
Findings 14 to 20 are new.

1. **UL book ratios cannot be recomputed.** UNIT_LINKED does not export eligible lives, the
   denominator of `*_pp`. `ul.total_reserve_pp` is therefore read as written for a single run
   and is never combined (`measures.yaml` note). This contradicts the §6.2 sketch
   `denominator: eligible_lives`.
2. **The RI CSM release takes both signs.** The CSM, loss-component and loss-recovery releases
   are stored negative. `ri_csm_release` can be positive, so its sign convention is
   `release_toward_zero`, not `negative_movement`.
3. **What the 7.5e-9 figure measures.** It is the largest per-row residual when summed left to
   right (7.45e-9). Exactly rounded, that residual is 5.59e-9. Across all rows, the summed
   residual is 5.6e-8.
4. **`pct_change` from zero.** The engine writes 0.0 for a change from 0 to 0 and leaves the
   value blank only for a non-zero change from zero. §7 says the value is "never filled with
   zero"; `attribution.pct_change` follows the engine.
5. **Equity bounds.** The §6.1 code uses a closed interval for equity shocks; guardrail G-4
   uses [0, 0.6). `ShockSpec` follows G-4. The engine accepts [0, 1), additive only, with no
   window.
6. **Evidence ids.** The §5 sketch derives `evidence_id` from `result_sha256`, so two
   different measures that both equal 0.0 would share an id. `seal` hashes the whole claim
   except `computed_at`.
7. **The DuckDB guard.** In DuckDB 2.0, `allowed_directories` still permits `COPY ... TO`
   into the allowed folder. The catalogue uses `allowed_paths`, an exact list of Parquet
   files, set before external access is disabled and the configuration is locked.
8. **Saved references have no `run_record.json`.** Saved demo runs are catalogued as
   `SavedRunRef`, identified by their manifest entries and file digests. No producing build is
   claimed for them.
9. **Morbidity shocks.** TERM, CREDIT_LIFE, UNIT_LINKED and PARTICIPATING refuse a morbidity
   shock ("shock morbidity is not used by this run"), and so do the four new products. Only
   the three riders accept it.
10. **IFRS 17 aggregate output.** The aggregate output of a UL IFRS 17 run has 29 columns:
    `Projection_Step` and 28 `IFRS17_*` columns, with none of the valuation reserve columns
    (the old record said 29 `IFRS17_*` columns). UL reserve measures therefore apply to
    Valuation runs only.
11. **Inputs referenced by relative paths.** A stress-set source can be named by a path
    relative to the book (`basis/PARTICIPATING/stress-source.json`). It can also list inputs
    that no setting names (`par_correlations.csv`). The ingester matches relative paths and
    names those inputs `file:<name>`.
12. **The UL run-type error message.** It says "UNIT_LINKED supports the Valuation run type
    only", but UNIT_LINKED accepts Valuation, StressCapital and IFRS17. Only Sensitivities
    and TechnicalProvisions are refused.
13. **Gap G2 is unchanged.** `check` passes UL Valuation with Cases. `run` then fails with
    `UNIT_LINKED: impact measure CASHFLOWS_GROSS_RESERVE_PP_RESERVING is absent`, after
    writing the Base outputs (`tests/test_capabilities_contract.py`, `-m engine`). In later
    builds `check` refuses these Cases before projection; the gap itself remains.
14. **A TechnicalProvisions run type.** The engine accepts `Run_Type: TechnicalProvisions`
    (docs/technical-provisions.md, illustrative) for TERM, CREDIT_LIFE and the three riders.
    The old matrix did not list it; it does now. UNIT_LINKED, PARTICIPATING and the four new
    products refuse it.
15. **Annuity reserves are reported at step 0.** For DEFERRED_ANNUITY and IMMEDIATE_ANNUITY
    the engine's case impacts read `CASHFLOWS_RESERVE_*` at step 0, the valuation-date present
    value (docs/products/immediate-annuity.md, "Reserves"). Every other product reports step 1
    (docs/output-conventions.md). The annuity measures use step 0.
16. **The account products export their reserving-basis reserve only as a ratio.**
    UNIVERSAL_LIFE and NONPAR_SAVINGS write `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` and
    `CASHFLOWS_NET_RESERVE_PP_RESERVING`, but neither the reserve amount nor its eligible
    lives. The ratios are read as written and never combined. The gross ratio is 0 at step 0,
    where only the net ratio is kept.
17. **No capital or IFRS 17 for the four new products.** They declare Valuation and Cases only
    in `avk.api.capabilities()` and refuse StressCapital, IFRS17 and TechnicalProvisions at
    preflight. Capital for UNIVERSAL_LIFE and NONPAR_SAVINGS is the required solvency capital
    in the Valuation output (zero at step 0). `Measure.applies_to` now also requires one of
    the measure's run types in the product's capability row, so the `any` capital and
    IFRS 17 measures skip these products.
18. **Kernel identities and wheel digests are platform-dependent.** See "Engine baseline".
19. **`avk.api.demo_products()` lists the seven original products.** `avk demo generate`
    makes books for all eleven, and the tests use the command line.
20. **The savings MCEV frictional cost is negative at step 1.** On the demo,
    `MCEV_FCC_BE` of UNIVERSAL_LIFE and NONPAR_SAVINGS is positive at step 0 and negative from
    step 1. No measure reads it; this is recorded for the maintainer.

## Checks

Inside `agentic/`:

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run lint-imports
uv run pytest                  # no projection or compile
uv run pytest -m engine        # opt-in: projects every run type of every product on 24 policies
uv run python scripts/rebaseline.py --check
```

Wrap `pytest -m engine` and the reproduction's run phase in the machine's engine lock, and set
`AVK_CACHE_DIR` to a warm kernel cache.
After changing the engine or its package metadata, run
`uv sync --locked --reinstall-package actuary-valuation-kit` from `agentic/` before the checks.
