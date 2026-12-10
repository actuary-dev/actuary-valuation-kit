# M0 evidence: foundations

This records how milestone M0 of `AGENTIC_ECOSYSTEM_PLAN.md` (§11) was checked, rebaselined on
the current engine (work package WP1). All data is the engine's invented demo
(`tests/saved/demo/10000`, seed 209). No real policy or assumption data was used.

## Engine baseline

The M0 baseline was the head of PR #5 (`fix/known-faults`, `bbe67af`), which had not merged
(decision D10). PR #5 has since merged into `main` (`8d3ccdd`), followed by the Excel replica
(PR #6), phase 3 with four new products (PR #8), the Valuation Studio (PR #7) and the CI tier
(PR #9). The baseline is now the engine source at `db90f79`, the last commit that changed
`src/` on the branch the agent layer is built on.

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
| The 109 old saved tables | | Byte-identical; their manifest entries (classes and row counts) are unchanged |
| `src/avk/testing/parity.py` | | Unchanged |
| Run types | Valuation, Sensitivities, StressCapital, IFRS17 | Also `TechnicalProvisions`, for TERM, CREDIT_LIFE and the three riders |
| Engine capability API | none | `avk.api.capabilities()`; the four new products declare Valuation and Cases only |
| Reproduction of the old 32 runs (109 tables) | 70 bitwise, 39 within tolerance, 0 different (macOS) | 105 bitwise, 4 within tolerance, 0 different (Windows); the 20 new tables are all bitwise |
| Largest reproduction difference | 4.6e-9 absolute in a UL column whose largest magnitude is 3.5e-7 | 2.3e-14 relative (`loss_component_experience`, UL roll-forward) |

The expected numbers of runs and tables are no longer constants in the tests. They come from
`tests/saved/demo/MANIFEST.json`.

## Exit criteria

| Criterion | Result | Evidence |
|---|---|---|
| The saved demo runs ingest | Every saved run in the manifest (40 runs, 129 tables) is catalogued as `SavedRunRef`. Each table follows its mode's layout, has a queryable view with the manifest's row count, and reproduces the saved table bit for bit. | `tests/test_catalog.py::test_every_saved_run_is_catalogued`, `::test_saved_tables_follow_the_known_layouts`, `::test_stored_tables_reproduce_the_saved_references` |
| ... and reproduce under `avk.testing.parity` | Every mode was re-run through `avk.api.run` on regenerated books, then ingested and compared: of 129 tables, 125 are bitwise equal, 4 are within tolerance and none differ (generated table below). | `scripts/reproduce_demo.py run`, `verify`, `report` |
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
| Source commit (last change to `src/`) | `db90f7997995eb7c68f9f76bedca93baa4950620` |
| Source tree (`git rev-parse HEAD:src`) | `7547db3bf63afe0f8f3b0f1866c2cb5d6a340f18` |
| Engine version | `0.1.0` |
| Wheel SHA-256 (windows, crlf sources) | `39ad413f43c94fcfd0c62338048d70e09d2180ff80f8f305741fcaa24592071c` |
| Saved-demo manifest SHA-256 | `2a0b8b0436831035dab29bbe92c5ea790b2d3e103d13f377ab4effa876eca8ce` |
| Saved tables SHA-256 (every manifest file) | `cdc16c301745e1d776528e9201374c0217c261b80c72a23c3510797cddd5a4fa` |
| `src/avk/testing/parity.py` SHA-256 (LF) | `4a4cc42c7256f680e14462461bde861a64f2f0cb71f254d949ef028b549474c0` |

Valuation kernel identities on `AMD64`:

| Product | Kernel identity |
|---|---|
| ACCIDENTAL_DEATH_RIDER | `24a556e1228396b8727fe5070f9066ff24843a30c06de83ce3eaf142370f80d7` |
| CREDIT_LIFE | `01c367124d6d13baea45063a418b8e4ec100059396192c86280d9cb676d2d621` |
| CRITICAL_ILLNESS_RIDER | `eadb901ae771b8e62a97e351502058c6d21ef9a3dd95bccea4bae6af70a58285` |
| DEFERRED_ANNUITY | `e020a77ef0c266ed64447d27148a03b8fa091ed6a6968543cbff5c15404b0c56` |
| DISABILITY_RIDER | `c262d7556647d285a164fe54e7b9b22a1fe07b4c2519b5c472a2c8681749569e` |
| IMMEDIATE_ANNUITY | `fc5e28b0fff08dfef065f2f2fa4129a7cde67c8e59708fa2ad7f06b4cb1932ca` |
| NONPAR_SAVINGS | `8de6a21154cab651ac94ddeb89354f3f020a0aaa9e2e6f7d94f136f99d9a4a96` |
| PARTICIPATING | `cc901378f4a601dea75907ad99835e8e4a9371b795bd54b33d6f38a9b26be965` |
| TERM | `037a0b56f3ceea618918b5e7f25890cd4fdd418ad4e6f4a90a39722a26699e3a` |
| UNIT_LINKED | `cd521d395f2d1a8e38d971df09020930a43cd4b5e9c6a9ce4d6cc68617ab0fac` |
| UNIVERSAL_LIFE | `46d7cfb8d83034fec5079af3d0e969eaf18c7ac41cd45fb4a69118c2668ce517` |

### Reproduction of the saved demo

Engine build: version `0.1.0`, wheel SHA-256 `39ad413f43c94fcfd0c62338048d70e09d2180ff80f8f305741fcaa24592071c`, commit `9fd80b878516367d601d7cfe31b9778b0e88745a`. Books: 10,000 invented policies per product, seed 209.

Across the 40 runs and 129 tables: 125 tables are bitwise equal, 4 are within tolerance and 0 differ.
The run phase took 1,476 s of engine time for these runs.

| Product | Mode | Run id | Seconds | Tables | Bitwise | Within tolerance | Different |
|---|---|---|---:|---:|---:|---:|---:|
| ACCIDENTAL_DEATH_RIDER | capital | `run_8e429a58ddc27f93` | 22.4 | 2 | 1 | 1 | 0 |
| ACCIDENTAL_DEATH_RIDER | cases | `run_45d173cbc7b9bc7d` | 15.0 | 3 | 3 | 0 | 0 |
| ACCIDENTAL_DEATH_RIDER | measurement | `run_d53883974971fe7b` | 31.7 | 3 | 3 | 0 | 0 |
| ACCIDENTAL_DEATH_RIDER | rollforward | `run_df1849ddd8ce219e` | 9.9 | 8 | 8 | 0 | 0 |
| ACCIDENTAL_DEATH_RIDER | valuation | `run_f35464fe9831c725` | 1.7 | 1 | 1 | 0 | 0 |
| CREDIT_LIFE | capital | `run_8a282d1de0813cc1` | 27.4 | 2 | 2 | 0 | 0 |
| CREDIT_LIFE | cases | `run_a153d6b9bc704762` | 17.6 | 3 | 3 | 0 | 0 |
| CREDIT_LIFE | measurement | `run_d8920fe80178906f` | 33.8 | 3 | 3 | 0 | 0 |
| CREDIT_LIFE | rollforward | `run_ae416f3665b0fa3b` | 10.8 | 8 | 8 | 0 | 0 |
| CREDIT_LIFE | valuation | `run_ae6cd9925bc9eb54` | 1.1 | 1 | 1 | 0 | 0 |
| CRITICAL_ILLNESS_RIDER | capital | `run_b44f71809a42eabb` | 33.0 | 2 | 2 | 0 | 0 |
| CRITICAL_ILLNESS_RIDER | cases | `run_803cbeb25a64bbe5` | 21.2 | 3 | 3 | 0 | 0 |
| CRITICAL_ILLNESS_RIDER | measurement | `run_e796580adcf804cd` | 47.3 | 3 | 3 | 0 | 0 |
| CRITICAL_ILLNESS_RIDER | rollforward | `run_63b977f7568134bf` | 14.2 | 8 | 8 | 0 | 0 |
| CRITICAL_ILLNESS_RIDER | valuation | `run_52c1f5bb592b24df` | 1.6 | 1 | 1 | 0 | 0 |
| DEFERRED_ANNUITY | cases | `run_bf4fd1914fd171fd` | 17.7 | 4 | 4 | 0 | 0 |
| DEFERRED_ANNUITY | valuation | `run_4ce4c81145234419` | 1.6 | 1 | 1 | 0 | 0 |
| DISABILITY_RIDER | capital | `run_704f33dd589599ff` | 42.1 | 2 | 1 | 1 | 0 |
| DISABILITY_RIDER | cases | `run_de60b8c7e17d35fc` | 19.3 | 3 | 3 | 0 | 0 |
| DISABILITY_RIDER | measurement | `run_5cbbec95b60b8ba3` | 40.5 | 3 | 3 | 0 | 0 |
| DISABILITY_RIDER | rollforward | `run_bf51b9c6eec20f2e` | 10.5 | 8 | 8 | 0 | 0 |
| DISABILITY_RIDER | valuation | `run_23ee8d493ed03047` | 1.0 | 1 | 1 | 0 | 0 |
| IMMEDIATE_ANNUITY | cases | `run_aeb51c541ef968a8` | 6.8 | 4 | 4 | 0 | 0 |
| IMMEDIATE_ANNUITY | valuation | `run_67df01c68c253772` | 0.5 | 1 | 1 | 0 | 0 |
| NONPAR_SAVINGS | cases | `run_b95ab9ed006d664c` | 13.1 | 4 | 4 | 0 | 0 |
| NONPAR_SAVINGS | valuation | `run_12a03b76d0ba98df` | 0.8 | 1 | 1 | 0 | 0 |
| PARTICIPATING | capital | `run_0c1607169a1c2738` | 48.0 | 3 | 3 | 0 | 0 |
| PARTICIPATING | measurement | `run_125d290d6a50be8b` | 80.7 | 5 | 5 | 0 | 0 |
| PARTICIPATING | valuation | `run_9e49fdb691274285` | 55.1 | 2 | 2 | 0 | 0 |
| TERM | capital | `run_0961e5be97a8679e` | 27.3 | 2 | 1 | 1 | 0 |
| TERM | cases | `run_ae6b03e15baadcc2` | 17.6 | 3 | 3 | 0 | 0 |
| TERM | measurement | `run_1143266fdd60e01f` | 39.5 | 3 | 3 | 0 | 0 |
| TERM | rollforward | `run_43e2091605533921` | 12.1 | 8 | 8 | 0 | 0 |
| TERM | valuation | `run_e9da8822ed5e436e` | 1.2 | 1 | 1 | 0 | 0 |
| UNIT_LINKED | capital | `run_5b462bfd9bb97cd5` | 239.6 | 2 | 2 | 0 | 0 |
| UNIT_LINKED | measurement | `run_0eb0b636a5fdf3d0` | 219.6 | 3 | 3 | 0 | 0 |
| UNIT_LINKED | rollforward | `run_7faabb11507543f6` | 62.9 | 8 | 7 | 1 | 0 |
| UNIT_LINKED | valuation | `run_93e0cd039eed8818` | 203.7 | 1 | 1 | 0 | 0 |
| UNIVERSAL_LIFE | cases | `run_7e797ef8f4f891c1` | 24.4 | 4 | 4 | 0 | 0 |
| UNIVERSAL_LIFE | valuation | `run_09887755a7ebd729` | 1.8 | 1 | 1 | 0 | 0 |

Largest differences among the tables within tolerance (relative to the saved value, and scaled by the column's largest magnitude):

| Product | Mode | Table | Column | Max relative | Max scaled |
|---|---|---|---|---:|---:|
| UNIT_LINKED | rollforward | `IFRS17_rollforward.parquet` | `loss_component_experience` | 2.28e-14 | 1.47e-15 |
| UNIT_LINKED | rollforward | `IFRS17_rollforward.parquet` | `csm_experience` | 1.45e-14 | 3.36e-15 |
| UNIT_LINKED | rollforward | `IFRS17_rollforward.parquet` | `csm_release` | 4.28e-16 | 2.04e-16 |
| UNIT_LINKED | rollforward | `IFRS17_rollforward.parquet` | `csm_closing` | 3.68e-16 | 1.6e-16 |
| ACCIDENTAL_DEATH_RIDER | capital | `ACCIDENTAL_DEATH_RIDER_StressCapital_aggregate_output.parquet` | `cost_of_capital` | 3.43e-16 | 1.8e-18 |

IFRS 17 roll-forwards, saved runs (opening + movements = closing, per row and per product, value class):

| Product | Balance | Rows | Max row residual | Max product residual | Allowed | Closes | Release sign holds |
|---|---|---:|---:|---:|---:|---|---|
| ACCIDENTAL_DEATH_RIDER | csm | 8 | 1.02e-10 | 2.69e-10 | 3.83 | True | True |
| ACCIDENTAL_DEATH_RIDER | loss_component | 8 | 7.96e-12 | 1.82e-12 | 0.188 | True | True |
| ACCIDENTAL_DEATH_RIDER | ri_csm | 8 | 3.87e-12 | 4.26e-12 | 0.0385 | True | True |
| ACCIDENTAL_DEATH_RIDER | loss_recovery_component | 8 | 2.27e-13 | 1.59e-12 | 0.0619 | True | True |
| CREDIT_LIFE | csm | 8 | 5.82e-11 | 3.78e-10 | 4.58 | True | True |
| CREDIT_LIFE | loss_component | 8 | 7.28e-12 | 2.73e-11 | 0.628 | True | True |
| CREDIT_LIFE | ri_csm | 8 | 1.82e-11 | 1.64e-11 | 0.193 | True | True |
| CREDIT_LIFE | loss_recovery_component | 8 | 7.73e-12 | 1.5e-11 | 0.158 | True | True |
| CRITICAL_ILLNESS_RIDER | csm | 8 | 3.35e-10 | 4.22e-10 | 6.13 | True | True |
| CRITICAL_ILLNESS_RIDER | loss_component | 8 | 4e-11 | 1.82e-11 | 1.59 | True | True |
| CRITICAL_ILLNESS_RIDER | ri_csm | 8 | 2e-11 | 3.18e-11 | 0.521 | True | True |
| CRITICAL_ILLNESS_RIDER | loss_recovery_component | 8 | 2.18e-11 | 1.82e-11 | 0.706 | True | True |
| DISABILITY_RIDER | csm | 8 | 2.62e-10 | 1.46e-10 | 6.33 | True | True |
| DISABILITY_RIDER | loss_component | 8 | 2.1e-12 | 5.09e-11 | 0.694 | True | True |
| DISABILITY_RIDER | ri_csm | 8 | 2.14e-11 | 9.09e-13 | 0.206 | True | True |
| DISABILITY_RIDER | loss_recovery_component | 8 | 4.09e-12 | 1.36e-12 | 0.299 | True | True |
| TERM | csm | 8 | 7.57e-10 | 1.43e-09 | 14.9 | True | True |
| TERM | loss_component | 8 | 6.37e-11 | 9.82e-11 | 0.771 | True | True |
| TERM | ri_csm | 8 | 2.73e-11 | 2.18e-11 | 0.256 | True | True |
| TERM | loss_recovery_component | 8 | 1.36e-11 | 8.19e-12 | 0.412 | True | True |
| UNIT_LINKED | csm | 240 | 5.59e-09 | 5.59e-08 | 1.42e+03 | True | True |
| UNIT_LINKED | loss_component | 240 | 3.38e-09 | 1.3e-08 | 482 | True | True |
| UNIT_LINKED | ri_csm | 240 | 0 | 0 | 1e-05 | True | True |
| UNIT_LINKED | loss_recovery_component | 240 | 0 | 0 | 1e-05 | True | True |

Identities of the semantic layer, saved runs (Base case of each run, value class; the largest residual over the product's runs, and whether all hold):

| Product | Measure | Step | Runs | Largest residual | Allowed there | Holds |
|---|---|---:|---:|---:|---:|---|
| DEFERRED_ANNUITY | `account.end_in_force` | 1 | 2 | -3.88e-08 | 490 | True |
| DEFERRED_ANNUITY | `deferred_annuity.be_reserve` | 0 | 2 | 3.28e-07 | 578 | True |
| DEFERRED_ANNUITY | `deferred_annuity.reserve` | 0 | 2 | -2.09e-07 | 651 | True |
| NONPAR_SAVINGS | `account.end_in_force` | 1 | 2 | -1.21e-08 | 1.35e+03 | True |
| NONPAR_SAVINGS | `nonpar_savings.net_reserve_pp` | 1 | 2 | 0 | 0.137 | True |
| UNIT_LINKED | `ul.non_unit_reserve` | 1 | 1 | 2.61e-08 | 38.5 | True |
| UNIT_LINKED | `ul.total_reserve` | 1 | 1 | 2.07e-06 | 2.08e+04 | True |
| UNIVERSAL_LIFE | `account.end_in_force` | 1 | 2 | -2.07e-07 | 352 | True |
| UNIVERSAL_LIFE | `universal_life.net_reserve_pp` | 1 | 2 | 0 | 0.0326 | True |

IFRS 17 roll-forwards, reproduced runs (opening + movements = closing, per row and per product, value class):

| Product | Balance | Rows | Max row residual | Max product residual | Allowed | Closes | Release sign holds |
|---|---|---:|---:|---:|---:|---|---|
| ACCIDENTAL_DEATH_RIDER | csm | 8 | 1.02e-10 | 2.69e-10 | 3.83 | True | True |
| ACCIDENTAL_DEATH_RIDER | loss_component | 8 | 7.96e-12 | 1.82e-12 | 0.188 | True | True |
| ACCIDENTAL_DEATH_RIDER | ri_csm | 8 | 3.87e-12 | 4.26e-12 | 0.0385 | True | True |
| ACCIDENTAL_DEATH_RIDER | loss_recovery_component | 8 | 2.27e-13 | 1.59e-12 | 0.0619 | True | True |
| CREDIT_LIFE | csm | 8 | 5.82e-11 | 3.78e-10 | 4.58 | True | True |
| CREDIT_LIFE | loss_component | 8 | 7.28e-12 | 2.73e-11 | 0.628 | True | True |
| CREDIT_LIFE | ri_csm | 8 | 1.82e-11 | 1.64e-11 | 0.193 | True | True |
| CREDIT_LIFE | loss_recovery_component | 8 | 7.73e-12 | 1.5e-11 | 0.158 | True | True |
| CRITICAL_ILLNESS_RIDER | csm | 8 | 3.35e-10 | 4.22e-10 | 6.13 | True | True |
| CRITICAL_ILLNESS_RIDER | loss_component | 8 | 4e-11 | 1.82e-11 | 1.59 | True | True |
| CRITICAL_ILLNESS_RIDER | ri_csm | 8 | 2e-11 | 3.18e-11 | 0.521 | True | True |
| CRITICAL_ILLNESS_RIDER | loss_recovery_component | 8 | 2.18e-11 | 1.82e-11 | 0.706 | True | True |
| DISABILITY_RIDER | csm | 8 | 2.62e-10 | 1.46e-10 | 6.33 | True | True |
| DISABILITY_RIDER | loss_component | 8 | 2.1e-12 | 5.09e-11 | 0.694 | True | True |
| DISABILITY_RIDER | ri_csm | 8 | 2.14e-11 | 9.09e-13 | 0.206 | True | True |
| DISABILITY_RIDER | loss_recovery_component | 8 | 4.09e-12 | 1.36e-12 | 0.299 | True | True |
| TERM | csm | 8 | 7.57e-10 | 1.43e-09 | 14.9 | True | True |
| TERM | loss_component | 8 | 6.37e-11 | 9.82e-11 | 0.771 | True | True |
| TERM | ri_csm | 8 | 2.73e-11 | 2.18e-11 | 0.256 | True | True |
| TERM | loss_recovery_component | 8 | 1.36e-11 | 8.19e-12 | 0.412 | True | True |
| UNIT_LINKED | csm | 240 | 5.59e-09 | 4.47e-08 | 1.42e+03 | True | True |
| UNIT_LINKED | loss_component | 240 | 3.38e-09 | 1.3e-08 | 482 | True | True |
| UNIT_LINKED | ri_csm | 240 | 0 | 0 | 1e-05 | True | True |
| UNIT_LINKED | loss_recovery_component | 240 | 0 | 0 | 1e-05 | True | True |

Identities of the semantic layer, reproduced runs (Base case of each run, value class; the largest residual over the product's runs, and whether all hold):

| Product | Measure | Step | Runs | Largest residual | Allowed there | Holds |
|---|---|---:|---:|---:|---:|---|
| DEFERRED_ANNUITY | `account.end_in_force` | 1 | 2 | -3.88e-08 | 490 | True |
| DEFERRED_ANNUITY | `deferred_annuity.be_reserve` | 0 | 2 | 3.28e-07 | 578 | True |
| DEFERRED_ANNUITY | `deferred_annuity.reserve` | 0 | 2 | -2.09e-07 | 651 | True |
| NONPAR_SAVINGS | `account.end_in_force` | 1 | 2 | -1.21e-08 | 1.35e+03 | True |
| NONPAR_SAVINGS | `nonpar_savings.net_reserve_pp` | 1 | 2 | 0 | 0.137 | True |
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
    `UNIT_LINKED: impact measure cashflows_gross_reserve_pp_reserving is absent`, after
    writing the Base outputs (`tests/test_capabilities_contract.py`, `-m engine`).
14. **A TechnicalProvisions run type.** The engine accepts `Run_Type: TechnicalProvisions`
    (docs/technical-provisions.md, illustrative) for TERM, CREDIT_LIFE and the three riders.
    The old matrix did not list it; it does now. UNIT_LINKED, PARTICIPATING and the four new
    products refuse it.
15. **Annuity reserves are reported at step 0.** For DEFERRED_ANNUITY and IMMEDIATE_ANNUITY
    the engine's case impacts read `cashflows_reserve_*` at step 0, the valuation-date present
    value (docs/products/immediate-annuity.md, "Reserves"). Every other product reports step 1
    (docs/output-conventions.md). The annuity measures use step 0.
16. **The account products export their reserving-basis reserve only as a ratio.**
    UNIVERSAL_LIFE and NONPAR_SAVINGS write `cashflows_gross_reserve_pp_reserving` and
    `cashflows_net_reserve_pp_reserving`, but neither the reserve amount nor its eligible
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
    `MCEV_fcc_BE` of UNIVERSAL_LIFE and NONPAR_SAVINGS is positive at step 0 and negative from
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
