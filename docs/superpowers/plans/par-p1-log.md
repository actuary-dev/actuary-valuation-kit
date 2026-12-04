# PAR P1 log

Plan: `docs/superpowers/plans/2026-12-04-par-p1-inputs.md`. Branch:
`claude/par-p1-inputs-c917fe` (cut from `feature/participating` at e6f1d09).

## Plan — committed

Decisions taken while writing the plan (the design left them to the builder):

- The skeleton derives from `Product`; `ParticipatingProduct` is added with its ports and
  P2a switches to it (the compiler refuses an unimplemented port).
- Duration in months counts whole months elapsed (0 for new business issued at the valuation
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

## Task 6: skeleton, factory, registration and demo book — done

- Files: `src/avk/products/participating/{time,formulas,factory,output_columns}.py`,
  `src/avk/products/registry.py` (registers `ParticipatingFactory`), `pyproject.toml`
  (mypy override and the two import-linter edges of `participating.time`), new
  `src/avk/demo/participating_book.py`, `src/avk/demo/generate.py` (PARTICIPATING branch and
  CLI choice; `PRODUCTS` unchanged), `tests/participating/test_par_skeleton_run.py`,
  `tests/unit_linked/test_demo_basis.py` (appended parameter rows may now be UNIT_LINKED
  or PARTICIPATING).
- Tests: `tests/participating` → 115 passed; `test_demo_inputs.py`, `test_demo_guards.py`,
  `tests/unit_linked/test_demo_basis.py`, `tests/unit_linked/test_skeleton_run.py` → 81
  passed after the one-line UL test change. Ruff, format, mypy, import contracts pass.
- Behaviour: `avk compile PARTICIPATING` → 8 columns, 1 pass, bases reserving/be/mc; the
  200-policy demo passes `avk check`; `avk run` writes `time_in_projection`,
  `time_premium_due`, `time_bonus_vests`, `time_maturity` (aggregate counts; seriatim at
  step 1), equal to counts computed independently from the book at steps 0, 1, 2 and 13;
  StressCapital and IFRS17 fail with `PARTICIPATING supports the Valuation run type only`;
  a Parquet book in batches of 7 prepares exactly as the CSV book.
- Decisions:
  - The flags component lists `policy_month` in `REQUIRES` (the compiler demands it).
  - Twenty fixed archetypes (design 5.18; the plan said 24) then random policies seeded
    `[seed, 6]`; a book smaller than 20 keeps the first archetypes.
  - Derived history: instalments paid = instalments due (paid-up: the drawn count, at
    least two years); vested bonus compounds the declared rate of each anniversary's
    calendar year (paid-up policies stop at cessation; revived ones keep every year);
    opening asset share = instalments net of commission accumulated at
    `historic_fund_return`, less maintenance, an invented 0.2% a year cost of cover on the
    sum assured and acquisition at issue, floored at 0, times Asset Share Scaling.
  - Revived policies: Status Date 30 months and Revival Date 6 months before the valuation.
  - `invalid_policies.csv` holds nine records: seven break one eligibility or status rule
    each, one breaks the premium consistency rule, and one has the source workbook's
    failing shape (entry age 58, 20-year term) on the second variant, which breaks entry
    and maturity age. It is written beside the book and named by no configuration.
  - The demo configuration names every basis table except the UL ones; Projection_Term 31.


## Task 7: documentation

- `docs/products/participating.md`: purpose and status, demo commands, the policy table,
  status codes, validation rules with message prefixes, product and regulation tables,
  every table field with its allowed range (generated from `features.py`), the demo regime
  constants with their verification status, scenario variables, parameters, model points,
  clocks and flags, the demo book and what is not modelled. README mentions the product;
  CHANGELOG has an Unreleased entry; `docs/reference/output-columns.md` regenerated (the
  four skeleton flags).
- Tests: `scripts/generate_reference.py --check` current; `tests/regression/test_documentation.py` 2 passed.


## Task 8: private reconciliation inputs (outside the repository)

- `C:\avkwt\_ref\par\recon\build_inputs.py` (not committed) reads the oracle worker's
  private extraction and writes `recon\policies_par.csv` (19 valid policies),
  `recon\policies_par_invalid.csv` (the eligibility-failure policy), `recon\basis\` (the
  demo basis with every PAR table, the mortality table and the PARTICIPATING parameters
  replaced) and `recon\valuation.json` (valuation 2026-03-31).
- Result: `avk check` passes (19 policies, 15 tables, three bases); `avk run` completes;
  the invalid policy fails exactly the entry-age and maturity-age rules.
- Mapping decisions: one variant and one channel; start date = valuation date less the
  duration in months (day clamped to the month end); paid-up Status Date = start plus the
  instalments paid; the revived policy's Status and Revival Dates are invented (30 and 6
  months before valuation) because the source has none; Date of Birth is one month before
  the entry-age birthday; workbook mortality in all three sex columns, age 0 from age 1 and
  ages past the table at 1; the single spot curve serves both `risk_free` and `ifrs17`,
  interpolated linearly to whole years; the lapse table ends with the ultimate rate in
  year 11; commission year 1, years 2-3 and year 4 onwards; the bonus rates per basis
  are the brief's; the opening estate takes both the per-policy amount and the percentage
  from the extraction (P2b decides which one the formulas read).

## Final checks (2026-12-04)

- `uv sync --locked`, ruff check, ruff format --check, mypy (164 files), lint-imports (14
  kept), `generate_reference.py --check`, `check_clean_install.py` and `uv build` pass.
- Full default suite: 848 passed, 11 deselected (24 min). `tests/participating`: 115.
- Open points: `tests/participating/oracle.py` from the oracle worker may clash with the UL
  tests' `oracle` module (no `__init__.py` in test folders), so give it a distinct name on
  merge. The `-m slow` suite was not run in P1: projection arithmetic is unchanged.
