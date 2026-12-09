# Phase 3: rate scenarios and weighted statistics (part 1)

Branch `claude/p3-03-rates-c2b6e1`. Part 1 delivers a seeded interest-rate
scenario generator and corrected weighted loss statistics. Part 2 (large tiled
stochastic runs and their measured report) follows once the bounded-memory
executor lands.

## Plan

1. Review the ESG registry, the supplied Parquet route and both statistics
   modules.
2. Correct the weighted statistics and cover the worked loss examples and edge
   cases.
3. Add a one-factor Hull-White generator to the registry, mapped to the six rate
   variables, with exact monthly sampling and seeds keyed to path number.
4. Label exported scenario files with their measure and check the label on
   re-read.
5. Document the model, basis and a small reproducible run in `docs/scenarios.md`.

All five are done.

## What changed

- `src/avk/esg/short_rate.py`: `HullWhiteRatesESG` and its settings, the exact
  monthly transition (`MonthlyScheme`), the convexity term and the integral
  variance used by the bias test.
- `src/avk/esg/registry.py`: registers the generator by name.
- `src/avk/esg/deterministic.py`: `placement_index`, the curve month each
  projection month holds, so generated rates use the product's own timing rule.
- `src/avk/esg/library.py`: `write_parquet` records `avk.measure` metadata.
- `src/avk/esg/supplied.py`: `validate_measure` and one call that checks the
  label. No other ingest change, to stay clear of the bounded-memory rewrite.
- `src/avk/outputs/scenario_statistics.py`: input validation, quantile
  tolerance, order-independent ties.
- Tests: `tests/esg/test_short_rate.py`, `tests/esg/test_rate_scenario_files.py`
  and additions to `tests/runs/test_scenario_statistics.py`.
- Docs: `docs/scenarios.md` (model, basis, mapping, reproducible run,
  statistics conventions), one phrase in `docs/unit-linked-stochastic.md`, and
  the changelog.

## Defects found in the existing statistics

Before this change, `summarize`:

- returned 3 instead of 2 for `P_0.8` with weights `[0.7, 0.1, 0.2]`, because
  0.7 + 0.1 rounds below 0.8 in binary;
- silently dropped negative and NaN weights and renormalised the rest;
- silently renormalised weights summing to 2;
- returned a mean of 0 for empty input, and raised `IndexError` with a
  percentile;
- accepted percentile levels outside [0, 1] (1.5 returned the minimum);
- gave tail averages that could differ in the last bit when tied values with
  different weights arrived in another order.

The worked examples already passed. `src/avk/runs/scenario_statistics.py`
(`tvog`, `ul_tvog`) had no defect; it inherits the new validation through
`summarize`. No saved table depends on these statistics, and the mean
arithmetic is unchanged.

## Decisions made (defaults chosen)

- **Discretisation.** Exact joint sampling of the factor at month ends and its
  monthly integral, with a continuously compounded bank account. The monthly
  grid adds no bias; a test propagates the scheme's covariance and compares it
  with the continuous-time variance to 1e-12.
- **Curve fit and interpolation.** Annual effective rates per curve year are a
  piecewise-constant forward curve, `f = log(1 + R)`. This equals the
  deterministic generator's monthly rates, so zero volatility reproduces them
  bit for bit.
- **Spreads.** Each driven variable is `(1 + d) * exp(Y) - 1` on its own curve:
  one factor, constant deterministic spreads over the reference curve.
- **Default driven set.** `roi`, `vroi`, `reference_forward`, `ifrs_current`.
  `ifrs_locked_in` and `ifrs_reference_forward` stay deterministic and cannot be
  driven (locked at recognition; the second is indexed by policy month).
  Driven rates must appear at least one month after the month they cover, which
  rules out `fiscal_lead` and unshifted timing.
- **Reference.** Defaults to `reference_forward` and must use one-month lag
  timing, which matches the MCEV discount recursion.
- **Real-world mode.** Same model with drift `-lambda * sigma` on the factor;
  `lambda = 0` reproduces the risk-neutral paths exactly. It requires an
  explicit `Market_Price_Of_Risk`, and the paths are labelled `real_world`.
  `tvog` already refuses non-risk-neutral sets.
- **Seeds.** Path `k` uses `SeedSequence(Seed, spawn_key=(k,))`. The Parquet
  `Seed` column holds the run seed; with the scenario number it identifies the
  stream. `First_Scenario` generates any tile of path numbers.
- **Measure label.** `avk.measure` Parquet metadata, written for every export.
  A `risk_neutral` or `real_world` label must match the receiving `Measure`.
  `deterministic` or unlabelled files read under any measure, which keeps the
  documented deterministic-file workflow.
- **Weight format.** The existing rules already match the intended ones
  (finite, nonnegative, constant within a path, sum to one within 1e-12). No
  rule changed, so the format is not versioned. The measure label is optional
  metadata that older readers ignore. A file without `Weight` and the same file
  with an explicit equal `Weight` give identical sets (tested).
- **Quantile convention.** Inverse CDF, smallest value with cumulative weight
  at least the level, with an absolute tolerance of 1e-12 (the same as the
  weight total). `P_0` is the minimum and `P_1` the maximum.
- **Tail convention.** `CTE_a` averages the `1 - a` mass in the chosen tail,
  with fractional mass at the boundary (expected shortfall for the upper tail).
- **Errors.** `summarize` raises `ValueError`, matching `tvog`.
- **Numerical reproducibility.** The recurrence uses elementwise IEEE operations
  across a chunk of paths, and `expm1` runs one contiguous path at a time, so a
  path's values do not depend on which other paths are generated.

## Decisions left for the maintainer

1. Measure policy: whether real-world paths should be blocked from any
   discounted output (today they are labelled, and `tvog` refuses them, but a
   Valuation run discounts them pathwise like any other set).
2. Curve mapping: driving `vroi` and `ifrs_current` with the factor (current
   default) or holding them at their deterministic bases; one shared factor
   versus separate spreads or factors per curve.
3. Quantile and tail convention: the inverse-CDF quantile with a 1e-12
   tolerance and the upper/lower CTE as implemented.
4. Whether `HullWhiteRatesESG` (and a generator plug-in interface) is stable
   enough to expose in `avk.api`. Nothing new was added to the public API.
5. `ScenarioSet` accepts weight totals within `numpy.isclose` (about 1e-5),
   while files and statistics use 1e-12. A set built directly through the API
   with a looser total now fails at the summary step rather than earlier.
   Tightening `ScenarioSet` itself is a model-layer change left for review.

## Checks run

- `uv run ruff check .`: pass.
- `uv run ruff format --check .`: pass.
- `uv run mypy`: pass (188 files).
- `uv run lint-imports`: 15 contracts kept.
- `uv run python scripts/generate_reference.py --check`: current.
- Targeted: `tests/esg`, scenario statistics, summary and TVOG tests (runs,
  UNIT_LINKED, PARTICIPATING) and the participating scenario library: 173
  passed.
- Docs run: the TERM example in `docs/scenarios.md` was run end to end and its
  snippet executed verbatim; the reported numbers come from that run.
- Full `pytest` through the heavy lock, after merging the integration branch:
  1175 passed, 11 deselected (the slow marker) in 24 min 48 s.
- `uv run python scripts/check_clean_install.py`: pass. `uv build`: sdist and
  wheel built.
- `pytest -m slow` was not run: the change adds a generator and statistics
  checks but does not touch projection or the source layout of existing
  modules.

## Open problems

- Large path counts hold every path in memory (the existing `ScenarioSet`
  design). Tiled generation with `First_Scenario` is ready for part 2, which
  also covers exact ranks for very large tiled sets.

# Part 2: generated paths by tile, and a reproducible stochastic report

Merged `feature/phase3` (bounded-memory route, run-file versions, jobs, shared
measurement, two products) at 175d8c5.

## What changed

- `src/avk/esg/base.py`: `EconomicScenarioGenerator.generate_paths(curves,
  horizon, start, stop)` returns the variables of a range of path positions;
  the default generates the whole set and slices it, so every other generator
  keeps working. `generate_deferred` is the set a run reads; the default is
  `generate`. `DeferredScenarios` (a `ScenarioSet`) holds ids, weights, seeds,
  measure and provenance; `tile(start, stop)` generates one range, and
  `variables` generates and keeps the whole set on first read, so any reader
  that needs every path still gets correct values.
- `src/avk/esg/short_rate.py`: `generate_paths` generates only the requested
  path numbers; `generate_deferred` generates every path once in ranges of
  1,024 to validate it (inputs are validated before projection), keeps none and
  returns a `DeferredScenarios`.
- `src/avk/runs/check.py`: the run gate asks for `generate_deferred`.
- `src/avk/runs/valuation.py` (the generator hook only): with a deferred set,
  the initial lowering uses path 0, the path count comes from the ids, and each
  tile is generated at the top of the tile loop and lowered on its own (both the
  in-memory and the streamed Parquet book). The executor is unchanged.
- `src/avk/runs/resources.py`: `ValuationShape.generated` counts the scenario
  arrays per tile instead of for every path.
- `tests/runs/test_generated_tiles.py`: tiles of 1, 2 and 3 paths (uneven) over
  5 paths give the one-tile bytes for the aggregate, seriatim, per-policy-month
  and summary files, on an in-memory and a streamed book, with the whole-set
  `variables` replaced by a failing property (so no step materialises every
  path) and the generated ranges recorded; an over-volatile set fails before
  projecting; a deferred set's tiles match its full variables.
- `docs/scenarios.md`: a seeded 5,000-policy x 1,000-path aggregate-only run
  with the mean, median, 99.5% value at risk and expected shortfall of
  `MCEV_bel_BE` at step 0, and its exact commands; the changelog.

## Decisions made (defaults chosen)

- Only `HullWhiteRatesESG` defers. Multi-asset and supplied sets keep the
  existing route unchanged (supplied files were already read by range).
- Validation stays before projection at the cost of generating every path
  twice (about 3 s for 10,000 x 1,200 months on this laptop).
- A tile's carrier set has equal weights within the tile; statistics always use
  the full set's weights.
- `DeferredScenarios` subclasses `ScenarioSet` so existing readers keep the
  same type; `dataclasses.replace` does not apply to it (documented).
- Report loss measure: best-estimate liability (`MCEV_bel_BE`, step 0),
  upper tail, 99.5%.

## Report run (on this laptop)

`avk run` of the documented run file: 1,000 paths in 3 tiles of up to 418
paths (Memory_Budget_MiB 1,024), 3 min 22 s through the heavy lock. Mean
20,685,291; median 20,688,657; VaR 99.5% 22,083,777 (995th smallest); ES
99.5% 22,327,092 (mean of the five largest). Deterministic BEL 20,705,190,
1.1 standard errors from the mean (standard error 18,023). The summary row was
recomputed from the aggregate file with `summarize` and agrees.

## Decisions left for the maintainer (part 2)

1. Whether other generators (multi-asset) should also generate by tile; their
   paths are independent too, but their seeds are spawned in sequence.
2. Whether `generate_paths` / `generate_deferred` become part of a public
   generator plug-in interface.
3. Whether to drop the up-front validation pass (halves generation time, but
   a bad path would then fail during projection).
4. The loss measure and levels used in the documented report.

## Checks (part 2)

- `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy`
  (223 files), `uv run lint-imports` (15 kept),
  `uv run python scripts/generate_reference.py --check`: pass.
- Targeted: `tests/esg`, `tests/runs/test_generated_tiles.py`,
  `tests/runs/test_path_tiles.py`, scenario statistics, summary and TVOG tests,
  `tests/unit_linked/test_ul_tvog.py`, `tests/regression/test_parity.py`:
  204 passed.
- Full `pytest` not run, as instructed.
