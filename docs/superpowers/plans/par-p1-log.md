# PAR P1 log

Plan: `docs/superpowers/plans/2026-12-04-par-p1-inputs.md`. Branch:
`claude/par-p1-inputs-c917fe` (cut from `feature/participating` at e6f1d09).

## Plan — committed

Decisions taken while writing the plan (the design left them to the builder):

- The skeleton derives from `Product`; `ParticipatingProduct` is added with its ports and
  P2a switches to it (the compiler refuses an unimplemented port).
- Duration in months counts whole months elapsed (0 for a policy written on the valuation
  date), the workbook's convention; UL counts the start month as 1.
- Keyed tables reuse `avk_ul_keyed_v1`, year-keyed ones `avk_ul_year_key_v1`; the declared
  rate history needs calendar years, so a new `avk_calendar_key_v1`.
- The terminal scales are keyed by completed years from 1 with the axis clamped below, and
  validation requires them nil below `terminal_bonus_first_year` (≥ 1), so completed year 0
  reads the year-1 value safely.
- The risk-free and IFRS 17 spots are a curve by whole term years (`par_spot_rates`); the
  workbook's knots are expanded to every whole year by the same linear rule, which then
  reproduces its interpolation.
- The death-benefit multiple has three entry-age bands as fields of `par_regulation`
  (equal multiples mean no split).
- Total premiums paid includes the modal factor (instalments x instalment), as the workbook.
- PAR mortality reads the male column of `mortality` with a female setback
  (`Mortality_Column` is 0 for every policy).

Next: Task 1.

## Task 1: family ports, constants and field catalogue — done

- Files: `src/avk/model/lang.py` (`ParticipatingProduct`), `src/avk/products/participating/
  {__init__,bindings,features}.py`, `tests/participating/test_par_catalogue.py`.
- Test: `uv run pytest tests/participating/test_par_catalogue.py -q` → 12 passed.
- Decisions:
  - Test files are prefixed `test_par_` (no `__init__.py` in test folders; basenames must
    stay unique across `tests/`).
  - `features.py` reuses the unit-linked `FieldRule` and `check_rules` (no copy).
  - The policy table has 35 columns (the plan's table).
- Next: Task 2 (formats).

## Task 2: public formats — done

- Files: `src/avk/inputs/public_formats.py` (`calendar_key` = `avk_calendar_key_v1`),
  `src/avk/inputs/registry.py` (eleven PAR logical tables), `docs/inputs/public-formats.md`,
  regenerated `docs/reference`, `tests/participating/test_par_formats.py`.
- Tests: `test_par_formats.py` → 10 passed; `tests/regression -k "format or input"` → 72 passed.
- Decisions: the calendar axis is `calendar_year`, starting at the first year in the file;
  the integer-axis rules come from the binding (as the year-key reader).
- Next: Task 3 (table rules).

## Task 3: table rules and the invented demo basis — done

- Files: `src/avk/products/participating/validation.py` (`check_tables`; the policy rules
  of Task 4 are written in the same module), `src/avk/demo/participating.py` (invented
  basis, `par_basis`, `parameter_rows`), `src/avk/demo/generate.py` (writes the PAR tables
  and parameter rows; keeps PAR tables out of every other product's configs, UL included),
  eleven new `examples/demo/basis/*par*.csv` files and 35 appended rows of
  `product_parameters.csv`, `tests/participating/conftest.py`,
  `tests/participating/test_par_tables.py`.
- Test: `test_par_tables.py` → 24 passed (one per rule plus the demo passing).
- Decisions:
  - The demo basis moved forward from Task 6 because the table tests mutate it.
  - Only the new files and the appended parameter rows were copied into
    `examples/demo/basis`; the shared mortality and morbidity files regenerate with
    last-digit `exp()` differences on Windows (known since UL P1) and were left as committed.
  - The demo basis uses plain arithmetic only (no `exp`), so its files are identical on
    every platform.
  - `par_gsv_scales`, `par_declared_rates` are single-field bindings named by the logical
    table; the two terminal scales bind as `par_bonus_scales/<field>`.
  - The fund-return check reads `investment_expense` from `product_parameters`.
- Next: Task 4 (policy validation tests).

## Task 4: policy validation — done

- Files: `src/avk/products/participating/validation.py` (`ParticipatingPolicyValidator`,
  `policy_messages`, `dated_messages`, `check_policies_against_tables`, `whole_months`),
  `tests/participating/test_par_validation.py`.
- Test: `test_par_validation.py` → 43 passed (23 row rules, 15 eligibility and status
  rules, the five-name cap, the tolerance, the workbook policy-20 shape, `whole_months`).
- Decisions:
  - Policy-level messages end `(<n> policy(ies): P1, ..., P5, ...)`; table-wide rules
    (missing columns or values, Product Code, Currency, nonnegative amounts) do not list
    policies.
  - Eligibility and status rules need the variant and regime, so they run in the adapter
    (`check_policies_against_tables`) and raise there together, as UL.
  - Instalments due to date = `min(ceil(duration / gap), payable)`: statuses 0 and 2 equal
    it (a revived policy has settled its arrears), status 1 has fewer.
  - Maturity uses `MaturityRule(adjust_day=True)`: a policy whose whole months reach the
    term is matured.
  - Derived-amount tolerance: 1e-9 relative plus 0.01 absolute.
- Next: Task 5 (preparation).

## Task 5: preparation — done

- Files: `src/avk/products/participating/{preparation,formulas}.py` (`formulas.FIELDS`
  spells the contract), `tests/participating/test_par_preparation.py`.
- Test: `test_par_preparation.py` → 13 passed; `tests/participating` → 102 passed.
- Decisions:
  - 79 prepared fields: 33 policy fields, 25 `V_*`, 7 `B_*`, 12 `R_*`, 2 `F_*`.
  - Integer fields (Int64): ids, codes, terms and months, Instalment_Gap,
    Instalments_Payable, Instalments_Paid, Is_Paid_Up, Is_Revived, Mortality_Column.
    Policy_Status and every amount, rate and feature value are Float64.
  - `Death_Benefit_Multiple` by entry age: band 3 from `death_multiple_age_3`, band 2 from
    `death_multiple_age_2`, else band 1.
  - `F_expected_return` is gross of the investment expense (the net return is
    `F_expected_return - investment_expense`, the parameter).
  - The Parquet-in-batches parity test moves to Task 6 (it needs the run layer).
- Next: Task 6 (skeleton, factory, registration, book generator).

## Task 6: skeleton, factory, demo book — IN PROGRESS (stopped: usage limit)

- Done: `src/avk/products/participating/time.py` (clocks and flags, one return per
  column; not yet compiled or tested). Committed as WIP.
- Left in Task 6: skeleton `Participating(PolicyClock, PolicyFlags, Product)` in
  `formulas.py` with every binding (keyed tables `axes=()`, `par_bonus_scales/<field>` and
  `par_declared_rates` by Variant_Id, `par_gsv_scales` by Regime_Id, `mortality` keymap
  `Mortality_Column`, channel tables value `rate`, curves `interest_rates`,
  `par_fund_curves`, `par_spot_rates`, scenarios roi/vroi/reference_forward/
  par_fund_return/expense_inflation_add, every `PARAMETERS` name as `param`);
  `factory.py` (assumption spec as UL P1, `ParticipatingTableAssumption` kinds),
  `output_columns.py` (`time_in_projection`, `time_premium_due`, `time_bonus_vests`,
  `time_maturity`), register in `ProductRegistry.default()`, pyproject mypy override and
  import-linter edges for `participating.time`/`formulas`, `participating_book.py` +
  `generate.py` branch and CLI choice, tests (compile, check, run, other run types,
  determinism, Parquet batches parity, invalid records).
- Then Task 7 (docs) and Task 8 (private recon inputs), then every CLAUDE.md check.
