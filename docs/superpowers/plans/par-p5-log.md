# PARTICIPATING P5 implementation log

Started from `90b3802` on `par/p5-dynamic-actions` in the assigned clone.
The tested P4 merge is `2ae884a`. The intervening commits update the tracker
and product documentation. P4 recorded 956 default tests and nine slow tests
passing. P5 uses that count as its baseline because the worker instructions
reserve the single full default run for the end.

## Decisions and as-built names

- Both actions apply to `be`. The market-consistent valuation receives the
  effect through TVOG. The lapse driver is the held bonus rate below its base.
  The demo step is 0.001. Declarations use expected static decrements.
- P5 retains the terminal bonus scales and the output schema. The dynamic
  demo has no saved table.

| Plan concept | P4 implementation |
|---|---|
| Eight paths | `par_scenario_paths`, `avk scenarios participating`, IDs 1 central, 2 and 3 equity shifts, 4 crash, 5 persistent low return, 6 and 7 fixed-income shifts, 8 inflation |
| Maturity supportability | `as_claim_at_maturity`, `payout_at_maturity`, `guarantee_at_maturity`, `payout_ratio`, `cost_of_guarantee`, `cost_of_smoothing`; `supportable_rate_closed_form`, `payout_within_target`, `discounted_guarantee_cost` |
| Scenario summary | `avk.runs.par_supportability`, `PARTICIPATING_supportability.csv`, `tvog`, `tvog_discounted`, `vif_after_tvog`, `mcev_after_tvog` |
| Calibration and sensitivities | `avk.runs.par_calibration.par_calibrate` and `avk par calibrate`; `avk par sensitivities` |
| IFRS 17 | `ifrs17.py` owns `i17_fcf`, `risk_adjustment`, `csm`, `loss_component`, `variable_fee_change`; `formulas.py` owns the `coverage_units` port |
| Stress capital | `ParticipatingFactory.capital_sources()` in `factory.py`; demo stresses under `basis/PARTICIPATING/stress-source.json`; shared execution in `runs/stress_capital.py` and `runs/cases.py`; scopes `full`, `nonhedgeable`, `nonfinancial` |
| Oracle and parity | `RunOptions`, `scenario_options`, `Result.bonus`, `Result.scenarios`, `Result.mcev`, `Result.ifrs17`, `Result.risk_capital`; existing `compare_book` and diagnostics |

## P4 decrement preflight

The nine public stresses use whole-book revaluation. Both `be` and `mc` have
`stress_on = 1`, zero margins, and shared rate tables and policy fields.
Mortality level uses `mortality_mult` on both bases. Mortality catastrophe uses
`mortality_add` on both bases in months 1–12. Lapse up and down use `lapse_mult`
on both bases. The expense level, expense inflation, equity, interest up and
interest down stresses change expenses, returns or discount rates, which the
decrement chain does not read. The stress runner constructs one parameter
schedule per case. No basis-specific decrement input was found. Task 3 checks
every decrement bitwise on the two paths and nine cases.

## Task 1 — P4 fingerprint

Capture all existing grids on the seeded 20-policy demo and seven clock
policies, using the generated library paths and the actual StressCapital cases.
Hash each column as little-endian float64 in path, policy, month order.
The P4 fingerprint has 627 columns per economy, 7,524 hashes in all.
The fingerprint test passed on the unchanged engine (1 test in 3.72 s).
Next: require the variant controls and lapse response parameters.

## Task 2 — Required inputs and validation

Red: 23 new catalogue and input tests failed against P4. Green: 73 tests
passed, including the off-state fingerprint. The variant validation checks
both the declared rate and the derived rate for mode 1. Required fields and
demo values follow the plan. Next: static sources and cross-basis rewiring.

## Task 3 — Static sources

- Red: the static shadow was missing and the BE unit price still depended on
  BE exits (2 failures). All 12 economy grids confirmed static BE and MC
  decrements bitwise. Green: the source tests, the P4 fingerprint, P2b, P3
  TVOG and P4 monthly comparisons passed in the first run (12 passes). The
  P2a harness still addressed several formerly shared columns by their old
  labels. It now compares each basis instance to the same static reference.
  The P2a parity and surrender rerun passed (10 passes).
- The compiler emits 712 projection columns at this stage. The first parity
  run including compilation and projection took 108.93 s. Isolated cold
  compile timing will be measured with the final composition.
- The shadow includes a static terminal amount so static maturity benefits
  retain the existing multiplication and addition order. The asset-share
  opening-lives source selects the previous population directly so its
  basis override sits outside the recursive state.
- The existing reserve comparator is now explicitly on `reserving`, keeping
  the reserve shared and static. Certainty-equivalent held capital multiplies
  the same per-policy capital by static MC lives. BE profit continues to use
  actual BE lives. These two cross-basis reads were implicit in P4.
- The fingerprint compares a formerly shared column to all three instances
  when the compiler splits it. The P4 source hashes remain the same.
- Next: anniversary declarations and the reference asset share.

## Task 4 — Bonus rule

- Red: seven tests reached missing declaration or reference-share columns.
  Green: nine action tests passed. The off-state fingerprint also passed
  after the rule was introduced. The hand cases covered cuts, rises,
  quantisation, floor, cap, and an exactly inert declaration. The two-month
  asset-share case needed identical test parameters on all bases because
  basis-independent columns read their parameter from the first context.
- The compiler schedules the BE award rate and asset share in the same
  forward pass. Basis overrides select the update expressions for the held
  rate and reference asset share. The carried columns themselves have one
  owner because the compiler reserves `@on` for non-state formulas.
- Next: apply the lagged bonus cut to discontinuance and paid-up surrender.

## Task 5 — Dynamic lapses

- Red: five tests found no lapse multiplier. Green: 19 tests passed across
  both actions, the static-source checks and the P4 fingerprint. The compiler
  puts the coupled BE declaration, lives and asset share in a single forward
  pass, with expected guarantee values scheduled first.
- Cut, cap and rise floor matched the hand values. The lapse stress compounds
  before the annual paid-up surrender cap. The driver increased on weaker
  equity, crash and persistent low return paths, with central unchanged.
- Next: independent staged oracle and monthly parity.

## Task 6 — Oracle and parity

- Red: seven tests reached the missing oracle action contract. Green: 12
  self-check tests passed, including exact equality of existing monthly
  values under neutral replay and all six hand declarations. Both public
  parity configurations passed in 45.34 s, so they remain in the default suite.
- The oracle stages full-term static unit prices, replays the observed prefix
  before each declaration, then projects all months with the resulting
  schedules. Its reference asset share compounds the same movements using a
  single after-tax factor. No kernel formula is called. The static oracle
  stages remain the reference for the reserving and MC reads.
- Eight policies, five economies, two switch settings. Comparisons used the
  P2a, P2b, P3 and P4 harness and classes. There were no tolerance breaches.

| Group | Largest absolute difference | Column |
|---|---:|---|
| Monthly engine | 16,384 | `as_after_transfer@reserving`, maturity-month spread intermediate, relative error 4.95e-15 |
| Action experience | 1.53e-14 | `bonus_experience@be`, including central-path roundoff |
| Valuation | 3.36e-8 | `res_raw_pp`, `reserve_pp`, `res_floor_sv` |
| IFRS 17 | 2.10e-9 | `i17_fcf_direct` |
| Opening supportability | 2.89e-15 | `payout_ratio@mc` |

- Next: Valuation, supportability, calibration, sensitivities and StressCapital.

## Task 7 — Valuation and capital interactions

- Red: trial-run calibration differed with actions enabled, and a sensitivity
  trial outside the declaration band aborted the grid. Green: all five P5
  interaction tests passed. Calibration now sets both switches to 0 on the
  trial model point. Sensitivities keep the selected action settings and mark
  out-of-band bonus trials `rate_out_of_range`. The investment-return cases
  move both the expected net reference return and the deterministic path.
- The initial demo rule lowered TVOG but raised the crash guarantee cost
  from INR 6.574m to INR 7.404m. The crash includes a recovery, after which
  some policies declare higher bonuses. A sweep of the invented controls
  kept sensitivity at 0.5 and the 0.001 step, changed the cut and rise limits
  to 0.002 and 0.001, and set the cap to 0.0385 against the 0.0375 base rate.
  The rule can restore cuts or raise the rate by up to 10 bp above the base.
  Crash, weaker equity, low return and weaker bonds then all had lower
  guarantee cost with the bonus rule. Favourable paths still permit increases.
  The hand cases retain the plan's broader bounds as explicit case inputs.

| Seed 209, 200 policies, INR | Both off | Bonus only | Both on |
|---|---:|---:|---:|
| Central guarantee cost | 6,649,447.14 | 6,649,447.14 | 6,649,447.14 |
| Crash guarantee cost | 6,573,565.82 | 6,443,880.94 | 6,508,459.30 |
| TVOG | 9,278,045.65 | 241,539.77 | 347,151.39 |
| Discounted TVOG | 2,365,641.75 | 133,246.93 | 164,824.97 |
| Equity-stressed liability | 372,724,370.58 | 335,149,990.27 | 337,336,075.36 |

- P10 was 179 and P11 flagged policies in all three runs. The equity stress
  reduced liabilities where declarations changed. The positive equity
  charges summed to INR 198.57 in each run. The other modules were unchanged:
  mortality INR 604,201.00, discontinuance INR 3,642,374.96, expense INR
  279,163.06, interest INR 29,360,004.18. The three scopes nested by policy.
- IFRS 17 cashflow, risk adjustment, coverage, CSM and loss identities passed
  on the crash path. Coverage uses the dynamic best-estimate benefits.
- Next: JIT, performance, generated demo and final checks.

## Task 8 — Batch, thread and JIT checks

- All 758 crash-path columns matched bitwise with both actions enabled at
  batch sizes 1, 7 and 40 and thread counts 1 and 4.
- `NUMBA_DISABLE_JIT=1` passed all 15 bonus-rule and lapse tests in 83.36 s,
  including the central-path fingerprint comparison.
- The full kernel compiled in 29.30 s from an isolated cache. On 1,000
  seeded policies and the eight-path demo, the warmed Valuation command took
  2.143 s with both switches off and 1.913 s with both on, at four threads.
  These are single measurements with output writing included.
- Next: exercise the generated static and dynamic configurations, refresh
  the reference and run the repository checks.

## Task 9 — Demo and repository checks

- Red: the generated-demo test could not find the two scenario run files.
  Green: the generated static and dynamic configurations share the same
  policies and the same marked eight-path library. The dynamic configuration
  changes only the bonus-rate input and switches both actions on. It writes
  the same supportability schema. The focused rerun of the generated demo,
  public P5 parity and off fingerprint passed (4 tests in 49.11 s).
- The P4 oracle loaded from the merge tree and the current oracle produced
  exactly equal default results on the 27 invented policies. This comparison
  includes the full monthly dictionaries and headline outputs.
- The reference generator ran and `--check` passed. The schema files have no
  diff. All 195 tracked files under `tests/saved`, including the manifest
  and every payload, match the detached P4 checkout by SHA-256.
- On the tuned demo basis the largest public engine difference remains
  16,384 in the maturity spread rung (4.95e-15 relative). The reference
  asset share differs by at most 2.89e-8, valuation by 3.36e-8 and IFRS 17
  by 1.63e-9. Held rates and lapse multipliers match exactly. The experience
  comparison uses the value class for a scaled asset-share residual. The
  hand cases also check its relative precision away from zero.
- The positive-return inflation path is reported alongside the four
  adverse investment paths. Its bonus-only guarantee cost moves from
  INR 5.677m to INR 5.802m as the rule credits some of the higher return.

| Check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | 109 packages resolved, 92 checked |
| `uv run ruff check .` | Passed |
| `uv run ruff format --check .` | 404 files already formatted |
| `uv run mypy` | Passed, 183 source files |
| `uv run lint-imports` | 14 contracts kept, 0 broken |
| `uv run python scripts/generate_reference.py --check` | Reference pages current |
| `uv run python scripts/check_clean_install.py` | Wheel installed in an isolated runtime environment and the eight-policy TERM check and Valuation passed |
| `uv build --out-dir .tmp/p5-dist` | Wheel and source distribution built. Each archive has 220 entries with no private, cache or scratch paths |
| `git diff --check` | Passed |
| `uv run pytest` | 1,012 passed, 2 stale expectations failed, 11 deselected in 36m 41s |
| Focused retry of the two expectations and both parity harnesses | 8 passed in 69.11 s |
| `uv run pytest -m slow` | 9 passed, 1,016 deselected in 20m 43s with `NUMBA_NUM_THREADS=4` to bound worker memory |

The single full default run found two stale expectations while progressing
through the participating tests. The diagnostics catalogue still listed 11
formerly shared columns without a basis, and the demo file inventory did
not include the scenario library and the two new run configurations. The
map now names each of the three basis instances (all 758 columns mapped or
explained) and the inventory expects the new files. These fixes affect tests
only. The focused rerun covers the two failures and both affected parity
harnesses. This keeps the default suite to one execution.

The private check uses a detached checkout of the P4 merge (`2ae884a`)
inside `.tmp`. The source checkout is prepared. The private book comparison
will run after the default and slow suites.

## Final private reconciliation

- The 19-policy book was copied to `_private/p5/`. The detached P4 CLI used
  the copied inputs with their original fields. The P5 CLI used the same
  inputs with the new controls and both switches 0. The aggregate CSV
  (1,124,453 bytes) and seriatim CSV (9,359 bytes) matched byte for byte.
- With both switches 1, use the cached workbook central and crash paths,
  reading months by their numeric labels. The first extract attempt hit a
  header row in the recalculated file. Month 0 starts on the following row.
- Both paths passed against the independent oracle through one month after
  maturity. The central path held base rates and unit lapse multipliers for
  all 19 policies. The crash changed held rates and lapse multipliers on 17
  policies. The IFRS 17 check used both the capital ratio comparison and
  an absolute comparison using the oracle's own month-one exposure to price
  the workbook-basis capital ratio.

| Column group | Central maximum absolute difference | Crash maximum absolute difference |
|---|---:|---:|
| Held and declared rates, lapse multiplier | 0 | 0 |
| Rates and population exits from the decrement chain | 0 | 0 |
| Investment experience | 2.08e-15 | 2.15e-15 |
| Reference asset share | 5.59e-9 | 4.66e-9 |
| Claim-point and closing asset shares | 1.03e-8 | 1.03e-8 |
| Maturity-month survivor-spread intermediate, `as_after_surrender@mc` | 65,536 | 65,536 |
| Valuation, including cashflows, reserves and MCEV | 1.03e-8 | 1.03e-8 |
| IFRS 17, including absolute risk adjustment | 1.87e-9 | 3.26e-9 |
| Opening supportability | 2.34e-15 | 4.66e-10 |

The largest maturity spread difference is 2.55e-14 relative. It occurs in
an intermediate cost allocation when the survivor fraction is near zero.
It does not carry into the closing asset share. All comparisons met the
existing tolerances.

### Required fields for the shared private basis

| Table | Field | Value added to the local off-state copy |
|---|---|---:|
| `par_bonus_rates`, each variant | `dynamic_bonus` | 0 |
| | `dynamic_lapses` | 0 |
| | `rule_sensitivity` | 0.5 |
| | `rule_max_cut` | 0.01 |
| | `rule_max_rise` | 0.005 |
| | `rule_rate_floor` | 0 |
| | `rule_rate_cap` | 0.06 |
| | `rule_rate_step` | 0.001 |
| `product_parameters`, PARTICIPATING | `dyn_lapse_cut_slope` | 20 |
| | `dyn_lapse_rise_slope` | 5 |
| | `dyn_lapse_mult_floor` | 0.8 |
| | `dyn_lapse_mult_cap` | 2 |

The private copy uses the original plan bounds. The tuned bounds apply to
the invented public demo. The shared private basis remains with the
orchestrator. All implementation files, the generator, its fingerprint
and this log are uncommitted on `par/p5-dynamic-actions`.

## Orchestrator review

- Rounding to the step could carry a change past its limit when a limit was
  not a whole number of steps (a 15 bp rise limit with a 10 bp step allowed
  a 20 bp rise). Validation now requires `rule_max_cut` and `rule_max_rise`
  to be whole multiples of `rule_rate_step` when the rule is enabled. Two
  validation cases cover it, and the product page states the requirement.
- Linux CI matched every test except the two that compared stored Windows
  hashes. The Linux math library rounds some transcendental functions, such
  as the annual mortality conversion, differently in the last bit. The
  off-state fingerprint test now runs on Windows only, where the hashes were
  recorded and CI still enforces them. The central-path inertness test
  compares two projections from the same run, so it holds on every platform.
