# UNIT_LINKED integration log

## Task 1. Residual additions

- Preparation calls the same as-sold roll as P3 and supplies the 4% gross
  schedule as an explicit per-policy input. The contract base excludes top-ups,
  strategies, and the highest-NAV maturity benefit. The credited amount is fixed
  across bases and paths per active life, with basis-specific expected exposure.
- The general fund pays the credit at the end of month 12n from year 6. Slots
  receive it by premium allocation weights after FMC and before exits. The
  credit enters the unit roll-forward and the highest-NAV units at maturity.
- Files: the UNIT_LINKED preparation, compliance, general-fund, profit and
  fund-slot modules, the fund-slot generator, the model schedule binding and
  lowering, and the UNIT_LINKED reconciliation, oracle and projection tests.
- With `NUMBA_DISABLE_JIT=1`, `uv run --no-sync pytest
  tests/unit_linked/test_projection_residual_additions.py -q --tb=short`
  initially failed on six missing anniversary credits, then passed 3 tests.
  The compiled regression run also includes a two-slot allocation case.
- `uv run --no-sync pytest tests/unit_linked/test_general_fund.py
  tests/unit_linked/test_unit_segment.py tests/unit_linked/test_projection_residual_additions.py
  -q --tb=short` with JIT disabled passed 24 tests, with 1 slow test deselected.
- Next: confirm the compiled reconciliation and capture the 10k result. Run
  the capital-factor tests against both guarantee triggers.

## Task 2. Guaranteed capital factors

- Files: `capital.py`, the fund-slot generator and generated `fund_slots.py`,
  and `tests/unit_linked/test_profit.py`.
- `uv run --no-sync pytest tests/unit_linked/test_profit.py
  tests/unit_linked/test_highest_nav.py -q --tb=short` with
  `NUMBA_DISABLE_JIT=1`: 20 passed. The type-1 holding case failed before the
  change. The test uses distinct sum-at-risk factors to verify both choices.
- The capital class applies when a held slot has a contractual guarantee,
  including months before its window starts. A type-1 fund with its window off
  and a type-2 fund keep the ordinary factors.
- Next: compare the three step-0 MCEV values with the certainty equivalent.

## Task 3. UNIT_LINKED TVOG

- Files: `src/avk/api.py`, `src/avk/runs/scenario_statistics.py`,
  `tests/unit_linked/test_ul_tvog.py` and `docs/unit-linked-stochastic.md`.
- With `NUMBA_DISABLE_JIT=1`, `uv run --no-sync pytest tests/runs/test_tvog.py
  tests/unit_linked/test_ul_tvog.py -q --tb=short` passed 10 tests. The three-path
  test uses unequal weights, matches a zero-shock path to the deterministic
  run and reverses the aggregate rows before calling the helper.
- `avk.api.ul_tvog` aligns step-0 MCEV rows to the supplied risk-neutral
  scenario IDs and uses the same signed mean-minus-reference calculation as
  `tvog`. The tutorial aligns reference asset returns with the risk-free
  forwards so the reserving liability used in MC profit is on the matching path.
- Next: verify the illustration rejection and execute the tutorial.

## Task 4. Illustration scope

- Files: `src/avk/runs/ul_compliance.py`, `docs/products/unit-linked-compliance.md`,
  and `tests/unit_linked/test_illustration{,_output}.py`.
- The three unsupported-policy cases each failed before the guard. With
  `NUMBA_DISABLE_JIT=1`, `uv run --no-sync pytest
  tests/unit_linked/test_illustration_output.py tests/unit_linked/test_illustration.py
  tests/unit_linked/test_oracle.py tests/unit_linked/test_projection_residual_additions.py
  -q --tb=short` passed 32 tests.
- Reject policies with top-ups enabled, a nonzero strategy or an enabled
  type-1 holding. The one-life illustration would require separate rolls for
  tagged top-up balances, strategy transfers and path-dependent maturity
  benefits. A rejection avoids showing a partial benefit. The existing
  reconciliation now rebases the prepared RIY schedule when restarting at
  issue and compares the residual column as well as the resulting fund.
- Next: verify the updated status, changelog and tutorial, and finish the
  repository checks.

## Task 5. Documentation and repository verification

- Files: `docs/products/unit-linked.md`, `docs/products/unit-linked-compliance.md`,
  `docs/unit-linked-stochastic.md`, and `CHANGELOG.md`. The product status now
  includes P3, P4b part 1, and P6a.
- `uv run --no-sync pytest tests/regression/test_documentation.py -q`: 2 passed.
- `uv run --no-sync ruff check .` and `uv run --no-sync ruff format --check .`
  passed. `uv run --no-sync mypy` checked 147 source files.
- `uv run --no-sync lint-imports`: 14 contracts kept, 0 broken.
  `uv run --no-sync python scripts/generate_reference.py --check` and
  `uv run --no-sync python scripts/generate_ul_fund_slots.py --check` passed.
- `uv run --no-sync python scripts/check_clean_install.py` passed, including
  the eight-policy TERM valuation from an isolated wheel. `uv build --out-dir
  .tmp/ul-integration-dist` built the sdist and wheel.
- Next: finish the compiled capture, tutorial, default suite and slow suite.

### Cold compilation

An attempt at `NUMBA_OPT=1` failed with a `MemoryError` inside Numba's
live-variable analysis on the largest UNIT_LINKED pass. The standard compile
was also paging heavily. The CPU emitter now divides any pass part with more
than 160 columns into ordered functions called within the same month and
scenario. Between functions, a column is read from the scratch array where it
was already written. The five original products emitted identical kernel
identities across the change. The final capture and suites use standard
Numba optimization.

The first slow-suite attempt also hit a memory allocation failure in the
100,000-policy TERM capital case while the large compile was active. The
slow suite was restarted for the final emitter.

### Compiled integration checks

- `uv run --no-sync pytest tests/unit_linked/test_projection_residual_additions.py
  tests/unit_linked/test_general_fund.py tests/unit_linked/test_unit_segment.py
  tests/unit_linked/test_spec_checks.py tests/unit_linked/test_oracle.py
  -q --tb=short` passed 61 tests, with 1 slow test deselected.
- All four Python blocks from the stochastic tutorial ran using
  `uv run --no-sync python .tmp/ul-integration-tutorial.py`. The demo produced
  TVOG of -385,373.54 for PVFP, +460,250.83 for BEL and -394,573.70 for VIF.
  Dynamic lapse produced different month-12 active surrenders on the eight paths.
- The warm 10,000-policy saved-result regression took 27.55 seconds, of which
  10.68 seconds were projection. The machine clock advanced more than six hours
  during the cold capture, so its wall time is unsuitable for a compile comparison.

### Preparation dependency fix

The first full default run passed 626 tests and failed six preparation tests.
The RIY-only case builder was reading a mortality charge table absent from the
preparation fixture. It now builds that case without reading the table.
`test_preparation.py` verifies the fixed-width schedule and equality across
physical batches. A compiled rerun of the preparation, residual additions and
illustration tests passed 46 tests. The repeat 10,000-policy capture reproduced
the aggregate Parquet SHA-256
`7cc602d66dc93d2fbf20b356b39989cfb7534170c069a7a55e72cb302e5cbf19`.

### Full suite results

- The final default run, `uv run --no-sync pytest --tb=short`, passed
  632 tests with 11 deselected in 28 minutes 47 seconds.
- `uv run --no-sync pytest -m slow` passed 9 tests with 634 deselected.
  This covered the 100,000-policy saved-result regressions, batch and thread
  invariance, JIT parity and the 10,000-policy UNIT_LINKED unit roll-forward.
- After the preparation fix, `uv run --no-sync pytest -m slow tests/unit_linked
  -q --tb=short` passed all 3 UNIT_LINKED slow tests. The final lint, format,
  typing, import, generator, build and isolated-install checks passed.
- Maintainer review point. Confirm the fixed 4% as-sold reference for valuation,
  including for contracts with top-ups or strategies.

## 10,000-policy saved valuation

Captured with `uv run --no-sync python -m avk.testing.demo tests/saved/demo
.tmp/ul-integration-compiled --counts 10000 --products UNIT_LINKED`.
Compared all files under `tests/saved` with the original Git blob hashes.
Only the UNIT_LINKED aggregate Parquet file changed. The manifest and the other
170 saved tables are byte-identical. The table below lists every column that
moved at any step, including the zero deltas for columns that first moved
after step 0. Amounts are in the demo currency where applicable.

Saved files: 172 checked, 1 changed.
113 columns changed in at least one month.
22 columns changed at step 0.

| Column | Previous step 0 | New step 0 | Step-0 delta |
|---|---:|---:|---:|
| `cashflows_benefits_non_unit_active_death_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_non_unit_additions_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_non_unit_paid_up_death_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_non_unit_return_of_charges_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_non_unit_total_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_active_death_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_active_discontinuance_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_active_maturity_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_paid_up_death_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_paid_up_expiry_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_paid_up_maturity_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_paid_up_surrender_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_total_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_withdrawals_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_end_of_month_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_fmc_active_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_fmc_paid_up_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_guarantee_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_mortality_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_start_of_month_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_total_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_fund_expenses_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_funds_active_reserving` | 19474962269.911896 | 19474962269.911896 | 0.0 |
| `cashflows_funds_paid_up_reserving` | 1172334826.011893 | 1172334826.011893 | 0.0 |
| `cashflows_gf_reserve_dcf_reserving` | -1585767258.6683617 | -1581215461.5806856 | 4551797.087676048 |
| `cashflows_gf_reserve_floor_reserving` | 702666.8565473582 | 702666.8565473582 | 0.0 |
| `cashflows_gf_reserve_held_reserving` | 24157493.50931907 | 24697695.877941478 | 540202.3686224073 |
| `cashflows_gf_reserve_pp_reserving` | 2415.749350931907 | 2469.769587794148 | 54.020236862240836 |
| `cashflows_interest_on_cashflows_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_net_cashflows_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_non_unit_reserve_pp_reserving` | 3818.1303470996095 | 3872.150583961851 | 54.020236862241745 |
| `cashflows_non_unit_reserve_reserving` | 38181303.4709961 | 38721505.83961851 | 540202.3686224148 |
| `cashflows_residual_additions_reserving` | 0.0 | 0.0 | 0.0 |
| `cashflows_revival_provision_reserving` | 14023809.96167701 | 14023809.96167701 | 0.0 |
| `cashflows_sum_at_risk_reserving` | 9297153997.779581 | 9297153997.779581 | 0.0 |
| `cashflows_total_reserve_pp_reserving` | 2080050.148447269 | 2080104.1686841305 | 54.02023686142638 |
| `cashflows_total_reserve_reserving` | 20800501484.47269 | 20801041686.841305 | 540202.3686141968 |
| `cashflows_unit_reserve_reserving` | 20762320181.00169 | 20762320181.00169 | 0.0 |
| `cashflows_be_net_cf_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_be_reserves_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_non_unit_active_death_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_non_unit_additions_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_non_unit_paid_up_death_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_non_unit_return_of_charges_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_non_unit_total_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_active_death_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_active_discontinuance_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_active_maturity_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_paid_up_death_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_paid_up_expiry_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_paid_up_maturity_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_paid_up_surrender_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_total_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_benefits_unit_withdrawals_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_end_of_month_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_fmc_active_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_fmc_paid_up_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_guarantee_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_mortality_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_start_of_month_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_charges_total_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_cost_of_capital_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_fund_expenses_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_funds_active_BE` | 19474962269.911896 | 19474962269.911896 | 0.0 |
| `cashflows_funds_paid_up_BE` | 1172334826.011893 | 1172334826.011893 | 0.0 |
| `cashflows_gf_reserve_dcf_BE` | -1723847344.86364 | -1719189948.9046128 | 4657395.95902729 |
| `cashflows_gf_reserve_floor_BE` | 702632.7110070603 | 702632.7110070603 | 0.0 |
| `cashflows_gf_reserve_held_BE` | 23010296.57514082 | 23524726.683177978 | 514430.10803715885 |
| `cashflows_gf_reserve_pp_BE` | 2301.029657514082 | 2352.472668317798 | 51.44301080371588 |
| `cashflows_increase_in_reserves_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_increase_in_solvency_capital_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_interest_on_cashflows_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_interest_on_reserves_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_interest_on_solvency_capital_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_net_cashflows_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_net_profit_after_sm_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_net_profit_before_sm_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_non_unit_reserve_BE` | 37034106.536817856 | 37548536.644855015 | 514430.10803715885 |
| `cashflows_non_unit_reserve_pp_BE` | 3703.410653681786 | 3754.8536644855017 | 51.44301080371588 |
| `cashflows_non_unit_segment_profit_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_part1_sm_BE` | 309482892.0733396 | 309489374.501763 | 6482.428423404694 |
| `cashflows_part2_sm_BE` | 27858732.690662585 | 27858732.690662585 | 0.0 |
| `cashflows_profit_before_tax_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_profit_transfer_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_required_solvency_capital_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_residual_additions_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_revival_provision_BE` | 14023809.96167701 | 14023809.96167701 | 0.0 |
| `cashflows_sum_at_risk_BE` | 9297153997.779581 | 9297153997.779581 | 0.0 |
| `cashflows_tax_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_total_profit_BE` | 0.0 | 0.0 | 0.0 |
| `cashflows_total_reserve_BE` | 20799354287.53851 | 20799868717.646545 | 514430.10803604126 |
| `cashflows_total_reserve_pp_BE` | 2079935.428753851 | 2079986.8717646545 | 51.443010803544894 |
| `cashflows_unit_reserve_BE` | 20762320181.00169 | 20762320181.00169 | 0.0 |
| `cashflows_unit_segment_profit_BE` | 0.0 | 0.0 | 0.0 |
| `MCEV_bel_MC` | 19479304721.230083 | 19484125087.062943 | 4820365.832859039 |
| `MCEV_bel_pp_MC` | 1947930.4721230085 | 1948412.5087062942 | 482.03658328577876 |
| `MCEV_crnhr_MC` | 61199265.596063375 | 61208583.91920313 | 9318.323139756918 |
| `MCEV_crnhr_charge_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_fcc_MC` | 14830191.421987386 | 14832449.49672977 | 2258.074742384255 |
| `MCEV_frictional_cost_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_gf_bel_MC` | -1283015459.7716086 | -1278195093.93875 | 4820365.8328585625 |
| `MCEV_increase_in_reserves_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_interest_on_reserve_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_interest_on_sm_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_net_cf_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_net_profit_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_profit_before_tax_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_profit_transfer_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_pvfp_MC` | 1074284240.6522853 | 1070248090.496043 | -4036150.1562423706 |
| `MCEV_required_solvency_capital_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_reserves_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_tax_MC` | 0.0 | 0.0 | 0.0 |
| `MCEV_vif_MC` | 998254783.6342345 | 994207057.08011 | -4047726.5541245937 |

- Sum of reserving residual additions: 5,672,049.453292768
- Sum of BE residual additions: 6,074,945.616870157

