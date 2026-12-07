# M0 evidence: foundations

This records how milestone M0 of `AGENTIC_ECOSYSTEM_PLAN.md` (§11) was checked. All data is the
engine's invented demo (`tests/saved/demo/10000`, seed 209). No real policy or assumption data was
used.

## Engine baseline

PR #5 (`fix/known-faults`) had not merged into `main` when M0 was built (decision D10). M0 is built
and tested against the PR head, as §2.6 and §11 require.

| Item | Value |
|---|---|
| Baseline | PR #5 head, `bbe67af6eb551ee3947b52ca677c66958505c79e` |
| Engine version | `0.1.0` |
| Wheel SHA-256 (`RunRef.engine_build`) | `722d25f05dc0375475549f50edb812955c4853809bb48c5598e839e799b29adf` |
| Checkout used | the plan branch merged with the PR #5 head; `src/`, `tests/`, `uv.lock` and `pyproject.toml` equal the PR head (`tests/test_project.py`) |

`uv_build` wheels are reproducible. The wheel built from the checkout has the same SHA-256 as the PR
head's wheel. `EngineBuild.from_wheel` also checks that every file in the wheel's `RECORD` is
installed with the same digest before a run is attributed to that build.

## Exit criteria

| Criterion | Result | Evidence |
|---|---|---|
| The saved demo runs ingest | All 32 saved runs (109 tables) are catalogued as `SavedRunRef`. The stored copies reproduce the saved tables bit for bit. | `tests/test_catalog.py::test_every_saved_run_is_catalogued`, `::test_stored_tables_reproduce_the_saved_references` |
| ... and reproduce under `avk.testing.parity` | Each mode was re-run through `avk.api.run` on regenerated books, then ingested. Across the 32 runs and 109 tables: 70 tables are bitwise equal, 39 are within tolerance and none differ. | `scripts/reproduce_demo.py` (table below) |
| The roll-forward closes through get_rollforward-equivalent logic | UL CSM: 240 rows. The largest per-row residual is 5.59e-9 when exactly rounded, and 7.45e-9 when summed left to right as the plan measured it. Across all rows the total residual is 5.6e-8, against an allowed 1.1e3. Release is stored negative on every row. All four balances close for all six products that have a roll-forward. The engine-reproduced UL run gives the same residuals. | `tests/test_exit_criteria.py::test_ul_csm_rollforward_closes_with_release_negative`, `::test_every_saved_rollforward_closes` |
| UL identities hold at step 1 | total = unit + non-unit: residual 2.07e-6, allowed 2.08e4. non-unit = gf_reserve_held + revival_provision: residual 2.61e-8, allowed 38.5. Both runs give the same result. | `tests/test_exit_criteria.py::test_ul_reserve_identities_hold_at_step_1` |
| Every analytics function has tests | Hand-calculated tests for all 18 registered functions. The tolerance rule agrees with `parity.compare` at the exact float boundary for every class. | `tests/analytics/` |
| Ruff, mypy and lint-imports pass in `agentic/` | Pass. The import contract was also checked to reject a private engine import (`avk.runs.cases`). | see "Checks" below |

## Reproduction of the saved demo

Commands, with a persistent kernel cache:

```sh
export AVK_CACHE_DIR=$HOME/avk-work/kernel-cache NUMBA_CACHE_DIR=$HOME/avk-work/kernel-cache/numba
uv run python scripts/reproduce_demo.py run $HOME/avk-work/m0-demo
uv run python scripts/reproduce_demo.py verify $HOME/avk-work/m0-demo
```

The run phase took 1,421 s with no cache to start from, and compiled 19 kernels from cold.
UNIT_LINKED took 189 s (capital), 317 s (valuation) and 335 s (measurement). With a warm cache, the
UL roll-forward run took 89 s and a UL Cases probe took 6 s. The verify phase took 8 s.

"Within tolerance" means parity passed, but at least one value differed from the saved value. The
largest relative differences are on values close to zero, where the 1e-5 money floor applies. The
largest is `cashflows_unit_segment_profit_BE` in UL valuation: an absolute difference of 4.6e-9 in a
column whose largest magnitude is 3.5e-7. Every other difference is below 1e-11 relative.

| Product | Mode | Run id | Tables | Bitwise | Within tolerance | Different |
|---|---|---|---:|---:|---:|---:|
| ACCIDENTAL_DEATH_RIDER | capital | `run_a7b875b9a40ccc7e` | 2 | 1 | 1 | 0 |
| ACCIDENTAL_DEATH_RIDER | cases | `run_085bdd70ea5c33ba` | 3 | 2 | 1 | 0 |
| ACCIDENTAL_DEATH_RIDER | measurement | `run_f05f1378e4f3deab` | 3 | 3 | 0 | 0 |
| ACCIDENTAL_DEATH_RIDER | rollforward | `run_64dd0fd43f206f8d` | 8 | 8 | 0 | 0 |
| ACCIDENTAL_DEATH_RIDER | valuation | `run_d468633484f84e9a` | 1 | 1 | 0 | 0 |
| CREDIT_LIFE | capital | `run_bbbc099bb2225435` | 2 | 1 | 1 | 0 |
| CREDIT_LIFE | cases | `run_4e27bb0a7a10ce47` | 3 | 1 | 2 | 0 |
| CREDIT_LIFE | measurement | `run_aba6da75c75613d2` | 3 | 1 | 2 | 0 |
| CREDIT_LIFE | rollforward | `run_4ec96264dd0efa61` | 8 | 2 | 6 | 0 |
| CREDIT_LIFE | valuation | `run_494caafffed00828` | 1 | 0 | 1 | 0 |
| CRITICAL_ILLNESS_RIDER | capital | `run_59580427639e9db9` | 2 | 2 | 0 | 0 |
| CRITICAL_ILLNESS_RIDER | cases | `run_6035a3e52bbf8dc7` | 3 | 1 | 2 | 0 |
| CRITICAL_ILLNESS_RIDER | measurement | `run_4cb4389e8f6afed5` | 3 | 3 | 0 | 0 |
| CRITICAL_ILLNESS_RIDER | rollforward | `run_3fe5b2abd1479653` | 8 | 8 | 0 | 0 |
| CRITICAL_ILLNESS_RIDER | valuation | `run_faacebcb53789d13` | 1 | 1 | 0 | 0 |
| DISABILITY_RIDER | capital | `run_30acf9c04a0078ed` | 2 | 1 | 1 | 0 |
| DISABILITY_RIDER | cases | `run_8bbf34aabe8aa328` | 3 | 1 | 2 | 0 |
| DISABILITY_RIDER | measurement | `run_778da38193b34f2a` | 3 | 3 | 0 | 0 |
| DISABILITY_RIDER | rollforward | `run_fe62380a35f5cb40` | 8 | 8 | 0 | 0 |
| DISABILITY_RIDER | valuation | `run_49479ff8c3404452` | 1 | 1 | 0 | 0 |
| PARTICIPATING | capital | `run_c5157bfb9f73101f` | 3 | 3 | 0 | 0 |
| PARTICIPATING | measurement | `run_932369200bda26b0` | 5 | 3 | 2 | 0 |
| PARTICIPATING | valuation | `run_a96b166f4ac16604` | 2 | 0 | 2 | 0 |
| TERM | capital | `run_74ae1ca0ae6788f3` | 2 | 0 | 2 | 0 |
| TERM | cases | `run_49e92ee266a160eb` | 3 | 1 | 2 | 0 |
| TERM | measurement | `run_6742406266da0eee` | 3 | 3 | 0 | 0 |
| TERM | rollforward | `run_0405d3d68da44d9d` | 8 | 8 | 0 | 0 |
| TERM | valuation | `run_6280db15087fd815` | 1 | 1 | 0 | 0 |
| UNIT_LINKED | capital | `run_2d0dde24ea1dd8cf` | 2 | 0 | 2 | 0 |
| UNIT_LINKED | measurement | `run_5558a26a7274a5ae` | 3 | 1 | 2 | 0 |
| UNIT_LINKED | rollforward | `run_c839873f445e1151` | 8 | 1 | 7 | 0 |
| UNIT_LINKED | valuation | `run_7605a781a66b73e4` | 1 | 0 | 1 | 0 |

Run ids are content-addressed on the engine build, the normalised settings and the input digests.
They depend on the wheel digest above, so another engine build gives other ids.

## Engine behaviour that differs from the plan

1. **UL book ratios cannot be recomputed.** UNIT_LINKED does not export eligible lives, the
   denominator of `*_pp`. `ul.total_reserve_pp` is therefore read as written for a single run and
   is never combined (`measures.yaml` note). This contradicts the §6.2 sketch
   `denominator: eligible_lives`.
2. **The RI CSM release takes both signs.** The CSM, loss-component and loss-recovery releases are
   stored negative. `ri_csm_release` can be positive, so its sign convention is
   `release_toward_zero`, not `negative_movement`.
3. **What the 7.5e-9 figure measures.** It is the largest per-row residual when summed left to
   right (7.45e-9). Exactly rounded, that residual is 5.59e-9. Across all rows, the summed
   residual is 5.6e-8.
4. **`pct_change` from zero.** The engine writes 0.0 for a change from 0 to 0 and leaves the value
   blank only for a non-zero change from zero. §7 says the value is "never filled with zero";
   `attribution.pct_change` follows the engine.
5. **Equity bounds.** The §6.1 code uses a closed interval for equity shocks; guardrail G-4 uses
   [0, 0.6). `ShockSpec` follows G-4. The engine accepts [0, 1), additive only, with no window.
6. **Evidence ids.** The §5 sketch derives `evidence_id` from `result_sha256`, so two different
   measures that both equal 0.0 would share an id. `seal` hashes the whole claim except
   `computed_at`.
7. **The DuckDB guard.** In DuckDB 2.0, `allowed_directories` still permits `COPY ... TO` into the
   allowed folder. The catalogue uses `allowed_paths`, an exact list of Parquet files, set before
   external access is disabled and the configuration is locked.
8. **Saved references have no `run_record.json`.** Saved demo runs are catalogued as
   `SavedRunRef`, identified by their manifest entries and file digests. No producing build is
   claimed for them.
9. **Morbidity shocks.** TERM, CREDIT_LIFE, UNIT_LINKED and PARTICIPATING refuse a morbidity shock
   ("shock morbidity is not used by this run"). The matrix and §6.1 listed morbidity as a shock for
   TERM and CREDIT_LIFE.
10. **IFRS 17 aggregate output.** The aggregate output of an IFRS 17 run has 29 `IFRS17_*` columns,
    and none of the valuation reserve columns. UL reserve measures therefore apply to Valuation
    runs only.
11. **Inputs referenced by relative paths.** A stress-set source can be named by a path relative to
    the book (`basis/PARTICIPATING/stress-source.json`). It can also list inputs that no setting
    names (`par_correlations.csv`). The ingester matches relative paths and names those inputs
    `file:<name>`.
12. **The UL run-type error message.** It says "UNIT_LINKED supports the Valuation run type only",
    but UNIT_LINKED accepts Valuation, StressCapital and IFRS17. Only Sensitivities is refused.
13. **Gap G2 is unchanged on the PR #5 head.** `check` passes UL Valuation with Cases. `run` then
    fails with `UNIT_LINKED: impact measure cashflows_gross_reserve_pp_reserving is absent`, after
    writing the Base outputs (`tests/test_capabilities_contract.py`, `-m engine`).

## Checks

Inside `agentic/`:

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run lint-imports
uv run pytest                 # 206 tests, about 30 s; no projection or compile
uv run pytest -m engine       # opt-in: projects UNIT_LINKED; set AVK_CACHE_DIR to a warm cache
```
