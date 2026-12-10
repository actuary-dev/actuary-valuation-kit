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

The expected numbers of runs and tables are no longer constants in the tests. They come from
`tests/saved/demo/MANIFEST.json`.

## Exit criteria

| Criterion | Result | Evidence |
|---|---|---|
| The saved demo runs ingest | Every saved run in the manifest (40 runs, 129 tables) is catalogued as `SavedRunRef`. Each table follows its mode's layout, has a queryable view with the manifest's row count, and reproduces the saved table bit for bit. | `tests/test_catalog.py::test_every_saved_run_is_catalogued`, `::test_saved_tables_follow_the_known_layouts`, `::test_stored_tables_reproduce_the_saved_references` |
| ... and reproduce under `avk.testing.parity` | Every mode was re-run through `avk.api.run` on regenerated books, then ingested and compared. See the generated table below: none differ. | `scripts/reproduce_demo.py run`, `verify`, `report` |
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
