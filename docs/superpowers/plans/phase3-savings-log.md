# Phase 3 savings log

Item: non-participating savings, then a deferred annuity on the immediate annuity's payout
contract. Branch `claude/phase3-savings-973d1e`, cut from `feature/phase3`.

## Status

- **Part A (NONPAR_SAVINGS endowment): done.** The product is built, tested against an
  independent calculator, documented, and has saved 10k tables.
- **Part B (DEFERRED_ANNUITY deferred annuity): built.** `feature/phase3` (with the
  immediate annuity) is merged in. The product, tests, independent calculator, docs and
  changelog are committed; the saved 10k tables are captured last (see Checks run).

## Plan and what was built

1. `SavingsProduct` family ports in `model/lang.py`: premium income, acquisition cost,
   expense outgo and benefit outgo, read by the shared net cashflow. The block sits after
   `LoanLinkedProduct`, away from the annuity worker's `PayoutProduct` edit.
2. `products/common/ledger.py` (`AccountLedger`): the account per policy in force. It opens
   from the policy data at the valuation instant. Each month it applies deposit and charges
   at the start, crediting on the remainder and withdrawals at the end. In-force columns add
   the accounts of exits, so the book also reconciles. The product supplies five ports. It
   is reusable for the deferred annuity and for universal life with a minimum crediting
   rate, which would supply a crediting rate of max(declared, guaranteed).
3. `products/savings/` (`NONPAR_SAVINGS`): bindings, formulas, output columns, validation,
   preparation and factory. It is registered in `ProductRegistry.default()`, with built-in
   formats in `inputs/registry.py`.
4. Demo: `demo/savings.py` writes the invented basis tables, parameters and modal factors
   into the endowment's own demo folder only (`own_tables`, after review), the seeded book
   and the `valuation.json` and `cases.json` run files. Other products' demo folders and
   `examples/demo/basis` are unchanged.
5. Tests: `tests/savings/` (ledger, events, in-force states, run-type gates, independent
   calculator), the appended-products guard in `tests/unit_linked/test_demo_basis.py`, and
   the saved tables `tests/saved/demo/10000/NONPAR_SAVINGS/{valuation,cases}`.
   `MANIFEST.json` only gained entries. `test_demo_suite` and `test_policy_numbers` include
   the product.
6. Docs: `docs/products/savings.md` (capability table, policy table, basis, event order,
   ledger, two worked examples), the demo README section, README, CHANGELOG and the
   regenerated `docs/reference/output-columns.md`.

## Part B: deferred annuity

1. `products/savings/deferred.py` (`DeferredAnnuity`, a `PayoutProduct`): deferral
   decrements (deaths, then surrenders, then vesting at the end of the vesting month, no
   surrender in it), the accumulation ports of `AccountLedger` (deposit, management charge
   and policy fee, guaranteed crediting), the death and surrender benefits, the conversion
   (income = account at vesting / annuity factor by age at vesting and guarantee) and the
   deferral cashflows and reserve. Payment is projected by `PayoutLives`, `PayoutCashflows`
   and `PayoutReserves` from `products/common/payout.py`, unchanged; three `@override`s
   add vested lives to `alive_end`, start `certain_begin` from the policy status and count
   vestings as entries in `contract_exits`. The module is registered with mypy and the
   formula import contract in `pyproject.toml`.
2. Bindings, validation (state rules: deferred not past vesting, in payment past vesting,
   guarantee-only with a payment left, positive income in payment), preparation (age,
   factor table, terminal age, premiums paid and horizon checks), output columns, factory
   with `DEFERRED_CAPABILITIES` (Valuation and Cases, both bases), registry and formats.
3. Demo: `demo/deferred_annuity.py` writes its own tables only into its own folder
   (`own_tables`), including annuity factors priced from an invented conversion basis, and
   a book of deferred, in-payment and guarantee-only policies with prefix-stable streams.
4. Tests: `tests/savings/test_deferred.py` (16) and the plain-Python calculator
   `tests/savings/deferred_oracle.py`; a deliberate 0.01% commission error in the
   calculator makes the comparison fail. `test_demo_suite` and `PRODUCT_MODES` include
   the product. `test_policy_numbers` does not, as for the immediate annuity: it shortens
   runs to 2 years, which the horizon check rejects.
5. Docs: `docs/products/savings.md` now covers both products (capabilities corrected to
   the shared matrix message), the demo README, README, CHANGELOG, regenerated references.

## Decisions made (defaults chosen)

- **Event order in a month:** the premium at the start; deaths during the month (death
  benefit at the end on the account after the month's premium); surrenders at the end from
  the survivors of death; maturity at the end of the maturity month. There is no surrender
  in the maturity month. A death in the maturity month gets the death benefit, not the
  maturity benefit.
- **Account:** premiums paid. Opening = `Premiums Paid to Date`. The input is rejected if it
  exceeds the instalments scheduled to the valuation date. Lower values (a premium in grace)
  are accepted.
- **Death benefit:** max(death sum assured, 1.05 × premiums paid, surrender value), with the
  1.05 multiple taken from the product parameter `death_benefit_premium_multiple`.
- **Surrender value:** factor(policy year, premium payment term) × premiums paid, read from
  the `avk_ul_year_key_v1` format, the same format as the participating GSV scales.
- **Surrender timing:** surrenders are tested every month (not only on premium months).
  After the payment term they continue only when `lapses_after_payment_term` = 1 (the demo
  sets 1).
- **Expenses and reinsurance:** the claim expense is a share of death and maturity benefits
  (not surrenders). There is no reinsurance: the ports are zero and the net reserve equals
  the gross.
- **Profit chain:** the best-estimate chain holds the opening reserve from the valuation date
  (`be_reserves` and `increase_in_reserves` overridden). Otherwise the opening reserve of a
  savings book would show as a month-1 loss. Capital keeps the shared convention (set up in
  month 1), so FCC at step 0 is positive.
- **Run types:** Valuation (with or without Cases) and Sensitivities are supported.
  StressCapital and IFRS17 are rejected during preparation, so `avk check` and preflight
  stop them before projection. The supported shocks are mortality, lapse, expense, inflation
  and interest.
- **Outputs:** the best-estimate layer uses the `cashflows_be_*` labels plus a best-estimate
  gross reserve. The seriatim file holds the opening account and the opening reserve per
  policy on both bases. `ledger_*_pp` aggregates are averages over the best-estimate lives in
  force.

## Decisions left for the maintainer

- Event order (above), and whether surrenders should be tested only on premium months.
- Guaranteed amounts: the 1.05 premiums-paid death floor, the surrender value as a death
  floor, and the surrender value scale on premiums paid (rather than a special surrender
  value on the paid-up maturity benefit).
- No reinsurance for the endowment.
- Holding the opening reserve from the valuation date in the profit chain (a product-level
  override of the shared convention).
- Deferred annuity (all in `docs/products/savings.md`): event order in deferral and in
  the vesting month; the death benefit floor of premiums paid; surrender value as account
  less a charge; the guaranteed crediting rate per policy; conversion by a factor table at
  entry age plus deferral years, one income for advance and arrears, no cash or guarantee
  option at vesting; one mortality table and margin in both phases; no reserve floor at
  the account or surrender value; per-policy account columns keep the converted amount
  after vesting; deferral expense, charges and crediting also apply in the vesting month.

## Worked examples

Both examples are in `docs/products/savings.md` and reproduced by the tests:

- **Ledger:** 1,000 + 100 = 1,100.
- **Surrender and death around maturity:** a surrender value of 6,200 in policy month 119,
  and a death benefit of 10,500 and a maturity benefit of 13,000 in the maturity month.

## Checks run

- `uv run pytest tests/savings`: 10 passed. This covers the ledger at 1,000 + 100, the
  identity every month for every policy and in force on both bases, surrender before
  maturity, death in the maturity month, maturity in the valuation month, an expired
  contract rejected, a future issue, premiums paid above the schedule rejected, StressCapital
  and IFRS17 rejected at check and preflight, and the calculator agreeing on policy, book and
  opening reserves on both bases.
- `test_demo_suite::test_public_10k` (NONPAR_SAVINGS valuation and cases) and
  `test_policy_numbers[NONPAR_SAVINGS]`: passed.
- `test_demo_inputs` (TERM and committed basis): 15 passed.
- `ruff check`, `ruff format --check`, `mypy`, `lint-imports` (15 contracts) and
  `generate_reference.py --check`: pass.
- Full pytest through the lock (2026-12-08, before the fix below): 1,117 passed and 1
  failed in 24 minutes. The failure was
  `tests/unit_linked/test_demo_basis.py::test_shared_files_unchanged_for_existing_products`:
  its list of products appended to `product_parameters.csv` after the original five did not
  include NONPAR_SAVINGS. With the product added to that list, the file and `tests/savings`
  pass (16 passed). The rerun of the touched tests (`test_demo_inputs`,
  `test_policy_numbers`, `test_documentation` and the NONPAR_SAVINGS and TERM
  `test_public_10k`) gives 74 passed. Static checks pass again. The orchestrator now runs
  the combined full suite after merging.

Capabilities: both factories declare them in the shared matrix (`ENDOWMENT_CAPABILITIES`,
`DEFERRED_CAPABILITIES`); `tests/savings/test_capabilities.py` has one acceptance or
rejection test per matrix cell for each product (26 passed), and the reference pages are
regenerated.

Part B (2026-12-08): static checks pass; `tests/savings` 26 passed;
`test_documentation` and `test_demo_inputs` 59 passed; `test_capabilities`,
`test_demo_basis` and the path-length test pass. Saved tables
`tests/saved/demo/10000/DEFERRED_ANNUITY/{valuation,cases}` are new (MANIFEST.json only
gained entries) and `test_demo_suite::test_public_10k[DEFERRED_ANNUITY-*]` passes (2).
Full pytest is left to the orchestrator.

## Open problems

- Supplied multi-path scenario sets use the shared machinery but are not separately tested
  for this product.
