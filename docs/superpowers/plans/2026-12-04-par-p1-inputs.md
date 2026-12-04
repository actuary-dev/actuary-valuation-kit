# PAR P1: inputs and contracts — implementation plan

> **For agentic workers:** implement this plan task by task. Steps use checkbox (`- [ ]`)
> syntax for tracking. Do not use Claude subagents (the Agent tool); work inline.

**Goal:** everything PARTICIPATING needs before its projection formulas exist: the
`ParticipatingProduct` family, the policy table contract, product and regulation tables,
public formats, validation of every eligibility and status rule, vectorised preparation,
a registered skeleton product that runs a Valuation on the demo, the invented demo basis
and book, documentation, and (outside the repository) the private reconciliation inputs.

**Architecture:** a new package `avk.products.participating`. One policy table
(`policies_par`); no companion table. Keyed product tables (string keys) reach formulas only
through prepared fields (`V_*`, `B_*`, `R_*`, `F_*`); year-keyed scales and curves are
bound tables. Every table, curve, parameter and scenario variable that later phases read is
declared now on the skeleton class (Term and UL precedent), so `avk check` validates it.

**Spec:** `docs/superpowers/specs/2026-12-04-participating-product-design.md` (5.1 to 5.5,
5.13, 5.18). Source material: `C:\avkwt\_ref\par\` (read-only, never copied into the repo).

## Global constraints

- Every CLAUDE.md check passes before the phase is reported; existing saved results stay
  byte-identical (`tests/regression/test_demo_suite.py` unchanged).
- `avk.demo.generate.PRODUCTS` stays the five existing codes. PARTICIPATING is generated
  through its own path, seeded with `np.random.SeedSequence([seed, 6])`.
- No per-policy Python loops (loops over policy years, instalments, fields or table rows
  are fine). No hidden defaults: every column required; null only where a rule says so.
- `avk.model` changes only by the new family class in `lang.py`. Import-linter contracts
  unchanged apart from the allowed edges of the new formula module `time.py`.
- Error messages name the table and the rule; a policy-level rule also names up to five
  failing Policy Numbers: `policies_par: <rule> (<n> policy(ies): P1, P2, ...)`.
- Commit locally after each green task on `claude/par-p1-inputs-c917fe`; never push;
  keep `docs/superpowers/plans/par-p1-log.md` current.

## Review focus

1. A policy failing eligibility (entry age 58, the workbook's demonstration policy 20) is
   rejected by `avk check` with an error naming the policy and the rule. Task 4.
2. Total premiums paid that disagree with instalments paid x instalment → error. Task 4.
3. A paid-up policy that has not paid the regime's paid-up years → error. Task 4.
4. Regenerating the demo leaves every existing product's files and saved results
   unchanged. Task 6.
5. `par_fund_curves.par_fund_return` disagreeing with the expected net return of
   `par_fund_mix` → error (the central path is the fund mix's). Task 3.

---

## File map

| File | Responsibility |
|---|---|
| `src/avk/model/lang.py` | `ParticipatingProduct(Product)` family with seven abstract ports |
| `src/avk/products/participating/__init__.py` | package docstring |
| `src/avk/products/participating/bindings.py` | code, table names, status codes, regimes, codes, policy columns, parameter names |
| `src/avk/products/participating/features.py` | `FieldRule` catalogues of every keyed and year-key table (reuses UL `FieldRule`, `check_rules`) |
| `src/avk/products/participating/validation.py` | `ParticipatingPolicyValidator`, `check_tables`, `check_policies_against_tables` |
| `src/avk/products/participating/preparation.py` | `ParticipatingModelPointAdapter` |
| `src/avk/products/participating/time.py` | formula module: the two clocks and the flags (design 5.5) |
| `src/avk/products/participating/formulas.py` | the field contract `FIELDS`; skeleton `Participating` with every binding |
| `src/avk/products/participating/factory.py` | `ParticipatingFactory` |
| `src/avk/products/participating/output_columns.py` | skeleton output entries |
| `src/avk/inputs/public_formats.py`, `registry.py` | `avk_calendar_key_v1`; `BUILTIN_FORMATS` entries for every PAR table |
| `src/avk/products/registry.py` | register `ParticipatingFactory` |
| `src/avk/demo/participating.py`, `participating_book.py`, `generate.py` | invented basis, book generator, CLI choice |
| `pyproject.toml` | mypy override and import-linter edges for `participating.time` |
| `docs/products/participating.md`, `docs/inputs/public-formats.md`, `README.md`, `CHANGELOG.md`, `docs/reference/*` | documentation |
| `tests/participating/test_*.py` | new tests |

## Interfaces fixed by this plan (P2a to P4 read them exactly)

### Family ports (`avk.model.lang`)

```python
class ParticipatingProduct(Product):
    (
        premium_income,
        acquisition_cost,
        expense_outgo,
        benefit_outgo,
    )
    guaranteed_benefit, asset_share, coverage_units  # abstract (self, t) -> float
```

The P1 skeleton derives from `Product` (as UL P1 did); P2a switches the composition to
`ParticipatingProduct` once it implements the ports (the compiler refuses a composition
that leaves a family port unimplemented).

### Constants (`bindings.py`)

```python
CODE = "PARTICIPATING"
POLICY_TABLE = "policies_par"
BASES = ("reserving", "be", "mc")
STATUS_IN_FORCE, STATUS_PAID_UP, STATUS_REVIVED = 0, 1, 2
REGIME_IRDAI_2024 = "IRDAI_2024"
PREMIUM_FREQUENCIES = (1, 2, 4, 12)
GENDER_CODES = {"M": 0, "F": 1}
SMOKER_CODES = {"NS": 0, "S": 1}
MEASUREMENT_MODELS = ("VFA",)
```

### Policy table `policies_par` (every column required; one row per policy)

| Group | Column | Type and rule |
|---|---|---|
| Keys | Policy Number | text, unique |
| | Product Code | `PARTICIPATING` |
| | Product Variant | text, a key of `par_variants` (exact) |
| | Valuation Date | date, equals the run's |
| Contract | Policy Start Date | date, not after the valuation date |
| | Policy Term (Years) | integer |
| | Premium Payment Term (Years) | integer |
| | Premium Frequency | 1, 2, 4 or 12 |
| | Annualised Premium | amount, before the modal factor |
| | Sum Assured | amount (basic sum assured) |
| | Distribution Channel | nonnegative integer (keys the channel tables) |
| | Currency | text, one per run |
| Life | Date of Birth | date |
| | Age at Policy Start | integer, completed years from birth to start |
| | Gender | `M` or `F` |
| | Smoking Status | `NS` or `S` |
| | Underwriting Class | nonnegative integer (0 standard; carried, not read) |
| | EMR | positive multiple of the table rate |
| | Flat Extra | nonnegative, per mille of sum at risk a year |
| | Flat Extra Term (Years) | nonnegative integer |
| Status | Policy Status | 0 in force (premium paying, or fully paid under a limited term), 1 reduced paid-up, 2 revived (projected as in force) |
| | Status Date | date the status began (status 1: premiums ceased; status 2: premiums first went unpaid) |
| | Revival Date | date; required for status 2, empty otherwise |
| | Paid Up Sum Assured | amount; status 1: `SA x Instalments Paid / instalments payable`; else 0 |
| History | Premiums Paid To Date | amount, `Instalments Paid x instalment` |
| | Instalments Paid | nonnegative integer |
| | Vested Reversionary Bonus | amount |
| | Opening Asset Share | amount |
| | Asset Share Scaling | positive; 1 unless the opening asset share was deliberately scaled (audit only) |
| IFRS 17 | Portfolio | text |
| | Issue Cohort | integer year |
| | Profitability Group | 0, 1 or 2 |
| | Transition Approach | 0, 1 or 2 |
| | Measurement Model | `VFA` |
| | Legal Entity | text |

Derived: duration in months = whole months from Policy Start Date to the valuation date
(`12 x years + months`, less one when the valuation day of month precedes the start day):
0 for new business issued at the valuation date (the workbook's convention; UL counts the start
month as 1). Gap = `12 / frequency`; instalment = `AP x modal factor / frequency`;
instalments payable = `frequency x PPT`.

### Product and regulation tables

| Logical table | Format | Key | Fields |
|---|---|---|---|
| `par_variants` | `avk_ul_keyed_v1` | Product Variant | below |
| `par_bonus_rates` | `avk_ul_keyed_v1` | Product Variant | below |
| `par_regulation` | `avk_ul_keyed_v1` | regime code | below |
| `par_fund_mix` | `avk_ul_keyed_v1` | asset class | weight, expected_return, volatility, is_equity |
| `par_bonus_scales` | `avk_ul_year_key_v1` | year = completed policy years (1..), key = variant_id | terminal_in_force, terminal_paid_up |
| `par_gsv_scales` | `avk_ul_year_key_v1` | year = policy year (1..), key = regime_id | premium_rate |
| `par_declared_rates` | `avk_calendar_key_v1` (new) | year = declaration (calendar) year, key = variant_id | declared_rate |
| `par_fund_curves` | `avk_curves_v1` | projection year | par_fund_return, expense_inflation_add (annual) |
| `par_spot_rates` | `avk_curves_v1` | term in whole years | risk_free, ifrs17 (annual spot) |
| `lapse_rates_par` | `avk_lapse_v1` | policy year, channel | annual discontinuance (last year is the ultimate rate) |
| `commissions_par` | `avk_commission_v1` | policy year, channel | commission rate of the premium |
| `mortality`, `interest_rates`, `product_parameters` | shared | | |

`par_variants` fields: variant_id (int ≥ 0, unique), regime_id (int, in `par_regulation`),
benefit_form {1 endowment}, min_entry_age, max_entry_age, max_maturity_age, min_term,
max_term (integers), limited_ppt_1..limited_ppt_4 (integer ≥ 0; 0 = not offered),
min_sum_assured, min_premium_annual, min_premium_half_yearly, min_premium_quarterly,
min_premium_monthly (amounts), modal_factor_annual, modal_factor_half_yearly,
modal_factor_quarterly, modal_factor_monthly (> 0), interim_bonus_on {0,1},
terminal_bonus_first_year (int ≥ 1), bonus_sv_first_year (int ≥ 1), bonus_sv_start_rate,
bonus_sv_maturity_rate ([0,1]), ssv_basis {0 asset share, 1 PV of paid-up benefits, 2 the
greater}.

`par_bonus_rates` fields: rate_reserving, rate_be, rate_mc ([0,1)), payout_target (> 0),
bonus_mode {0 declared, 1 derived}, estate_absorbs {0 shareholder, 1 estate},
coverage_unit_basis {0 SA on death + vested, 1 including expected terminal bonus}.

`par_regulation` fields: regime_id (int, unique), death_multiple_1 (from entry age 0),
death_multiple_age_2, death_multiple_2, death_multiple_age_3, death_multiple_3 (three
bands by entry age; equal multiples mean no split), death_premium_floor (1.05),
paid_up_years (int), revival_years (int), policyholder_share ((0,1]), shareholder_fraction
(= (1 − share) / share within 1e-12), solvency_factor_reserve, solvency_factor_sum_at_risk,
control_level (≥ 1), reserve_floor (≥ 0), gsv_prescribed_years (int ≥ 1; the scale's
years 1..n are prescribed), gsv_final_rate ([0,1]), gsv_final_years (int ≥ 1).

GSV premium scale by policy year y for term n (P = gsv_prescribed_years, F =
gsv_final_years, g = gsv_final_rate, s = `par_gsv_scales.premium_rate`):
`s(y)` for y ≤ P; g for y ≥ n − F + 1; else `s(P) + (g − s(P)) x (y − P) / max(n − F − P, 1)`.

`product_parameters` column `PARTICIPATING`: mortality_experience_pct,
female_setback_years, smoker_loading, reserving_margin_mortality, paid_up_surrender_rate,
cash_take_up, reserving_margin_lapse (signed), acquisition_expense_fixed,
acquisition_expense_pct_ap, maintenance_expense_pa, claim_expense, expense_inflation,
pricing_expense_uplift, reserving_margin_expense, reserving_margin_inflation,
valuation_rate, investment_expense, tax_rate, hurdle_rate, ifrs17_coc_rate,
ifrs17_ra_discount_rate, contingency_rate, ssv_comparator_rate,
opening_estate_per_policy, opening_estate_pct_reserve, historic_fund_return,
stress_mortality_level, stress_mortality_catastrophe, stress_lapse_up, stress_lapse_down,
stress_expense_level, stress_expense_inflation, stress_equity, stress_interest_up,
stress_interest_down.

### Scenario variables

`roi`, `vroi`, `reference_forward` (`interest_rates`, as Term), `par_fund_return` and
`expense_inflation_add` (`par_fund_curves`), all `lag` 1 month: monthly effective, zero at
t = 0. `par_fund_return` deterministic = `(1 + Σ w r − investment_expense)^(1/12) − 1`
(the curve must equal the fund mix's net return each year). `expense_inflation_add` is the
monthly-effective equivalent of the annual addition (annual = `(1 + x)^12 − 1`).

### Prepared model-point fields (`formulas.FIELDS`; P2a reads `self.policy.<name>`)

- Policy: Variant_Id, Regime_Id, Duration_in_Months, Age_at_Entry, Gender_Code (0 M, 1 F),
  Smoker_Code (0 NS, 1 S), Mortality_Column (0: the male column, the female setback is a
  formula), Distribution_Channel, Policy_Term, Premium_Payment_Term, Policy_Term_Months,
  Premium_Term_Months, Premium_Frequency, Instalment_Gap, Modal_Factor,
  Annualised_Premium, Instalment_Premium, Instalments_Payable, Sum_Assured, EMR,
  Flat_Extra, Flat_Extra_Term_Months, Policy_Status, Is_Paid_Up, Is_Revived,
  Paid_Up_Sum_Assured, Paid_Up_Proportion, Premiums_Paid_To_Date, Instalments_Paid,
  Vested_Bonus, Opening_Asset_Share, Asset_Share_Scaling, Death_Benefit_Multiple.
- `V_<field>` for every `par_variants` field except variant_id and regime_id.
- `B_<field>` for every `par_bonus_rates` field.
- `R_<field>` for every `par_regulation` field except regime_id and the death-multiple
  band fields (resolved into Death_Benefit_Multiple by entry age).
- Fund: F_equity_weight (Σ weight of is_equity rows), F_expected_return (Σ w r, gross of
  the investment expense; the net return is a formula with `investment_expense`).

Integers (Int64): ids, codes, terms, months, counts, Gender_Code, Smoker_Code,
Mortality_Column, Is_Paid_Up, Is_Revived. Policy_Status is Float64 (as UL). Everything
else Float64.

### Skeleton columns (`time.py`, design 5.5)

`policy_month` = Duration_in_Months + t; `policy_year` = 0 at m = 0, else (m − 1) // 12 + 1;
`completed_years` = m // 12; `age` = Age_at_Entry + max(0, (m − 1) // 12);
`in_projection` = 0 < m ≤ term months; `premium_due` = t > 0 and m ≤ PPT months and
(m − 1) % gap = 0 and not paid-up; `bonus_vests` = t > 0 and m > 0 and m % 12 = 0 and
m ≤ term months and not paid-up; `maturity` = m = term months. Flags are 0/1 floats.
Output entries (basis-independent): `time_in_projection`, `time_premium_due`,
`time_bonus_vests`, `time_maturity` (aggregate counts and seriatim).

---

### Task 1: Family, constants and field catalogue

**Files:** `src/avk/model/lang.py`; `bindings.py`, `features.py`, `__init__.py`; test
`tests/participating/test_catalogue.py`.

- [ ] Tests: ports are abstract on `ParticipatingProduct` and a composition missing one
  raises `family port ParticipatingProduct.<port> is not implemented`; rule names unique
  per table; `check_rules` on every catalogue accepts boundary values and flags each kind
  of breach; field spellings equal `field_name(name)`.
- [ ] Run: fail. Implement. Run: pass. Commit `feat(par): family ports, constants and field catalogue`.

### Task 2: Public formats

**Files:** `public_formats.py` (`calendar_key` = `avk_calendar_key_v1`), `registry.py`,
`docs/inputs/public-formats.md`; test `tests/participating/test_formats.py`.

`calendar_key(frame, spec)`: columns year,key,field,value; one declared field; years
consecutive integers (any start); keys nonnegative integers; complete rectangle; axes
`(integer_axis("calendar_year", first_year, n, rule), key_axis("key", keys))`.

- [ ] Tests: round trip; non-consecutive years, missing combination, Boolean, non-finite,
  two fields selected, negative key → errors. Every PAR table resolves to its format.
- [ ] Implement. Run tests and `uv run pytest tests/regression -q -k "format or input"`.
  Commit `feat(inputs): participating table formats`.

### Task 3: Table rules (`check_tables`)

**Files:** `validation.py` (table part); test `tests/participating/test_tables.py`.

Rules (one test each, exact message): field rules of every catalogue; variant_id and
regime_id unique; regime_id exists; `par_bonus_rates` keys equal `par_variants` keys;
year-key keys equal the ids (bonus scales, GSV scales, declared rates); min ≤ max for ages
and terms; limited terms below max_term; death-multiple ages 0 < age_2 ≤ age_3;
shareholder_fraction = (1 − share)/share; GSV table holds at least gsv_prescribed_years
years; bonus scales cover every completed year up to max_term; terminal scales nil below
terminal_bonus_first_year; fund weights sum to 1 within 1e-12; `par_fund_return` equals the
mix's net return within 1e-12 each year.

- [ ] Tests on the demo tables mutated one rule at a time. Implement. Commit.

### Task 4: Policy validation

**Files:** `validation.py` (policy part); `tests/participating/conftest.py` (valid book
covering the statuses); test `tests/participating/test_validation.py`.

Rules (one test each): columns present; values non-null except Revival Date; numbers
finite; dates parse; Policy Number unique; Product Code; one Currency; Gender; Smoking
Status; Measurement Model; integer columns; code columns; amounts nonnegative; EMR and
Asset Share Scaling positive; Valuation Date equals the run's; Start ≤ Status Date ≤
valuation; Age at Policy Start from the dates; Revival Date iff status 2 and Status Date ≤
Revival Date ≤ valuation; matured before the valuation date. Against tables
(`check_policies_against_tables`): variant exists; entry age within limits; maturity age;
term within limits; PPT equal to the term or an offered limited term below it; sum
assured minimum; premium minimum for the mode; Premiums Paid To Date = Instalments Paid x
instalment (1e-9 relative, 0.01 absolute); Instalments Paid = instalments due to date
(`min(ceil(duration / gap), payable)`) for statuses 0 and 2, fewer for status 1; paid-up
only after paid_up_years of premiums; Paid Up Sum Assured = SA x paid / payable for status
1 (same tolerance), 0 otherwise; revival within revival_years of Status Date; a policy at
duration 0 carries no vested bonus or asset share. Each policy-level message names the
policies. The workbook's policy 20 shape (entry 58, term 20) fails two named rules.

- [ ] Write tests, fail, implement vectorised, pass. Commit.

### Task 5: Preparation

**Files:** `preparation.py`, `formulas.py` (FIELDS); test `tests/participating/test_preparation.py`.

- [ ] Tests: hand-computed fields for annual, half-yearly, quarterly, monthly, limited
  pay, paid-up and revived policies; Death_Benefit_Multiple by entry-age band (three
  bands); V_/B_/R_/F_ fields; dtypes; Parquet in batches equals CSV.
- [ ] Implement with polars joins. Commit.

### Task 6: Skeleton, factory, registration, demo

**Files:** `time.py`, `formulas.py`, `factory.py`, `output_columns.py`, product registry,
`pyproject.toml`, `src/avk/demo/participating.py`, `participating_book.py`, `generate.py`;
tests `tests/participating/test_skeleton_run.py`, `test_demo.py`.

Demo basis (invented): two variants (`PAR_ENDOWMENT` id 0, regular and limited 5/7/10/12;
`PAR_ENDOWMENT_PLUS` id 1, limited 5/10, a richer terminal scale, ssv_basis 2), regime
`IRDAI_2024` (regulatory constants as published: 7x, 105%, two years, five years, 90:10,
4% and 0.3%, 150%, GSV 0/30/35/50/50/50/50 then grading to 90%), invented company limits,
modal factors, scales, declared history 2000–2025, fund mix, curves, rates and parameters.

Book (vectorised, seed `[seed, 6]`): the first 24 rows are fixed archetypes covering design
5.18 (new business, 105% floor, 7x floor, completed years 9 and 11, limited pay after its
term, paid-up early and late, duration 18 months, the SSV crossover, maximum entry age,
minimum age with maximum term, monthly mode, asset share scaled below and above the
guarantee, revived); the rest random within the eligibility limits. Opening vested bonus
compounds the declared rate of each anniversary's calendar year; opening asset share
accumulates each instalment net of commission and expenses at `historic_fund_return`,
less acquisition at issue; then x Asset Share Scaling. `invalid_policies.csv` holds one
record per eligibility rule (not referenced by any config).

- [ ] Tests: `avk compile PARTICIPATING`; generated demo passes `avk check`; `avk run`
  writes the four flags whose step-1 sums match hand counts from the book; other run
  types rejected (`PARTICIPATING supports the Valuation run type only`); generation is
  deterministic; existing products' files unchanged; every invalid record fails its rule.
- [ ] Regenerate `examples/demo/basis` (new PAR files, appended parameter rows only).
  Commit `feat(par): skeleton product, factory and demo`.

### Task 7: Documentation

`docs/products/participating.md` (inputs, tables, fields, validation rules, status codes,
regimes, verification status of each prescribed constant), README product list, CHANGELOG,
regenerated `docs/reference`. Every CLAUDE.md check; summary in the log. Commit.

### Task 8: Private reconciliation inputs (outside the repository)

`C:\avkwt\_ref\par\recon\build_inputs.py` reads the workbook extracts and writes the 20
policies (`policies_par.csv`, valuation date 2026-03-31, start dates from the durations)
and the workbook's basis in these formats (`basis\`), plus a `valuation.json`. Policy 20
goes to `policies_par_invalid.csv`. Run `avk check` on the result. Never committed.

## Done when

All tasks committed, every project check passes, saved results unchanged, and
`par-p1-log.md` lists decisions and open points for P2a.
