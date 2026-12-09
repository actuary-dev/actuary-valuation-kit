# Phase 3: immediate annuity and product authoring - log

Branch `claude/p3-06-annuity-40b107`, worktree
`.claude/worktrees/p3-06-annuity-40b107`. Environment outside OneDrive:
`source C:/avkwt/p3-06-env/env.sh` (venv and kernel cache in `C:/avkwt/p3-06-env`).

## Plan

1. A single-premium immediate annuity product `IMMEDIATE_ANNUITY` in the existing
   product structure, on shared payout components a later deferred annuity can reuse.
2. A public capability matrix (product x run mode x basis) with preflight rejection.
3. An independent calculator, the hand-checkable acceptance cases, a demo book and saved
   10,000-policy tables.
4. Authoring helpers extracted from the declarations every product repeats, documented
   with the counts and time to add the product.

## What was built

- `model/lang.py`: `PayoutProduct` family (ports `payment_outgo`, `expense_outgo`).
- `products/common/payout.py`: `PayoutLives` (alive and guarantee states, deaths,
  terminal exits, paid contracts), `PayoutCashflows` (payments, per-payment expenses),
  `PayoutReserves` (outgo by timing, interest, net cashflow, reserve, reserve per
  contract). Ports are listed in the module docstring.
- `products/common/case_shocks.py`: `CaseShocks` split into `RateShocks` and
  `ExpenseInflation` (same bindings and columns; `CaseShocks` keeps its two switches).
- `products/immediate_annuity/`: bindings, formulas, factory, output columns,
  preparation, validation.
- `products/capabilities.py`, `ProductFactory.capabilities`,
  `ProductRegistry.capability_matrix`, `avk.api.capabilities()`, `avk capabilities`, and
  the preflight call at the top of `runs/check.check`.
- `products/authoring.py`: `LAYERS`, `POLICY_MONTH_KEYS`, `layered`, `declare_age_sex`,
  `declare_interest_curves`, `product_codes`, `months_in_force`, `Number`, `PolicyChecks`.
- `demo/immediate_annuity.py` and the `--product IMMEDIATE_ANNUITY` dispatch; run modes
  `valuation` and `cases` in `testing/demo.py`.
- Tests: `tests/immediate_annuity/` (oracle, acceptance, capabilities, validation) and
  the 10k saved-table regression via `test_demo_suite.test_public_10k`.
- Docs: `docs/products/immediate-annuity.md`, `docs/developer/adding-a-product.md`,
  demo README section, README, changelog, generated reference.

## Decisions made (defaults chosen)

- **Benefit timing**: a policy field `Payment Timing` (`Arrears` or `Advance`), not one
  fixed choice. Arrears pays at the end of the policy month to survivors of the month;
  advance at the start to the annuitants alive then. The payment of the month holding
  the valuation date is treated as made.
- **Guarantee**: `Guarantee Period (Months)` counted from the policy start (payments of
  policy months 1..G). A death within it moves the contract to a guarantee state paying
  the rest; in arrears the death month's payment is guaranteed too. A guarantee running
  past the terminal age continues to the beneficiary.
- **In-force state**: `Annuitant Status` `Alive` or `Deceased` (deceased within the
  guarantee, at least one guaranteed payment left); other deceased policies are rejected.
- **Terminal age**: product parameter `annuity_terminal_age` (demo 110). Age is entry age
  plus completed policy years; survivors exit at the end of policy month
  `(terminal age - entry age) x 12`, after that month's arrears payment.
- **Survival basis**: invented annuitant table (Gompertz-Makeham, female x 0.75), no
  improvements; reserving mortality x (1 + `prudent_margin_mortality`) with demo -10%.
- **Discount**: reserving at VROI, best estimate at the reference forward rates (so the
  BE reserve is a best-estimate liability on the risk-free curve, as `bel` elsewhere).
- **Expenses**: `expense_per_payment` per payment made (demo 2.5) with the payment,
  inflated at `Inflation` from the valuation date, +10% on reserving; initial expense and
  premium are before valuation and not projected. Future-dated policies are rejected.
- **Rounding**: none in the projection; income must be stated to at most 2 decimals.
- **Reserve at step 0** is reported (not masked as TERM's gross reserve is).
- **Horizon**: preflight rejects a `Projection_Term` that cannot reach every policy's
  last possible payment; the demo uses 55 years.
- **Capabilities**: Valuation and Cases on both bases; StressCapital, IFRS17 and the
  roll-forward rejected. Existing products declare nothing (their behaviour is
  unchanged; the matrix shows them as undeclared).
- **Demo basis** is written into the annuity's own folder only (annuitant table and the
  annuity rows of `product_parameters.csv`), so other products' basis folders and the
  committed `examples/demo/basis` are unchanged.
- **Starter command** (`avk product new`): not built. The helpers and the developer page
  cover the authoring contract; a generator was not justified before a second payout
  product exists. The brief made it conditional.

## Decisions left for the maintainer

1. Benefit timing: keep both timings as a policy field, or fix one.
2. Survival basis: the annuitant table, its margin and whether to add improvements.
3. BE discount curve (reference forward) and per-payment expense convention.
4. Whether to declare capabilities for the existing products (would make undeclared run
   types fail in preflight for them too).
5. Whether to ship a starter command once the deferred annuity confirms the helpers.

## Checks (8 December)

- `ruff check`, `ruff format --check`, `mypy` (198 files), `lint-imports` (15 contracts
  kept) and `generate_reference.py --check`: pass.
- `tests/immediate_annuity` and the two IMMEDIATE_ANNUITY saved-table regressions:
  47 passed.
- Saved tables unchanged by the `CaseShocks` split: TERM valuation and cases,
  CREDIT_LIFE valuation and ACCIDENTAL_DEATH_RIDER valuation against `tests/saved`:
  4 passed. `MANIFEST.json` gained entries only.
- Full `pytest` through the heavy lock at a4d2628: 1152 passed, 11 deselected (40 min).
- Not run here: `pytest -m slow`, `check_clean_install.py` and `uv build` (left to the
  orchestrator's combined run).

## Status

Done: product, shared payout components, capability matrix and preflight, authoring
helpers and guide, demo book, saved 10k valuation and cases tables, docs. Not done: a
starter command (deliberately not built, see decisions).

## Time and counts

Reading the engine and design: about 1 hour (7 December, before a usage stop). Writing the
product package, shared components, demo and first tests to a passing end-to-end run:
about 25 minutes (8 December 00:20-00:51 commits). Counts are in
`docs/developer/adding-a-product.md`.

## Open problems

- None known.
