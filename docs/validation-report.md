# Validation report

Use this page to decide how far to trust a figure from AVK, and what to check yourself. Find your
product, run and basis in the tables. Where the **Second calculation** column shows a dash, compare
AVK with your own model before you rely on the figure.

## What was checked, and how

| Check | What it means |
| --- | --- |
| Second calculation | A separate calculator works the same policies out from the same input tables. It shares no code with the projection. The two must agree within the tolerances used for saved results. |
| Known answer | A published value, a closed formula or a case worked by hand. |
| Identity | Figures that must balance: every life is somewhere, a month opens where the last one closed, a named case equals a run on the changed table. |
| Limit case | An extreme with a known result, such as no interest, or a projection longer than the longest policy. |
| Order and split | The order of the policies changes no figure, and two halves of a book add up to the whole. |
| Saved table | Approved results of the invented demo book, which must not move unnoticed. A saved table shows that a figure has not changed, not that it is right. |

The identities, limit cases and order checks of the valuation run on small random books of all 11
products. They held on six different random books of each product (25 December 2026). To repeat that, set
`AVK_BOOK_SEEDS=11,12,13,14,15,16` and run `pytest tests/validation/test_properties.py`. A rule that
does not apply to a product is skipped.

## Published examples

| Source | What AVK was asked | Result |
| --- | --- | --- |
| [IFRS 17 Illustrative Examples](https://www.ifrs.org/content/dam/ifrs/publications/html-standards/english/2025/issued/ifrs17-ie.html), Example 1 | Present value, contractual service margin and loss at first recognition, for the profitable and the onerous group | Agrees to the whole currency units printed |
| [Society of Actuaries, Exam FAM tables](https://www.soa.org/globalassets/assets/files/edu/2024/fall/2024-10-exam-fam-tables.pdf), Standard Ultimate Life Table at 5% | Annuities-due and pure endowments of 10 and 20 years at ages 30, 45 and 60 | Agrees to every decimal printed |

The IFRS 17 example goes through the measurement functions with yearly steps. The life table goes
through a complete Term run.

## Faults found

These faults were found by the second calculation and are mended. The maintainer approved the change
of figures. Each has a test in `tests/validation/test_known_faults.py` that keeps it mended. The
effects were measured on the invented demo book of 10,000 policies, and no test repeats them.

| Fault | Smallest case | Effect on the demo book |
| --- | --- | --- |
| The current IFRS 17 curve `ifrs_current` gave no interest in its first months: one month at a 31 December valuation, seven at 30 June. | 1,000 due after 12 months at 3.7% is worth 964.32. AVK gave 967.24 at 31 December and 984.98 at 30 June. | Term best estimate at the current rate: 128,144 of 42,388,617 (0.30%) at 31 December, and 1,011,734 of 51,391,121 (1.97%) at 30 June. Credit life and the riders move by similar shares. |
| The premium share of the IFRS 17 renewal expense missed the first projected month, and later followed years counted from the valuation date. Yearly premiums were not affected. | A premium of 40 due in month 1, with a share of 1.5%, costs 0.60. AVK charged nothing. | None, because the demo book pays yearly. With monthly premiums, 15,383 (0.03%) for Term and 10,407 (0.07%) for the critical illness rider. |
| Term did not use `Reinsurance Retention Limit proportion`. Credit life and the riders did. | Cover of 100,000, a retention of 60,000 and a proportion of 0.75 cede 30,000. AVK ceded 40,000. | Cover ceded in month 1 was 928,222,360 and is a quarter lower. The reserve held after reinsurance in month 1 rises by 86,628 (2.4%). The required solvency capital of month 1 rises by 156,901 (6.0%). The value of in-force business rises by 6,674 (0.02%) at the valuation date and by 76,575 (0.17%) in month 1, and the stress capital by 2,464 (0.01%). |

Term also asks for 17 settings that no formula reads, among them `Setback in years`,
`Use Male Mortality for Female`, `IFRS 17 RA Ratio` and the operational risk charges. No figure
depends on them. `avk check` warns by name about each one that is set, and
`test_a_setting_moves_a_figure_or_is_reported` holds the engine to that.

Two more points are choices, not faults, and you should know them. The IFRS 17 claim expense of the
five protection products is an amount per death and does not depend on the sum assured. A named case
moves the reserving basis of every product except participating, where it moves the best estimate and
leaves the reserving basis alone.

### A choice that was changed: who pays for the opening reserve

Until this change, term, credit life and the three riders charged the whole opening reserve to the first
month, as if a policy that is years old set it up then. That month showed a loss that nobody made. Now
a policy that has started by the valuation date brings its reserve, and the reserve earns interest in
the first month. A policy that starts later still pays for its own first reserve. The maintainer
approved the change of figures. The value of future profits at the valuation date (projection step 0),
for the invented demo of 10,000 policies:

| Product | Before | After |
| --- | ---: | ---: |
| Term | 32,735,947 | 35,067,104 |
| Credit life | -1,996,796 | 9,999,911 |
| Accidental death rider | 11,090,376 | 12,688,534 |
| Critical illness rider | 13,380,019 | 21,171,941 |
| Disability rider | 16,930,876 | 21,036,701 |

An IFRS 17 run shows the same values. The profit of month 1 and total profit rise with them. The rows
after month 1, the reserve per policy, the required solvency capital, the stress capital and every
IFRS 17 measure do not move. The reserve that a policy brings is the net reserve with the floors that
month 1 has: the unearned premium, and for credit life the surrender value. The independent calculators
follow the same rule, and `tests/validation/test_opening_reserve.py` works one policy in force and one
new policy by hand.

Savings and universal life also hold the opening reserve from the valuation date, but for every policy,
also one that starts later. Unit-linked still charges its non-unit reserve to the first month.

## What is not proven

- **An interest case of a participating run.** Deaths, lapses, expenses, inflation and share prices
  have a second calculation as named cases. A change of the interest curve has one only in the
  stress capital run.
- **Solvency capital, and the value after its cost,** for the products listed in
  [Reference cases](reference-cases.md). For credit life and the riders the calculators go on to
  profit, tax and the value of future profits. For the others they stop at the reserve, the cash flows
  and the best estimate. For Term all these figures have a second calculation, in the base run and in
  four named cases.
- **Your method and basis.** The checks show that AVK does the arithmetic it describes. They do not
  show that a method meets a regulation or suits a company. Nobody has signed them.
- **Real data.** Every policy and rate used here is invented.
- **Other models.** No comparison with another open or commercial model has been made. Models that
  place cash flows at other points in the month need an agreed timing first.

## The matrix

A script builds these tables from the list of tests, the saved results and the runs that AVK offers.
A test fails when a table is out of date. To rebuild them, run
`python tests/validation/evidence.py`.

<!-- matrix: start -->

AVK offers 112 combinations of product, run and basis. A second calculation
covers 112 of them. A number is the count of tests or saved books, a dash is a gap.

### ACCIDENTAL_DEATH_RIDER

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | - | 5 | 1 | 2 | 2 |
| Valuation | be | 1 | 1 | 5 | 2 | 2 | 2 |
| Cases | reserving | 1 | - | - | - | - | 2 |
| Cases | be | 1 | - | - | - | - | 2 |
| StressCapital | be | 1 | - | - | - | 1 | 2 |
| IFRS17 | be | 2 | 1 | 2 | - | 1 | 2 |
| IFRS17 roll-forward | be | 1 | - | - | - | - | 2 |
| TechnicalProvisions | be | 1 | - | - | - | - | - |
| SolvencyII | be | 2 | - | - | - | - | - |

### CREDIT_LIFE

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | 1 | 4 | 1 | 2 | 2 |
| Valuation | be | 1 | 1 | 4 | 2 | 2 | 2 |
| Cases | reserving | 1 | - | - | - | - | 2 |
| Cases | be | 1 | - | - | - | - | 2 |
| StressCapital | be | 1 | - | - | - | 1 | 2 |
| IFRS17 | be | 2 | 1 | 1 | - | 1 | 2 |
| IFRS17 roll-forward | be | 1 | - | - | - | - | 2 |
| TechnicalProvisions | be | 1 | - | - | - | - | - |
| SolvencyII | be | 2 | - | - | - | - | - |

### CRITICAL_ILLNESS_RIDER

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | - | 5 | 1 | 2 | 2 |
| Valuation | be | 1 | - | 5 | 2 | 2 | 2 |
| Cases | reserving | 1 | - | - | - | - | 2 |
| Cases | be | 1 | - | - | - | - | 2 |
| StressCapital | be | 1 | - | - | - | 1 | 2 |
| IFRS17 | be | 2 | 1 | 2 | - | 1 | 2 |
| IFRS17 roll-forward | be | 1 | - | - | - | - | 2 |
| TechnicalProvisions | be | 1 | - | - | - | - | - |
| SolvencyII | be | 2 | - | - | - | - | - |

### DEFERRED_ANNUITY

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | 1 | 5 | 1 | 2 | 1 |
| Valuation | be | 1 | 1 | 5 | 3 | 2 | 1 |
| Cases | reserving | 1 | - | - | - | - | 1 |
| Cases | be | 1 | - | - | - | - | 1 |
| SolvencyII | be | 2 | - | - | - | - | - |

### DISABILITY_RIDER

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | - | 5 | 1 | 2 | 2 |
| Valuation | be | 1 | - | 5 | 2 | 2 | 2 |
| Cases | reserving | 1 | - | - | - | - | 2 |
| Cases | be | 1 | - | - | - | - | 2 |
| StressCapital | be | 1 | - | - | - | 1 | 2 |
| IFRS17 | be | 2 | 1 | 2 | - | 1 | 2 |
| IFRS17 roll-forward | be | 1 | - | - | - | - | 2 |
| TechnicalProvisions | be | 1 | - | - | - | - | - |
| SolvencyII | be | 2 | - | - | - | - | - |

### IMMEDIATE_ANNUITY

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | 1 | 4 | 1 | 2 | 1 |
| Valuation | be | 1 | 1 | 4 | 3 | 2 | 1 |
| Cases | reserving | 1 | - | - | - | - | 1 |
| Cases | be | 1 | - | - | - | - | 1 |
| SolvencyII | be | 2 | - | - | - | - | - |

### NONPAR_SAVINGS

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | - | 5 | 1 | 2 | 1 |
| Valuation | be | 1 | - | 5 | 2 | 2 | 1 |
| Cases | reserving | 1 | - | - | - | - | 1 |
| Cases | be | 1 | - | - | - | - | 1 |
| SolvencyII | be | 2 | - | - | - | - | - |

### PARTICIPATING

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | - | 4 | 1 | 2 | 1 |
| Valuation | be | 1 | 1 | 4 | 1 | 2 | 1 |
| Valuation | mc | 1 | - | 4 | 1 | 2 | 1 |
| Cases | reserving | 1 | - | - | - | - | - |
| Cases | be | 1 | - | 1 | - | - | - |
| Cases | mc | 1 | - | 1 | - | - | - |
| StressCapital | be | 1 | - | - | - | 1 | 1 |
| IFRS17 | be | 1 | - | 1 | - | 1 | 1 |
| IFRS17 roll-forward | be | 1 | - | - | - | - | - |
| SolvencyII | mc | 4 | - | - | - | - | - |

### TERM

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | 2 | 4 | 1 | 2 | 2 |
| Valuation | be | 1 | 3 | 4 | 3 | 2 | 2 |
| Cases | reserving | 1 | - | 1 | - | - | 2 |
| Cases | be | 1 | - | 1 | - | - | 2 |
| StressCapital | be | 1 | 1 | - | - | 1 | 2 |
| IFRS17 | be | 2 | 1 | 1 | - | 1 | 2 |
| IFRS17 roll-forward | be | 1 | - | 1 | - | - | 2 |
| TechnicalProvisions | be | 1 | - | 1 | - | - | - |
| SolvencyII | be | 2 | - | - | - | - | - |

### UNIT_LINKED

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | - | 2 | 1 | 2 | 1 |
| Valuation | be | 1 | - | 2 | 1 | 2 | 1 |
| Valuation | mc | 1 | - | 2 | 1 | 2 | 1 |
| StressCapital | mc | 1 | - | - | - | 1 | 1 |
| IFRS17 | mc | 2 | - | 1 | - | 1 | 1 |
| IFRS17 roll-forward | mc | 1 | - | 1 | - | - | 1 |
| SolvencyII | mc | 3 | 1 | - | - | - | - |

### UNIVERSAL_LIFE

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | 1 | 4 | 1 | 2 | 1 |
| Valuation | be | 1 | 1 | 4 | 2 | 2 | 1 |
| Cases | reserving | 1 | - | - | - | - | 1 |
| Cases | be | 1 | - | - | - | - | 1 |
| SolvencyII | be | 3 | - | - | - | - | - |

### US_FIXED_ANNUITY

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | - | - | - | - | - |
| Valuation | be | 1 | - | - | - | - | - |
| Cases | reserving | 1 | - | - | - | - | - |
| Cases | be | 1 | - | - | - | - | - |
| USAnnuityReserves | reserving | 1 | - | - | - | - | - |
| USGAAP | be | 2 | 1 | - | - | 1 | - |

### US_INCOME_ANNUITY

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 1 | - | - | - | - | - |
| Valuation | be | 1 | - | - | - | - | - |
| Cases | reserving | 1 | - | - | - | - | - |
| Cases | be | 1 | - | - | - | - | - |
| USAnnuityReserves | reserving | 1 | - | - | - | - | - |
| USGAAP | be | 1 | 2 | 1 | - | 1 | - |

### US_TERM

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 2 | 1 | - | - | - | - |
| Valuation | be | 1 | - | - | - | - | - |
| Cases | reserving | 1 | - | - | - | - | - |
| Cases | be | 1 | - | - | - | - | - |
| USReserves | reserving | 1 | - | - | - | - | - |
| USGAAP | be | 1 | 1 | 1 | 1 | 1 | - |

### US_UNIVERSAL_LIFE

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 2 | - | - | 1 | - | - |
| Valuation | be | 1 | - | - | - | - | - |
| Cases | reserving | 1 | - | - | - | - | - |
| Cases | be | 1 | - | - | - | - | - |
| USReserves | reserving | 1 | - | - | - | - | - |
| USGAAP | be | 2 | 3 | 1 | - | 1 | - |

### US_WHOLE_LIFE

| Run | Basis | Second calculation | Known answer | Identity | Limit case | Order and split | Saved table |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Valuation | reserving | 2 | 1 | - | - | - | - |
| Valuation | be | 1 | - | - | - | - | - |
| Cases | reserving | 1 | - | - | - | - | - |
| Cases | be | 1 | - | - | - | - | - |
| USReserves | reserving | 1 | - | - | - | - | - |
| USGAAP | be | 1 | 1 | - | - | 1 | - |

### The tests

| Check | Test |
| --- | --- |
| Known answer | `tests/us_gaap/test_accounts.py` `test_last_month` |
| Known answer | `tests/us_gaap/test_accounts.py` `test_load_and_surrender` |
| Identity | `tests/us_gaap/test_accounts.py` `test_mean_before_ratio` |
| Known answer | `tests/us_gaap/test_accounts.py` `test_account_movement` |
| Order and split | `tests/us_gaap/test_accounts.py` `test_account_batches` |
| Second calculation | `tests/us_gaap/test_second_us_gaap_accounts.py` `test_demo` |
| Second calculation | `tests/us_gaap/test_second_us_gaap_accounts.py` `test_examples` |
| Second calculation | `tests/us_gaap/test_second_us_gaap.py` `test_demo` |
| Known answer | `tests/us_gaap/test_gaap.py` `test_exit_and_replacement_movements` |
| Known answer | `tests/us_gaap/test_gaap.py` `test_level_mortality` |
| Known answer | `tests/us_gaap/test_gaap.py` `test_single_premium` |
| Known answer | `tests/us_gaap/test_gaap.py` `test_whole_life_limited_service` |
| Identity | `tests/us_gaap/test_gaap.py` `test_income_movement_and_no_expenses` |
| Limit case | `tests/us_gaap/test_gaap.py` `test_cap_floor_and_transition` |
| Identity | `tests/us_gaap/test_gaap.py` `test_split_and_movement` |
| Order and split | `tests/us_gaap/test_gaap.py` `test_threads_and_batches` |
| Second calculation | `tests/validation/test_term_valuation.py` `test_monthly_figures_of_each_policy_on_both_bases` |
| Second calculation | `tests/validation/test_term_valuation.py` `test_monthly_figures_of_a_case` |
| Second calculation | `tests/credit_life/test_reference_cases.py` `test_every_state_and_shock_on_both_bases` |
| Second calculation | `tests/riders/test_reference_cases.py` `test_every_state_and_shock_on_both_bases` |
| Second calculation | `tests/savings/test_reference_cases.py` `test_every_shock_on_both_bases` |
| Second calculation | `tests/universal_life/test_reference_cases.py` `test_every_state_and_shock_on_both_bases` |
| Second calculation | `tests/immediate_annuity/test_reference_cases.py` `test_every_state_and_shock_on_both_bases` |
| Second calculation | `tests/unit_linked/test_oracle.py` `test_oracle_reconciles_every_output_column` |
| Second calculation | `tests/participating/test_kernel_parity_p2b.py` `test_valuation_matches_oracle` |
| Second calculation | `tests/participating/test_named_cases.py` `test_a_named_case_matches_the_independent_model` |
| Second calculation | `tests/us/test_us_life.py` `test_projection_matches_the_second_projection` |
| Second calculation | `tests/us/test_us_life.py` `test_reserve_matches_the_second_calculation` |
| Second calculation | `tests/us/test_us_life.py` `test_a_named_case_matches_the_second_projection` |
| Second calculation | `tests/us/test_us_annuity.py` `test_annuity_matches_the_second_calculation` |
| Second calculation | `tests/us/test_us_annuity.py` `test_a_named_case_matches_the_second_projection` |
| Second calculation | `tests/us/test_us_reserves.py` `test_reserves_match_the_second_calculation` |
| Second calculation | `tests/us/test_us_ulsg.py` `test_every_step_of_the_net_premium_reserve` |
| Second calculation | `tests/us/test_us_ulsg.py` `test_every_projected_month` |
| Second calculation | `tests/us/test_us_ulsg.py` `test_a_named_case_matches_the_second_projection` |
| Second calculation | `tests/us/test_us_ulsg.py` `test_every_reserve_of_the_group` |
| Limit case | `tests/us/test_us_ulsg.py` `test_the_cases_reach_what_they_name` |
| Second calculation | `tests/us/test_us_vm22.py` `test_every_amount_matches_the_second_calculation` |
| Known answer | `tests/us/test_published_examples.py` `test_term_example_of_the_soa_smaller_insurance_company_section` |
| Known answer | `tests/us/test_published_examples.py` `test_modified_premium_example_of_an_insurance_textbook` |
| Second calculation | `tests/solvency_ii/test_best_estimate.py` `test_every_product_agrees_with_the_second_calculation` |
| Second calculation | `tests/solvency_ii/test_requirement.py` `test_every_figure_agrees_with_the_second_calculation` |
| Second calculation | `tests/solvency_ii/test_second_time_value.py` `test_whole_run` |
| Second calculation | `tests/solvency_ii/test_second_time_value.py` `test_participating_months` |
| Known answer | `tests/solvency_ii/test_second_time_value.py` `test_bond` |
| Second calculation | `tests/validation/test_stress_capital.py` `test_capital_of_each_policy_and_of_the_book` |
| Second calculation | `tests/unit_linked/test_oracle_capital.py` `test_oracle_stress_capital` |
| Second calculation | `tests/participating/test_stress_capital.py` `test_participating_stress_and_two_stage_run` |
| Second calculation | `tests/validation/test_general_measurement.py` `test_monthly_cash_flows_and_present_values` |
| Second calculation | `tests/validation/test_general_measurement.py` `test_first_recognition_and_groups` |
| Second calculation | `tests/unit_linked/test_oracle_ifrs17.py` `test_oracle_in_force_vfa_excludes_residual_credits_from_external_cashflows` |
| Second calculation | `tests/unit_linked/test_ifrs17_recognition.py` `test_recognition_balances_match_scalar_issue_cashflows` |
| Second calculation | `tests/participating/test_kernel_parity_p4.py` `test_ifrs17_live_parity` |
| Second calculation | `tests/validation/test_general_measurement.py` `test_roll_forward_with_new_business_leavers_and_new_assumptions` |
| Second calculation | `tests/validation/test_variable_fee.py` `test_groups_move_as_the_policies_say` |
| Second calculation | `tests/validation/test_other_runs.py` `test_technical_provisions_of_each_group` |
| Known answer | `tests/validation/test_opening_reserve.py` `test_a_policy_in_force_brings_its_reserve` |
| Known answer | `tests/validation/test_opening_reserve.py` `test_a_policy_that_starts_later_pays_for_its_first_reserve` |
| Identity | `tests/validation/test_opening_reserve.py` `test_an_ifrs_17_run_shows_the_same_profit_and_value` |
| Known answer | `tests/validation/test_start_dates.py` `test_nobody_dies_of_a_catastrophe_before_the_cover_starts` |
| Known answer | `tests/validation/test_start_dates.py` `test_a_rider_that_starts_on_the_31st_pays_in_its_first_month` |
| Identity | `tests/validation/test_start_dates.py` `test_at_a_month_end_the_day_of_the_start_does_not_count` |
| Known answer | `tests/validation/test_published_examples.py` `test_standard_ultimate_life_table_annuities_and_endowments` |
| Known answer | `tests/validation/test_published_examples.py` `test_ifrs17_example_1_first_recognition` |
| Known answer | `tests/savings/test_deferred.py` `test_guarantee_only_contract_is_a_certain_annuity` |
| Known answer | `tests/immediate_annuity/test_acceptance.py` `test_twelve_guaranteed_arrears_payments` |
| Known answer | `tests/universal_life/test_ledger.py` `test_hand_reconciled_year` |
| Known answer | `tests/regression/test_credit_life_outstanding_loan.py` `test_no_interest_example_opens_at_75000` |
| Known answer | `tests/participating/test_capital_profit.py` `test_held_capital_and_discounted_profit` |
| Identity | `tests/validation/test_properties.py` `test_every_life_is_somewhere` |
| Identity | `tests/validation/test_properties.py` `test_the_next_month_opens_where_the_last_one_closed` |
| Identity | `tests/validation/test_properties.py` `test_the_account_ledger_closes` |
| Identity | `tests/validation/test_properties.py` `test_a_book_written_twice_doubles_the_totals` |
| Identity | `tests/validation/test_properties.py` `test_amounts_twice_as_large_double_the_benefits` |
| Identity | `tests/validation/test_other_runs.py` `test_a_named_case_equals_a_run_on_the_changed_table` |
| Identity | `tests/unit_linked/test_ifrs17_vfa.py` `test_vfa_identity` |
| Identity | `tests/participating/test_ifrs17_columns.py` `test_ifrs17_identities` |
| Identity | `tests/runs/test_measurement_paths.py` `test_rollforward_movements_reconcile_for_every_group_and_the_total` |
| Identity | `tests/unit_linked/test_ifrs17_rollforward.py` `test_six_month_rollforward_balances_and_service` |
| Identity | `tests/runs/test_technical_provisions.py` `test_pooled_capital_and_margin_are_the_stress_capital_run` |
| Limit case | `tests/validation/test_properties.py` `test_a_longer_projection_adds_nothing` |
| Limit case | `tests/validation/test_properties.py` `test_without_interest_a_present_value_is_a_plain_sum` |
| Limit case | `tests/validation/test_properties.py` `test_a_higher_death_rate_moves_the_liability_the_right_way` |
| Order and split | `tests/validation/test_properties.py` `test_the_order_of_the_policies_changes_no_figure` |
| Order and split | `tests/validation/test_properties.py` `test_two_halves_add_up_to_the_book` |
| Order and split | `tests/validation/test_other_runs.py` `test_the_order_of_the_policies_changes_no_group_or_total` |

<!-- matrix: end -->
