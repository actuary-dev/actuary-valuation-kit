# Phase 3 guarantee log: universal life minimum crediting guarantee

Branch `claude/phase3-guarantee-c05ee7`, cut from `feature/phase3` 175d8c5; `feature/phase3`
81da28d (deferred annuity, demo tables in product folders) merged in at e8749dc.

## Plan

1. A universal life product family on the shared account ledger: flexible premiums, monthly
   charges, crediting at a declared rate with a contractual floor, death benefit options,
   a documented depletion and lapse order, in-force opening account and grace state.
2. Validation before projection, invented demo basis and book, saved 10k tables, capability
   declaration.
3. The floor on/off paired valuation on identical seeded Hull-White paths, with its standard
   error and the scenarios driving it.
4. Evidence: hand-reconciled paths, edge cases, floor dominance, an independent plain-Python
   calculator, the paired cost; docs, README, capability table and changelog.

## What was built

- `src/avk/products/universal_life/` (`UNIVERSAL_LIFE`): `UniversalLifeDecrements`,
  `FlexiblePremiumAccount` (the ledger ports, charges, grace and crediting),
  `UniversalLifeBenefits`, `UniversalLifeCashflows`, composed with the shared ledger, lives,
  net cashflow, reserves, profit, solvency and market-consistent components, and the
  endowment's `Unreinsured`. The ledger itself is unchanged (no edit to `common/ledger.py`).
- Six new tables (`coi_rates_`, `surrender_rates_`, `surrender_charges_`, `commissions_`,
  `premium_patterns_`, `expenses_universal_life`) registered with existing formats.
- `avk.runs.guarantee_cost` / `avk.api.guarantee_cost` / `avk guarantee-cost`.
- `avk/demo/universal_life.py`: tables written into the product's own demo folder with the
  savings worker's `own_tables` (the shared basis and `examples/demo/basis` are unchanged).
- Tests in `tests/universal_life/` (53): oracle agreement (deterministic floor on and off,
  Hull-White paths), hand-reconciled years, edge cases, floor dominance, paired cost,
  validation, capability cells; the product added to `test_demo_suite` and
  `test_policy_numbers`.

## Decisions made (defaults in force)

- Product code `UNIVERSAL_LIFE`; no `ul_` prefix anywhere (that prefix means UNIT_LINKED).
- Order within a month: deposit, then charges (premium load, policy fee, then COI on the net
  amount at risk after those two), then crediting on the remainder, then deaths (death
  benefit on the closing account), then surrenders from the survivors of death, then the
  depletion lapse, then maturity. No surrender or lapse in the maturity month.
- Charges the account cannot pay are a shortfall, waived (not deducted from the death
  benefit, not recovered later). A month with a shortfall is a month in grace; reaching
  `grace_period_months` (demo 2) consecutive months lapses every survivor with nothing paid.
  A month without a shortfall cures the grace. No no-lapse guarantee.
- Declared rate: `(1 + roi)^12 - 1 - crediting_spread` (annual, may be negative); credited
  rate `max(declared, floor)` with the floor on, the declared rate with it off; both bounded
  below at -99% a year so the monthly rate stays real. The account is credited at the same
  rate on both bases. After maturity the account is neither charged nor credited.
- Death benefit: level option `max(face, account)`, increasing `face + account`.
- Surrender value: account less a surrender charge by policy year and channel.
- No partial withdrawals; no reinsurance; no dynamic lapse; premiums follow the policy's
  premium pattern on every path.
- Reserve: the shared prospective gross premium reserve floored at zero; a book in force
  holds its opening reserve (as NONPAR_SAVINGS).
- Guarantee cost measure: `-MCEV_bel_BE` at step 0 per path; cost = weighted mean of the
  per-path differences; standard error `sqrt(n/(n-1) * sum(w^2 (c - m)^2))`.
- Policies issued after the valuation date carry no step-0 present value (shared
  market-consistent convention), so they are outside the cost; stated in every report.
- Contract columns (`contract_*`) are per-policy-month keys, not summed in the aggregate.
- `Annualised_premium` is the month's premium without its modal loading (the annual premium
  it represents). The endowment's formula also multiplied by the premium frequency (12 times
  the annual premium for monthly payers); fixed separately for TERM, the riders and
  NONPAR_SAVINGS. No saved table holds the column.
- Minimum credited rate accepted above -0.5 and below 0.25 (a guard against percentages).

## Decisions left for the maintainer

- **Charge timing:** start-of-month deduction before crediting, COI on the net amount at
  risk after the load and fee, unpaid charges waived rather than carried or recovered.
- **Guarantee basis:** an annual effective floor on the annualised declared rate, applied
  monthly; the floor-off counterfactual credits negative declared rates down to -99%.
- **Liability definition:** the cost reads the best-estimate market-consistent liability
  `MCEV_bel_BE` at step 0 (new business excluded); the reserve is not floored at the
  surrender value or the account.
- Whether surrenders should respond to the credited rate (dynamic lapse) before the cost is
  used for decisions; the cost today assumes no selective behaviour.

## Checks

- `uv run ruff check .`, `uv run ruff format --check .`: pass.
- `uv run mypy`: no issues in 244 source files (after both merges).
- `uv run lint-imports`: 15 contracts kept.
- `uv run python scripts/generate_reference.py --check`: current (capabilities, output
  columns and, after the operator merge, the output dictionary regenerated).
- `tests/operations/test_dictionary.py`: 4 passed; `tests/regression/test_policy_numbers.py`:
  9 passed.
- `python C:/avkwt/p3scan.py <worktree> feature/phase3`: clean (one test docstring reworded).
- `uv run pytest tests/universal_life`: 54 passed (after both merges of feature/phase3).
- Full pytest not run (as instructed); the orchestrator runs the combined suite.

## Results

- 40-policy demo, 200 risk-neutral paths: cost 59,815 (standard error 5,755) on a liability of
  1,315,221 with the floor and 1,255,406 without; every path's cost positive; correlation of
  the cost with the path's ten-year average return -0.78; legs correlated -0.81 (without the
  floor the account follows the market and its liability barely moves). Two projections of
  40 policies x 200 paths take about 9 seconds with a warm kernel cache.

- 10,000-policy demo, 200 risk-neutral paths (`avk guarantee-cost guarantee.json`, through the
  shared lock, 269 s for both projections): cost 17,079,733 (standard error 1,566,253) on a
  liability of 310,802,496 with the floor (standard error 1,445,606) and 293,722,762 without
  (142,770); legs correlated -0.83; smallest path cost 26,125; correlation with the ten-year
  average return -0.81; the ten largest contributions are 25% of the cost.
- Saved 10,000-policy tables `tests/saved/demo/10000/UNIVERSAL_LIFE/{valuation,cases}`
  (5 files, about 1.1 MB, MANIFEST entries added only; no existing saved table changed).
  `test_demo_suite -k UNIVERSAL_LIFE` passes against them (2 passed, through the lock).
- `test_policy_numbers` shortens every demo's projection to 2 years; universal life refuses a
  projection that ends before maturity, so that test keeps its demo horizon for it.

## Merges

- e8749dc: `feature/phase3` 81da28d (deferred annuity). The demo generator took the savings
  worker's layout (each savings-family product writes its own tables into its own demo
  folder via `own_tables`); universal life follows it, so the shared basis and
  `examples/demo/basis` are unchanged.
- 7008644: `feature/phase3` 5f20d2d (operator, rates part 2). Changelog kept both. Generated
  Hull-White sets are now deferred: `guarantee_cost` describes the paths a tile of 256 at a
  time (tested equal to the whole-set reading).

## Open problems

- None blocking.
