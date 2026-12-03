# UNIT_LINKED integration plan

## Tasks and tests

1. **Residual additions.** Reuse the P3 single-life calculation during model-point
   preparation. Use its 4% gross compliance case as the fixed valuation
   reference, since a valuation has no prescribed illustration rate. Carry a
   per-policy schedule into the existing table lookup machinery. Credit active
   lives at the end of the anniversary month, after FMC and before exits,
   from policy year 6 through maturity. Allocate by the premium weights.
   Compare the amounts with P3, check the anniversary, maturity and off cases,
   and reconcile the cost, fund balances and unit profit on all bases.
   Run `pytest tests/unit_linked/test_projection_residual_additions.py
   tests/unit_linked/test_illustration.py tests/unit_linked/test_general_fund.py
   tests/unit_linked/test_unit_segment.py tests/unit_linked/test_spec_checks.py
   tests/unit_linked/test_oracle.py -q`. Capture and compare the 10k UNIT_LINKED
   saved valuation, including a step-0 delta for every changed column.
2. **Capital.** Reuse the per-slot highest-NAV eligibility flags. Test both
   reserve and sum-at-risk factors for GMMB, a type-1 holding before its
   guarantee window opens, a disabled window, and a type-2 holding.
   Run `pytest tests/unit_linked/test_profit.py tests/unit_linked/test_highest_nav.py -q`.
3. **TVOG.** Add a helper for the three step-0 MC present values. Align rows to
   scenario IDs, validate path coverage, and test unequal-weight risk-neutral
   paths against a matched deterministic valuation. Run
   `pytest tests/runs/test_tvog.py tests/unit_linked/test_ul_tvog.py -q` and execute
   the Python blocks from the stochastic tutorial.
4. **Illustration.** Reject out-of-scope policy features with one documented
   error. Test top-ups, strategies and highest-NAV holdings individually using
   `pytest tests/unit_linked/test_illustration_output.py
   tests/unit_linked/test_illustration.py -q`.
5. **Docs and verification.** Update the feature status, compliance methodology,
   stochastic tutorial and changelog. Run the CLAUDE.md checks, the fund-slot
   generator check, the default and slow test suites, and compare every
   unaffected saved file to HEAD.

Run repository tools through `uv run --no-sync`; use `uv build` for the build.
Record each completed task in `ul-integration-log.md`.

## Review focus

- The year-5 RIY design test and year-6 credit follow P3. The same per-life
  cash credit passes between funds and is weighted by the same exposure.
- The kernel reads validated numeric schedules. Preparation follows the
  policy order across batches and uses the same P3 compound-growth convention.
- If a merged pass exceeds the available Numba compiler memory, split its
  generated functions within the same timestep and preserve column order.
  Verify the original products' emitted identities and saved files.
- Review whether 4% should remain the fixed valuation reference and how to
  extend the as-sold RIY calculation to contracts that exercise P6a features.
- Highest-NAV capital classification is contractual, including before the
  window opens. A final-month settlement uses the carried unit balance.
- TVOG uses the risk-neutral scenario probabilities and preserves the signs
  of the three published columns. The certainty-equivalent run uses the same
  policies, valuation date, run case and non-economic assumptions.
- Compare captured data against the prior saved table with the existing
  tolerances. Check every other saved file byte-for-byte.
