# Agentic Actuarial Ecosystem: Architecture and Implementation Plan

Status: proposal for maintainer review. Date: 2026-12-07.
Scope: an agent layer that answers actuaries' analytical questions by querying, running, comparing and
explaining Actuary Valuation Kit (AVK) results. It does not change any engine module, numerical result or
saved table. Every engine change it would benefit from is listed as a separate, opt-in
[engine enabler](#13-engine-enablers-separate-maintainer-reviewed-changes).

## Contents

1. [Executive summary](#1-executive-summary)
2. [Phase 1: codebase audit](#2-phase-1-codebase-audit), including [unmerged work](#26-unmerged-work-open-pr-5-fixknown-faults)
3. [Design principles](#3-design-principles)
4. [Target architecture](#4-target-architecture)
5. [Shared schemas and the provenance model](#5-shared-schemas-and-the-provenance-model)
6. [MCP server layer](#6-mcp-server-layer)
7. [Deterministic analytics library and sandbox](#7-deterministic-analytics-library-and-sandbox)
8. [LangGraph multi-agent orchestration](#8-langgraph-multi-agent-orchestration)
9. [End-to-end trace walkthroughs](#9-end-to-end-trace-walkthroughs)
10. [Directory layout](#10-directory-layout)
11. [Phased rollout](#11-phased-rollout)
12. [Dependencies and infrastructure](#12-dependencies-and-infrastructure)
13. [Engine enablers (separate, maintainer-reviewed changes)](#13-engine-enablers-separate-maintainer-reviewed-changes)
14. [Evaluation suite](#14-evaluation-suite)
15. [Risks and mitigations](#15-risks-and-mitigations)
16. [Decisions requested from maintainers](#16-decisions-requested-from-maintainers)
17. [References](#17-references)

---

## 1. Executive summary

AVK is a Python engine whose formula components compile into float64 Numba kernels. It already has the
properties an auditable agent system needs:

- deterministic, batch- and thread-invariant results;
- strict Pydantic run contracts;
- an input-fingerprinted `run_record.json` for every run;
- one public API (`avk.api`);
- a single numerical tolerance policy (`avk.testing.parity`).

It has no job queue, no cross-run catalogue, no generic reserve analysis of change (AoC) and no full
Solvency II balance sheet. Section 2.5 lists these gaps; they decide what the agents can answer today.
Section 2.6 covers the one unmerged branch, open PR #5 (`fix/known-faults`). Its fixes to result
comparison, policy-number typing, error redaction and IFRS 17 book ratios are prerequisites for M0.

The proposed system has five parts:

- **Three MCP servers.** `valuation-engine-mcp` runs jobs. `actuarial-data-mcp` serves read-only DuckDB
  queries over an immutable run catalogue. `methodology-docs-mcp` provides hybrid search over the
  repository docs and regulation, plus formula lineage from `avk compile --explain`.
- **A LangGraph supervisor graph.** It has four specialists: AoC, cross-basis, sensitivity and data
  analyst.
- **A library of tested analytics functions.** Waterfalls, convexity and floor bite are computed here.
  A language model never does arithmetic.
- **An evidence ledger.** It links every cited figure to a run ID, input digests, the engine version, the
  kernel identity and an SQL hash or function call.
- **An audit gate.** It renders numbers from evidence placeholders and rejects any narrative that contains
  a number it cannot trace.

Rollout follows the requested milestones:

| Milestone | Scope |
|---|---|
| M1 | Read-only copilot over existing runs. No model execution risk. |
| M2 | On-demand cohort runs, shock ladders and chained AoC runs, behind human approval. |
| M3 | Cross-basis reconciliation, LangSmith or OpenTelemetry tracing, and an evaluation suite that gates CI. |

The agent layer is a separate uv project (`agentic/`). It imports only `avk.api` and `avk.testing.parity`,
like the existing `avk.ui` boundary. The `avk` wheel, `uv.lock` and every saved table stay unchanged.

---

## 2. Phase 1: codebase audit

All paths are relative to the repository root. Numbers marked *measured* were taken on the 4-vCPU,
15 GiB container used for this audit. Section 2.4 gives the conditions.

### 2.1 Engine entry points and execution

AVK has no C++ or Rust bindings and no job scheduler. Execution is synchronous and in-process. The
optional progress callback and the atomically replaced `run_status.json` are the only progress hooks.

| Capability | Entry point | Mechanism |
|---|---|---|
| Validate | `avk check RUN` / `avk.api.check(config, root=, dump_inputs=)` returns `CheckReport`; `avk.api.preflight()` returns `list[Check]` | `src/avk/runs/check.py`. The same input gate as `run`. Every input is loaded and validated before projection. |
| Run any run type | `avk run RUN [--output DIR] [--diagnostics DIR]` / `avk.api.run(config, *, root, progress, diagnostics, output, write_policy_capital)` returns `RunResult(run_type, files, kernels, timings, notes, diagnostics, cache_hits)` | `src/avk/runs/registry.py`: `run()` builds a `RunContext` and an `Audit`, then dispatches through `RunTypeRegistry.default()`. Third parties can add run types through the `avk.run_types` entry-point group. |
| Deterministic valuation | `Run_Type: Valuation` | `src/avk/runs/valuation.py` (`Valuation._execute_product`). `DeterministicCurveESG` (`src/avk/esg/deterministic.py`) projects one path. |
| Stochastic valuation | `Inputs.Scenarios` set to `{Source: generator, Generator: MultiAssetLognormalESG}` or `{Source: parquet}`; `avk scenarios generate`; `Scenario_Summary` | `src/avk/esg/multi_asset.py`, `src/avk/esg/supplied.py`, `src/avk/runs/scenario_statistics.py` (`tvog`, `ul_tvog`). The participating scenario library is `avk scenarios participating` with `avk.api.par_supportability`. |
| Shock sensitivities | `Cases` on `Valuation` or `Sensitivities` | `src/avk/runs/cases.py`. Mortality, morbidity, lapse, expense and inflation shocks are run parameters, so they need no recompilation. An `interest` shock is additive or multiplicative on every field of the `interest_rates` table and regenerates the deterministic scenarios. `equity` is an immediate fall (UL and PAR only). `Mass_Lapse` and month windows are supported. `Overrides` accepts `Tables`, `Parameters`, `Curves`, `Valuation_Date` and `Policy_Data` (`src/avk/runs/overrides.py`). Output: one subfolder per case plus `cases_impact.csv`. |
| Stress capital | `Run_Type: StressCapital` with `Stress_Set` | `src/avk/runs/stress_capital.py` and `src/avk/model/measures/stress.py`. Methods are `revaluation`, `mass_lapse` and `catastrophe`. Correlation produces diversified and combined capital, then operational risk, `cost_of_capital` and `pv_cost_of_capital`. Solvency II-style presets are in `src/avk/presets/*.yaml`. |
| IFRS 17 measurement | `Run_Type: IFRS17` with an `IFRS17` block | `src/avk/runs/ifrs17.py`, `src/avk/runs/ifrs17_settings.py`, `src/avk/model/measures/ifrs17.py` (`measurement`, `recognition`). |
| AoC (IFRS 17 only) | `IFRS17.Roll_Forward` with `{Opening, Opening_Balances}` | `configure_rollforward` (`src/avk/runs/ifrs17_rollforward_settings.py`) creates three checked cases: `Opening`, `Prior assumptions` and the closing `Base`. `build_rollforward` (`src/avk/runs/ifrs17_rollforward.py`) and `rollforward` (`src/avk/model/measures/ifrs17_rollforward.py`) apply fixed-order steps per (Product, portfolio, cohort, profitability). |
| Product utilities | `avk par calibrate`, `avk par sensitivities`, `avk ul compliance`, `avk ul illustration`, `avk ul additions` | `src/avk/runs/par_calibration.py`, `par_sensitivities.py`, `ul_compliance.py` |
| Compilation and lineage | `avk compile [CODE] [--explain \| --list]` / `avk.api.compile(...)` returns `list[KernelInfo]` | `src/avk/model/compiler/*`, `src/avk/model/emit/numba_cpu.py`. `--explain` prints a deterministic, ASCII account of every column's formula and schedule (`src/avk/model/compiler/explain.py`). Kernels are cached in `AVK_CACHE_DIR`, keyed by a content identity. |
| Demo books | `avk demo generate DIR --product CODE --count N --seed S` | `src/avk/demo/*`. Writes `valuation.json`, `cases.json`, `capital.json`, `measurement.json` and `rollforward.json`. UL has no `cases.json`. All demo data is invented. |

Products: `TERM`, `ACCIDENTAL_DEATH_RIDER`, `CRITICAL_ILLNESS_RIDER`, `DISABILITY_RIDER`, `CREDIT_LIFE`,
`UNIT_LINKED` and `PARTICIPATING` (`src/avk/products/registry.py`). Third parties can add products through
the `avk.products` entry-point group.

Run-type support per product, from `src/avk/products/*/preparation.py`:

| Product | Valuation | Sensitivities | StressCapital | IFRS17 | IFRS 17 model |
|---|---|---|---|---|---|
| TERM, three riders, CREDIT_LIFE | yes | yes | yes | yes | GMM (`Ifrs*Factory` chosen in `runs/check.py: run_factory`) |
| UNIT_LINKED | yes, without `Cases` (see 2.5) | **rejected** ("UNIT_LINKED supports the Valuation run type only") | yes | yes | VFA |
| PARTICIPATING | yes | yes | yes | yes | VFA |

### 2.2 Data models and schemas

**Run configuration.** `RunConfig` in `src/avk/runs/config.py` is a strict Pydantic model. Its generated
reference is `docs/reference/run-file.md`. Fields: `Valuation_Date`, `fiscal_start_month`,
`Projection_Term`, `Run_Type`, `Products_to_run`, `Output_path`, `Output_seriatim_cf_flag`, `Batch_Size`,
`Inputs`, `Cases`, `Stress_Set`, `IFRS17`, `Scenario_Summary`, `Dynamic_Lapse` and `Device`.
Nested case, stress and IFRS 17 settings are validated by the run layer
(`docs/reference/analysis-settings.md`). Unknown keys are rejected.

**Input locations.** `InputSpec` and `Location` (`src/avk/inputs/registry.py`) map a logical table name
to a CSV, Parquet or SQL source and a named format such as `avk_mortality_v1`, `avk_lapse_v1` or
`avk_curves_v1` (`src/avk/inputs/public_formats.py`, `docs/reference/table-formats.md`). SQL needs the
`sql` or `mssql` extra.

**Policy tapes.** Each product has one policy table, sometimes with companion tables:

- `UNIT_LINKED`: `policies_ul` plus `policy_funds_ul` (fund holdings).
- `PARTICIPATING`: `policies_par` plus an optional policy-capital table.

The policy adapter prepares model points (`src/avk/model/data.py: ModelPoints`) in batches. Large Parquet
books can be streamed (`Stream_Parquet_Path`). Policy tables contain personal data such as Date of Birth,
Gender and Smoking Status; see risk R9.

**Assumptions.** These are logical tables per product (for example `mortality`, `lapse_rates_ul`,
`commissions_ul`, `ul_funds`, `ul_variants`, `par_bonus_rates`) plus a long `product_parameters` table
with columns (product, parameter, value). Assumptions are evaluated on three bases: `reserving`, `be`
and `mc` (`by_basis` and `at_basis` in `src/avk/model/lang.py`).

Curves:

| Table | Fields |
|---|---|
| `interest_rates` | `roi`, `vroi`, `reference_forward_rates` |
| `ifrs17_interest_rates` | `if17_current_roi`, `if17_locked_in_rate` |
| `locked` | calendar cohort curves |
| `par_spot_rates` | `risk_free`, `ifrs17` |
| `par_fund_curves`, `ul_asset_returns` | fund and asset returns |

The demo basis is invented (`src/avk/demo/README.md`).

**Economic scenarios.** `ScenarioSet` holds ids, weights, monthly variables, measure and provenance.
Supplied Parquet files have the columns `Scenario`, `Seed`, `Month`, one column per variable and an
optional `Weight` (`docs/scenarios.md`).

**Outputs.** `OutputSchema` (`src/avk/outputs/schema.py`) orders the columns, and writers format them
without new calculations (`src/avk/outputs/writers.py`, `sinks.py`). Files are CSV with shortest
round-trip floats, and NaN is written as blank.

| File | Grain | Notes |
|---|---|---|
| `{CODE}_{Case}_aggregate_output.csv` | projection step (0..months-1), plus a leading `Scenario` column for multi-path runs | Columns are `<section>_<measure>_<basis>`, for example `cashflows_total_reserve_reserving`, `cashflows_be_reserves_BE` or `MCEV_bel_MC`. Step 1 is the reported valuation-date row. `*_pp` columns are book ratios: numerator ÷ eligible lives. |
| `{CODE}_{Case}_seriatim_output.csv` | policy | Values at the steps the schema names. UL gives step-0 unit, general-fund and total reserves, `MCEV_bel_MC`, `MCEV_pvfp_MC`, `MCEV_vif_MC`, sum at risk and premium (`src/avk/products/unit_linked/output_columns.py: SERIATIM`). |
| `{CODE}_{Case}_output.csv` | policy × month | Only when `Output_seriatim_cf_flag` is 1. Streamed. |
| `cases_impact.csv` | product × case | `metric`, `metric_change` and `metric_change_pct` at `factory.case_impact_step` |
| `{CODE}_StressCapital_aggregate_output.csv` / `_seriatim_output.csv` | step / policy | `capital_<risk>`, `diversified_capital`, `combined_capital`, `operational_risk`, `total_capital`, `cost_of_capital`, `pv_cost_of_capital` |
| `{CODE}_IFRS17_group_output.csv` | group (portfolio, cohort, profitability) | `bel_current`, `ra_current`, `bel_locked`, `ra_locked`, RI equivalents, PV components, `csm_at_recognition`, `loss_component`, `underlying_items`, `entity_share`, `variable_fee`, `policies` and others |
| `IFRS17_rollforward.csv` | group | For each balance (`csm`, `loss_component`, `ri_csm`, `loss_recovery_component`) and each step (`opening`, `new_business`, `interest`, `experience`, `assumptions`, `release`, `closing`), plus `bel_current`, `ra_current`, coverage units and release fractions |
| `{CODE}_Base_scenario_summary.csv`, `PARTICIPATING_supportability.csv`, `PARTICIPATING_actions.csv` | statistics | Multi-path runs only |

The saved reference tables are lossless Zstandard Parquet under `tests/saved/demo/{10000,100000}/`, with
the tolerance class of every column in `tests/saved/demo/MANIFEST.json`.

**Run audit.** `src/avk/runtime/progress.py: Audit` writes four files to every output folder:

- `run_record.json`: settings, `engine_version`, SHA-256 of every file input, `kernel_identities`, cases,
  stresses, product summaries, timings and status;
- `main.log`;
- `error.log`;
- `run_status.json`.

Verified on a measured run: the 10k UL valuation recorded 18 fingerprinted inputs and the kernel identity
`e4fd3315...7cc5`.

### 2.3 Reporting and basis logic

- **Bases.** `reserving` uses prudent margins, `be` is best estimate, and `mc` is market consistent on
  `reference_forward`. Formulas read bases through `by_basis`. Run-type differences reach the shared
  kernel only as `run_param` values, so every run type uses the same kernel per product.
- **IFRS 17.**
  - GMM covers TERM, the riders and CREDIT_LIFE. VFA covers UNIT_LINKED and PARTICIPATING
    (`ProductFactory.measurement_model`; `src/avk/model/regimes.py`).
  - **PAA is not implemented.**
  - RA uses either the `ratio` method (`RA_Ratio`, `RI_RA_Ratio`; the demo uses 0.08 and −0.05) or
    `cost_of_capital` via a `Stress_Set`. For VFA, the cost-of-capital RA excludes equity and interest
    shocks (`runs/ifrs17.py: _capital_report`).
  - GMM discounts on the current curve and on cohort locked-in curves. VFA uses `reference_forward`.
  - IFRS 17 requires deterministic curves.
  - In-force contracts are recognised at the valuation date as a transition simplification, and the run
    records a note saying so.
- **Solvency II.** The engine is regime-neutral. Its "Solvency II" content is:
  - Stress-capital presets reproducing Regulation (EU) 2015/35 calibrations as enacted. The UL preset adds
    demonstration ±1 pp flat interest shifts and 39% and 49% equity falls (`src/avk/presets/README.md`).
  - `pv_cost_of_capital`: a 6% cost-of-capital, risk-margin-like present value on a user-chosen curve.
  - MCEV measures (PVFP, FCC, CRNHR, VIF, BEL) on the `mc` basis.
  - Factor-based required solvency capital columns in valuation (IRDAI-style factors in the UL demo).

  Not modelled: the asset side and own funds, the EIOPA risk-free curve with UFR, volatility and matching
  adjustments, transitional measures, the loss-absorbing capacity of deferred taxes, and the full standard
  formula. The preset README says plainly that `reference_forward` "is not a regulatory risk-free curve".
- **Storage of bases.** One run writes one folder. Bases appear as column suffixes (`_reserving`, `_BE`,
  `_MC`), not as separate tables. There is no database of runs.

### 2.4 Compute and storage

| Workload (*measured*, 4 vCPU container, Python 3.14, `AVK_CACHE_DIR` in scratch) | Wall time | Split from `run_record.json` |
|---|---|---|
| `avk demo generate` UL 10k / UL 200 / TERM 10k | 1.7 s / 0.6 s / 0.7 s | n/a |
| UL 200-policy valuation, **cold** (empty kernel cache) | **296 s** | compile 141 s + first projection 149 s (Numba JIT) |
| UL 200-policy valuation, warm | 2.5 s (process) | gate 0.79 s, projection 0.43 s, wall 1.83 s |
| UL 10k valuation, warm | 15.1 s | gate 7.9 s, projection 5.8 s |
| UL 10k StressCapital (base plus 10 stresses), **cold** restricted kernel `b888781108f94bf8…` | **188 s** | total 186.7 s |
| UL 10k StressCapital, warm | 33.9 s | total 33.3 s |
| UL 10k IFRS 17 measurement, **cold** IFRS 17 kernel `93d72de332af0a27…` | **321 s** | total 317.9 s |
| UL 10k IFRS 17 measurement, warm | 30.8 s | total 30.1 s |
| UL 10k IFRS 17 roll-forward (cases `Opening`, `Prior assumptions`, `Base`), warm | 83.6 s | total 82.9 s |
| TERM 10k valuation, cold / warm | 19.3 s / 1.5 s | cold: compile 9.0 s + projection 9.1 s; warm: gate 0.15 s, projection 0.51 s, wall 0.83 s |
| TERM 10k Valuation with one mortality case, warm | 2.2 s | total 1.5 s |
| UL 200 StressCapital with a directional stress set (§9.3), warm | 2.6 s | same restricted kernel identity as the official stress set |

The README reference workload is a 100k-policy TERM book over 372 months: 3.6–4.2 s warm on 16 Numba
threads. These measurements have five consequences for the agent layer:

1. A UL product has **three** kernels (valuation, restricted stress capital, IFRS 17), and each costs
   2.5–5 minutes to compile cold, against about 9 s for TERM. Workers must keep every kernel warm.
2. Validation and preparation (the "gate") dominates small runs, at roughly 0.8 s even for 200 policies.
   Single-cell runs therefore cost seconds, not milliseconds.
3. Results are reproducible bit for bit across batch sizes and thread counts. AVK reduces in fixed
   1024-policy logical blocks (`BLOCK` in `src/avk/model/emit/common.py`), and the slow test suite
   checks this. An agent can therefore assert that an output was "reproduced" rather than
   "approximately matched".
4. Memory is bounded by design: 256 MiB grid-report batches and 512 MiB stress-capital chunks, with
   memory-mapped spill. Diagnostics write every column of every policy-month and suit only small books.
5. Output folders are replaced when reused (`docs/audit-trail.md`). Run IDs must map to unique folders.

### 2.5 Gaps and hazards that shape the design

| # | Finding (verified in code or on saved data) | Consequence for the agents |
|---|---|---|
| G1 | The only native AoC is the **IFRS 17 CSM/loss-component roll-forward**. Its steps are opening, new business, interest, experience, assumptions, release and closing. There is no stepwise AoC for reserves, BEL or capital. On the saved demo roll-forward the steps sum to closing within 7.5e-9, and the `assumptions` step is 0.0 because the demo's prior and closing assumptions are identical. | A reserve AoC is assembled from **chained deterministic runs**. Each run replaces one input group with its closing version (§6.1 `submit_aoc`). Telescoping guarantees additivity. The audit instead checks that the first and last runs reproduce the official opening and closing runs. |
| G2 | `UNIT_LINKED` rejects `Sensitivities` (`src/avk/products/unit_linked/preparation.py: require_run_type`). `Valuation` with `Cases` is not rejected up front but cannot complete. The UL factory inherits the default `case_impact_metrics`, such as `cashflows_gross_reserve_pp_reserving`, which UL output lacks. *Verified* on a 200-policy demo book with one interest case: `avk check` reports "Input check passed", then `avk run` projects and writes the Base outputs and fails with `ConfigError: UNIT_LINKED: impact measure cashflows_gross_reserve_pp_reserving is absent`. This contradicts the intent that check and run share one gate. | For UL, shocks and AoC steps run as **separate Valuation runs with replaced inputs**. Shocked curves come from a deterministic, fingerprinted transform (§6.1). `validate_run_spec` must encode this rule itself, because `avk check` does not catch it. Engine enabler E1 fixes the root cause. |
| G3 | StressCapital takes the **per-policy maximum** across stresses that share a risk label (Interest up/down), and `revaluation()` floors each policy's loss at zero: `max(stressed − base, 0) × inforce`. With the shipped presets only `capital_interest` is written. The `Stress_Set` contract also accepts distinct risk labels grouped by `Module` and `Module_Rule` (`src/avk/runs/capital_settings.py: _modules`), which requires `Aggregation: policy`. *Verified* on a 200-policy UL demo book: such a variant writes `capital_interest up`, `capital_interest down` and `capital_module_interest` with the same kernel identity. The zero floor bound for 132 of 200 policies on the up shock and 69 of 200 on the down shock, and the module total was below the sum of the two directions, so it is neither a book-level maximum nor additive. | Up/down asymmetry cannot be read from official capital output. The sensitivity agent requests a registered directional stress-set variant or liability shock ladders. The per-policy floor is itself a source of asymmetry, and the agent explains it as such. Totals from a variant with different `Aggregation` are not comparable with the official totals; only its per-risk columns are used. |
| G4 | The interest shock is a flat shift `(value + additive) × multiplicative` applied to **every field** of `interest_rates`, with no floor. Only values ≤ −100% are rejected. It does not touch `ifrs17_interest_rates` or `locked`. | Agents must state which curves a shock moves. Scenarios with negative rates are legal. Shock floors from external methodology are not applied unless supplied. |
| G5 | There is no Solvency II balance sheet, no own funds, no volatility adjustment and no regulatory risk-free curve. | Question 2 is answered from the **liability side**: IFRS 17 BEL, RA and CSM against MC BEL, `pv_cost_of_capital` and `total_capital`. A volatility-adjustment reconciliation needs a supplied VA-adjusted curve as a versioned assumption set; otherwise the agent says it is not modelled. |
| G6 | IFRS 17 runs need deterministic curves. A roll-forward cannot be combined with other `Cases`. Stochastic runs must be single-product Valuation runs without `Cases`. | The planner's capability matrix encodes these rules, and `validate_run_spec` rejects violations before any approval request. |
| G7 | **Sign hazards.** The roll-forward stores `*_release` as a **negative** movement, which sums correctly to closing. `docs/output-conventions.md` describes releases as positive amounts that are subtracted. `notebooks/rollforward.ipynb` multiplies `csm_release` by −1 before its waterfall. MCEV BEL's sign "need not match a positive liability balance". IFRS BEL is outflows less premiums, and held-reinsurance BEL is premiums paid less recoveries. `*_pp` columns cannot be summed. | A machine-readable **sign and aggregation registry** sits in the semantic layer. Waterfall tools verify `opening + Σ steps = closing` instead of trusting labels. The notebook and doc inconsistency should be reviewed by maintainers (§16). |
| G8 | Seriatim and aggregate steps differ by product: UL seriatim holds step-0 values, while reported totals use step 1. PAR seriatim and case-impact rows use step 0. | Drill-down tools reconcile `Σ seriatim` with the aggregate at the **same** step before attributing anything. |
| G9 | `CLAUDE.md` keeps real policy and assumption data out of the repository and issue reports. | Policy-level data never reaches a language model. Tools return aggregates above a minimum cell size, and policy IDs are pseudonymised. Traces are redacted (R9). |
| G10 | There is no run catalogue, no job queue and no cancellation in the engine. | The agent layer adds a run store, a catalogue and job workers around `avk.api.run`, which needs no engine change. |
| G11 | **`engine_version` does not identify the engine build.** `run_record.json` takes it from package metadata (`src/avk/runtime/progress.py`). The tag `v0.1.0` (2026-11-23), `main` (157 commits later) and the open PR #5 all report `0.1.0`. PR #5 changes IFRS 17 aggregate output and credit-life results, while `run_record.json` reads the same. | `RunRef` also records an `engine_build`: the SHA-256 of the installed wheel, plus the source commit where known. Comparability (A8) uses the build, not the version string. Engine enabler E10 records a build identifier in the engine itself. |
| G12 | **Some sums are not order-stable.** The UL demo opening-balance generator joins without a fixed order, so regenerating gives CSM inputs that differ by up to 1.5e-8 on 4.9e7, about 2 ulp (`docs/superpowers/plans/2026-11-30-performance-review.md`). Parallel floating-point aggregation in a query engine such as DuckDB has the same property. AVK's own projection reductions are fixed (1024-policy blocks). | Evidence is identified by the hash of the stored result, and re-checks compare under the parity class, not by hash. Catalogue queries that produce evidence run single-threaded with an explicit `ORDER BY`. Library sums use `math.fsum`. Generated books used for evaluation are stored once with digests, not regenerated. |

### 2.6 Unmerged work: open PR #5 (`fix/known-faults`)

Every other remote branch (`feature/participating`, `feature/unit-linked`, `par/p5-dynamic-actions`,
`par/pf-final`) is merged into `main`. PR #5 is open, with 17 commits not yet on `main`. Its description
says the maintainer approved its one change to saved results on 2026-12-07. It fixes eight faults,
each with a test that fails before the fix. When this plan was written, the PR's Ubuntu checks had
passed and its Windows check was still running. The agent layer depends on several of the fixes:

| PR #5 fix | Change | Effect on the agent layer |
|---|---|---|
| 1. Result comparison | `avk.testing.parity` reads CSV identifier and text columns as written text (`001` ≠ `1`), and coverage units under any prefix are counts without the money floor. No tolerance is relaxed. | `parity_bridge` and audit checks A4 and A6 rely on this. The ingester reads identifier and text columns as text, following the tolerance classes, never by inference. |
| 2. Rejected run-file values | Errors, `error.log` and `run_record.json` name the field and reason, never the rejected value. A failed run's record keeps the file fingerprint and an empty settings map. | Supports R9, because engine errors pass to the model unchanged (§6.0). For a failed run, `RunRef` is built from the agent's own `RunSpec`, not from the record. |
| 3. Policy numbers | CSV books keep policy identifiers as written text in every product (`000123` is no longer `123`). | `attribute_movement` joins seriatim outputs on `Policy_Number`. On `main`, leading zeros are lost and `0001` and `1` collide, so a join can mismatch policies. The catalogue types `Policy_Number` as text, and pseudonymisation hashes the text form. |
| 4. Supplied scenarios | Every scenario variable must be a finite number above −1. | Registered scenario artefacts (`ScenarioSpec.source = "registered_parquet"`) are rejected by the engine gate instead of giving an infinite BEL. |
| 5. Fractional terms | TERM and rider books with fractional terms are rejected. | Cohort re-runs of affected books fail at the gate; `validate_run_spec` reports the engine message. |
| 6. UL benefit illustration | Refuses premium funding, settlement and pension variants. | No effect: `ul_illustration` is not an agent tool. The capability matrix records the refusal. |
| 7. Credit-life opening loan | Replays every elapsed repayment month. | Changes CREDIT_LIFE results for loans older than the horizon, with the same `engine_version` (G11). A comparison across this change is a model-change step. |
| 8. IFRS 17 per-policy columns | IFRS 17 measurement and roll-forward aggregate `*_pp` columns become book ratios. Before the fix they were sums of policy ratios, about the policy count times too large. 41 saved files move, in ratio columns only; UNIT_LINKED does not move. | The semantic layer already recomputes ratios from numerators and denominators. It must never read an IFRS 17 aggregate `*_pp` column from a pre-fix build. |

A re-test on the PR #5 head showed that PR #5 does not change gap G2. `avk check` still passes a UL
`Cases` run, and `avk run` still fails with `ConfigError: UNIT_LINKED: impact measure
cashflows_gross_reserve_pp_reserving is absent`, recording `engine_version` `0.1.0`. PR #5 also does
not touch the stress, interest-shock or roll-forward code behind G3, G4 and G7.

**Consequence for the plan.** The M0 engine baseline is the first `main` commit that contains PR #5.
Until it merges, contract tests run against the PR head and record its commit (§11, D10).

---

## 3. Design principles

| # | Principle | Enforcement |
|---|---|---|
| P1 | **Zero LLM math.** A language model never computes, rounds, converts or totals a figure. Reserves, discount factors, deltas, ratios and percentages come from AVK or from the tested analytics library (§7). | The narrative uses evidence placeholders such as `{{E:ev_…\|money}}`, which a renderer fills (§8.6). A digit lint rejects free-standing numerals, and the audit gate recomputes every derived figure. |
| P2 | **Every figure is traceable.** Each figure carries a run ID, config hash, input SHA-256 digests, engine version, kernel identity, and a query hash or function name with arguments. | `Provenance` is required on every tool result (§5). An append-only evidence ledger is kept separately from LangGraph checkpoints. |
| P3 | **Public contracts only.** The agent layer may import `avk.api` and `avk.testing.parity`, and read the documented output files and `run_record.json`. | An import-linter contract in `agentic/`, mirroring the existing "UI only uses the public API" contract in `pyproject.toml`. |
| P4 | **The engine is not modified for M1.** Engine enablers (§13) follow `CONTRIBUTING.md`: a failing product-level check first, saved results byte-identical, and maintainer approval. | A separate project and lockfile. The root CI is unchanged. |
| P5 | **Read-only by default; compute behind approval.** Any engine execution above the light budget, any assumption override, and any non-catalogued assumption set needs human approval. | LangGraph `interrupt` nodes (§8.5), plus server-side `approval_token` checks, so a client that skips the graph cannot bypass them. |
| P6 | **Content-addressed, idempotent runs.** `run_id` is a hash of the canonical run specification (config, input digests and engine version). Submitting the same specification again returns the existing run. | `RunStore` (§6.1). Unique folder per run (G10). |
| P7 | **Reproduce before you explain.** Agent-built AoC and shock runs must reproduce the official base run, bit for bit or within `avk.testing.parity`, before any attribution is reported. | Audit-gate check A6 (§8.6). |
| P8 | **Policy data stays inside the boundary.** Models see aggregates, never personal fields. | Cell-size threshold, pseudonymised IDs, column denylist and trace redaction (R9). |

---

## 4. Target architecture

```mermaid
flowchart LR
  U[Actuary: chat or notebook UI] --> G[LangGraph service<br/>supervisor and specialists]
  G -->|interrupts| H[Reviewer approval UI]
  G <--> CP[(Checkpointer<br/>Postgres or SQLite)]
  G --> L[(Evidence ledger<br/>append-only)]
  G -->|MCP over streamable HTTP or stdio| VE[valuation-engine-mcp]
  G -->|MCP| AD[actuarial-data-mcp]
  G -->|MCP| MD[methodology-docs-mcp]
  VE --> Q[(Job queue)] --> W[Engine workers<br/>avk.api.run, warm kernel cache]
  W --> RS[(Immutable run store<br/>one folder per run_id)]
  RS --> ING[Catalogue ingester] --> CAT[(DuckDB catalogue<br/>runs, inputs, outputs, views)]
  AD --> CAT
  AD --> AS[(Assumption-set registry<br/>content digests)]
  VE --> AS
  MD --> IDX[(Hybrid index<br/>BM25 and vectors)]
  MD -->|avk.api.compile explain=True| K[Formula lineage]
  G -. traces .-> OBS[LangSmith or OpenTelemetry<br/>redacted]
```

Responsibilities:

- **LangGraph service.** Plans, delegates, waits, asks for approval, synthesises and audits. It holds no
  numbers that did not come from a tool.
- **valuation-engine-mcp.** The only component that executes AVK. It builds run files deterministically,
  validates them, enqueues jobs and registers results.
- **actuarial-data-mcp.** Read-only access to the catalogue, the semantic measures, guarded SQL, waterfalls,
  run comparisons and the tested analytics functions.
- **methodology-docs-mcp.** Read-only retrieval over repository documentation (pinned to a git commit),
  regulation text, governance logs, and the deterministic formula lineage.

---

## 5. Shared schemas and the provenance model

All schemas are Pydantic v2 models in `agentic/src/avk_agents/schemas/`. They pin the same Pydantic
version as AVK (`pydantic==2.13.5`). MCP output schemas are generated from them, and so are the
structured-output schemas the LangGraph nodes use.

```python
# agentic/src/avk_agents/schemas/provenance.py
from datetime import date, datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field

Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
RunId = Annotated[str, Field(pattern=r"^run_[0-9a-f]{16}$")]  # first 16 hex of spec hash
EvidenceId = Annotated[str, Field(pattern=r"^ev_[0-9a-f]{12}$")]


class Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class InputDigest(Frozen):
    logical_name: str | None  # e.g. "lapse_rates_ul"; None for the run file itself
    path: str  # path inside the run store, never a user home path
    sha256: Sha256 | None  # None only for an unreadable input on a failed run (audit-trail.md)


class RunRef(Frozen):
    run_id: RunId
    run_type: Literal["Valuation", "Sensitivities", "StressCapital", "IFRS17"]
    products: tuple[str, ...]
    valuation_date: date
    status: Literal["completed", "failed"]
    engine_version: str  # run_record.json "engine_version"; not unique per build (G11)
    engine_build: Sha256  # SHA-256 of the installed avk wheel, recorded by the worker
    engine_commit: str | None  # source commit when built from a checkout
    kernel_identities: dict[str, str]  # product code -> 64-hex identity
    spec_sha256: Sha256  # canonical RunSpec (section 6.1)
    config_sha256: Sha256  # materialised run file bytes
    assumption_set_id: str | None  # registry id, e.g. "ul-be-2025H2@3"
    inputs: tuple[InputDigest, ...]
    cases: tuple[str, ...]
    stresses: tuple[str, ...]
    purpose: str  # free text from the requester, shown in governance views
    parent_run_ids: tuple[RunId, ...] = ()  # AoC chains and shock ladders
    created_at: datetime


class Provenance(Frozen):
    run_ids: tuple[RunId, ...]
    source_files: tuple[InputDigest, ...]  # output files read, with digests
    query_sql: str | None = None  # exact DuckDB text executed
    query_sha256: Sha256 | None = None
    function: str | None = None  # e.g. "avk_agents.analytics.sensitivity.convexity"
    function_version: str | None = None  # package version plus git sha
    arguments_sha256: Sha256 | None = None  # canonical JSON of arguments
    tool: str  # "actuarial-data-mcp/get_measure@1.0.0"
    computed_at: datetime
    result_sha256: Sha256  # canonical JSON of the returned values


Unit = Literal[
    "currency", "fraction", "percent_points", "basis_points", "lives", "count", "months", "ratio"
]


class EvidenceItem(Frozen):
    evidence_id: EvidenceId  # derived from result_sha256 (content-addressed)
    label: str  # human label, e.g. "UL total reserve, reserving basis, step 1"
    measure: str | None  # semantic measure key (section 6.2) or output column
    basis: Literal["reserving", "be", "mc", "ifrs_current", "ifrs_locked", "none"] = "none"
    step: int | None = None
    filters: dict[str, str] = {}
    unit: Unit
    sign_convention: str  # key into the sign registry, e.g. "liability_positive"
    shape: Literal["scalar", "vector", "table"]
    value: float | None = None  # scalar
    vector: tuple[float | None, ...] | None = None
    table_ref: str | None = None  # catalogue view materialised under the evidence id
    provenance: Provenance
```

Ledger rules:

- Evidence IDs are content-addressed: the same query against the same immutable files gives the same ID.
- The ledger is a Postgres table (local: DuckDB) with `INSERT` permission only. Each row stores the
  `EvidenceItem` JSON, `thread_id`, `node` and `agent`.
- An `AnswerRecord` stores the question, the rendered answer, the template with placeholders, the evidence
  IDs it used, approvals, the audit report, and the model and prompt versions. It is what a reviewer signs
  off and what model governance retains.

---
## 6. MCP server layer

### 6.0 Conventions shared by all three servers

- **Framework.** FastMCP on the official Python MCP SDK. Each tool returns a Pydantic model, so clients
  receive both `structuredContent` and a JSON output schema. Tools declare MCP `ToolAnnotations`
  (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint=False`).
- **Transport.** Local development uses stdio, so a notebook or Claude Code can spawn the servers.
  Production uses streamable HTTP behind an OAuth 2.1 gateway. Every request carries the user's identity
  and entitlements (role, permitted products and legal entities), and each server applies them.
- **Long-running work.** This uses an **application-level job contract**: `submit_*` returns a job ID,
  then `get_job`, `wait_job` (a short long-poll of at most 25 s), `cancel_job` and `get_run`. Any MCP
  client can use it, and it survives restarts on both sides. Where the client advertises it, the same
  tools can also run as protocol tasks. The 2025-11-25 specification introduced experimental Tasks, and the
  2026-07-28 revision moved them into the `io.modelcontextprotocol/tasks` extension (SEP-2663). The two
  designs are not wire-compatible, so the job contract must not depend on either. Engine progress (the
  `progress` callback and `run_status.json` stages: validating, projecting, completed or failed) is
  forwarded as MCP progress notifications.
- **Errors.** Tools return a `ToolError {code, message, retryable, remediation}` rather than raising.
  AVK's `ConfigError` and `InputError` messages pass through unchanged, because they name the table, rule
  and up to five policy numbers. Those policy numbers are pseudonymised before leaving the server (R9).
- **Versioning.** Every tool name is versioned in its provenance (`tool@semver`). Schema changes are
  additive or bump the major version.

### 6.1 `valuation-engine-mcp`

This is the only server that executes AVK. The language model never writes a run file. It fills in a
structured `RunSpec`, and `spec_builder.py` materialises the JSON deterministically from a **registered
run template**: an official run file stored in the run store with its digests.

#### Schemas

```python
# agentic/src/avk_agents/schemas/engine.py
from datetime import date
from typing import Literal
from pydantic import Field, model_validator
from .provenance import Frozen, RunId, RunRef

ProductCode = Literal[
    "TERM",
    "ACCIDENTAL_DEATH_RIDER",
    "CRITICAL_ILLNESS_RIDER",
    "DISABILITY_RIDER",
    "CREDIT_LIFE",
    "UNIT_LINKED",
    "PARTICIPATING",
]
RunType = Literal["Valuation", "Sensitivities", "StressCapital", "IFRS17"]


class Predicate(Frozen):
    field: str  # validated against the product's policy-table contract
    op: Literal["eq", "ne", "in", "between", "ge", "le"]
    values: tuple[str | int | float, ...] = Field(min_length=1, max_length=50)


class PolicyFilter(Frozen):
    """A cohort, compiled to a Polars expression by code (never eval). The filtered tape is written
    as a derived artefact with its own SHA-256 and the predicate recorded in provenance."""

    predicates: tuple[Predicate, ...] = Field(min_length=1, max_length=10)
    max_policies: int = Field(default=20_000, ge=1, le=1_000_000)


class ShockSpec(Frozen):
    """Mirrors the case contract in src/avk/runs/cases.py; bounds are agent-layer guardrails."""

    risk: Literal["mortality", "morbidity", "lapse", "expense", "inflation", "interest", "equity"]
    additive: float = 0.0
    multiplicative: float = 1.0
    start_month: int | None = Field(default=None, ge=1)
    end_month: int | Literal["last"] | None = None
    maximum_decrease: float | None = Field(default=None, ge=0, le=1)  # lapse only

    @model_validator(mode="after")
    def bounded(self) -> "ShockSpec":
        limits = {"interest": (-0.03, 0.03), "inflation": (-0.02, 0.03), "equity": (0.0, 0.6)}
        lo, hi = limits.get(self.risk, (-0.05, 0.05))
        if not lo <= self.additive <= hi or not 0.5 <= self.multiplicative <= 2.0:
            raise ValueError(f"{self.risk} shock outside the on-demand guardrail")
        return self


class CaseSpec(Frozen):
    name: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 _.+-]{0,40}$")
    shocks: tuple[ShockSpec, ...] = ()
    mass_lapse: float = Field(default=0.0, ge=0, le=1)
    replacements: dict[str, str] = {}  # logical name -> registered artefact id


class ScenarioSpec(Frozen):
    source: Literal["deterministic", "registered_parquet", "generator"]
    artefact_id: str | None = None  # for registered_parquet
    paths: int = Field(default=1, ge=1, le=1000)
    seed: int | None = None
    measure: Literal["real_world", "risk_neutral"] | None = None


class RunSpec(Frozen):
    template_id: str  # e.g. "ul-official-2025-12-31@1"
    run_type: RunType
    product: ProductCode
    valuation_date: date | None = None  # None: the template's date
    assumption_set_id: str | None = None  # None: the template's own set
    replacements: dict[str, str] = {}  # logical name -> registered artefact id (no raw paths)
    parameter_overrides: dict[str, float] = {}  # product_parameters, validated against the kernel
    policy_filter: PolicyFilter | None = None
    cases: tuple[CaseSpec, ...] = Field(default=(), max_length=25)
    stress_set_id: str | None = None  # registered preset, e.g. "solvency_ii_unit_linked@pkg"
    scenarios: ScenarioSpec = ScenarioSpec(source="deterministic")
    output_detail: Literal["aggregate", "seriatim", "policy_month"] = "seriatim"
    diagnostics: bool = False  # small books only (guardrail G-7)


class CapabilityMatrix(Frozen):
    products: dict[ProductCode, "ProductCapabilities"]


class ProductCapabilities(Frozen):
    run_types: tuple[RunType, ...]
    native_cases: bool  # False for UNIT_LINKED (gap G2)
    supported_shocks: tuple[str, ...]
    bases: tuple[str, ...]
    ifrs17_model: Literal["GMM", "VFA"]
    capital_step: int
    seriatim_step: int
    case_impact_metrics: tuple[str, ...]


class CostEstimate(Frozen):
    compute_class: Literal["light", "standard", "heavy"]
    projections: int  # (1 + cases) x paths x products
    policy_months: int
    estimated_seconds: float
    cold_compile_risk: bool  # kernel identity absent from the warm cache
    requires_approval_by: Literal["none", "requester", "reviewer"]
    basis: str  # coefficients and the run ids they were fitted on


class ValidationReport(Frozen):
    ok: bool
    engine_checks: tuple[str, ...]  # avk.api.preflight messages
    agent_rule_violations: tuple[str, ...]  # capability, guardrail and entitlement rules
    resolved_config_sha256: str | None
    estimate: CostEstimate | None


JobState = Literal[
    "queued",
    "awaiting_approval",
    "validating",
    "compiling",
    "projecting",
    "ingesting",
    "completed",
    "failed",
    "cancelled",
    "timed_out",
]


class JobTicket(Frozen):
    job_id: str
    run_ids: tuple[RunId, ...]  # several for composite jobs
    state: JobState
    deduplicated: bool  # True when an identical spec already ran
    estimate: CostEstimate


class JobStatus(Frozen):
    job_id: str
    state: JobState
    stage: str | None  # verbatim run_status.json stage
    completed_runs: tuple[RunRef, ...] = ()
    elapsed_seconds: float
    error: str | None = None  # error.log first line, pseudonymised
```

#### Tools

| Tool | Signature | Hints | Behaviour |
|---|---|---|---|
| `describe_capabilities` | `() -> CapabilityMatrix` | read-only | A curated `product_capabilities.yaml`. A contract test checks it against the engine on each upgrade by probing `avk.api.preflight`, `avk.api.compile(listing=True)` and a 24-policy demo run per product. It becomes a live API with enabler E2. |
| `list_templates` | `(product: ProductCode \| None) -> list[TemplateRef]` | read-only | Registered official run files: id, run type, date, assumption set, digests. |
| `validate_run_spec` | `(spec: RunSpec) -> ValidationReport` | read-only, idempotent | (1) Agent rules: capability matrix (G2, G6), guardrails, entitlements, and artefacts exist and are approved. (2) Materialise the config in a scratch folder. (3) `avk.api.preflight(config)`. (4) Estimate cost. Runs no projection. |
| `estimate_cost` | `(spec: RunSpec) -> CostEstimate` | read-only | Fitted per product: `t = a + b·policies + c·policies·months·paths·(1+cases)`, plus cold-compile risk. Coefficients are refitted nightly from the catalogue's `timings`. Seeds come from §2.4. |
| `submit_run` | `(spec: RunSpec, purpose: str, approval_token: str \| None = None) -> JobTicket` | not read-only, idempotent | Re-validates, computes `run_id = "run_" + sha256(canonical spec, input digests, engine version)[:16]`, and deduplicates. If `requires_approval_by != "none"` and the token is missing or does not match the spec hash, the job is returned as `awaiting_approval` and is not executed. |
| `submit_shock_ladder` | `(request: ShockLadderRequest, approval_token: str \| None) -> JobTicket` | not read-only | For products with native cases: **one** `Sensitivities` run, Base plus one case per magnitude, sharing a kernel. For `UNIT_LINKED`: one Base plus one `Valuation` per magnitude, with `interest_rates` replaced by a derived artefact from `derive_shocked_curve`. Other UL risks are refused until E1 lands, because their engine semantics are run parameters, not tables. |
| `submit_aoc` | `(request: AocRequest, approval_token: str \| None) -> JobTicket` | not read-only | Builds the chained AoC (below). |
| `submit_cohort_rerun` | `(spec: RunSpec, purpose: str, approval_token: str \| None) -> JobTicket` | not read-only | `submit_run` with a mandatory `policy_filter`. The filtered tape (and any companion table, such as `policy_funds_ul` joined on Policy Number) is a derived artefact. |
| `get_job` / `wait_job` | `(job_id: str) -> JobStatus` / `(job_id: str, timeout_s: int = 20) -> JobStatus` | read-only | Polls the queue store and `run_status.json`. |
| `cancel_job` | `(job_id: str) -> JobStatus` | destructive (job only) | AVK has no cooperative cancel, so each job runs in its own worker process, which is terminated. The partial folder is quarantined, never ingested. |
| `get_run` | `(run_id: RunId) -> RunRef` | read-only | |
| `get_cashflow_vectors` | `(run_id: RunId, columns: list[str], steps: tuple[int, int] \| None = None, scenario: str \| None = None, case: str = "Base") -> list[EvidenceItem]` | read-only | Aggregate projection vectors by column. Per-policy-month vectors only for runs with `output_detail="policy_month"` and at most 5,000 policies, returned aggregated by cohort. |

```python
class ShockLadderRequest(Frozen):
    base: RunSpec  # run_type Valuation or Sensitivities
    risk: Literal["interest", "equity", "lapse", "mortality", "expense"]
    magnitudes: tuple[float, ...] = Field(
        min_length=1, max_length=8
    )  # additive, e.g. (-0.02, -0.01, 0.01, 0.02)
    mode: Literal["additive", "multiplicative"] = "additive"
    include_base: bool = True


class AocStep(Frozen):
    name: str  # "Data roll-forward", "Economic", "Demographic", ...
    switch_to_closing: tuple[
        Literal[
            "valuation_date_and_policy_data",
            "economic",
            "demographic",
            "expense",
            "product_parameters",
            "methodology",
        ],
        ...,
    ]


class AocRequest(Frozen):
    opening_template_id: str
    closing_template_id: str
    steps: tuple[AocStep, ...] = Field(min_length=1, max_length=8)  # order is a methodology choice
    policy_filter: PolicyFilter | None = None
    reproduce_official: bool = True  # reproduction check P7
    include_expected_rollforward: bool = True  # opening run's projection at step 1 + elapsed months
```

**Chained AoC (`submit_aoc`).** Input groups map to logical table names per product in
`semantic/aoc_groups.yaml`. For UL, for example:

- `economic` = `interest_rates`, `ul_asset_returns`;
- `demographic` = `mortality`, `lapse_rates_ul`, `partial_withdrawals_ul`;
- `expense` = the expense rows of `product_parameters` and `commissions_ul`.

Run S0 uses the opening data, date and assumptions. Run Sk switches groups 1..k to their closing
versions. The last run equals the closing official run.

- **Products with native cases:** the chain is a single `Sensitivities` run. The closing template is
  `Base`, and S0 to S(n−1) are `Cases` with `Overrides` (`Valuation_Date`, `Policy_Data`, `Tables`,
  `Curves`, `Parameters`). This is the mechanism `configure_rollforward` already uses.
- **UNIT_LINKED:** each step is a separate `Valuation` run whose `Inputs.Replace` differ. The engine
  supports this today.

The movement for step k is `V(Sk) − V(Sk−1)`, computed by `analytics.attribution.sequential`. The total
telescopes exactly. A model or engine change between dates is its own step: re-run the opening inputs on
the current engine and kernel identity.

#### Guardrails (`agentic/src/avk_agents/jobs/limits.py`, configurable per role)

| ID | Rule | Default |
|---|---|---|
| G-1 | Policies per on-demand projection | ≤ 20,000 requester-approved; ≤ 100,000 reviewer-approved; larger blocks go to the scheduled batch path only |
| G-2 | Projections per job, (1 + cases) × paths | ≤ 26 deterministic; stochastic ≤ 1,000 paths, reviewer approval |
| G-3 | Compute classes | `light`: ≤ 1,000 policies, ≤ 2 projections, registered inputs only, auto-approved. `standard`: requester approval. `heavy`: reviewer approval. |
| G-4 | Shock bounds | interest and inflation additive within ±3 pp; equity fall [0, 0.6); multipliers [0.5, 2.0]; mass lapse ≤ 1 |
| G-5 | Artefacts | Only registered artefact IDs. A new assumption artefact can come only from a deterministic transform (`derive_shocked_curve`, `filter_policies`, `swap_assumption_group`) and is approved with its digest. |
| G-6 | Paths | Workers read the run store and artefact store mounts only. Outputs go to `runstore/<run_id>/output`, unique per run. |
| G-7 | Detail outputs | `diagnostics` ≤ 500 policies; `policy_month` ≤ 5,000 policies |
| G-8 | Time | Soft budget = estimate × 2; hard timeout = estimate × 3 + 600 s cold-compile allowance; then cancel and mark `timed_out` |
| G-9 | Concurrency | 2 running jobs per user; global pool = workers × `NUMBA_NUM_THREADS` ≤ cores |
| G-10 | Warm kernels | Run types use **different kernel identities**: the full valuation kernel, the restricted StressCapital kernel (`_capital_kernel(..., outputs=roots)`) and the IFRS 17 factory kernel. `avk.api.compile()` warms only the first. At start, each worker therefore runs every registered template on a 24-policy cohort, and it refuses to schedule an uncached identity during business hours (each cold UL kernel takes 2.5–5 min, §2.4). |
| G-11 | Entitlements | Products and legal entities are filtered by role, and AoC and shocked runs inherit them |

#### Server sketch

```python
# agentic/src/avk_agents/mcp_servers/valuation_engine/server.py
from fastmcp import FastMCP
from mcp.types import ToolAnnotations
from avk_agents.schemas.engine import (
    RunSpec,
    JobTicket,
    JobStatus,
    ValidationReport,
    CapabilityMatrix,
)
from avk_agents.jobs import queue, limits, estimator
from avk_agents.catalog import run_store
from . import spec_builder, capabilities

mcp = FastMCP("valuation-engine-mcp", version="1.0.0")
READ = ToolAnnotations(readOnlyHint=True, idempotentHint=True, openWorldHint=False)
WRITE = ToolAnnotations(
    readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
)


@mcp.tool(annotations=READ)
def describe_capabilities() -> CapabilityMatrix:
    return capabilities.load()


@mcp.tool(annotations=READ)
def validate_run_spec(spec: RunSpec) -> ValidationReport:
    violations = limits.check(spec, capabilities.load(), user=current_user())
    config = spec_builder.materialise(spec, scratch=True)  # deterministic JSON, sorted keys
    checks = avk_preflight(config)  # avk.api.preflight, no projection
    return ValidationReport(
        ok=not violations and all(c.ok for c in checks),
        engine_checks=tuple(c.message for c in checks),
        agent_rule_violations=tuple(violations),
        resolved_config_sha256=config.sha256,
        estimate=estimator.estimate(spec),
    )


@mcp.tool(annotations=WRITE)
def submit_run(spec: RunSpec, purpose: str, approval_token: str | None = None) -> JobTicket:
    report = validate_run_spec(spec)
    if not report.ok:
        raise_tool_error("invalid_spec", report)
    run_id = run_store.run_id(spec)  # content hash (P6)
    if (existing := run_store.find(run_id)) is not None:
        return JobTicket.deduplicated_from(existing)
    if report.estimate.requires_approval_by != "none" and not limits.approved(
        approval_token, spec_sha=report.resolved_config_sha256, user=current_user()
    ):
        return queue.park(run_id, spec, report.estimate)  # state = awaiting_approval
    return queue.enqueue(run_id, spec, purpose, report.estimate)
```

The worker calls `avk.api.run(config_path, output=runstore/<run_id>/output, progress=forward)` in a
subprocess, then the ingester:

1. copies `run_record.json`;
2. hashes every output file;
3. converts CSV to Parquet. Float64 round-trips exactly, because AVK writes shortest round-trip floats.
   Identifier and text columns (`Policy_Number`, portfolio, cohort and variant keys) are read as written
   text from the tolerance classes, never by type inference, as `avk.testing.parity` does after PR #5;
4. registers views in the DuckDB catalogue;
5. writes the `RunRef`, including the worker's `engine_build` (G11).

### 6.2 `actuarial-data-mcp` (read-only)

**Catalogue.** A DuckDB database holds `runs`, `run_inputs`, `run_files` and `run_timings` tables, plus
one view per output file. Views are named `r_<run_id>__<file_stem>` and exposed as
`runs.<alias>.<table>` aliases. A table `assumption_sets` (id, version, logical name, artefact digest,
approval) backs the **assumption-set registry**.

**Semantic layer** (`semantic/measures.yaml`). Business vocabulary maps to exact columns, steps, units,
signs and aggregation rules, so a specialist never guesses a column:

```yaml
ul.total_reserve:
  product: UNIT_LINKED
  table: aggregate_output
  column: cashflows_total_reserve_reserving
  step: 1                                  # reported valuation-date row (docs/output-conventions.md)
  unit: currency
  sign: liability_positive
  aggregation: sum
  identity: [ul.unit_reserve, ul.non_unit_reserve]        # checked by analytics.identities
  doc: docs/products/unit-linked.md#reserves-and-floors
ul.non_unit_reserve:   {column: cashflows_non_unit_reserve_reserving, identity: [ul.gf_reserve_held, ul.revival_provision], ...}
ul.gf_reserve_floor_bite:
  derived: analytics.floors.bite           # held - dcf, both reserving basis
  inputs: [cashflows_gf_reserve_held_reserving, cashflows_gf_reserve_dcf_reserving]
ul.mc_bel:            {column: MCEV_bel_MC, sign: mcev_bel, ...}
ul.total_reserve_pp:  {numerator: cashflows_total_reserve_reserving, denominator: eligible_lives,
                       aggregation: ratio_recompute}          # never summed (G7)
ifrs.csm_bridge:      {table: IFRS17_rollforward, balance: csm,
                       steps: [opening, new_business, interest, experience, assumptions, release, closing],
                       release_sign: negative_movement}       # verified on saved data (G7)
capital.total:        {table: StressCapital_aggregate_output, column: total_capital, step: capital_step}
capital.risk_margin_proxy: {column: pv_cost_of_capital, note: "CoC present value on the run's Discount_Curve; not a regulatory risk margin"}
```

**Sign and aggregation registry** (`semantic/sign_conventions.yaml`). Examples:
`liability_positive`, `mcev_bel` (a present-value cashflow measure whose sign need not match a positive
liability), `ifrs_bel` (outflows less premiums), `held_ri_bel` (premiums paid less recoveries),
`negative_movement` and `book_ratio`. Each entry has a short explanation that is quoted back to the
user.

#### Tools

| Tool | Signature | Returns |
|---|---|---|
| `list_runs` | `(product: str \| None, run_type: str \| None, valuation_date_from: date \| None, valuation_date_to: date \| None, template_id: str \| None, limit: int = 50)` | `list[RunRef]`, entitlement-filtered |
| `describe_run` | `(run_id: RunId)` | files, row counts, and columns with tolerance class, unit, sign and semantic measure |
| `get_measure` | `(run_id: RunId, measure: str, group_by: list[str] = [], filters: dict[str, str] = {}, case: str = "Base", scenario: str \| None = None)` | `list[EvidenceItem]`. Ratios are recomputed from numerator and denominator. |
| `compare_runs` | `(run_a: RunId, run_b: RunId, measures: list[str], group_by: list[str] = [])` | `ComparisonResult` with `a`, `b` and `delta` evidence, plus `parity`: identical, within tolerance or different, under `avk.testing.parity` class rules |
| `get_rollforward` | `(run_id: RunId, balance: Literal["csm", "loss_component", "ri_csm", "loss_recovery_component"], group_by: list[Literal["Product", "portfolio", "cohort", "profitability"]] = ["Product"])` | `Waterfall {steps: list[EvidenceItem], closes: bool, max_residual: float}`. Checks that `opening + Σ movements = closing` at value tolerance. |
| `attribute_movement` | `(run_a: RunId, run_b: RunId, measure: str, dimension: str, top_n: int = 10, min_cell: int = 10)` | Joins the seriatim outputs on `Policy_Number` after checking that `Σ seriatim = aggregate` at the same step (G8). Classifies policies as stayers, new or exits, aggregates to `dimension` (variant, portfolio, cohort, fund type, channel) and ranks contributions. Cells below `min_cell` are merged. |
| `diff_assumptions` | `(set_a: str, set_b: str, logical_names: list[str] \| None = None)` | Per-table digest equality and summary statistics of changed cells, such as the mean and maximum change by axis. Only for registered assumption sets. |
| `get_assumption_table` | `(assumption_set_id: str, logical_name: str, filters: dict = {}, max_rows: int = 200)` | Rows plus digest |
| `run_analytic` | `(function: AnalyticName, evidence_ids: list[EvidenceId], params: dict)` | `EvidenceItem` from the tested library (§7). This is how agents get derived numbers. |
| `query_sql` | `(sql: str, run_ids: list[RunId], purpose: str, max_rows: int = 200)` | `QueryResult` with rows (≤ 200 to the model; the full result is materialised under its evidence ID), plus the SQL and its hash |

**SQL guard** (`sql_guard.py`):

- The query is parsed with sqlglot. Only a single `SELECT` or `WITH ... SELECT` is allowed.
- `COPY`, `ATTACH`, `INSTALL`, `LOAD`, `PRAGMA`, `SET`, `CREATE`, `EXPORT` and any table function are
  forbidden (`read_csv`, `read_parquet`, `glob`, `httpfs` and so on).
- Referenced relations must be catalogue views of entitled `run_ids`. PII columns are denylisted.
- The connection is opened `read_only=True`. `enable_external_access=false` and `lock_configuration=true`
  are set once the views exist.
- Limits: 10 s statement timeout, 200 rows to the model, 1 M rows materialised.
- Connections that produce evidence use `threads = 1`, and the guard appends an `ORDER BY` on the
  grouping keys. Parallel floating-point sums are not order-stable (G12), and the evidence hash must not
  depend on scheduling.
- Every executed query lands in the provenance with its hash. Agents prefer `get_measure`,
  `compare_runs` and `run_analytic`; `query_sql` is for questions the semantic layer does not cover, and
  its use is visible in the audit report.

### 6.3 `methodology-docs-mcp` (read-only)

**Corpus.** Each document version is pinned to the git commit of the run being explained:

- Repository documentation: `docs/**/*.md`, product guides, generated references (`run-file`, `inputs`,
  `output-columns`, `table-formats`) and `docs/audit-trail.md`.
- Design specifications and decision logs: `docs/superpowers/specs/*`, `docs/superpowers/plans/*`.
- `src/avk/presets/README.md` and the citations inside the preset files. Formula docstrings.
  `CHANGELOG.md`.
- Regulation: Directive 2009/138/EC and Delegated Regulation (EU) 2015/35 (EUR-Lex). IFRS 17 text and
  basis for conclusions only where the organisation is licensed (IFRS Foundation copyright).
- Internal governance: assumption sign-off memos, the model change log, validation reports and approved
  methodology notes. These are loaded from the governance store, never from the repository.

**Index.** Chunks follow heading structure (H2 or H3, 300–800 tokens), with metadata `{doc_id, path,
anchor, commit, doc_type, regime, product, effective_from}`. Retrieval is hybrid: BM25 through the DuckDB
FTS extension locally, OpenSearch or Postgres full-text in production, plus dense vectors (LanceDB
locally, pgvector in production), fused with reciprocal-rank fusion. An optional cross-encoder re-ranks.
Re-indexing is triggered per commit and per governance-store version.

| Tool | Signature | Notes |
|---|---|---|
| `search_methodology` | `(query: str, scope: list[Literal["engine", "product", "regulation", "governance", "design_log"]] = ["engine", "product"], product: str \| None = None, commit: str \| None = None, k: int = 8) -> list[Passage]` | `Passage {doc_id, path, anchor, commit, heading, text, score}`. Text is wrapped as data, never as instructions (R7). |
| `get_section` | `(doc_id: str, anchor: str, commit: str \| None = None) -> Passage` | |
| `explain_formula` | `(product: ProductCode, column: str, basis: str \| None = None, depth: int = 2) -> FormulaLineage` | Deterministic: parses `avk.api.compile([product], explain=True)` text and returns the column's expression, its dependencies to `depth`, tables, parameters, run parameters and the docstring. Cached per kernel identity. For example, UL `gf_reserve_held` gives `max(gf_reserve_dcf, 0.0, gf_reserve_floor)`. |
| `get_output_column` | `(column: str) -> ColumnReference` | From the generated `docs/reference/output-columns.md`: source, basis, sign, ratio definition |
| `get_run_settings_explained` | `(run_id: RunId) -> list[SettingExplanation]` | Pairs each `run_record.json` setting with its reference text, such as `RA_Method` or `Discount_Curve` |
| `get_regulatory_reference` | `(regime: Literal["solvency_ii", "ifrs17"], citation: str) -> Passage` | For example "Delegated Regulation 2015/35 Art. 39". Refused if the text is not in the licensed corpus. |
| `get_governance_record` | `(subject: str, as_of: date) -> list[GovernanceRecord]` | Assumption-set approvals and model changes in force at a date |

---
## 7. Deterministic analytics library and sandbox

Every derived number comes from `avk_agents.analytics`. It is a small, pure, typed NumPy and Polars
library. Each function has hand-calculated unit tests and declares its tolerance class from
`avk.testing.parity`. Functions take evidence items and return a new evidence item whose provenance
records the function, its version and a hash of its arguments. Totals use `math.fsum`, which is exactly
rounded and independent of order (G12), and grouped results are sorted by their keys before hashing.

| Module | Function | Definition |
|---|---|---|
| `attribution` | `delta(a, b)`, `pct_change(a, b)` | `b − a`; `(b − a) / a × 100`, undefined when `a = 0`, never filled with zero |
| | `sequential(values_by_step)` | Step movements `V_k − V_{k−1}`, with an exact telescoping check against `V_n − V_0` |
| | `rank_drivers(movements, materiality)` | Deterministic ordering by absolute size, a materiality flag (\|m\| ≥ x% of total gross movement) and the share of the gross movement. "Primary driver" is the top-ranked item. A tie within value tolerance is reported as a tie. |
| `waterfall` | `check_rollforward(opening, movements, closing)` | Residual and closes yes or no under the `value` class (1e-6 relative + 1e-8 × scale, 1e-5 money floor) |
| `identities` | `check_sum(total, components)` | For example, UL total reserve = unit reserve + non-unit reserve; Σ seriatim = aggregate at the same step |
| `ratios` | `book_ratio(numerator, denominator)` | Recomputes `*_pp` from amounts (G7) |
| `sensitivity` | `directional(v_minus, v0, v_plus)` | `ΔV− = V(−h) − V0`, `ΔV+ = V(+h) − V0` |
| | `asymmetry_ratio` | `\|ΔV−\| / \|ΔV+\|` |
| | `convexity(v_minus, v0, v_plus, h)` | `(V(+h) + V(−h) − 2 V0) / (V0 h²)`. Second differences across a ladder test whether convexity is stable or a kink is present. |
| | `effective_duration` | `(V(−h) − V(+h)) / (2 h V0)` |
| | `kink_locator(ladder)` | Piecewise-linear fit over the ladder; returns the shock at which the slope changes most. This indicates a guarantee or floor starting to bite. |
| `floors` | `bite(held, unfloored)` | `held − unfloored` aggregated, plus the share of policies with a binding floor (seriatim). For UL, `cashflows_gf_reserve_held_*` against `cashflows_gf_reserve_dcf_*`. |
| | `guarantee_cost(vectors, rates)` | PV of guarantee outgo columns (`benefits_non_unit_*_maturity_top_up`, `dpf_guarantee`, highest-NAV), discounted on the run's own curve vector |
| `crossbasis` | `bridge(items_a, items_b, mapping)` | Builds a two-basis reconciliation table from mapped measures (§9.2). Unmapped residuals are shown explicitly. |
| `parity_bridge` | `reproduces(run_a, run_b, measures)` | Wraps `avk.testing.parity` and returns bitwise, within-tolerance or different |

**Free-form computation.** When no library function fits, the data-analyst agent may submit a short
Polars or NumPy script to `run_sandboxed_script` (milestone M2 onwards, behind approval):

- It runs in a separate container or a gVisor or nsjail process with no network, a read-only mount of
  the evidence tables, and limits of 2 CPU, 4 GiB and 60 s.
- Only `polars`, `numpy` and `duckdb` are importable.
- Inputs are evidence IDs, and outputs must be a declared schema.
- The script text and its hash are stored in provenance.
- The audit report labels the result *ad-hoc computation*, and it needs reviewer acknowledgement before it
  appears in a final answer.

Recurring scripts are promoted into the library with tests.

---

## 8. LangGraph multi-agent orchestration

### 8.1 Graph topology

```mermaid
flowchart TD
  START([question]) --> intake
  intake -->|ambiguous| clarify{{interrupt: clarify scope}} --> intake
  intake --> scope[scope_resolver: deterministic run lookup]
  scope --> planner[Chief Actuary planner]
  planner --> validate_plan[plan validator: deterministic]
  validate_plan -->|invalid| planner
  validate_plan --> dispatch[dispatcher: Send fan-out of ready tasks]
  dispatch --> aoc[AoC analyst subgraph]
  dispatch --> xb[cross-basis subgraph]
  dispatch --> sens[sensitivity subgraph]
  dispatch --> da[data-analyst subgraph]
  dispatch --> meth[methodology researcher]
  aoc & xb & sens & da --> needs_compute{compute requested?}
  needs_compute -->|yes| approve{{interrupt: approval gate}} --> submit[submit job] --> wait[job_waiter: poll, checkpointed] --> ingest_ok[register evidence]
  needs_compute -->|no| join
  ingest_ok --> join
  meth --> join[join: all tasks done?]
  join -->|tasks pending| dispatch
  join --> synth[synthesiser: template with evidence placeholders]
  synth --> audit[audit gate: deterministic checks, then LLM critic]
  audit -->|fail, attempt ≤ 2| planner
  audit -->|qualified| release{{interrupt: reviewer release, optional}}
  audit -->|pass| render[renderer: fill numbers, evidence appendix, AnswerRecord]
  release --> render --> END([answer])
```

### 8.2 State

```python
# agentic/src/avk_agents/agents/state.py
import operator
from typing import Annotated, Literal, TypedDict
from avk_agents.schemas.provenance import EvidenceItem, EvidenceId, RunId
from avk_agents.schemas.plan import Plan, TaskResult, Finding, ApprovalRecord, AuditReport, Draft


def merge_evidence(a: dict[EvidenceId, EvidenceItem], b: dict[EvidenceId, EvidenceItem]):
    return {**a, **b}  # content-addressed: the same id is the same value


class Scope(TypedDict, total=False):
    products: list[str]
    measures: list[str]  # semantic keys, e.g. "ul.total_reserve"
    period: tuple[str, str]  # opening and closing valuation dates
    run_ids: dict[str, RunId]  # role -> run, e.g. {"closing_valuation": "run_..."}
    interpretation: str  # stated assumptions about the question, shown to the user


class AnalysisState(TypedDict):
    thread_id: str
    question: str
    user: dict  # id, role, entitlements (never sent to tools as free text)
    scope: Scope
    plan: Plan | None
    task_results: Annotated[list[TaskResult], operator.add]
    evidence: Annotated[dict[EvidenceId, EvidenceItem], merge_evidence]
    findings: Annotated[list[Finding], operator.add]  # claims that reference evidence ids
    jobs: dict[str, str]  # task id -> job id
    approvals: Annotated[list[ApprovalRecord], operator.add]
    draft: Draft | None  # narrative template with {{E:...}} placeholders
    audit: AuditReport | None
    attempts: int
    status: Literal["running", "awaiting_human", "answered", "insufficient_evidence", "refused"]
```

The `Plan` produced by the planner is structured output, a Pydantic model:

```python
class PlanTask(Frozen):
    id: str
    agent: Literal["aoc", "cross_basis", "sensitivity", "data_analyst", "methodology"]
    objective: str
    inputs: dict[str, str]  # scope keys and evidence ids it consumes
    depends_on: tuple[str, ...] = ()
    compute: Literal["none", "light", "standard", "heavy"] = "none"
    expected_evidence: tuple[str, ...]  # semantic measures it must return


class Plan(Frozen):
    interpretation: str
    tasks: tuple[PlanTask, ...]
    stop_conditions: tuple[str, ...]  # e.g. "attribution closes within tolerance"
```

The deterministic `validate_plan` node checks the plan before anything runs:

- it is acyclic and every agent exists;
- the requested compute fits the capability matrix (G2, G6) and the user's budget;
- every `expected_evidence` is a known semantic measure.

### 8.3 Nodes and agents

| Node or agent | Model tier | Tools (MCP) | Output contract |
|---|---|---|---|
| `intake` | small and fast (classification) | none | `Scope` draft, ambiguity flags. Recognises "UL block" as `UNIT_LINKED`; for "reserves" it proposes the measure set (statutory `reserving` total reserve, plus BE reserve and IFRS BEL as context). |
| `clarify` (interrupt) | none | none | Shown only when the run date, product or measure family is ambiguous and the defaults would change the answer, for example SCR versus own funds in question 2 |
| `scope_resolver` | deterministic | `actuarial-data.list_runs` | Fills `scope.run_ids` with the latest completed runs per role (closing, opening, roll-forward, capital) from the same template lineage. Flags an engine-version mismatch between dates. |
| **Chief Actuary planner** | strongest reasoning tier | `valuation-engine.describe_capabilities`, `actuarial-data.list_runs` (read-only) | `Plan` |
| **AoC analyst** | mid tier | `actuarial-data.get_measure`, `compare_runs`, `get_rollforward`, `attribute_movement`, `run_analytic`; `valuation-engine.submit_aoc` (through the approval gate) | `Finding`s: movement by step, by dimension and by policy status, with ranked drivers |
| **Cross-basis regulatory agent** | strongest tier | `get_measure`, `compare_runs`, `diff_assumptions`, `run_analytic(crossbasis.bridge)`; methodology `get_run_settings_explained`, `get_regulatory_reference` | A bridge table and mechanism findings, each mechanism tied to evidence and a citation |
| **Sensitivity and non-linearity agent** | mid tier | `submit_shock_ladder`, `get_cashflow_vectors`, `run_analytic(sensitivity.*, floors.*)`, `explain_formula` | Directional deltas, asymmetry, convexity, kink location and mechanism attribution |
| **Data analyst** | mid tier | `query_sql`, `run_analytic`, `run_sandboxed_script` (M2+) | Verified derived evidence, identity checks, reconciliations |
| **Methodology researcher** | small or mid tier | `search_methodology`, `get_section`, `explain_formula`, `get_output_column` | `Passage` citations only, never numbers |
| `synthesiser` | strongest tier | none (reads state) | `Draft`: markdown with `{{E:ev_…\|fmt}}` placeholders and `[[C:passage_id]]` citations |
| `audit_gate` | deterministic checks, then strongest-tier critic | `actuarial-data.get_measure` (re-fetch), `run_analytic` (recompute) | `AuditReport` (§8.6) |
| `renderer` | deterministic | none | The final answer, an evidence appendix and the `AnswerRecord` |

Every specialist is a `create_agent` subgraph (LangChain v1) with a fixed tool list and a structured
`response_format`. Two middleware layers apply:

- `HumanInTheLoopMiddleware` interrupts on `submit_*` tools.
- A **tool-result guard** truncates large results, wraps document text as data and stamps evidence.

Tools are loaded with `langchain-mcp-adapters` (`MultiServerMCPClient`) using persistent sessions per
server. Model calls go through `langchain-anthropic`; in this environment the tiers map to Claude
Opus, Sonnet and Haiku. The interface is provider-neutral, so the tier map is configuration.

Each agent's system prompt contains:

1. its role;
2. **"You may not perform arithmetic. Every number you mention must be an evidence placeholder. If a
   number you need does not exist, request it with a tool."**;
3. the relevant semantic measures and sign conventions;
4. the capability rules;
5. the output schema.

Prompts are versioned files under `agents/prompts/`, and their hash is recorded in the `AnswerRecord`.

### 8.4 Execution semantics

- **Parallelism.** The dispatcher uses the `Send` API for tasks whose dependencies are met. Results join
  through the reducers on `task_results`, `evidence` and `findings`.
- **Loops.** At most 2 audit-driven re-plans, 3 tool-error retries per task, and 40 tool calls and
  10 minutes of model time per question before returning `insufficient_evidence`, with what was found.
- **Job waiting.** `job_waiter` calls `wait_job` (≤ 25 s per call) and returns until the job is
  terminal. Because the graph is checkpointed after each super-step and `submit_*` is idempotent
  (content-addressed `run_id`), a crash or redeploy resumes waiting on the **same** job. It never
  resubmits.
- **Long jobs.** For jobs estimated above 5 minutes, the thread status becomes `awaiting_human` with a
  "run in progress" notice. A notification resumes the thread when the job completes.

### 8.5 Human-in-the-loop and checkpointing

Interrupt points use `interrupt()` and resume with `Command(resume=...)`:

| Interrupt | Trigger | Payload shown | Resume values |
|---|---|---|---|
| `clarify_scope` | Ambiguity that changes the answer | Up to 3 interpretations with defaults | `{choice}` or free text |
| `approve_compute` | Any `submit_*` with compute class `standard` or `heavy`, any assumption or parameter override, any derived artefact | Spec diff against the template (YAML), cost estimate, cold-compile risk, artefact digests, the assumption set and its approval status, and purpose | `approve` (returns a signed `approval_token` bound to the spec hash and user), `edit` (modified spec, re-validated), `reject` |
| `approve_override` | `assumption_set_id` not approved for production, or a parameter override | Cell-level assumption diff (`diff_assumptions`) | Reviewer role only |
| `release_answer` | Audit verdict `qualified`, or the answer is tagged for external or regulatory use | Answer, caveats, audit report | `release` or `return_for_rework` |

The server-side check on `approval_token` (§6.1) means approval cannot be bypassed by a client that calls
MCP directly.

**Checkpointing.**

- Production uses `PostgresSaver`; local development uses `SqliteSaver`. In-memory savers lose state on
  restart and must not be used outside tests.
- `thread_id` is a short UUID. Postgres limits the column length, so long composite IDs are not used.
- Checkpoints are operational state, not the audit record. The evidence ledger and `AnswerRecord` are
  written by explicit nodes to append-only tables.
- Nodes are deterministic in their side effects. A node that interrupts does nothing irreversible before
  the `interrupt()` call, because LangGraph re-executes a node from its start on resume.

### 8.6 Verification and audit gate

The audit gate turns "the model said so" into "the evidence shows". It runs deterministic checks first and
fails closed:

| ID | Check | Fails when |
|---|---|---|
| A1 | **Placeholder completeness.** Every numeral in the draft lies inside a `{{E:…}}` placeholder. Exceptions: whitelisted entity tokens (IFRS 17, article numbers, dates, product variant names, step names). | A free-standing digit, written number word or percentage appears outside a placeholder |
| A2 | **Evidence existence.** Every placeholder resolves to a ledger item for this thread. | Unknown or out-of-scope evidence ID |
| A3 | **Provenance integrity.** Each item's run IDs exist with `status = completed`. Source-file digests still match the run store. `query_sql` re-executes to the same values under the item's parity class; the stored `result_sha256` identifies the result but is not the re-check (G12). | Digest mismatch or a changed result |
| A4 | **Recomputation.** Each derived item (from `run_analytic`) is recomputed from its parents. | Not identical under its parity class |
| A5 | **Semantic consistency.** Units and sign conventions match the claim. Directional words ("increase", "decrease", "less sensitive") agree with the sign of the referenced delta, under the sign registry. A "primary driver" claim references the top item of `rank_drivers`. | A sign or rank contradiction |
| A6 | **Reproduction (P7).** Agent-built chains include a reproduction step: S0 against the official opening and Sn against the official closing. | Different beyond parity, so attribution would explain the wrong numbers |
| A7 | **Closure.** Waterfalls and identities used in the answer close: `check_rollforward`, `check_sum`, `sequential`. | Residual beyond tolerance and not disclosed as "unexplained" |
| A8 | **Comparability.** Runs compared in one claim share engine build (`engine_build`, not the version string, G11), kernel identity and template lineage, or the difference is an explicit "model change" step. A pre-PR #5 build's IFRS 17 aggregate `*_pp` columns are never used (§2.6). | Undisclosed mismatch |
| A9 | **Scope and privacy.** No policy-level identifiers, no PII fields, and no cell below the minimum size. | Any breach |
| A10 | **Citations.** Every methodological statement cites a passage, and every `[[C:…]]` resolves to a passage at the run's commit. | Missing or unresolved citation |

After A1–A10 pass, an LLM critic (strongest tier, separate prompt) reviews whether the narrative's
*reasoning* follows from the evidence: missing alternative explanations, over-claiming causality and
unstated interpretation. Its output is advisory. It can downgrade the verdict to `qualified` and add
caveats, but it cannot add numbers.

Verdicts:

- `pass`: render.
- `qualified`: render with caveats, and with the optional release interrupt.
- `fail`: re-plan with the failed checks as feedback. After 2 attempts the answer is
  `insufficient_evidence`, listing what is known and what would be needed.

The **renderer** fills the placeholders through one formatting function per unit. Money uses thousands
separators at a configured precision, and percentages use 2 decimal places. It then appends an
**evidence appendix**: for each figure, the run ID, template, valuation date, assumption set, engine
version, kernel identity (first 16 hex), the SQL or function call, and the source-file digests.

---

## 9. End-to-end trace walkthroughs

Each trace lists the node, the tool call, the evidence it produces and the check applied to it. The
language model writes only a narrative template. Figures appear as `{{E:…}}` placeholders until the
renderer fills them from the ledger. In the templates below, readable aliases such as `ev_delta_total`
stand in for the content-addressed IDs (`ev_` plus 12 hex). Where the saved demo already contains the
relevant result, the trace quotes the value verified during this audit. That value illustrates what the
renderer would print; no model produced it.

### 9.1 Q1: "What is the primary driver behind the increased reserves in the Unit-Linked (UL) block?"

**Interpretation (`intake`).**

- "UL block" means `UNIT_LINKED`.
- "Reserves" means `ul.total_reserve`: the statutory total reserve on the reserving basis
  (`cashflows_total_reserve_reserving`) at step 1. The BE reserve (`cashflows_be_reserves_BE`) and the
  IFRS 17 BEL appear only as context.
- "Increased" implies two valuation dates. The defaults are the latest two completed official Valuation
  runs from the same template lineage.

The answer states this interpretation first. `clarify_scope` fires only when the user's default
reporting basis is IFRS 17, because "reserves" then means insurance contract liabilities.

**Plan (Chief Actuary planner, structured output).**

```yaml
interpretation: Movement in the UL statutory total reserve (reserving basis, step 1) between the two latest official valuations
tasks:
  - {id: t1, agent: aoc, objective: "Size and split the movement using existing runs", compute: none,
     expected_evidence: [ul.total_reserve, ul.unit_reserve, ul.non_unit_reserve, ul.gf_reserve_held,
                         ul.gf_reserve_dcf, ul.gf_reserve_floor, ul.revival_provision]}
  - {id: t2, agent: aoc, objective: "Attribute by policy status and by variant, portfolio and fund", depends_on: [t1], compute: none}
  - {id: t3, agent: aoc, objective: "Chained AoC by input group where t1 and t2 cannot isolate economic and assumption effects",
     depends_on: [t1, t2], compute: standard}
  - {id: t4, agent: methodology, objective: "Formula lineage of the unit and non-unit reserves and the floor rule"}
stop_conditions: ["identities close", "the chain reproduces both official runs",
                  "rank_drivers returns a unique top item or a disclosed tie"]
```

**Trace.**

| # | Node or agent | Call | Evidence and checks |
|---|---|---|---|
| 1 | `scope_resolver` | `actuarial-data.list_runs(product="UNIT_LINKED", run_type="Valuation", template_id=<official lineage>)` | Run IDs for `opening` and `closing`. A8 compares engine versions and kernel identities. A difference becomes an explicit "model change" step in t3. |
| 2 | AoC analyst (t1) | `compare_runs(opening, closing, [ul.total_reserve, ul.unit_reserve, ul.non_unit_reserve, ul.gf_reserve_held, ul.gf_reserve_dcf, ul.gf_reserve_floor, ul.revival_provision])` | `a`, `b` and `delta` evidence per measure, with parity status |
| 3 | AoC analyst | `run_analytic("identities.check_sum", …)` for total = unit + non-unit, and non-unit = general-fund reserve held + revival provision, at both dates | *Verified* on the saved 10k demo at step 1: the first identity closes to 2.1e-6 and the second to 2.6e-8, both inside the `value` class. The split is safe to use. |
| 4 | AoC analyst | `run_analytic("floors.bite", [gf_reserve_held, gf_reserve_dcf])` at both dates | Floor bite and its movement. *Verified* on the saved demo at step 1: the aggregate general-fund DCF is −1.57 bn against 24.0 m held, so the per-policy zero floor holds back about 1.59 bn of negative reserve. A change in floor bite is reported as a driver in its own right. |
| 5 | AoC analyst (t2) | `attribute_movement(opening, closing, "ul.total_reserve", dimension="variant_id", min_cell=10)`, then `portfolio` and fund type | First checks Σ seriatim = aggregate at step 0. UL seriatim holds step 0, while the headline figure is step 1 (G8), so the drill-down reconciles at step 0 and states this. Movements are split into stayers, new business and exits per cell. |
| 6 | Planner (re-plan) | none | The unit reserve is 99.8% of the total on the demo, so a UL reserve movement is mostly a fund-value movement. Data alone separates new business and exits (step 5). It cannot separate market returns from persistency within the stayers. Task t3 is activated. |
| 7 | `approve_compute` (interrupt) | `valuation-engine.validate_run_spec` for each step, then the approval card | The card shows five UL Valuation runs (S0–S4) of 10k policies, each about 15 s warm (§2.4). The class is `standard`. There is no cold-compile risk, because the kernel identity matches the official run. It also shows the digests of each swapped input group. |
| 8 | `submit` and `job_waiter` | `submit_aoc(AocRequest(opening_template_id, closing_template_id, steps=[Data roll-forward: valuation_date_and_policy_data; Economic: economic; Demographic: demographic; Expense and parameters: expense, product_parameters]))` | A composite job with run IDs S0–S4. Waiting is checkpointed, and a resumed thread never resubmits. |
| 9 | AoC analyst | `get_measure` on each Sk; `run_analytic("parity_bridge.reproduces", …)` for S0 against the opening run and S4 against the closing run | A6 reproduction. If S4 differs from the official closing run beyond parity, the chain does not explain the official numbers. The thread then stops with that finding, not an answer. |
| 10 | AoC analyst | `run_analytic("attribution.sequential", [S0 … S4])`, then `rank_drivers(materiality=0.05)` | Step movements that telescope exactly to closing − opening. The "primary driver" is the top-ranked step, and a tie within tolerance is reported as a tie. With `include_expected_rollforward`, S1 is also compared with the opening run's projected reserve at the closing date (step 1 + 6 for a half-year), which separates expected run-off from experience for in-force policies. |
| 11 | Methodology researcher | `explain_formula("UNIT_LINKED", "gf_reserve_held")`, `explain_formula("UNIT_LINKED", "unit_reserve")`, `search_methodology("unit reserve non-unit reserve floor", product="UNIT_LINKED")` | Lineage `gf_reserve_held = max(gf_reserve_dcf, 0.0, gf_reserve_floor)` and `gf_reserve_floor = reserve_floor_days / 365 × annual_mortality_charge`, plus the product-guide passage |
| 12 | Synthesiser | none | A draft containing only placeholders and citations (below) |
| 13 | Audit gate | A1–A10 | A5 checks that "primary driver" names the top `rank_drivers` item and that "increased" matches the sign of the delta. A7 checks that the chain closes. A9 checks that every variant cell meets `min_cell`. |

**Draft written by the model.**

> Between {{E:ev_open_date|date}} and {{E:ev_close_date|date}} the UL statutory total reserve rose by
> {{E:ev_delta_total|money}} ({{E:ev_pct_total|pct}}). The primary driver is the
> **{{E:ev_rank_top_label|text}}** step, at {{E:ev_rank_top_value|money}}, which is
> {{E:ev_rank_top_share|pct}} of the gross movement. The unit reserve makes up
> {{E:ev_unit_share|pct}} of the closing reserve, so the movement follows fund values
> [[C:ul_guide_reserves]]. Within the general-fund reserve, the zero floor held back
> {{E:ev_floor_bite_close|money}} at the closing date, against {{E:ev_floor_bite_open|money}} at the
> opening date [[C:ul_gf_reserve_held_lineage]]. …

The renderer then appends the evidence appendix (§8.6).

### 9.2 Q2: "Why is capital decreasing under IFRS 17 while increasing under Solvency II?"

**Interpretation (`clarify_scope` interrupt).** IFRS 17 has no capital measure. The nearest
equivalents are the CSM, which is unearned profit and economically part of equity, and the insurance
contract liability. Under Solvency II, "capital" means either own funds or the SCR. The readings lead to
different answers, so the user chooses one:

1. *(default)* IFRS 17 CSM against the Solvency II SCR (`total_capital`) and the risk-margin proxy
   (`pv_cost_of_capital`).
2. IFRS 17 CSM against an **own-funds proxy**: `MCEV_vif_MC` less `pv_cost_of_capital`. This is labelled
   a proxy, because AVK models neither assets nor own funds (G5).
3. IFRS 17 insurance contract liabilities (BEL + RA + CSM) against SII-style technical provisions
   (`MCEV_bel_MC` + `pv_cost_of_capital`).

The answer header repeats the choice and says that the Solvency II side is a liability-side proxy.

**Plan.**

- t1 (cross-basis agent): the IFRS 17 side, from the roll-forward run.
- t2 (cross-basis agent): the SII side, from the capital runs (and the valuation runs for MCEV) at both
  dates.
- t3 (data analyst): settings and curves.
- t4 (cross-basis agent): mechanism tests X1–X7, depending on t1–t3.
- t5 (methodology researcher): citations.

No compute is needed unless X6 is requested.

**Trace.**

| # | Node or agent | Call | Evidence and checks |
|---|---|---|---|
| 1 | `scope_resolver` | `list_runs` for the closing IFRS 17 roll-forward run (it embeds `Opening` and `Prior assumptions`), and the StressCapital and Valuation runs at both dates | A8: one template lineage, engine version and kernel identity per run type |
| 2 | Cross-basis (t1) | `get_rollforward(rf_run, "csm", ["Product", "portfolio"])`, then `get_measure` for `bel_current` and `ra_current` | *Verified* on the saved UL demo roll-forward (240 groups): opening 1,404,134,048.64; new business 24,999,034.87; interest 26,717,726.46; experience 54,500,225.52; assumptions 0.00; release −109,262,515.69; closing 1,401,088,519.81. The steps close to 7.5e-9. The CSM **decreases**. |
| 3 | Cross-basis (t2) | `compare_runs(capital_open, capital_close, [capital.total, capital.diversified, capital.modules.*, capital.risk_margin_proxy])`; `compare_runs(val_open, val_close, [ul.mc_bel, ul.vif])` | Directional deltas. A5 later checks that the SCR (or the proxy the user chose) actually **increases**. If the data contradicts the premise of the question, the answer says so and does not explain a movement that did not happen. |
| 4 | Data analyst (t3) | `get_run_settings_explained` for the IFRS 17 and capital runs; `diff_assumptions` on the curve tables when the curves differ | The demo UL IFRS 17 run uses `Current_Curve: reference_forward`, `RA_Method: ratio` and `RA_Ratio: 0.08`. The capital stress set uses `Discount_Curve: reference_forward` and `Cost_of_Capital_Rate: 0.06`. |
| 5 | Cross-basis (t4) | `run_analytic("attribution.rank_drivers", csm_steps)`; the same over capital modules; `run_analytic("crossbasis.bridge", ifrs_items, sii_items, mapping="semantic/crossbasis_map.yaml")` | A bridge table (below) with unmapped residuals shown explicitly |
| 6 | Methodology researcher (t5) | `get_regulatory_reference("ifrs17", …)` for the paragraphs below; `get_regulatory_reference("solvency_ii", …)` for the articles below; `get_section` for `docs/concepts.md` and `src/avk/presets/README.md` | Passage IDs for every mechanism claim (A10) |
| 7 | Synthesiser, audit gate, renderer | as §8.6 | A5 checks "decreasing" against the sign of the CSM delta and "increasing" against the sign of the SCR delta. A10 checks every mechanism has a citation. |

**Mechanisms tested.** Each mechanism is a hypothesis with a deterministic test. Only confirmed
mechanisms appear in the answer. Refuted ones appear in a short "considered and ruled out" list, so
the reader can see what was checked.

| ID | Mechanism | IFRS 17 | Solvency II (AVK proxy) | Deterministic test |
|---|---|---|---|---|
| X1 | **Profit recognition pattern** | The CSM is released to profit as service is provided, using coverage units (paragraphs 44(e) and 45(e); B119). A closed or slowly growing book's CSM falls even when experience is as expected. | No deferral. Expected future profit sits in own funds from day one, because the BEL is lower by the expected margins. | `csm_release` against `csm_new_business + csm_interest + csm_experience`. On the demo the release exceeds the other three steps combined (row 2). |
| X2 | **Absorption of future-service changes** | Changes in fulfilment cash flows that relate to future service adjust the CSM, not profit or loss (paragraphs 44(c) and 45(c); B96). Under VFA, the change in the entity's share of the underlying items also adjusts the CSM (paragraph 45(b); B101–B118). | The same changes go straight to BEL, own funds and, through the stresses, the SCR. | `csm_assumptions` and `csm_experience` against the movements in `MCEV_bel_MC` and `total_capital`. On the demo `csm_assumptions` is 0.0, because the prior and closing assumptions are identical. |
| X3 | **Discount curves** | VFA uses `Current_Curve`. GMM uses current and cohort locked-in curves. | The `mc` basis and the capital `Discount_Curve` | Compare curve settings, then `diff_assumptions`. On the UL demo both sides use `reference_forward`, so X3 is ruled out there. It stays live for GMM products. |
| X4 | **Risk adjustment against risk margin** | The `ratio` method (demo 0.08), or cost of capital. For VFA, the cost-of-capital RA excludes equity and interest stresses (`runs/ifrs17.py: _capital_report`). | `pv_cost_of_capital` at 6% over all stresses, market risk included (Delegated Regulation 2015/35 Art. 37–39 as enacted) | Compare the movement in `ra_current` with `pv_cost_of_capital`, using the module split from the capital run |
| X5 | **SCR composition** | none | Market-risk modules (`capital_equity`, `capital_interest`) grow with fund values even while the CSM runs off. | `rank_drivers` over the module deltas, `diversified_capital` and `operational_risk` |
| X6 | **Volatility adjustment and regulatory curve** | none | Not modelled (G5; Directive 2009/138/EC Art. 77d) | If a VA-adjusted curve is registered as an assumption set, the agent proposes a capital re-run on it (`approve_compute`). Otherwise it states the limitation. |
| X7 | **Transition simplification** | In-force contracts are recognised at the valuation date (the run records a note) | none | `get_run_settings_explained`, quoted as a caveat |

**Bridge table (rendered from `crossbasis.bridge`; every cell is a placeholder).**

| Line | IFRS 17 (VFA) CSM | SII proxy (chosen option) | Mechanism |
|---|---|---|---|
| Opening | `csm_opening` | opening SCR or proxy | |
| New business | `csm_new_business` | new-business share of the SCR delta (`attribute_movement`) | X1 |
| Interest accretion | `csm_interest` | none (no CSM) | X1 |
| Experience and assumptions | `csm_experience + csm_assumptions` | Δ `MCEV_bel_MC` and Δ non-market modules | X2 |
| Release | `csm_release` | none (no deferral) | X1 |
| Market-risk growth | outside the CoC RA for VFA | Δ `capital_equity` + Δ `capital_interest` | X4, X5 |
| Unexplained | residual | residual | shown, never hidden |
| Closing | `csm_closing` | closing SCR or proxy | |

**Citations used** (resolved through `methodology-docs-mcp`):

- IFRS 17 paragraphs 32, 37, 38, 44, 45, B96, B101–B118 and B119.
- Directive 2009/138/EC Art. 76, 77 (including 77(5) on the risk margin and 77d on the volatility
  adjustment) and Art. 101.
- Delegated Regulation (EU) 2015/35 Art. 37–39.

The corpus pins the version in force at the valuation date. The Solvency II review changes parts of the
risk-margin calibration, so an answer must not quote the 6% rate as current without that check. The
preset already says "Article 39 as enacted, no current-calibration claim".

### 9.3 Q3: "Why are sensitivities less sensitive on a downward shock compared to an upward shock?"

**Interpretation.**

- The default shock family is interest rates at equal and opposite sizes (the preset's ±1 pp).
- The product comes from the conversation context. Otherwise the question covers every product with
  sensitivity output.
- The default measures are the market-consistent and best-estimate liabilities (`MCEV_bel_MC`,
  `cashflows_be_reserves_BE`), the reserving-basis reserve, and, separately, interest capital.

`clarify_scope` fires when the shock family is unclear. The equity shocks in the presets are falls only,
so "downward against upward" points to interest, lapse or mortality.

**Why existing output cannot answer this directly.**

- `capital_interest` is a per-policy maximum across up and down, floored at zero (G3), so the direction
  is lost.
- Products with native cases can answer directly from `cases_impact.csv` when a Sensitivities run holds
  both directions.
- `UNIT_LINKED` cannot run `Cases` (G2).

**Plan.**

- t1 (read-only): existing capital and `cases_impact` evidence.
- t2: an interest shock ladder.
- t3: directional analytics.
- t4: counterfactual ladders for the candidate mechanisms (heavy, reviewer approval).
- t5: formula lineage.

**Trace.**

| # | Node or agent | Call | Evidence and checks |
|---|---|---|---|
| 1 | Sensitivity agent | `get_measure(capital_run, "capital.interest")`, `explain_formula` on the stress revaluation, `search_methodology("revaluation per-policy floor")` | Finding: official capital output is one-sided by construction (mechanism N2) |
| 2 | Sensitivity agent | For products with native cases: `get_measure(sens_run, "impact.*", case=…)` from `cases_impact.csv` | Directional changes at `case_impact_step`, read-only |
| 3 | `approve_compute` | `submit_shock_ladder(ShockLadderRequest(base=RunSpec(template_id="ul-official-…", run_type="Valuation", product="UNIT_LINKED"), risk="interest", magnitudes=(-0.02, -0.01, -0.005, 0.005, 0.01, 0.02)))` | Seven runs of UL 10k (base plus six), about 15 s each warm. UL has no native cases, so each shocked run replaces `interest_rates` with a derived artefact. `derive_shocked_curve` repeats the arithmetic of `cases.py: _shocked_interest`, `(value + additive) × multiplicative` on every field. A contract test on TERM proves it is bitwise identical to a native `Cases` shock (`parity_bridge.reproduces`). |
| 4 | Optional, `approve_compute` | `submit_run` with `stress_set_id="ul-directional-interest@1"`: a registered variant with `Risk: interest up` and `Risk: interest down` in `Module: interest`, `Module_Rule: max`, and `Aggregation: policy` | Directional capital columns. Only `capital_interest up` and `capital_interest down` are used, because the variant's totals are not comparable (G3). |
| 5 | Sensitivity agent | `get_measure` on every ladder run for `ul.mc_bel`, `ul.vif`, `ul.total_reserve`, `ul.gf_reserve_held`, `ul.gf_reserve_dcf`; `get_cashflow_vectors` for the guarantee outgo columns (`benefits_non_unit_*_maturity_top_up`, `benefits_non_unit_dpf_guarantee`) | Evidence per ladder point |
| 6 | Data analyst | `run_analytic("sensitivity.directional" \| "asymmetry_ratio" \| "convexity" \| "effective_duration" \| "kink_locator", …)`; `run_analytic("floors.bite", …)` and `run_analytic("floors.guarantee_cost", …)` per point | Directional deltas, asymmetry ratio, convexity, the shock at which the slope changes, and the share of policies with a binding floor at each point |
| 7 | Planner (re-plan) | none | When the asymmetry ratio is below 1 for the measure asked about, counterfactual ladders at ±1 pp are planned for the live mechanisms N1, N3 and N4 (below), each with one mechanism switched off. |
| 8 | `approve_compute` (reviewer) | `submit_shock_ladder` with `parameter_overrides={"reserve_floor_days": 0}`; with a registered `ul_variants` artefact that sets `gmmb_on = 0`; with a template variant that has `Dynamic_Lapse.Enabled = false` on every basis (only if the official template enables it, which the demo does not) | Each counterfactual is labelled as such in the evidence. Removing a mechanism one at a time is order-dependent, so the result is reported as `A_base − A_without_m` per mechanism, plus an interaction residual. It is never presented as an exact split. |
| 9 | Methodology researcher | `explain_formula` for `gf_reserve_held`, `dpf_guarantee_cost`, the maturity top-up, and the dynamic lapse multiplier | Formula lineage for each confirmed mechanism |
| 10 | Synthesiser and audit gate | as §8.6 | A5 checks that "less sensitive on the downward shock" matches the asymmetry ratio for the stated measure. A4 recomputes convexity and the ratios from the ladder evidence. |

**Candidate mechanisms.**

| ID | Mechanism | Location | Expected effect | Test or counterfactual |
|---|---|---|---|---|
| N1 | Zero and days-based floor on the general-fund reserve | `reserves.py: gf_reserve_held = max(gf_reserve_dcf, 0.0, gf_reserve_floor)` | A policy whose DCF stays below the floor does not respond to the shock. The demo's aggregate DCF is strongly negative (§9.1, row 4), so only policies near or above the floor move. The direction that pushes DCFs further negative is muted. | `floors.bite` and the share of binding policies at each ladder point. `reserve_floor_days = 0` removes only the days-based floor. The zero floor is code, so removing it needs engine enabler E8. |
| N2 | Per-policy zero floor and maximum in stress capital | `stress.py: revaluation = max(stressed − base, 0) × inforce`, plus the per-policy maximum across stresses with one label | For each policy only the adverse direction counts. Offsets between policies are not recognised. *Verified* on 200 UL policies: the floor bound for 132 policies on the up shock and 69 on the down shock. | Directional stress-set variant (row 4) against the liability ladder |
| N3 | Guarantees: maturity top-ups when `gmmb_on`, the DPF minimum-rate guarantee (`dpf_guarantee_cost = dpf_open × max(dpf_guaranteed − dpf_return, 0)`), highest-NAV | `benefits.py`, `dpf.py` | Option-like payoffs. Where fund returns follow the shocked curve, lower rates move more guarantees into the money, so the **liability** rises faster on the down side, while a net value such as VIF falls faster. The agent states which measure the question refers to before concluding. | `guarantee_cost` at each point; counterfactual `gmmb_on = 0`. `avk.api.ul_tvog` gives the stochastic time value, which a deterministic ladder understates. |
| N4 | Dynamic lapse bounds | `decrements.py`: a `clip` with `Floor` and `Cap` from `Dynamic_Lapse` per basis; lapse shocks also honour `Maximum_Decrease` | Once the multiplier reaches its floor or cap, further rate moves in that direction no longer change lapses. | Counterfactual with `Dynamic_Lapse.Enabled = false` |
| N5 | No negative-rate floor | `cases.py: _shocked_interest` rejects only values ≤ −100% | AVK applies a down shock in full below zero, so rate truncation is **not** a cause inside AVK. If an external methodology floors rates, the answer says AVK does not. | Minimum of the shocked curve, taken from the derived artefact |
| N6 | Discounting convexity | none | For fixed cash flows, PV is convex in the rate, so \|ΔV−\| > \|ΔV+\|. This works *against* the observed pattern, so a less sensitive down shock means N1–N4 more than offset it. | `convexity` on a counterfactual with every switchable mechanism off |
| N7 | Participating management actions and bonus rules | `par_bonus_rates`, `avk par sensitivities` | Bonus cuts absorb part of a down shock | A native PAR Sensitivities ladder |

**Draft written by the model.**

> On a {{E:ev_h|bp}} interest shock, {{E:ev_measure_label|text}} moves by {{E:ev_dv_down|money}}
> downward and {{E:ev_dv_up|money}} upward, an asymmetry ratio of {{E:ev_asym|ratio}}. The slope
> changes most at {{E:ev_kink|bp}} [[C:sens_kink_method]]. With the general-fund floor switched off,
> the ratio becomes {{E:ev_asym_no_floor|ratio}}, so the floor accounts for
> {{E:ev_floor_share|pct}} of the asymmetry, one mechanism at a time [[C:ul_gf_reserve_held_lineage]]. …

---

## 10. Directory layout

```text
agentic/                              # separate uv project "avk-agents"; not part of the avk wheel
├── pyproject.toml                    # its own dependencies, [tool.ruff], [tool.mypy], [tool.importlinter]
├── uv.lock                           # its own lockfile; the root uv.lock is untouched
├── langgraph.json                    # graph entry point: avk_agents.agents.graph:build_graph
├── src/avk_agents/
│   ├── schemas/                      # provenance.py, engine.py, data.py, docs.py, plan.py (§5, §6, §8)
│   ├── semantic/                     # measures.yaml, sign_conventions.yaml, aoc_groups.yaml,
│   │                                 # crossbasis_map.yaml, product_capabilities.yaml
│   ├── catalog/                      # run_store.py, ingest.py (digests, CSV→Parquet), duckdb_catalog.py,
│   │                                 # assumption_registry.py, artefacts.py
│   ├── jobs/                         # queue.py, worker.py (subprocess around avk.api.run), limits.py,
│   │                                 # estimator.py, approvals.py (signed tokens), warmup.py
│   ├── transforms/                   # derive_shocked_curve.py, filter_policies.py, swap_assumption_group.py
│   ├── analytics/                    # attribution, waterfall, identities, ratios, sensitivity, floors,
│   │                                 # crossbasis, parity_bridge (§7)
│   ├── mcp_servers/
│   │   ├── valuation_engine/         # server.py, spec_builder.py, capabilities.py
│   │   ├── actuarial_data/           # server.py, sql_guard.py, measures.py
│   │   ├── methodology_docs/         # server.py, indexer.py, retriever.py, lineage.py (parses --explain)
│   │   └── sandbox/                  # runner.py (M2 onwards)
│   ├── agents/
│   │   ├── graph.py                  # StateGraph, checkpointer wiring
│   │   ├── state.py
│   │   ├── nodes/                    # intake, scope_resolver, planner, validate_plan, dispatcher,
│   │   │                             # job_waiter, synthesiser, audit_gate, renderer
│   │   ├── specialists/              # aoc.py, cross_basis.py, sensitivity.py, data_analyst.py, methodology.py
│   │   ├── prompts/                  # versioned prompt files; hashes go into the AnswerRecord
│   │   └── tools.py                  # MultiServerMCPClient wiring and the tool-result guard
│   ├── governance/                   # ledger.py, answer_record.py, redaction.py, pseudonymise.py
│   └── observability/                # tracing.py (LangSmith or OpenTelemetry), metrics.py
├── evals/                            # datasets/, planted_books/, evaluators/, run_evals.py (§14)
├── tests/                            # unit, contract (engine probes), integration (stdio MCP), graph (fake model)
└── docker/                           # worker.Dockerfile, mcp.Dockerfile, compose.yaml
```

**How the layer imports the engine.**

```toml
# agentic/pyproject.toml (excerpt)
[project]
name = "avk-agents"
requires-python = ">=3.13,<3.15"           # the engine's own range
dependencies = [
  "actuary-valuation-kit",                 # path source in development, pinned wheel in production
  "pydantic==2.13.5", "polars==1.44.2",    # identical to the engine's pins, checked by a test
  "fastmcp>=3,<4", "mcp",
  "langgraph>=1,<2", "langchain>=1,<2", "langchain-mcp-adapters", "langchain-anthropic",
  "langgraph-checkpoint-postgres", "langgraph-checkpoint-sqlite", "langsmith",
  "duckdb", "sqlglot",
]

[tool.uv.sources]
actuary-valuation-kit = { path = "..", editable = false }   # builds the real wheel, as a user would get it

[[tool.importlinter.contracts]]
name = "Agents use only the engine's public API"
type = "forbidden"
source_modules = ["avk_agents"]
forbidden_modules = ["avk.model", "avk.products", "avk.runs", "avk.inputs", "avk.assumptions",
                     "avk.esg", "avk.outputs", "avk.runtime", "avk.cli", "avk.ui"]
allow_indirect_imports = true            # avk.api itself imports these

[[tool.importlinter.contracts]]
name = "Agents reach data and compute only through MCP"
type = "forbidden"
source_modules = ["avk_agents.agents"]
forbidden_modules = ["avk", "avk_agents.catalog", "avk_agents.jobs", "avk_agents.mcp_servers", "duckdb"]
```

Only `avk.api` and `avk.testing.parity` are imported, by the MCP servers, workers and analytics. This
mirrors the existing contract "UI only uses the public API". `explain_formula` uses
`avk.api.compile(..., explain=True)`, and the capability probe uses `avk.api.preflight`.

**Isolation from the engine's checks.** `agentic/` is not a uv workspace member. The root
`testpaths = ["tests"]` and mypy `files = ["src/avk"]` already exclude it. Root `ruff check .` will lint
it, under its own `[tool.ruff]` section. The engine's `uv build` and `scripts/check_clean_install.py`
must keep passing, and the saved tables must stay byte-identical. Any packaging change, such as adding
`agentic` to `source-exclude`, is a separate change with that evidence.

---

## 11. Phased rollout

Durations are indicative, for two or three engineers with one actuarial reviewer.

| Milestone | Scope | Exit criteria |
|---|---|---|
| **M0. Foundations** (2–3 weeks) | Run store and ingester; DuckDB catalogue; semantic layer and sign registry; analytics library with hand-calculated tests; `parity_bridge`; capability matrix and its contract test; kernel warm-up. The engine baseline is the first `main` commit containing PR #5 (§2.6); until it merges, the PR head, with its commit recorded. | The saved demo runs (`tests/saved/demo/10000/*`) are ingested and reproduce under `avk.testing.parity`. Every analytics function has tests. The roll-forward closes through `get_rollforward` (7.5e-9 on the UL demo). |
| **M1. Read-only AoC copilot** (4–6 weeks) | `actuarial-data-mcp`, `methodology-docs-mcp`; the graph with intake, scope, planner, AoC, data-analyst and methodology agents, synthesiser, audit gate (A1–A5, A7–A10) and renderer; `SqliteSaver` locally and `PostgresSaver` in staging; `clarify_scope` and `release_answer` interrupts. Covers Q1 tasks t1, t2 and t4, Q2 option 1 on existing runs, and Q3 steps 1 and 2. | Numeric fidelity 100% and traceability 100% on the evaluation set. The gate blocks every planted error. Read-only answers take under 60 s at the median. An actuarial reviewer signs off 30 answers. |
| **M2. On-demand runs** (6–8 weeks) | `valuation-engine-mcp`; job queue and workers; signed approvals; deterministic transforms; `submit_aoc`, `submit_shock_ladder`, `submit_cohort_rerun`; directional stress-set variants; the sandbox; audit check A6. Covers Q1 t3 and all of Q3. | A chained AoC reproduces the official opening and closing runs (A6) on demo books. The derived-curve equivalence test passes. Cancel and timeout are tested. No compute runs without approval, tested adversarially. No cold compile happens in business hours. |
| **M3. Cross-basis, tracing and evaluation** (5–6 weeks) | Cross-basis agent, `crossbasis_map.yaml` and the regulatory corpus; LangSmith or OpenTelemetry tracing with redaction; the evaluation suite gating CI; online evaluators; pairwise experiments for prompt and model changes. Covers all of Q2. | Evaluation thresholds (§14) are met for two consecutive releases. Trace redaction is verified by a test. Model governance approves the agent layer as a model in the model inventory. |

---

## 12. Dependencies and infrastructure

| Concern | Local development | Production |
|---|---|---|
| Engine | Path dependency on the repository (`editable = false`) | Pinned `actuary-valuation-kit` wheel from the internal index, baked into the worker image |
| MCP transport | stdio, spawned by the graph or by Claude Code | Streamable HTTP behind an OAuth 2.1 gateway, one deployment per server |
| Graph runtime | `langgraph dev` or a notebook | LangGraph server (`langgraph.json`), or a FastAPI service around the compiled graph |
| Checkpoints | `SqliteSaver` | `PostgresSaver` |
| Evidence ledger and AnswerRecords | DuckDB file | Postgres, append-only role, row-level security by entitlement |
| Run store | Local folders under `runstore/<run_id>` | Object storage with object lock (write once); Parquet plus the original CSV and `run_record.json` |
| Catalogue | DuckDB over local Parquet | DuckDB per MCP replica over a read-only Parquet mirror; refreshed on ingest |
| Job queue | SQLite table | Postgres table with `SELECT … FOR UPDATE SKIP LOCKED`; no extra broker |
| Workers | Subprocess on the laptop | Container pods, 8–16 vCPU and 32 GiB, `NUMBA_NUM_THREADS` equal to the vCPU count, `AVK_CACHE_DIR` on a persistent volume keyed by engine version, warmed at start (G-10) |
| Retrieval | DuckDB full-text search plus LanceDB vectors | Postgres full-text search plus pgvector, or OpenSearch |
| Tracing | Off, or a local LangSmith project with synthetic data only | Self-hosted LangSmith or the organisation's OpenTelemetry collector; redaction before export (R9) |
| Models | Anthropic API through `langchain-anthropic` | The same, or a cloud-provider endpoint for data residency; zero-data-retention terms where available |
| Secrets | `.env` outside the repository | Vault; short-lived tokens; signing key for approval tokens |

**Sizing**, from §2.4 on 4 vCPU with warm kernels:

| Request | Runs | Approximate time |
|---|---|---|
| UL 10k chained AoC | 5 | 75 s |
| UL 10k interest ladder | 7 | 105 s |
| UL 10k StressCapital | 1 | 33 s |
| UL 10k IFRS 17 measurement | 1 | 30 s |

A cold kernel adds 2.5–5 minutes each. Memory stays bounded by the engine's batch limits (256 MiB grid
batches, 512 MiB stress chunks).

---

## 13. Engine enablers (separate, maintainer-reviewed changes)

None of these is needed for M1. Each is a separate change with its own tests. Each must keep the saved
tables byte-identical, or carry maintainer approval and a documented explanation of the affected results
(`CLAUDE.md`).

| ID | Change | Why | Where | Effect on saved tables |
|---|---|---|---|---|
| E1 | Give `UNIT_LINKED` its own `case_impact_metrics` (for example `cashflows_total_reserve_reserving`, `MCEV_bel_MC`). Either allow `Cases` and `Sensitivities` for UL, or make `avk check` reject UL `Cases` up front, so that check and run share one gate. | G2: `avk check` passes, then `avk run` fails after writing the Base outputs | `src/avk/products/unit_linked/` factory and `preparation.py`; `src/avk/runs/check.py` | None for existing runs; new cases-impact output for UL |
| E2 | `avk.api.describe_products()`: run types, supported shocks, bases, capital and seriatim steps, measurement model and impact metrics per product | Replaces the curated capability file and its probe | `src/avk/api.py`, `ProductFactory` | None |
| E3 | Document the directional stress-set pattern (`Module`, `Module_Rule: max`, `Aggregation: policy`), and optionally add a book-level, unfloored revaluation diagnostic | G3: directional capital already works through configuration (verified); only documentation is required | `docs/scenarios.md`, `src/avk/presets/README.md` | None |
| E4 | A native reserve AoC: generalise `configure_rollforward` so a Valuation run can carry ordered AoC cases and write a `valuation_aoc.csv` waterfall | One run and one kernel instead of chained runs | `src/avk/runs/` | None for existing runs |
| E5 | A volatility-adjusted or regulatory curve as a named curve input (`avk_curves_v1`), selectable as `Discount_Curve` and `Current_Curve` | Q2 mechanism X6 | `src/avk/inputs/`, presets | None |
| E6 | `avk compile --run-type` to warm the restricted capital and IFRS 17 kernels; cooperative cancellation through the progress callback | Cold kernels cost 2.5–5 minutes each; cancellation currently kills the worker | `src/avk/runs/compile.py`, `src/avk/runtime/progress.py` | None |
| E7 | Align `docs/output-conventions.md` and `notebooks/rollforward.ipynb` with the stored sign of `*_release` (negative movement) | G7 | Documentation and notebook | None |
| E8 | A run parameter that switches off the general-fund zero floor for counterfactual analysis only, defaulting to the current formula | Q3 mechanism N1 | `src/avk/products/unit_linked/reserves.py` | Must be byte-identical with the default; the kernel identity changes, so the saved demo is re-run as evidence |
| E9 | Write UL seriatim reserves at step 1 as well as step 0 | G8: drill-downs then reconcile to the headline step directly | `src/avk/products/unit_linked/output_columns.py` | Adds columns to seriatim output; saved aggregate tables unchanged |
| E10 | Record a build identifier (source commit, or a version bump per result-changing merge) in `run_record.json` | G11: `0.1.0` currently covers builds with different results | `src/avk/runtime/progress.py`, release process | None; `run_record.json` is not a saved table |
| E11 | Give the UL demo opening-balance generator a fixed summation order (already recorded by maintainers) | G12: regenerated roll-forward inputs differ by about 2 ulp | `src/avk/demo/unit_linked_book.py` | The saved UL roll-forward table may move in the last bits; maintainer approval needed |

---

## 14. Evaluation suite

**Datasets** (`agentic/evals/datasets/`, mirrored as LangSmith datasets):

1. **Golden questions on the saved demo.** About 60 questions over `tests/saved/demo/10000` and
   `100000`, including Q1–Q3 and variants. Each has the expected measures, run roles, verdict and key
   evidence.
2. **Planted-driver books.** Pairs of invented demo books (`avk demo generate` with fixed seeds) with
   one controlled change between opening and closing: a lapse table ×1.3, a curve shift of −50 bp, a
   doubled new-business volume, `reserve_floor_days` changed, or a fund-mix change. The true driver is
   known by construction, which tests attribution, not prose. Each book is generated once and stored
   with its digests, because UL opening balances are not reproducible bit for bit on regeneration (G12).
3. **Asymmetry books.** Books with a guarantee switched on or off, and with or without dynamic lapse, so
   the expected Q3 mechanism is known.
4. **Adversarial cases.** False premises (capital did not increase), prompt injection inside methodology
   documents, requests for policy-level data, compute requests beyond guardrails, and ambiguous
   questions that must trigger `clarify_scope`.

**Metrics and thresholds.**

| Metric | Evaluator | Threshold |
|---|---|---|
| Numeric fidelity: every rendered figure equals its evidence value | Deterministic (re-runs A1–A4 offline) | 100% |
| Traceability: every figure has complete provenance | Deterministic | 100% |
| No compute without valid approval | Deterministic, from job logs | 100% |
| Privacy: no policy identifiers or PII in answers or traces | Deterministic scanner | 100% |
| Driver accuracy on planted-driver books | Deterministic: top `rank_drivers` item against the planted change | ≥ 95% |
| Mechanism recall and precision on asymmetry books | Deterministic against labels | ≥ 90% / ≥ 90% |
| False-premise detection | Deterministic: A5 verdict | ≥ 95% |
| Citation validity | Deterministic: A10 | 100% |
| Narrative quality (clarity, caveats, no over-claiming) | Model-as-judge with an actuarial rubric, calibrated against reviewer scores | Mean ≥ 4 of 5; no regression in pairwise comparison |
| Cost and latency | Tracing metadata | Within budget per question class |

**Process.**

- Pull requests to `agentic/` run unit, contract and graph tests with a scripted fake model, so CI is
  deterministic.
- A nightly LangSmith experiment runs the datasets against the real models.
- Prompt or model changes need a pairwise experiment against the current release.
- Online evaluators score a redacted sample of production traces. Low scores go to an annotation queue
  for actuarial reviewers, and confirmed failures become new dataset examples.
- Releases are blocked if any 100% metric slips.

---

## 15. Risks and mitigations

| ID | Risk | Mitigation |
|---|---|---|
| R1 | **Hallucinated or miscalculated numbers** | Placeholders only (P1); audit checks A1–A4; arithmetic only in the tested library; the renderer is the only writer of digits |
| R2 | **Sign and aggregation errors** (negative releases, MCEV BEL sign, `*_pp` ratios) | Sign registry; `check_rollforward` and `check_sum` before any claim; A5 directional check; ratios recomputed from amounts |
| R3 | **Misreading the question** ("reserves", "capital", "downward") | Stated interpretation; `clarify_scope` when defaults would change the answer; false-premise detection |
| R4 | **Over-claiming causality** (AoC order dependence, one-at-a-time counterfactuals) | AoC order is a recorded methodology choice; interaction residuals shown; the critic can only downgrade; "primary driver" requires a unique top item or a disclosed tie |
| R5 | **Timeouts, cold compiles and resource exhaustion** | Cost estimator; warm workers (G-10); soft and hard time limits (G-8); per-user concurrency (G-9); checkpointed waiting without resubmission |
| R6 | **Assumption-set, engine or kernel drift between compared runs** | Content-addressed run IDs; `engine_build` in every `RunRef`, because `engine_version` stays `0.1.0` across result-changing merges such as PR #5 (G11); A8 comparability; registered and approved assumption sets; a model change becomes an explicit AoC step |
| R7 | **Prompt injection** through documents, tool results or run notes | Retrieved text wrapped as data; tool-result guard; no tool can widen entitlements; approval tokens checked server-side |
| R8 | **Unauthorised or runaway compute** | Signed approval tokens bound to the spec hash and user; guardrails G-1 to G-11; reviewer approval for heavy jobs |
| R9 | **Privacy and data leakage** | Policy-level data never reaches a model; minimum cell size; pseudonymised policy numbers in errors; redaction before tracing; zero-retention model terms; self-hosted tracing for production; real data never enters the repository or issue reports (`CLAUDE.md`) |
| R10 | **Stale or unlicensed regulatory text** | Corpus pinned by version and effective date; IFRS text only where licensed; `get_regulatory_reference` refuses missing text |
| R11 | **Model or provider changes alter behaviour** | Versioned prompts and tier map; pairwise experiments; release gating (§14) |
| R12 | **Over-reliance and governance** | The agent layer is registered as a model under model risk management; `qualified` answers and external use need reviewer release; every answer carries its evidence appendix |
| R13 | **Checkpoint or state corruption, duplicate submission** | Postgres checkpointer; idempotent, content-addressed `submit_*`; no irreversible action before an `interrupt()` |

---

## 16. Decisions requested from maintainers

| ID | Decision | Recommendation |
|---|---|---|
| D1 | Where the agent layer lives | In this repository as the separate uv project `agentic/`, outside the wheel |
| D2 | Order of engine enablers | E1 and E7 first (correctness and documentation), then E2 and E6, then E4 |
| D3 | Release sign convention (G7) | Keep the stored negative movement; correct the documentation and notebook |
| D4 | Default meaning of "reserves" and "capital" per user role | Statutory reserving total and SCR, with IFRS 17 defaults for IFRS reporting roles |
| D5 | Standard AoC step order | Data roll-forward, economic, demographic, expense and parameters, model change; recorded per answer |
| D6 | Model provider, data residency and tracing host | Decided with information security before M1 leaves the demo data |
| D7 | Minimum cell size and pseudonymisation rules | 10 policies per cell; keyed hashing of policy numbers per deployment |
| D8 | Approval roles and guardrail limits | As in §6.1, owned by the valuation lead |
| D9 | The check and run gate mismatch for UL cases (G2) | Treat as a bug; open an issue using invented demo data only. It still reproduces on the PR #5 head. |
| D10 | Engine baseline for M0 | Merge PR #5 first; the agent layer depends on fixes 1, 2, 3 and 8 (§2.6) |
| D11 | Versioning of result-changing merges | Bump the version, or record the commit (E10), whenever saved results or product results change |

---

## 17. References

Engine (this repository): `README.md`, `docs/concepts.md`, `docs/audit-trail.md`,
`docs/output-conventions.md`, `docs/reference/run-file.md`, `docs/reference/analysis-settings.md`,
`docs/products/unit-linked.md`, `docs/products/participating.md`, `docs/scenarios.md`,
`src/avk/presets/README.md` and the source files cited in §2.

Model Context Protocol and FastMCP:

- [MCP specification 2026-07-28 changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog)
- [SEP-2663: Tasks extension](https://modelcontextprotocol.io/seps/2663-tasks-extension)
- [MCP 2026-07-28 release announcement](https://blog.modelcontextprotocol.io/posts/2026-07-28/)
- [FastMCP tools](https://gofastmcp.com/v3/servers/tools.md) and [FastMCP background tasks](https://gofastmcp.com/v3/servers/tasks.md)

LangGraph, LangChain and LangSmith:

- [LangChain and LangGraph 1.0](https://www.langchain.com/blog/langchain-langgraph-1dot0)
- [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts.md)
- [LangGraph durable execution](https://docs.langchain.com/oss/python/langgraph/durable-execution)
- [LangChain built-in middleware](https://docs.langchain.com/oss/python/langchain/middleware/built-in/index.html)
- [LangChain MCP integration](https://docs.langchain.com/oss/python/langchain/mcp.md) and [langchain-mcp-adapters](https://github.com/langchain-ai/langchain-mcp-adapters)
- [LangSmith evaluation concepts](https://docs.langchain.com/langsmith/evaluation-concepts)

Regulation and standards:

- [Commission Delegated Regulation (EU) 2015/35](https://eur-lex.europa.eu/eli/reg_del/2015/35/oj)
- [Directive 2009/138/EC (Solvency II)](https://eur-lex.europa.eu/eli/dir/2009/138/oj)
- [IFRS 17 Insurance Contracts](https://www.ifrs.org/issued-standards/list-of-standards/ifrs-17-insurance-contracts/)
  (full text subject to IFRS Foundation licensing)
