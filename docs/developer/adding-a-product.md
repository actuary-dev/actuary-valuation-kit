# Adding a product

The [Term tutorial](../tutorials/term.md) and [return of premium](../tutorials/return_of_premium.md)
extend an existing product from a package outside the engine. This page lists what a new
product family needs, with the immediate annuity (`src/avk/products/immediate_annuity`)
as the worked example. `avk.products.authoring` holds the declarations every product
repeats.

## Files

| File | Contents | Annuity |
|---|---|---|
| `bindings.py` | code, policy table, table names, label codes, capabilities | 30 lines |
| `formulas.py` | the product's own components and the composition | 2 components, 15 columns |
| `output_columns.py` | public output names and the columns they read | 2 tuples |
| `validation.py` | row rules that need only the policies and valuation date | `PolicyChecks` |
| `preparation.py` | model-point fields; rules that need the loaded tables | 1 adapter |
| `factory.py` | assumption spec, adapter, validator, schema, ratios, cases | 1 factory |

Then register the factory in `ProductRegistry.default` (or an `avk.products` entry
point), add the demo book under `avk/demo` and its run modes to `avk.testing.demo`.

## Steps

1. **Family and shared components.** Pick a family in `avk.model.lang` (protection,
   loan-linked, unit-linked, participating, payout) and the shared components in
   `products/common` that consume its ports. The annuity joins `PayoutLives`,
   `PayoutCashflows` and `PayoutReserves` (`common/payout.py`) and implements their ports
   (`q`, `terminal`, `policy_month`, `initial_alive`, `guarantee_end_month`,
   `in_advance`, `payment_due`, `payment_amount`, `expense_per_payment`,
   `discount_rate`) and the family ports `payment_outgo` and `expense_outgo`.
2. **Case shocks.** Inherit `RateShocks` and `ExpenseInflation` for case shocks and
   expense inflation; `CaseShocks` adds the protection products' payment-term switches.
   Set `supported_shocks`, `case_impact_metrics` and `case_impact_step` on the factory.
3. **Assumptions.** `declare_age_sex` and `declare_interest_curves` declare the common
   tables; the formulas' `table(...)` bindings supply the axis rules. Every bound table,
   curve and scenario variable must be declared, and nothing else.
4. **Outputs.** `POLICY_MONTH_KEYS` and `layered(section, pairs, bases)` spell the keys and
   `<section>_<name>_<layer>` names. Override `aggregate_ratios` for per-policy columns.
5. **Policies.** `PolicyChecks` collects required columns, identifiers, number rules
   (`Number`), label lists and dates with one message prefix; `product_codes` and
   `months_in_force` derive the standard fields. Prove every table lookup lands before
   projection, and that the projection horizon covers the contract.
6. **Capabilities.** Declare `Capabilities` (run modes and the bases each reports). The
   preflight in `check` rejects every other mode before any input is read; test every
   cell (`tests/immediate_annuity/test_capabilities.py`).
7. **Evidence.** An independent calculation outside the engine, hand-checkable cases,
   the demo book and saved 10,000-policy tables (`python -m avk.testing.demo`).

## What adding the annuity took

Manual declarations in the product package: 7 bindings in the formulas (1 table, 2
parameters, 3 by-basis bindings, 1 generator curve), 12 port columns and 3 helper
columns, 2 assumption tables and 2 scenario variables in the factory, 7 prepared
fields, 8 policy columns with 3 number rules and 3 label lists, 15 output names per basis
and 3 seriatim slices. The package is 7 files; the engine changes were the registry
entry, the demo dispatch and the run modes, plus the shared pieces it introduced (payout
components, capability matrix, authoring helpers). After the reading and design, the
package, demo book and first tests took about 25 minutes of writing to a passing
end-to-end run; with the helpers and payout components in place, a second payout
product reuses all but the formulas, the policy table and the demo.
