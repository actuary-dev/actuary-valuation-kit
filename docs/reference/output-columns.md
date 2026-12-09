# Output columns

Generated from product output schemas and the approved public reporting schemas.
Do not edit. Amount columns are in the input currency; rates are fractions.
See [output conventions](../output-conventions.md) before summing or taking ratios.
A source identifies the formula column; basis selects its evaluation assumptions.
Keys identify rows. Aggregates sum amounts; book ratios are documented below.
Seriatim is one selected-step row per policy; policy-month exports use the keys.

## ACCIDENTAL_DEATH_RIDER

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `Modal_Factor` | `modal_factor` | - | key |
| `decrements_adb_reserving` | `rider_event` | reserving | aggregate / policy-month |
| `decrements_deaths_reserving` | `deaths` | reserving | aggregate / policy-month |
| `decrements_lapses_reserving` | `lapses` | reserving | aggregate / policy-month |
| `decrements_lives_so_begin_reserving` | `lives_begin` | reserving | aggregate / policy-month |
| `decrements_lives_so_end_reserving` | `lives_end` | reserving | aggregate / policy-month |
| `decrements_maturities_reserving` | `maturities` | reserving | aggregate / policy-month |
| `cashflows_adb_benefit_reserving` | `adb_benefit` | reserving | aggregate / policy-month |
| `cashflows_claim_expenses_reserving` | `claim_expenses` | reserving | aggregate / policy-month |
| `cashflows_commissions_reserving` | `commissions` | reserving | aggregate / policy-month |
| `cashflows_discounted_cf_reserving_reserving` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `cashflows_discounted_cf_with_reins_reserving` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_initial_expense_reserving` | `initial_expense` | reserving | aggregate / policy-month |
| `cashflows_interest_on_cashflows_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cf_with_reinsurance_reserving` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_premiums_reserving` | `premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_premiums_reserving` | `reins_premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_recoveries_reserving` | `reins_recoveries` | reserving | aggregate / policy-month |
| `cashflows_reins_sum_assured_reserving` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `cashflows_renewal_expenses_reserving` | `renewal_expenses` | reserving | aggregate / policy-month |
| `cashflows_surrender_benefits_reserving` | `surrender_benefits` | reserving | aggregate / policy-month |
| `cashflows_upr_reserving` | `upr` | reserving | aggregate / policy-month |
| `decrements_adb_BE` | `rider_event` | be | aggregate / policy-month |
| `decrements_deaths_BE` | `deaths` | be | aggregate / policy-month |
| `decrements_lapses_BE` | `lapses` | be | aggregate / policy-month |
| `decrements_lives_so_begin_BE` | `lives_begin` | be | aggregate / policy-month |
| `decrements_lives_so_end_BE` | `lives_end` | be | aggregate / policy-month |
| `decrements_maturities_BE` | `maturities` | be | aggregate / policy-month |
| `cashflows_be_adb_benefit_BE` | `adb_benefit` | be | aggregate / policy-month |
| `cashflows_be_claim_expenses_BE` | `claim_expenses` | be | aggregate / policy-month |
| `cashflows_be_commissions_BE` | `commissions` | be | aggregate / policy-month |
| `cashflows_be_initial_expense_BE` | `initial_expense` | be | aggregate / policy-month |
| `cashflows_be_interest_on_cashflows_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_be_net_cf_BE` | `be_net_cf` | be | aggregate / policy-month |
| `cashflows_be_premiums_BE` | `premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_be_renewal_expenses_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `cashflows_be_reserves_BE` | `be_reserves` | be | aggregate / policy-month |
| `cashflows_be_surrender_benefits_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `cashflows_cost_of_capital_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `cashflows_gross_sar_BE` | `gross_sar` | be | aggregate / policy-month |
| `cashflows_increase_in_reserves_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `cashflows_increase_in_solvency_capital_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `cashflows_interest_on_reserves_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `cashflows_interest_on_solvency_capital_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `cashflows_net_cf_with_reinsurance_BE` | `net_cf_with_reinsurance` | be | aggregate / policy-month |
| `cashflows_net_profit_after_sm_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `cashflows_net_profit_before_sm_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `cashflows_net_sar_BE` | `net_sar` | be | aggregate / policy-month |
| `cashflows_profit_before_tax_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `cashflows_profit_transfer_BE` | `profit_transfer` | be | aggregate / policy-month |
| `cashflows_reins_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_reins_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_reins_sum_assured_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `cashflows_required_solvency_capital_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `cashflows_tax_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_bel_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_bel_pp_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_coc_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_fcc_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_ifrs_expense_capital_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_interest_on_cashflows_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_interest_on_reserve_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_interest_on_sm_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_net_cf_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_net_profit_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_profit_before_tax_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_profit_transfer_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_profit_transfer_interest_on_sm_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pv_premium_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_tax_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_tax_interest_on_sm_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_pv_premium_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_bel_BE` | `bel` | be | seriatim step 0 |
| `MCEV_fcc_BE` | `fcc` | be | seriatim step 0 |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | seriatim step 0 |
| `Annualised_premium` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_bel_pp_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## CREDIT_LIFE

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `Modal_Factor` | `modal_factor` | - | key |
| `decrements_deaths_reserving` | `deaths` | reserving | aggregate / policy-month |
| `decrements_lapses_reserving` | `lapses` | reserving | aggregate / policy-month |
| `decrements_lives_so_begin_reserving` | `lives_begin` | reserving | aggregate / policy-month |
| `decrements_lives_so_end_reserving` | `lives_end` | reserving | aggregate / policy-month |
| `decrements_maturities_reserving` | `maturities` | reserving | aggregate / policy-month |
| `cashflows_claim_expenses_reserving` | `claim_expenses` | reserving | aggregate / policy-month |
| `cashflows_commissions_reserving` | `commissions` | reserving | aggregate / policy-month |
| `cashflows_death_benefits_reserving` | `death_benefits` | reserving | aggregate / policy-month |
| `cashflows_discounted_cf_reserving_reserving` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `cashflows_discounted_cf_with_reins_reserving` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_initial_expense_reserving` | `initial_expense` | reserving | aggregate / policy-month |
| `cashflows_interest_on_cashflows_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cf_with_reinsurance_reserving` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_premiums_reserving` | `premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_premiums_reserving` | `reins_premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_recoveries_reserving` | `reins_recoveries` | reserving | aggregate / policy-month |
| `cashflows_reins_sum_assured_reserving` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `cashflows_renewal_expenses_reserving` | `renewal_expenses` | reserving | aggregate / policy-month |
| `cashflows_surrender_benefits_reserving` | `surrender_benefits` | reserving | aggregate / policy-month |
| `cashflows_sv_reserving` | `sv` | reserving | aggregate / policy-month |
| `decrements_deaths_BE` | `deaths` | be | aggregate / policy-month |
| `decrements_lapses_BE` | `lapses` | be | aggregate / policy-month |
| `decrements_lives_so_begin_BE` | `lives_begin` | be | aggregate / policy-month |
| `decrements_lives_so_end_BE` | `lives_end` | be | aggregate / policy-month |
| `decrements_maturities_BE` | `maturities` | be | aggregate / policy-month |
| `cashflows_be_claim_expenses_BE` | `claim_expenses` | be | aggregate / policy-month |
| `cashflows_be_commissions_BE` | `commissions` | be | aggregate / policy-month |
| `cashflows_be_death_benefits_BE` | `death_benefits` | be | aggregate / policy-month |
| `cashflows_be_initial_expense_BE` | `initial_expense` | be | aggregate / policy-month |
| `cashflows_be_interest_on_cashflows_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_be_net_cf_BE` | `be_net_cf` | be | aggregate / policy-month |
| `cashflows_be_premiums_BE` | `premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_be_renewal_expenses_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `cashflows_be_reserves_BE` | `be_reserves` | be | aggregate / policy-month |
| `cashflows_be_surrender_benefits_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `cashflows_cost_of_capital_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `cashflows_gross_sar_BE` | `gross_sar` | be | aggregate / policy-month |
| `cashflows_increase_in_reserves_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `cashflows_increase_in_solvency_capital_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `cashflows_interest_on_reserves_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `cashflows_interest_on_solvency_capital_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `cashflows_net_profit_after_sm_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `cashflows_net_profit_before_sm_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `cashflows_net_sar_BE` | `net_sar` | be | aggregate / policy-month |
| `cashflows_part1_sm_BE` | `part1_sm` | be | aggregate / policy-month |
| `cashflows_part2_sm_BE` | `part2_sm` | be | aggregate / policy-month |
| `cashflows_profit_before_tax_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `cashflows_profit_transfer_BE` | `profit_transfer` | be | aggregate / policy-month |
| `cashflows_reins_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_reins_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_reins_sum_assured_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `cashflows_required_solvency_capital_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `cashflows_tax_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_bel_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_bel_pp_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_coc_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_fcc_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_ifrs_expense_capital_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_interest_on_cashflows_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_interest_on_reserve_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_interest_on_sm_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_net_cf_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_net_profit_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_profit_before_tax_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_profit_transfer_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_profit_transfer_interest_on_sm_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pv_premium_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_tax_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_tax_interest_on_sm_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_pv_premium_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_bel_BE` | `bel` | be | seriatim step 0 |
| `MCEV_fcc_BE` | `fcc` | be | seriatim step 0 |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | seriatim step 0 |
| `Annualised_premium` | `premiums` | be | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_bel_pp_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## CRITICAL_ILLNESS_RIDER

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `Modal_Factor` | `modal_factor` | - | key |
| `decrements_critical_illness_reserving` | `rider_event` | reserving | aggregate / policy-month |
| `decrements_cumulative_critical_illness_reserving` | `cumulative_claims` | reserving | aggregate / policy-month |
| `decrements_deaths_out_of_critical_illness_reserving` | `stock_deaths` | reserving | aggregate / policy-month |
| `decrements_deaths_reserving` | `deaths` | reserving | aggregate / policy-month |
| `decrements_lapses_reserving` | `lapses` | reserving | aggregate / policy-month |
| `decrements_lives_so_begin_reserving` | `lives_begin` | reserving | aggregate / policy-month |
| `decrements_lives_so_end_reserving` | `lives_end` | reserving | aggregate / policy-month |
| `decrements_maturities_reserving` | `maturities` | reserving | aggregate / policy-month |
| `decrements_net_cumulative_critical_illness_reserving` | `claim_stock` | reserving | aggregate / policy-month |
| `cashflows_ci_benefit_reserving` | `event_benefit` | reserving | aggregate / policy-month |
| `cashflows_claim_expenses_reserving` | `claim_expenses` | reserving | aggregate / policy-month |
| `cashflows_commissions_reserving` | `commissions` | reserving | aggregate / policy-month |
| `cashflows_discounted_cf_reserving_reserving` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `cashflows_discounted_cf_with_reins_reserving` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_initial_expense_reserving` | `initial_expense` | reserving | aggregate / policy-month |
| `cashflows_interest_on_cashflows_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cf_with_reinsurance_reserving` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_premiums_reserving` | `premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_premiums_reserving` | `reins_premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_recoveries_reserving` | `reins_recoveries` | reserving | aggregate / policy-month |
| `cashflows_reins_sum_assured_reserving` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `cashflows_renewal_expenses_reserving` | `renewal_expenses` | reserving | aggregate / policy-month |
| `cashflows_surrender_benefits_reserving` | `surrender_benefits` | reserving | aggregate / policy-month |
| `cashflows_upr_reserving` | `upr` | reserving | aggregate / policy-month |
| `cashflows_wop_benefit_reserving` | `wop_benefit` | reserving | aggregate / policy-month |
| `decrements_critical_illness_BE` | `rider_event` | be | aggregate / policy-month |
| `decrements_cumulative_critical_illness_BE` | `cumulative_claims` | be | aggregate / policy-month |
| `decrements_deaths_BE` | `deaths` | be | aggregate / policy-month |
| `decrements_deaths_out_of_critical_illness_BE` | `stock_deaths` | be | aggregate / policy-month |
| `decrements_lapses_BE` | `lapses` | be | aggregate / policy-month |
| `decrements_lives_so_begin_BE` | `lives_begin` | be | aggregate / policy-month |
| `decrements_lives_so_end_BE` | `lives_end` | be | aggregate / policy-month |
| `decrements_maturities_BE` | `maturities` | be | aggregate / policy-month |
| `decrements_net_cumulative_critical_illness_BE` | `claim_stock` | be | aggregate / policy-month |
| `cashflows_be_ci_benefit_BE` | `event_benefit` | be | aggregate / policy-month |
| `cashflows_be_claim_expenses_BE` | `claim_expenses` | be | aggregate / policy-month |
| `cashflows_be_commissions_BE` | `commissions` | be | aggregate / policy-month |
| `cashflows_be_initial_expense_BE` | `initial_expense` | be | aggregate / policy-month |
| `cashflows_be_interest_on_cashflows_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_be_net_cf_BE` | `be_net_cf` | be | aggregate / policy-month |
| `cashflows_be_premiums_BE` | `premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_be_renewal_expenses_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `cashflows_be_reserves_BE` | `be_reserves` | be | aggregate / policy-month |
| `cashflows_be_surrender_benefits_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `cashflows_be_wop_benefit_BE` | `wop_benefit` | be | aggregate / policy-month |
| `cashflows_cost_of_capital_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `cashflows_gross_sar_BE` | `gross_sar` | be | aggregate / policy-month |
| `cashflows_increase_in_reserves_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `cashflows_increase_in_solvency_capital_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `cashflows_interest_on_reserves_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `cashflows_interest_on_solvency_capital_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `cashflows_net_cf_with_reinsurance_BE` | `net_cf_with_reinsurance` | be | aggregate / policy-month |
| `cashflows_net_profit_after_sm_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `cashflows_net_profit_before_sm_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `cashflows_net_sar_BE` | `net_sar` | be | aggregate / policy-month |
| `cashflows_profit_before_tax_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `cashflows_profit_transfer_BE` | `profit_transfer` | be | aggregate / policy-month |
| `cashflows_reins_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_reins_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_reins_sum_assured_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `cashflows_required_solvency_capital_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `cashflows_tax_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_bel_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_bel_pp_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_coc_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_fcc_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_ifrs_expense_capital_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_interest_on_cashflows_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_interest_on_reserve_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_interest_on_sm_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_net_cf_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_net_profit_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_profit_before_tax_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_profit_transfer_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_profit_transfer_interest_on_sm_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pv_premium_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_tax_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_tax_interest_on_sm_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_pv_premium_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_bel_BE` | `bel` | be | seriatim step 0 |
| `MCEV_fcc_BE` | `fcc` | be | seriatim step 0 |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | seriatim step 0 |
| `Annualised_premium` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_bel_pp_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## DEFERRED_ANNUITY

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `decrements_annuitant_deaths_reserving` | `deaths` | reserving | aggregate / policy-month |
| `decrements_annuitants_begin_reserving` | `alive_begin` | reserving | aggregate / policy-month |
| `decrements_annuitants_end_reserving` | `alive_end` | reserving | aggregate / policy-month |
| `decrements_deferral_deaths_reserving` | `deferral_deaths` | reserving | aggregate / policy-month |
| `decrements_guarantee_begin_reserving` | `certain_begin` | reserving | aggregate / policy-month |
| `decrements_guarantee_end_reserving` | `certain_end` | reserving | aggregate / policy-month |
| `decrements_in_force_end_reserving` | `total_in_force_end` | reserving | aggregate / policy-month |
| `decrements_in_payment_end_reserving` | `in_force_end` | reserving | aggregate / policy-month |
| `decrements_lives_so_begin_reserving` | `lives_begin` | reserving | aggregate / policy-month |
| `decrements_lives_so_end_reserving` | `lives_end` | reserving | aggregate / policy-month |
| `decrements_paid_lives_reserving` | `paid_lives` | reserving | aggregate / policy-month |
| `decrements_surrenders_reserving` | `surrenders` | reserving | aggregate / policy-month |
| `decrements_terminal_exits_reserving` | `terminal_exits` | reserving | aggregate / policy-month |
| `decrements_vestings_reserving` | `vestings` | reserving | aggregate / policy-month |
| `cashflows_commissions_reserving` | `commissions` | reserving | aggregate / policy-month |
| `cashflows_death_benefits_reserving` | `death_benefits` | reserving | aggregate / policy-month |
| `cashflows_deferral_expenses_reserving` | `deferral_expenses` | reserving | aggregate / policy-month |
| `cashflows_deferral_interest_reserving` | `deferral_interest` | reserving | aggregate / policy-month |
| `cashflows_deferral_net_cashflows_reserving` | `deferral_net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_deferral_reserve_reserving` | `deferral_reserve` | reserving | aggregate / policy-month |
| `cashflows_initial_expense_reserving` | `initial_expense` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `total_net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_payment_expenses_reserving` | `expenses` | reserving | aggregate / policy-month |
| `cashflows_payments_reserving` | `payments` | reserving | aggregate / policy-month |
| `cashflows_payout_interest_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_payout_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_payout_reserve_reserving` | `reserve` | reserving | aggregate / policy-month |
| `cashflows_premiums_reserving` | `premiums` | reserving | aggregate / policy-month |
| `cashflows_reserve_pp_reserving` | `total_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_reserve_reserving` | `total_reserve` | reserving | aggregate / policy-month |
| `cashflows_surrender_benefits_reserving` | `surrender_benefits` | reserving | aggregate / policy-month |
| `cashflows_vesting_proceeds_reserving` | `vesting_proceeds` | reserving | aggregate / policy-month |
| `decrements_annuitant_deaths_BE` | `deaths` | be | aggregate / policy-month |
| `decrements_annuitants_begin_BE` | `alive_begin` | be | aggregate / policy-month |
| `decrements_annuitants_end_BE` | `alive_end` | be | aggregate / policy-month |
| `decrements_deferral_deaths_BE` | `deferral_deaths` | be | aggregate / policy-month |
| `decrements_guarantee_begin_BE` | `certain_begin` | be | aggregate / policy-month |
| `decrements_guarantee_end_BE` | `certain_end` | be | aggregate / policy-month |
| `decrements_in_force_end_BE` | `total_in_force_end` | be | aggregate / policy-month |
| `decrements_in_payment_end_BE` | `in_force_end` | be | aggregate / policy-month |
| `decrements_lives_so_begin_BE` | `lives_begin` | be | aggregate / policy-month |
| `decrements_lives_so_end_BE` | `lives_end` | be | aggregate / policy-month |
| `decrements_paid_lives_BE` | `paid_lives` | be | aggregate / policy-month |
| `decrements_surrenders_BE` | `surrenders` | be | aggregate / policy-month |
| `decrements_terminal_exits_BE` | `terminal_exits` | be | aggregate / policy-month |
| `decrements_vestings_BE` | `vestings` | be | aggregate / policy-month |
| `cashflows_commissions_BE` | `commissions` | be | aggregate / policy-month |
| `cashflows_death_benefits_BE` | `death_benefits` | be | aggregate / policy-month |
| `cashflows_deferral_expenses_BE` | `deferral_expenses` | be | aggregate / policy-month |
| `cashflows_deferral_interest_BE` | `deferral_interest` | be | aggregate / policy-month |
| `cashflows_deferral_net_cashflows_BE` | `deferral_net_cashflows` | be | aggregate / policy-month |
| `cashflows_deferral_reserve_BE` | `deferral_reserve` | be | aggregate / policy-month |
| `cashflows_initial_expense_BE` | `initial_expense` | be | aggregate / policy-month |
| `cashflows_net_cashflows_BE` | `total_net_cashflows` | be | aggregate / policy-month |
| `cashflows_payment_expenses_BE` | `expenses` | be | aggregate / policy-month |
| `cashflows_payments_BE` | `payments` | be | aggregate / policy-month |
| `cashflows_payout_interest_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_payout_net_cashflows_BE` | `net_cashflows` | be | aggregate / policy-month |
| `cashflows_payout_reserve_BE` | `reserve` | be | aggregate / policy-month |
| `cashflows_premiums_BE` | `premiums` | be | aggregate / policy-month |
| `cashflows_reserve_BE` | `total_reserve` | be | aggregate / policy-month |
| `cashflows_reserve_pp_BE` | `total_reserve_pp` | be | aggregate / policy-month |
| `cashflows_surrender_benefits_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `cashflows_vesting_proceeds_BE` | `vesting_proceeds` | be | aggregate / policy-month |
| `ledger_account_begin_in_force_BE` | `account_begin_in_force` | be | aggregate / policy-month |
| `ledger_account_begin_in_force_reserving` | `account_begin_in_force` | reserving | aggregate / policy-month |
| `ledger_account_begin_pp` | `account_begin` | - | aggregate / policy-month |
| `ledger_account_charge_in_force_BE` | `account_charge_in_force` | be | aggregate / policy-month |
| `ledger_account_charge_in_force_reserving` | `account_charge_in_force` | reserving | aggregate / policy-month |
| `ledger_account_charge_pp` | `account_charge` | - | aggregate / policy-month |
| `ledger_account_credit_in_force_BE` | `account_credit_in_force` | be | aggregate / policy-month |
| `ledger_account_credit_in_force_reserving` | `account_credit_in_force` | reserving | aggregate / policy-month |
| `ledger_account_credit_pp` | `account_credit` | - | aggregate / policy-month |
| `ledger_account_deposit_in_force_BE` | `account_deposit_in_force` | be | aggregate / policy-month |
| `ledger_account_deposit_in_force_reserving` | `account_deposit_in_force` | reserving | aggregate / policy-month |
| `ledger_account_deposit_pp` | `account_deposit` | - | aggregate / policy-month |
| `ledger_account_end_in_force_BE` | `account_end_in_force` | be | aggregate / policy-month |
| `ledger_account_end_in_force_reserving` | `account_end_in_force` | reserving | aggregate / policy-month |
| `ledger_account_end_pp` | `account_end` | - | aggregate / policy-month |
| `ledger_account_exits_in_force_BE` | `account_exits_in_force` | be | aggregate / policy-month |
| `ledger_account_exits_in_force_reserving` | `account_exits_in_force` | reserving | aggregate / policy-month |
| `ledger_account_withdrawal_in_force_BE` | `account_withdrawal_in_force` | be | aggregate / policy-month |
| `ledger_account_withdrawal_in_force_reserving` | `account_withdrawal_in_force` | reserving | aggregate / policy-month |
| `ledger_account_withdrawal_pp` | `account_withdrawal` | - | aggregate / policy-month |
| `ledger_opening_account` | `account_begin` | - | seriatim step 0 |
| `cashflows_reserve_reserving` | `total_reserve` | reserving | seriatim step 0 |
| `cashflows_reserve_BE` | `total_reserve` | be | seriatim step 0 |
| `Vesting_Month` | `vesting_month` | - | seriatim step 0 |
| `Annuity_Factor` | `annuity_factor` | - | seriatim step 0 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_reserve_pp_reserving` | `total_reserve` | `total_in_force_end` | reserving | 1 |
| `cashflows_reserve_pp_BE` | `total_reserve` | `total_in_force_end` | be | 1 |
| `ledger_account_begin_pp` | `account_begin_in_force` | `lives_begin` | be | 1 |
| `ledger_account_deposit_pp` | `account_deposit_in_force` | `lives_begin` | be | 1 |
| `ledger_account_credit_pp` | `account_credit_in_force` | `lives_begin` | be | 1 |
| `ledger_account_charge_pp` | `account_charge_in_force` | `lives_begin` | be | 1 |
| `ledger_account_withdrawal_pp` | `account_withdrawal_in_force` | `lives_begin` | be | 1 |
| `ledger_account_end_pp` | `account_end_in_force` | `lives_end` | be | 1 |

## DISABILITY_RIDER

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `Modal_Factor` | `modal_factor` | - | key |
| `decrements_cumulative_disability_reserving` | `cumulative_claims` | reserving | aggregate / policy-month |
| `decrements_deaths_out_of_disability_reserving` | `stock_deaths` | reserving | aggregate / policy-month |
| `decrements_deaths_reserving` | `deaths` | reserving | aggregate / policy-month |
| `decrements_disability_reserving` | `rider_event` | reserving | aggregate / policy-month |
| `decrements_lapses_reserving` | `lapses` | reserving | aggregate / policy-month |
| `decrements_lives_so_begin_reserving` | `lives_begin` | reserving | aggregate / policy-month |
| `decrements_lives_so_end_reserving` | `lives_end` | reserving | aggregate / policy-month |
| `decrements_maturities_reserving` | `maturities` | reserving | aggregate / policy-month |
| `decrements_net_cumulative_disability_reserving` | `claim_stock` | reserving | aggregate / policy-month |
| `cashflows_claim_expenses_reserving` | `claim_expenses` | reserving | aggregate / policy-month |
| `cashflows_commissions_reserving` | `commissions` | reserving | aggregate / policy-month |
| `cashflows_discounted_cf_reserving_reserving` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `cashflows_discounted_cf_with_reins_reserving` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_initial_expense_reserving` | `initial_expense` | reserving | aggregate / policy-month |
| `cashflows_interest_on_cashflows_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cf_with_reinsurance_reserving` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_premiums_reserving` | `premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_premiums_reserving` | `reins_premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_recoveries_reserving` | `reins_recoveries` | reserving | aggregate / policy-month |
| `cashflows_reins_sum_assured_reserving` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `cashflows_renewal_expenses_reserving` | `renewal_expenses` | reserving | aggregate / policy-month |
| `cashflows_surrender_benefits_reserving` | `surrender_benefits` | reserving | aggregate / policy-month |
| `cashflows_tpd_benefit_reserving` | `event_benefit` | reserving | aggregate / policy-month |
| `cashflows_upr_reserving` | `upr` | reserving | aggregate / policy-month |
| `cashflows_wop_benefit_reserving` | `wop_benefit` | reserving | aggregate / policy-month |
| `decrements_cumulative_disability_BE` | `cumulative_claims` | be | aggregate / policy-month |
| `decrements_deaths_BE` | `deaths` | be | aggregate / policy-month |
| `decrements_deaths_out_of_disability_BE` | `stock_deaths` | be | aggregate / policy-month |
| `decrements_disability_BE` | `rider_event` | be | aggregate / policy-month |
| `decrements_lapses_BE` | `lapses` | be | aggregate / policy-month |
| `decrements_lives_so_begin_BE` | `lives_begin` | be | aggregate / policy-month |
| `decrements_lives_so_end_BE` | `lives_end` | be | aggregate / policy-month |
| `decrements_maturities_BE` | `maturities` | be | aggregate / policy-month |
| `decrements_net_cumulative_disability_BE` | `claim_stock` | be | aggregate / policy-month |
| `cashflows_be_claim_expenses_BE` | `claim_expenses` | be | aggregate / policy-month |
| `cashflows_be_commissions_BE` | `commissions` | be | aggregate / policy-month |
| `cashflows_be_initial_expense_BE` | `initial_expense` | be | aggregate / policy-month |
| `cashflows_be_interest_on_cashflows_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_be_net_cf_BE` | `be_net_cf` | be | aggregate / policy-month |
| `cashflows_be_premiums_BE` | `premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_be_renewal_expenses_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `cashflows_be_reserves_BE` | `be_reserves` | be | aggregate / policy-month |
| `cashflows_be_surrender_benefits_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `cashflows_be_tpd_benefit_BE` | `event_benefit` | be | aggregate / policy-month |
| `cashflows_be_wop_benefit_BE` | `wop_benefit` | be | aggregate / policy-month |
| `cashflows_cost_of_capital_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `cashflows_gross_sar_BE` | `gross_sar` | be | aggregate / policy-month |
| `cashflows_increase_in_reserves_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `cashflows_increase_in_solvency_capital_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `cashflows_interest_on_reserves_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `cashflows_interest_on_solvency_capital_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `cashflows_net_cf_with_reinsurance_BE` | `net_cf_with_reinsurance` | be | aggregate / policy-month |
| `cashflows_net_profit_after_sm_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `cashflows_net_profit_before_sm_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `cashflows_net_sar_BE` | `net_sar` | be | aggregate / policy-month |
| `cashflows_profit_before_tax_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `cashflows_profit_transfer_BE` | `profit_transfer` | be | aggregate / policy-month |
| `cashflows_reins_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_reins_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_reins_sum_assured_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `cashflows_required_solvency_capital_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `cashflows_tax_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_bel_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_bel_pp_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_coc_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_fcc_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_ifrs_expense_capital_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_interest_on_cashflows_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_interest_on_reserve_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_interest_on_sm_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_net_cf_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_net_profit_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_profit_before_tax_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_profit_transfer_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_profit_transfer_interest_on_sm_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pv_premium_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_tax_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_tax_interest_on_sm_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_pv_premium_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_bel_BE` | `bel` | be | seriatim step 0 |
| `MCEV_fcc_BE` | `fcc` | be | seriatim step 0 |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | seriatim step 0 |
| `Annualised_premium` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_bel_pp_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## IMMEDIATE_ANNUITY

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `decrements_annuitants_begin_reserving` | `alive_begin` | reserving | aggregate / policy-month |
| `decrements_annuitants_end_reserving` | `alive_end` | reserving | aggregate / policy-month |
| `decrements_contract_exits_reserving` | `contract_exits` | reserving | aggregate / policy-month |
| `decrements_deaths_reserving` | `deaths` | reserving | aggregate / policy-month |
| `decrements_guarantee_begin_reserving` | `certain_begin` | reserving | aggregate / policy-month |
| `decrements_guarantee_end_reserving` | `certain_end` | reserving | aggregate / policy-month |
| `decrements_in_force_end_reserving` | `in_force_end` | reserving | aggregate / policy-month |
| `decrements_paid_lives_reserving` | `paid_lives` | reserving | aggregate / policy-month |
| `decrements_terminal_exits_reserving` | `terminal_exits` | reserving | aggregate / policy-month |
| `cashflows_expenses_reserving` | `expenses` | reserving | aggregate / policy-month |
| `cashflows_interest_on_cashflows_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_payments_reserving` | `payments` | reserving | aggregate / policy-month |
| `cashflows_reserve_pp_reserving` | `reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_reserve_reserving` | `reserve` | reserving | aggregate / policy-month |
| `decrements_annuitants_begin_BE` | `alive_begin` | be | aggregate / policy-month |
| `decrements_annuitants_end_BE` | `alive_end` | be | aggregate / policy-month |
| `decrements_contract_exits_BE` | `contract_exits` | be | aggregate / policy-month |
| `decrements_deaths_BE` | `deaths` | be | aggregate / policy-month |
| `decrements_guarantee_begin_BE` | `certain_begin` | be | aggregate / policy-month |
| `decrements_guarantee_end_BE` | `certain_end` | be | aggregate / policy-month |
| `decrements_in_force_end_BE` | `in_force_end` | be | aggregate / policy-month |
| `decrements_paid_lives_BE` | `paid_lives` | be | aggregate / policy-month |
| `decrements_terminal_exits_BE` | `terminal_exits` | be | aggregate / policy-month |
| `cashflows_expenses_BE` | `expenses` | be | aggregate / policy-month |
| `cashflows_interest_on_cashflows_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_net_cashflows_BE` | `net_cashflows` | be | aggregate / policy-month |
| `cashflows_payments_BE` | `payments` | be | aggregate / policy-month |
| `cashflows_reserve_BE` | `reserve` | be | aggregate / policy-month |
| `cashflows_reserve_pp_BE` | `reserve_pp` | be | aggregate / policy-month |
| `cashflows_reserve_reserving` | `reserve` | reserving | seriatim step 0 |
| `cashflows_reserve_BE` | `reserve` | be | seriatim step 0 |
| `Monthly_Income` | `payment_amount` | - | seriatim step 0 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_reserve_pp_reserving` | `reserve` | `in_force_end` | reserving | 1 |
| `cashflows_reserve_pp_BE` | `reserve` | `in_force_end` | be | 1 |

## NONPAR_SAVINGS

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `Modal_Factor` | `modal_factor` | - | key |
| `decrements_deaths_reserving` | `deaths` | reserving | aggregate / policy-month |
| `decrements_lives_so_begin_reserving` | `lives_begin` | reserving | aggregate / policy-month |
| `decrements_lives_so_end_reserving` | `lives_end` | reserving | aggregate / policy-month |
| `decrements_maturities_reserving` | `maturities` | reserving | aggregate / policy-month |
| `decrements_surrenders_reserving` | `lapses` | reserving | aggregate / policy-month |
| `cashflows_claim_expenses_reserving` | `claim_expenses` | reserving | aggregate / policy-month |
| `cashflows_commissions_reserving` | `commissions` | reserving | aggregate / policy-month |
| `cashflows_death_benefits_reserving` | `death_benefits` | reserving | aggregate / policy-month |
| `cashflows_discounted_net_cf_reserving` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_initial_expense_reserving` | `initial_expense` | reserving | aggregate / policy-month |
| `cashflows_interest_on_cashflows_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_maturity_benefits_reserving` | `maturity_benefits` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_premiums_reserving` | `premiums` | reserving | aggregate / policy-month |
| `cashflows_renewal_expenses_reserving` | `renewal_expenses` | reserving | aggregate / policy-month |
| `cashflows_surrender_benefits_reserving` | `surrender_benefits` | reserving | aggregate / policy-month |
| `decrements_deaths_BE` | `deaths` | be | aggregate / policy-month |
| `decrements_lives_so_begin_BE` | `lives_begin` | be | aggregate / policy-month |
| `decrements_lives_so_end_BE` | `lives_end` | be | aggregate / policy-month |
| `decrements_maturities_BE` | `maturities` | be | aggregate / policy-month |
| `decrements_surrenders_BE` | `lapses` | be | aggregate / policy-month |
| `cashflows_be_claim_expenses_BE` | `claim_expenses` | be | aggregate / policy-month |
| `cashflows_be_commissions_BE` | `commissions` | be | aggregate / policy-month |
| `cashflows_be_death_benefits_BE` | `death_benefits` | be | aggregate / policy-month |
| `cashflows_be_initial_expense_BE` | `initial_expense` | be | aggregate / policy-month |
| `cashflows_be_interest_on_cashflows_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_be_maturity_benefits_BE` | `maturity_benefits` | be | aggregate / policy-month |
| `cashflows_be_net_cf_BE` | `be_net_cf` | be | aggregate / policy-month |
| `cashflows_be_premiums_BE` | `premiums` | be | aggregate / policy-month |
| `cashflows_be_renewal_expenses_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `cashflows_be_reserves_BE` | `be_reserves` | be | aggregate / policy-month |
| `cashflows_be_surrender_benefits_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `cashflows_cost_of_capital_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `cashflows_discounted_net_cf_BE` | `discounted_net_cf` | be | aggregate / policy-month |
| `cashflows_gross_reserve_pp_BE` | `gross_reserve_pp` | be | aggregate / policy-month |
| `cashflows_gross_sar_BE` | `gross_sar` | be | aggregate / policy-month |
| `cashflows_increase_in_reserves_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `cashflows_increase_in_solvency_capital_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `cashflows_interest_on_reserves_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `cashflows_interest_on_solvency_capital_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `cashflows_net_profit_after_sm_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `cashflows_net_profit_before_sm_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `cashflows_net_sar_BE` | `net_sar` | be | aggregate / policy-month |
| `cashflows_part1_sm_BE` | `part1_sm` | be | aggregate / policy-month |
| `cashflows_part2_sm_BE` | `part2_sm` | be | aggregate / policy-month |
| `cashflows_profit_before_tax_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `cashflows_profit_transfer_BE` | `profit_transfer` | be | aggregate / policy-month |
| `cashflows_required_solvency_capital_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `cashflows_tax_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_bel_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_bel_pp_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_coc_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_fcc_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_interest_on_cashflows_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_interest_on_reserve_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_interest_on_sm_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_net_cf_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_net_profit_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_profit_before_tax_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_profit_transfer_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_profit_transfer_interest_on_sm_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pv_premium_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_tax_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_tax_interest_on_sm_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `ledger_account_begin_in_force_BE` | `account_begin_in_force` | be | aggregate / policy-month |
| `ledger_account_begin_in_force_reserving` | `account_begin_in_force` | reserving | aggregate / policy-month |
| `ledger_account_begin_pp` | `account_begin` | - | aggregate / policy-month |
| `ledger_account_charge_in_force_BE` | `account_charge_in_force` | be | aggregate / policy-month |
| `ledger_account_charge_in_force_reserving` | `account_charge_in_force` | reserving | aggregate / policy-month |
| `ledger_account_charge_pp` | `account_charge` | - | aggregate / policy-month |
| `ledger_account_credit_in_force_BE` | `account_credit_in_force` | be | aggregate / policy-month |
| `ledger_account_credit_in_force_reserving` | `account_credit_in_force` | reserving | aggregate / policy-month |
| `ledger_account_credit_pp` | `account_credit` | - | aggregate / policy-month |
| `ledger_account_deposit_in_force_BE` | `account_deposit_in_force` | be | aggregate / policy-month |
| `ledger_account_deposit_in_force_reserving` | `account_deposit_in_force` | reserving | aggregate / policy-month |
| `ledger_account_deposit_pp` | `account_deposit` | - | aggregate / policy-month |
| `ledger_account_end_in_force_BE` | `account_end_in_force` | be | aggregate / policy-month |
| `ledger_account_end_in_force_reserving` | `account_end_in_force` | reserving | aggregate / policy-month |
| `ledger_account_end_pp` | `account_end` | - | aggregate / policy-month |
| `ledger_account_exits_in_force_BE` | `account_exits_in_force` | be | aggregate / policy-month |
| `ledger_account_exits_in_force_reserving` | `account_exits_in_force` | reserving | aggregate / policy-month |
| `ledger_account_withdrawal_in_force_BE` | `account_withdrawal_in_force` | be | aggregate / policy-month |
| `ledger_account_withdrawal_in_force_reserving` | `account_withdrawal_in_force` | reserving | aggregate / policy-month |
| `ledger_account_withdrawal_pp` | `account_withdrawal` | - | aggregate / policy-month |
| `ledger_opening_account` | `account_begin` | - | seriatim step 0 |
| `MCEV_pvfp_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_pv_premium_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_bel_BE` | `bel` | be | seriatim step 0 |
| `MCEV_fcc_BE` | `fcc` | be | seriatim step 0 |
| `cashflows_opening_reserve_pp_reserving` | `ceding_reserve_pp` | reserving | seriatim step 0 |
| `cashflows_opening_reserve_pp_BE` | `ceding_reserve_pp` | be | seriatim step 0 |
| `Annualised_premium` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_gross_reserve_pp_BE` | `gross_reserve_amount` | `eligible_reserve_lives` | be | 1 |
| `MCEV_bel_pp_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `ledger_account_begin_pp` | `account_begin_in_force` | `lives_begin` | be | 1 |
| `ledger_account_deposit_pp` | `account_deposit_in_force` | `lives_begin` | be | 1 |
| `ledger_account_credit_pp` | `account_credit_in_force` | `lives_begin` | be | 1 |
| `ledger_account_charge_pp` | `account_charge_in_force` | `lives_begin` | be | 1 |
| `ledger_account_withdrawal_pp` | `account_withdrawal_in_force` | `lives_begin` | be | 1 |
| `ledger_account_end_pp` | `account_end_in_force` | `lives_end` | be | 1 |

## PARTICIPATING

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `decrements_active_begin_reserving` | `active_begin` | reserving | aggregate / policy-month |
| `decrements_active_end_reserving` | `active_end` | reserving | aggregate / policy-month |
| `decrements_conversions_reserving` | `conversions` | reserving | aggregate / policy-month |
| `decrements_deaths_active_reserving` | `deaths_active` | reserving | aggregate / policy-month |
| `decrements_deaths_paid_up_reserving` | `deaths_paid_up` | reserving | aggregate / policy-month |
| `decrements_in_force_begin_reserving` | `in_force_begin` | reserving | aggregate / policy-month |
| `decrements_in_force_end_reserving` | `in_force_end` | reserving | aggregate / policy-month |
| `decrements_lapses_nv_reserving` | `lapses_nv` | reserving | aggregate / policy-month |
| `decrements_maturities_active_reserving` | `maturities_active` | reserving | aggregate / policy-month |
| `decrements_maturities_paid_up_reserving` | `maturities_paid_up` | reserving | aggregate / policy-month |
| `decrements_paid_up_begin_reserving` | `paid_up_begin` | reserving | aggregate / policy-month |
| `decrements_paid_up_end_reserving` | `paid_up_end` | reserving | aggregate / policy-month |
| `decrements_surrenders_active_reserving` | `surrenders_active` | reserving | aggregate / policy-month |
| `decrements_surrenders_paid_up_reserving` | `surrenders_paid_up` | reserving | aggregate / policy-month |
| `cashflows_acquisition_cost_reserving` | `acquisition_cost` | reserving | aggregate / policy-month |
| `cashflows_acquisition_expense_reserving` | `acquisition_expense` | reserving | aggregate / policy-month |
| `cashflows_asset_share_if_reserving` | `asset_share_if` | reserving | aggregate / policy-month |
| `cashflows_benefit_outgo_reserving` | `benefit_outgo` | reserving | aggregate / policy-month |
| `cashflows_bonus_cost_if_reserving` | `bonus_cost_if` | reserving | aggregate / policy-month |
| `cashflows_bonus_fund_cost_if_reserving` | `bonus_fund_cost_if` | reserving | aggregate / policy-month |
| `cashflows_bonus_vesting_if_reserving` | `bonus_vesting_if` | reserving | aggregate / policy-month |
| `cashflows_claim_expense_outgo_reserving` | `claim_expense_outgo` | reserving | aggregate / policy-month |
| `cashflows_commission_reserving` | `commission` | reserving | aggregate / policy-month |
| `cashflows_death_outgo_reserving` | `death_outgo` | reserving | aggregate / policy-month |
| `cashflows_end_net_reserving` | `end_net` | reserving | aggregate / policy-month |
| `cashflows_expense_outgo_reserving` | `expense_outgo` | reserving | aggregate / policy-month |
| `cashflows_liability_if_reserving` | `liability_if` | reserving | aggregate / policy-month |
| `cashflows_liability_pp_reserving` | `liability_pp` | reserving | aggregate / policy-month |
| `cashflows_liability_summed_reserving` | `liability_summed` | reserving | aggregate / policy-month |
| `cashflows_lives_serviced_reserving` | `lives_serviced` | reserving | aggregate / policy-month |
| `cashflows_maintenance_expense_reserving` | `maintenance_expense` | reserving | aggregate / policy-month |
| `cashflows_maturity_outgo_reserving` | `maturity_outgo` | reserving | aggregate / policy-month |
| `cashflows_net_outgo_reserving` | `net_outgo` | reserving | aggregate / policy-month |
| `cashflows_premium_income_reserving` | `premium_income` | reserving | aggregate / policy-month |
| `cashflows_pup_rb_stock_reserving` | `pup_rb_stock` | reserving | aggregate / policy-month |
| `cashflows_pup_sa_stock_reserving` | `pup_sa_stock` | reserving | aggregate / policy-month |
| `cashflows_res_floor_adjustment_reserving` | `res_floor_adjustment` | reserving | aggregate / policy-month |
| `cashflows_res_held_if_reserving` | `res_held_if` | reserving | aggregate / policy-month |
| `cashflows_res_raw_if_reserving` | `res_raw_if` | reserving | aggregate / policy-month |
| `cashflows_res_raw_pp_reserving` | `res_raw_pp` | reserving | aggregate / policy-month |
| `cashflows_res_unfloored_if_reserving` | `res_unfloored_if` | reserving | aggregate / policy-month |
| `cashflows_reserve_pp_reserving` | `reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_sar_if_reserving` | `sar_if` | reserving | aggregate / policy-month |
| `cashflows_sh_transfer_if_reserving` | `sh_transfer_if` | reserving | aggregate / policy-month |
| `cashflows_start_interest_reserving` | `start_interest` | reserving | aggregate / policy-month |
| `cashflows_start_net_reserving` | `start_net` | reserving | aggregate / policy-month |
| `cashflows_surrender_outgo_reserving` | `surrender_outgo` | reserving | aggregate / policy-month |
| `cashflows_vested_bonus_if_reserving` | `vested_bonus_if` | reserving | aggregate / policy-month |
| `decrements_active_begin_BE` | `active_begin` | be | aggregate / policy-month |
| `decrements_active_begin_MC` | `active_begin` | mc | aggregate / policy-month |
| `decrements_active_end_BE` | `active_end` | be | aggregate / policy-month |
| `decrements_active_end_MC` | `active_end` | mc | aggregate / policy-month |
| `decrements_conversions_BE` | `conversions` | be | aggregate / policy-month |
| `decrements_conversions_MC` | `conversions` | mc | aggregate / policy-month |
| `decrements_deaths_active_BE` | `deaths_active` | be | aggregate / policy-month |
| `decrements_deaths_active_MC` | `deaths_active` | mc | aggregate / policy-month |
| `decrements_deaths_paid_up_BE` | `deaths_paid_up` | be | aggregate / policy-month |
| `decrements_deaths_paid_up_MC` | `deaths_paid_up` | mc | aggregate / policy-month |
| `decrements_in_force_begin_BE` | `in_force_begin` | be | aggregate / policy-month |
| `decrements_in_force_begin_MC` | `in_force_begin` | mc | aggregate / policy-month |
| `decrements_in_force_end_BE` | `in_force_end` | be | aggregate / policy-month |
| `decrements_in_force_end_MC` | `in_force_end` | mc | aggregate / policy-month |
| `decrements_lapses_nv_BE` | `lapses_nv` | be | aggregate / policy-month |
| `decrements_lapses_nv_MC` | `lapses_nv` | mc | aggregate / policy-month |
| `decrements_maturities_active_BE` | `maturities_active` | be | aggregate / policy-month |
| `decrements_maturities_active_MC` | `maturities_active` | mc | aggregate / policy-month |
| `decrements_maturities_paid_up_BE` | `maturities_paid_up` | be | aggregate / policy-month |
| `decrements_maturities_paid_up_MC` | `maturities_paid_up` | mc | aggregate / policy-month |
| `decrements_paid_up_begin_BE` | `paid_up_begin` | be | aggregate / policy-month |
| `decrements_paid_up_begin_MC` | `paid_up_begin` | mc | aggregate / policy-month |
| `decrements_paid_up_end_BE` | `paid_up_end` | be | aggregate / policy-month |
| `decrements_paid_up_end_MC` | `paid_up_end` | mc | aggregate / policy-month |
| `decrements_surrenders_active_BE` | `surrenders_active` | be | aggregate / policy-month |
| `decrements_surrenders_active_MC` | `surrenders_active` | mc | aggregate / policy-month |
| `decrements_surrenders_paid_up_BE` | `surrenders_paid_up` | be | aggregate / policy-month |
| `decrements_surrenders_paid_up_MC` | `surrenders_paid_up` | mc | aggregate / policy-month |
| `cashflows_acquisition_cost_BE` | `acquisition_cost` | be | aggregate / policy-month |
| `cashflows_acquisition_cost_MC` | `acquisition_cost` | mc | aggregate / policy-month |
| `cashflows_acquisition_expense_BE` | `acquisition_expense` | be | aggregate / policy-month |
| `cashflows_acquisition_expense_MC` | `acquisition_expense` | mc | aggregate / policy-month |
| `cashflows_asset_share_if_BE` | `asset_share_if` | be | aggregate / policy-month |
| `cashflows_asset_share_if_MC` | `asset_share_if` | mc | aggregate / policy-month |
| `cashflows_asset_shares_if_BE` | `asset_shares_if` | be | aggregate / policy-month |
| `cashflows_benefit_outgo_BE` | `benefit_outgo` | be | aggregate / policy-month |
| `cashflows_benefit_outgo_MC` | `benefit_outgo` | mc | aggregate / policy-month |
| `cashflows_bonus_cost_if_BE` | `bonus_cost_if` | be | aggregate / policy-month |
| `cashflows_bonus_cost_if_MC` | `bonus_cost_if` | mc | aggregate / policy-month |
| `cashflows_bonus_fund_cost_if_BE` | `bonus_fund_cost_if` | be | aggregate / policy-month |
| `cashflows_bonus_fund_cost_if_MC` | `bonus_fund_cost_if` | mc | aggregate / policy-month |
| `cashflows_bonus_vesting_if_BE` | `bonus_vesting_if` | be | aggregate / policy-month |
| `cashflows_bonus_vesting_if_MC` | `bonus_vesting_if` | mc | aggregate / policy-month |
| `cashflows_capital_if_BE` | `capital_if` | be | aggregate / policy-month |
| `cashflows_capital_increase_BE` | `capital_increase` | be | aggregate / policy-month |
| `cashflows_capital_interest_BE` | `capital_interest` | be | aggregate / policy-month |
| `cashflows_capital_pp_BE` | `capital_pp` | be | aggregate / policy-month |
| `cashflows_claim_expense_outgo_BE` | `claim_expense_outgo` | be | aggregate / policy-month |
| `cashflows_claim_expense_outgo_MC` | `claim_expense_outgo` | mc | aggregate / policy-month |
| `cashflows_commission_BE` | `commission` | be | aggregate / policy-month |
| `cashflows_commission_MC` | `commission` | mc | aggregate / policy-month |
| `cashflows_contingency_appropriation_BE` | `contingency_appropriation` | be | aggregate / policy-month |
| `cashflows_death_outgo_BE` | `death_outgo` | be | aggregate / policy-month |
| `cashflows_death_outgo_MC` | `death_outgo` | mc | aggregate / policy-month |
| `cashflows_distributable_discounted_BE` | `distributable_discounted` | be | aggregate / policy-month |
| `cashflows_distributable_profit_BE` | `distributable_profit` | be | aggregate / policy-month |
| `cashflows_end_net_BE` | `end_net` | be | aggregate / policy-month |
| `cashflows_end_net_MC` | `end_net` | mc | aggregate / policy-month |
| `cashflows_estate_BE` | `estate` | be | aggregate / policy-month |
| `cashflows_expense_outgo_BE` | `expense_outgo` | be | aggregate / policy-month |
| `cashflows_expense_outgo_MC` | `expense_outgo` | mc | aggregate / policy-month |
| `cashflows_fund_assets_BE` | `fund_assets` | be | aggregate / policy-month |
| `cashflows_fund_cost_total_BE` | `fund_cost_total` | be | aggregate / policy-month |
| `cashflows_fund_identity_BE` | `fund_identity` | be | aggregate / policy-month |
| `cashflows_liability_if_BE` | `liability_if` | be | aggregate / policy-month |
| `cashflows_liability_if_MC` | `liability_if` | mc | aggregate / policy-month |
| `cashflows_liability_pp_BE` | `liability_pp` | be | aggregate / policy-month |
| `cashflows_liability_pp_MC` | `liability_pp` | mc | aggregate / policy-month |
| `cashflows_liability_summed_BE` | `liability_summed` | be | aggregate / policy-month |
| `cashflows_liability_summed_MC` | `liability_summed` | mc | aggregate / policy-month |
| `cashflows_lives_serviced_BE` | `lives_serviced` | be | aggregate / policy-month |
| `cashflows_lives_serviced_MC` | `lives_serviced` | mc | aggregate / policy-month |
| `cashflows_maintenance_expense_BE` | `maintenance_expense` | be | aggregate / policy-month |
| `cashflows_maintenance_expense_MC` | `maintenance_expense` | mc | aggregate / policy-month |
| `cashflows_maturity_outgo_BE` | `maturity_outgo` | be | aggregate / policy-month |
| `cashflows_maturity_outgo_MC` | `maturity_outgo` | mc | aggregate / policy-month |
| `cashflows_net_outgo_BE` | `net_outgo` | be | aggregate / policy-month |
| `cashflows_net_outgo_MC` | `net_outgo` | mc | aggregate / policy-month |
| `cashflows_ph_distribution_BE` | `ph_distribution` | be | aggregate / policy-month |
| `cashflows_premium_income_BE` | `premium_income` | be | aggregate / policy-month |
| `cashflows_premium_income_MC` | `premium_income` | mc | aggregate / policy-month |
| `cashflows_profit_after_appropriation_BE` | `profit_after_appropriation` | be | aggregate / policy-month |
| `cashflows_profit_after_tax_BE` | `profit_after_tax` | be | aggregate / policy-month |
| `cashflows_profit_before_tax_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `cashflows_profit_transfer_BE` | `profit_transfer` | be | aggregate / policy-month |
| `cashflows_pup_rb_stock_BE` | `pup_rb_stock` | be | aggregate / policy-month |
| `cashflows_pup_rb_stock_MC` | `pup_rb_stock` | mc | aggregate / policy-month |
| `cashflows_pup_sa_stock_BE` | `pup_sa_stock` | be | aggregate / policy-month |
| `cashflows_pup_sa_stock_MC` | `pup_sa_stock` | mc | aggregate / policy-month |
| `cashflows_res_close_held_BE` | `res_close_held` | be | aggregate / policy-month |
| `cashflows_res_interest_BE` | `res_interest` | be | aggregate / policy-month |
| `cashflows_res_open_held_BE` | `res_open_held` | be | aggregate / policy-month |
| `cashflows_rsm_if_BE` | `rsm_if` | be | aggregate / policy-month |
| `cashflows_rsm_pp_BE` | `rsm_pp` | be | aggregate / policy-month |
| `cashflows_sh_transfer_fund_BE` | `sh_transfer_fund` | be | aggregate / policy-month |
| `cashflows_sh_transfer_if_BE` | `sh_transfer_if` | be | aggregate / policy-month |
| `cashflows_sh_transfer_if_MC` | `sh_transfer_if` | mc | aggregate / policy-month |
| `cashflows_shareholder_guarantee_cost_BE` | `shareholder_guarantee_cost` | be | aggregate / policy-month |
| `cashflows_shareholder_tax_BE` | `shareholder_tax` | be | aggregate / policy-month |
| `cashflows_start_interest_BE` | `start_interest` | be | aggregate / policy-month |
| `cashflows_start_interest_MC` | `start_interest` | mc | aggregate / policy-month |
| `cashflows_start_net_BE` | `start_net` | be | aggregate / policy-month |
| `cashflows_start_net_MC` | `start_net` | mc | aggregate / policy-month |
| `cashflows_surplus_arising_BE` | `surplus_arising` | be | aggregate / policy-month |
| `cashflows_surplus_expense_BE` | `surplus_expense` | be | aggregate / policy-month |
| `cashflows_surplus_flooring_BE` | `surplus_flooring` | be | aggregate / policy-month |
| `cashflows_surplus_investment_BE` | `surplus_investment` | be | aggregate / policy-month |
| `cashflows_surplus_maturity_BE` | `surplus_maturity` | be | aggregate / policy-month |
| `cashflows_surplus_mortality_BE` | `surplus_mortality` | be | aggregate / policy-month |
| `cashflows_surplus_residual_BE` | `surplus_residual` | be | aggregate / policy-month |
| `cashflows_surplus_surrender_BE` | `surplus_surrender` | be | aggregate / policy-month |
| `cashflows_surplus_transfer_BE` | `surplus_transfer` | be | aggregate / policy-month |
| `cashflows_surrender_outgo_BE` | `surrender_outgo` | be | aggregate / policy-month |
| `cashflows_surrender_outgo_MC` | `surrender_outgo` | mc | aggregate / policy-month |
| `cashflows_tax_loss_bf_BE` | `tax_loss_bf` | be | aggregate / policy-month |
| `cashflows_tax_loss_cf_BE` | `tax_loss_cf` | be | aggregate / policy-month |
| `cashflows_tax_relief_used_BE` | `tax_relief_used` | be | aggregate / policy-month |
| `cashflows_taxable_profit_BE` | `taxable_profit` | be | aggregate / policy-month |
| `cashflows_vested_bonus_if_BE` | `vested_bonus_if` | be | aggregate / policy-month |
| `cashflows_vested_bonus_if_MC` | `vested_bonus_if` | mc | aggregate / policy-month |
| `cashflows_vif_traditional_BE` | `vif_traditional` | be | aggregate / policy-month |
| `MCEV_anw_MC` | `anw` | mc | aggregate / policy-month |
| `MCEV_capital_expense_MC` | `capital_expense` | mc | aggregate / policy-month |
| `MCEV_capital_movement_MC` | `capital_movement` | mc | aggregate / policy-month |
| `MCEV_capital_movement_disc_MC` | `capital_movement_disc` | mc | aggregate / policy-month |
| `MCEV_capital_rf_return_MC` | `capital_rf_return` | mc | aggregate / policy-month |
| `MCEV_capital_rf_return_disc_MC` | `capital_rf_return_disc` | mc | aggregate / policy-month |
| `MCEV_capital_rf_tax_MC` | `capital_rf_tax` | mc | aggregate / policy-month |
| `MCEV_crnhr_MC` | `crnhr` | mc | aggregate / policy-month |
| `MCEV_crnhr_disc_MC` | `crnhr_disc` | mc | aggregate / policy-month |
| `MCEV_crnhr_flow_MC` | `crnhr_flow` | mc | aggregate / policy-month |
| `MCEV_direct_disc_MC` | `direct_disc` | mc | aggregate / policy-month |
| `MCEV_direct_flow_MC` | `direct_flow` | mc | aggregate / policy-month |
| `MCEV_direct_value_MC` | `direct_value` | mc | aggregate / policy-month |
| `MCEV_frictional_cost_MC` | `frictional_cost` | mc | aggregate / policy-month |
| `MCEV_frictional_disc_MC` | `frictional_disc` | mc | aggregate / policy-month |
| `MCEV_frictional_flow_MC` | `frictional_flow` | mc | aggregate / policy-month |
| `MCEV_mc_guarantee_cost_MC` | `mc_guarantee_cost` | mc | aggregate / policy-month |
| `MCEV_mcev_before_tvog_MC` | `mcev_before_tvog` | mc | aggregate / policy-month |
| `MCEV_mcev_capital_MC` | `mcev_capital` | mc | aggregate / policy-month |
| `MCEV_mcev_transfer_MC` | `mcev_transfer` | mc | aggregate / policy-month |
| `MCEV_mcev_transfer_after_tax_MC` | `mcev_transfer_after_tax` | mc | aggregate / policy-month |
| `MCEV_mcev_transfer_tax_MC` | `mcev_transfer_tax` | mc | aggregate / policy-month |
| `MCEV_nh_driver_MC` | `nh_driver` | mc | aggregate / policy-month |
| `MCEV_nh_requirement_MC` | `nh_requirement` | mc | aggregate / policy-month |
| `MCEV_pv_capital_movements_MC` | `pv_capital_movements` | mc | aggregate / policy-month |
| `MCEV_pv_capital_rf_return_MC` | `pv_capital_rf_return` | mc | aggregate / policy-month |
| `MCEV_pvfp_MC` | `pvfp` | mc | aggregate / policy-month |
| `MCEV_pvfp_flow_MC` | `pvfp_flow` | mc | aggregate / policy-month |
| `MCEV_vif_before_tvog_MC` | `vif_before_tvog` | mc | aggregate / policy-month |
| `MCEV_vnb_before_tvog_MC` | `vnb_before_tvog` | mc | aggregate / policy-month |
| `time_bonus_vests` | `bonus_vests` | - | aggregate / policy-month |
| `time_in_projection` | `in_projection` | - | aggregate / policy-month |
| `time_maturity` | `maturity` | - | aggregate / policy-month |
| `time_premium_due` | `premium_due` | - | aggregate / policy-month |
| `policy_month` | `policy_month` | - | seriatim step 0 |
| `reserve` | `reserve_pp` | - | seriatim step 0 |
| `raw_gpv` | `res_raw_pp` | - | seriatim step 0 |
| `reserve_floor_code` | `reserve_floor_code` | - | seriatim step 0 |
| `surrender_value` | `sv_pp` | be | seriatim step 0 |
| `sv_binding` | `sv_binding` | be | seriatim step 0 |
| `asset_share` | `as_close` | be | seriatim step 0 |
| `bel` | `liability_pp` | be | seriatim step 0 |
| `mc_liability` | `liability_pp` | mc | seriatim step 0 |
| `required_margin` | `rsm_pp` | - | seriatim step 0 |
| `capital_held` | `capital_pp` | - | seriatim step 0 |
| `traditional_vif` | `vif_traditional` | - | seriatim step 0 |
| `pvfp` | `pvfp` | - | seriatim step 0 |
| `frictional_cost` | `frictional_cost` | - | seriatim step 0 |
| `crnhr` | `crnhr` | - | seriatim step 0 |
| `vif_before_tvog` | `vif_before_tvog` | - | seriatim step 0 |
| `mcev_before_tvog` | `mcev_before_tvog` | - | seriatim step 0 |
| `vnb_before_tvog` | `vnb_before_tvog` | - | seriatim step 0 |
| `sum_at_risk` | `sar_pp` | - | seriatim step 0 |
| `annualised_premium` | `annualised_premium` | - | seriatim step 0 |
| `sum_assured` | `sum_assured` | - | seriatim step 0 |
| `ssv_first_special_step` | `ssv_first_special_step` | be | seriatim step 0 |
| `vested_bonus` | `rb_vested` | be | seriatim step 0 |
| `time_in_projection` | `in_projection` | - | seriatim step 0 |
| `time_premium_due` | `premium_due` | - | seriatim step 0 |
| `time_bonus_vests` | `bonus_vests` | - | seriatim step 0 |
| `time_maturity` | `maturity` | - | seriatim step 0 |
| `payout_ratio` | `payout_ratio` | be | seriatim step 0 |
| `cost_of_guarantee` | `cost_of_guarantee` | be | seriatim step 0 |
| `cost_of_smoothing` | `cost_of_smoothing` | be | seriatim step 0 |
| `ifrs17_fcf` | `i17_fcf` | - | seriatim step 0 |
| `ifrs17_risk_adjustment` | `risk_adjustment` | - | seriatim step 0 |
| `ifrs17_recognition_margin` | `recognition_margin` | - | seriatim step 0 |
| `ifrs17_csm` | `csm` | - | seriatim step 0 |
| `ifrs17_loss_component` | `loss_component` | - | seriatim step 0 |
| `ifrs17_profitability_code` | `profitability_code` | - | seriatim step 0 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_liability_pp_reserving` | `liability_if` | `in_force_end` | reserving | 1 |
| `cashflows_res_raw_pp_reserving` | `res_raw_if` | `res_in_force` | reserving | 1 |
| `cashflows_reserve_pp_reserving` | `res_held_if` | `res_in_force` | reserving | 1 |
| `cashflows_capital_pp_BE` | `capital_if` | `pf_in_force` | be | 1 |
| `cashflows_liability_pp_BE` | `liability_if` | `in_force_end` | be | 1 |
| `cashflows_liability_pp_MC` | `liability_if` | `in_force_end` | mc | 1 |
| `cashflows_rsm_pp_BE` | `rsm_if` | `pf_in_force` | be | 1 |

## TERM

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `Modal_Factor` | `modal_factor` | - | key |
| `decrements_deaths_reserving` | `deaths` | reserving | aggregate / policy-month |
| `decrements_lapses_reserving` | `lapses` | reserving | aggregate / policy-month |
| `decrements_lives_so_begin_reserving` | `lives_begin` | reserving | aggregate / policy-month |
| `decrements_lives_so_end_reserving` | `lives_end` | reserving | aggregate / policy-month |
| `decrements_maturities_reserving` | `maturities` | reserving | aggregate / policy-month |
| `cashflows_claim_expenses_reserving` | `claim_expenses` | reserving | aggregate / policy-month |
| `cashflows_commissions_reserving` | `commissions` | reserving | aggregate / policy-month |
| `cashflows_death_benefits_reserving` | `death_benefits` | reserving | aggregate / policy-month |
| `cashflows_discounted_cf_with_reins_reserving` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `cashflows_discounted_net_cf_reserving` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_initial_expense_reserving` | `initial_expense` | reserving | aggregate / policy-month |
| `cashflows_interest_on_cashflows_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cf_with_reinsurance_reserving` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_premiums_reserving` | `premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_premiums_reserving` | `reins_premiums` | reserving | aggregate / policy-month |
| `cashflows_reins_recoveries_reserving` | `reins_recoveries` | reserving | aggregate / policy-month |
| `cashflows_reins_sum_assured_reserving` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `cashflows_renewal_expenses_reserving` | `renewal_expenses` | reserving | aggregate / policy-month |
| `cashflows_surrender_benefits_reserving` | `surrender_benefits` | reserving | aggregate / policy-month |
| `decrements_deaths_BE` | `deaths` | be | aggregate / policy-month |
| `decrements_lapses_BE` | `lapses` | be | aggregate / policy-month |
| `decrements_lives_so_begin_BE` | `lives_begin` | be | aggregate / policy-month |
| `decrements_lives_so_end_BE` | `lives_end` | be | aggregate / policy-month |
| `decrements_maturities_BE` | `maturities` | be | aggregate / policy-month |
| `cashflows_be_claim_expenses_BE` | `claim_expenses` | be | aggregate / policy-month |
| `cashflows_be_commissions_BE` | `commissions` | be | aggregate / policy-month |
| `cashflows_be_death_benefits_BE` | `death_benefits` | be | aggregate / policy-month |
| `cashflows_be_initial_expense_BE` | `initial_expense` | be | aggregate / policy-month |
| `cashflows_be_interest_on_cashflows_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_be_net_cf_BE` | `be_net_cf` | be | aggregate / policy-month |
| `cashflows_be_premiums_BE` | `premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_be_reinsurance_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_be_renewal_expenses_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `cashflows_be_reserves_BE` | `be_reserves` | be | aggregate / policy-month |
| `cashflows_be_surrender_benefits_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `cashflows_cost_of_capital_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `cashflows_gross_sar_BE` | `gross_sar` | be | aggregate / policy-month |
| `cashflows_increase_in_reserves_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `cashflows_increase_in_solvency_capital_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `cashflows_interest_on_reserves_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `cashflows_interest_on_solvency_capital_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `cashflows_net_cf_with_reinsurance_BE` | `net_cf_with_reinsurance` | be | aggregate / policy-month |
| `cashflows_net_profit_after_sm_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `cashflows_net_profit_before_sm_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `cashflows_net_sar_BE` | `net_sar` | be | aggregate / policy-month |
| `cashflows_part1_sm_BE` | `part1_sm` | be | aggregate / policy-month |
| `cashflows_part2_sm_BE` | `part2_sm` | be | aggregate / policy-month |
| `cashflows_profit_before_tax_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `cashflows_profit_transfer_BE` | `profit_transfer` | be | aggregate / policy-month |
| `cashflows_reins_premiums_BE` | `reins_premiums` | be | aggregate / policy-month |
| `cashflows_reins_recoveries_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `cashflows_reins_sum_assured_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `cashflows_required_solvency_capital_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `cashflows_tax_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_bel_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_bel_pp_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_coc_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_fcc_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_ifrs_expense_capital_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_interest_on_cashflows_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_interest_on_reserve_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_interest_on_sm_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_net_cf_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_net_profit_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_profit_before_tax_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_profit_transfer_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_profit_transfer_interest_on_sm_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pv_premium_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_tax_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_tax_interest_on_sm_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_pv_premium_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_bel_BE` | `bel` | be | seriatim step 0 |
| `MCEV_fcc_BE` | `fcc` | be | seriatim step 0 |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | seriatim step 0 |
| `Annualised_premium` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_bel_pp_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_ifrs_bel_pp_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## UNIT_LINKED

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `decrements_cessations_active_reserving` | `cessations_A` | reserving | aggregate / policy-month |
| `decrements_deaths_active_reserving` | `deaths_A` | reserving | aggregate / policy-month |
| `decrements_deaths_dpf_reserving` | `deaths_D` | reserving | aggregate / policy-month |
| `decrements_deaths_paid_up_reserving` | `deaths_R` | reserving | aggregate / policy-month |
| `decrements_deaths_pfb_reserving` | `deaths_pfb` | reserving | aggregate / policy-month |
| `decrements_deaths_settlement_reserving` | `deaths_S` | reserving | aggregate / policy-month |
| `decrements_exits_active_paid_reserving` | `paid_out_A` | reserving | aggregate / policy-month |
| `decrements_exits_dpf_lock_in_reserving` | `lockin_exits_D` | reserving | aggregate / policy-month |
| `decrements_exits_funded_reserving` | `maturity_exits_F` | reserving | aggregate / policy-month |
| `decrements_exits_settlement_reserving` | `settlement_exits` | reserving | aggregate / policy-month |
| `decrements_expiries_paid_up_reserving` | `expiries_R` | reserving | aggregate / policy-month |
| `decrements_lives_active_begin_reserving` | `A_begin` | reserving | aggregate / policy-month |
| `decrements_lives_active_end_reserving` | `A_end` | reserving | aggregate / policy-month |
| `decrements_lives_dpf_begin_reserving` | `D_begin` | reserving | aggregate / policy-month |
| `decrements_lives_dpf_end_reserving` | `D_end` | reserving | aggregate / policy-month |
| `decrements_lives_funded_begin_reserving` | `F_begin` | reserving | aggregate / policy-month |
| `decrements_lives_funded_end_reserving` | `F_end` | reserving | aggregate / policy-month |
| `decrements_lives_paid_up_begin_reserving` | `R_begin` | reserving | aggregate / policy-month |
| `decrements_lives_paid_up_end_reserving` | `R_end` | reserving | aggregate / policy-month |
| `decrements_lives_settlement_begin_reserving` | `S_begin` | reserving | aggregate / policy-month |
| `decrements_lives_settlement_end_reserving` | `S_end` | reserving | aggregate / policy-month |
| `decrements_lives_total_end_reserving` | `lives_end` | reserving | aggregate / policy-month |
| `decrements_maturities_active_reserving` | `maturities_A` | reserving | aggregate / policy-month |
| `decrements_maturities_funded_reserving` | `maturities_F` | reserving | aggregate / policy-month |
| `decrements_maturities_paid_up_reserving` | `maturities_R` | reserving | aggregate / policy-month |
| `decrements_maturities_reserving` | `maturities` | reserving | aggregate / policy-month |
| `decrements_maturities_settlement_reserving` | `S_last` | reserving | aggregate / policy-month |
| `decrements_surrenders_active_reserving` | `surrenders_A` | reserving | aggregate / policy-month |
| `decrements_surrenders_paid_up_reserving` | `surrenders_R` | reserving | aggregate / policy-month |
| `decrements_transfers_to_dpf_reserving` | `to_dpf` | reserving | aggregate / policy-month |
| `decrements_transfers_to_paid_up_reserving` | `to_rpu` | reserving | aggregate / policy-month |
| `decrements_transfers_to_settlement_reserving` | `to_settlement` | reserving | aggregate / policy-month |
| `cashflows_annuity_purchase_reserving` | `annuity_purchase` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_active_death_reserving` | `death_non_unit_A` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_active_maturity_top_up_reserving` | `maturity_guarantee_A` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_additions_reserving` | `addition_outgo` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_dpf_guarantee_reserving` | `dpf_guarantee_cost` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_funded_maturity_top_up_reserving` | `maturity_guarantee_F` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_paid_up_death_reserving` | `death_non_unit_R` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_paid_up_maturity_top_up_reserving` | `maturity_guarantee_R` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_pfb_lump_sum_reserving` | `pfb_lump_sum` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_return_of_charges_reserving` | `return_of_charges` | reserving | aggregate / policy-month |
| `cashflows_benefits_non_unit_total_reserving` | `non_unit_benefit_outgo` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_active_death_reserving` | `death_unit_A` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_active_discontinuance_reserving` | `surrender_unit_A` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_active_maturity_reserving` | `maturity_unit_A` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_dpf_death_reserving` | `dpf_death_paid` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_dpf_release_reserving` | `dpf_lockin_paid` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_funded_maturity_reserving` | `maturity_unit_F` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_paid_up_death_reserving` | `death_unit_R` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_paid_up_expiry_reserving` | `expiry_unit_R` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_paid_up_maturity_reserving` | `maturity_unit_R` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_paid_up_surrender_reserving` | `surrender_unit_R` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_settlement_death_reserving` | `settlement_death_outgo` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_settlement_instalment_reserving` | `settlement_instalment_outgo` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_total_reserving` | `unit_benefit_outgo` | reserving | aggregate / policy-month |
| `cashflows_benefits_unit_withdrawals_reserving` | `partial_withdrawal_outgo` | reserving | aggregate / policy-month |
| `cashflows_charges_administration_reserving` | `admin_income` | reserving | aggregate / policy-month |
| `cashflows_charges_allocation_reserving` | `pac_income` | reserving | aggregate / policy-month |
| `cashflows_charges_discontinuance_reserving` | `disc_charge_income` | reserving | aggregate / policy-month |
| `cashflows_charges_end_of_month_reserving` | `charges_end` | reserving | aggregate / policy-month |
| `cashflows_charges_fmc_active_reserving` | `fmc_income_A` | reserving | aggregate / policy-month |
| `cashflows_charges_fmc_dpf_reserving` | `dpf_fmc` | reserving | aggregate / policy-month |
| `cashflows_charges_fmc_paid_up_reserving` | `rpu_fmc_total` | reserving | aggregate / policy-month |
| `cashflows_charges_fmc_settlement_reserving` | `settlement_fmc_income` | reserving | aggregate / policy-month |
| `cashflows_charges_funded_reserving` | `pfb_charge_income` | reserving | aggregate / policy-month |
| `cashflows_charges_guarantee_reserving` | `gc_income` | reserving | aggregate / policy-month |
| `cashflows_charges_mortality_reserving` | `mc_income` | reserving | aggregate / policy-month |
| `cashflows_charges_start_of_month_reserving` | `charges_start` | reserving | aggregate / policy-month |
| `cashflows_charges_total_reserving` | `charge_income` | reserving | aggregate / policy-month |
| `cashflows_claim_expenses_reserving` | `claim_expenses` | reserving | aggregate / policy-month |
| `cashflows_commissions_reserving` | `commissions` | reserving | aggregate / policy-month |
| `cashflows_fund_expenses_reserving` | `fund_expenses` | reserving | aggregate / policy-month |
| `cashflows_funded_premiums_reserving` | `pfb_premium_outgo` | reserving | aggregate / policy-month |
| `cashflows_funds_active_reserving` | `unit_reserve_A` | reserving | aggregate / policy-month |
| `cashflows_funds_dpf_reserving` | `dpf_close` | reserving | aggregate / policy-month |
| `cashflows_funds_funded_reserving` | `pfb_close_total` | reserving | aggregate / policy-month |
| `cashflows_funds_paid_up_reserving` | `rpu_close_total` | reserving | aggregate / policy-month |
| `cashflows_funds_settlement_reserving` | `stl_close_total` | reserving | aggregate / policy-month |
| `cashflows_gf_reserve_dcf_reserving` | `gf_reserve_dcf` | reserving | aggregate / policy-month |
| `cashflows_gf_reserve_floor_reserving` | `gf_reserve_floor` | reserving | aggregate / policy-month |
| `cashflows_gf_reserve_held_reserving` | `gf_reserve_held` | reserving | aggregate / policy-month |
| `cashflows_gf_reserve_pp_reserving` | `gf_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_initial_expense_reserving` | `initial_expense` | reserving | aggregate / policy-month |
| `cashflows_interest_on_cashflows_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_non_unit_reserve_pp_reserving` | `non_unit_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_non_unit_reserve_reserving` | `non_unit_reserve` | reserving | aggregate / policy-month |
| `cashflows_pfb_remaining_premium_annuity_pp_reserving` | `pfb_annuity_pp` | reserving | aggregate / policy-month |
| `cashflows_premiums_allocated_reserving` | `allocated_premiums` | reserving | aggregate / policy-month |
| `cashflows_premiums_reserving` | `premium_income` | reserving | aggregate / policy-month |
| `cashflows_renewal_expenses_reserving` | `renewal_expenses` | reserving | aggregate / policy-month |
| `cashflows_residual_additions_reserving` | `residual_additions` | reserving | aggregate / policy-month |
| `cashflows_revival_provision_reserving` | `revival_provision` | reserving | aggregate / policy-month |
| `cashflows_sum_at_risk_reserving` | `sum_at_risk` | reserving | aggregate / policy-month |
| `cashflows_total_reserve_pp_reserving` | `total_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_total_reserve_reserving` | `total_reserve` | reserving | aggregate / policy-month |
| `cashflows_unit_reserve_reserving` | `unit_reserve` | reserving | aggregate / policy-month |
| `cashflows_vesting_commutation_reserving` | `vesting_commutation` | reserving | aggregate / policy-month |
| `decrements_cessations_active_BE` | `cessations_A` | be | aggregate / policy-month |
| `decrements_cessations_active_MC` | `cessations_A` | mc | aggregate / policy-month |
| `decrements_deaths_active_BE` | `deaths_A` | be | aggregate / policy-month |
| `decrements_deaths_active_MC` | `deaths_A` | mc | aggregate / policy-month |
| `decrements_deaths_dpf_BE` | `deaths_D` | be | aggregate / policy-month |
| `decrements_deaths_dpf_MC` | `deaths_D` | mc | aggregate / policy-month |
| `decrements_deaths_paid_up_BE` | `deaths_R` | be | aggregate / policy-month |
| `decrements_deaths_paid_up_MC` | `deaths_R` | mc | aggregate / policy-month |
| `decrements_deaths_pfb_BE` | `deaths_pfb` | be | aggregate / policy-month |
| `decrements_deaths_pfb_MC` | `deaths_pfb` | mc | aggregate / policy-month |
| `decrements_deaths_settlement_BE` | `deaths_S` | be | aggregate / policy-month |
| `decrements_deaths_settlement_MC` | `deaths_S` | mc | aggregate / policy-month |
| `decrements_exits_active_paid_BE` | `paid_out_A` | be | aggregate / policy-month |
| `decrements_exits_active_paid_MC` | `paid_out_A` | mc | aggregate / policy-month |
| `decrements_exits_dpf_lock_in_BE` | `lockin_exits_D` | be | aggregate / policy-month |
| `decrements_exits_dpf_lock_in_MC` | `lockin_exits_D` | mc | aggregate / policy-month |
| `decrements_exits_funded_BE` | `maturity_exits_F` | be | aggregate / policy-month |
| `decrements_exits_funded_MC` | `maturity_exits_F` | mc | aggregate / policy-month |
| `decrements_exits_settlement_BE` | `settlement_exits` | be | aggregate / policy-month |
| `decrements_exits_settlement_MC` | `settlement_exits` | mc | aggregate / policy-month |
| `decrements_expiries_paid_up_BE` | `expiries_R` | be | aggregate / policy-month |
| `decrements_expiries_paid_up_MC` | `expiries_R` | mc | aggregate / policy-month |
| `decrements_lives_active_begin_BE` | `A_begin` | be | aggregate / policy-month |
| `decrements_lives_active_begin_MC` | `A_begin` | mc | aggregate / policy-month |
| `decrements_lives_active_end_BE` | `A_end` | be | aggregate / policy-month |
| `decrements_lives_active_end_MC` | `A_end` | mc | aggregate / policy-month |
| `decrements_lives_dpf_begin_BE` | `D_begin` | be | aggregate / policy-month |
| `decrements_lives_dpf_begin_MC` | `D_begin` | mc | aggregate / policy-month |
| `decrements_lives_dpf_end_BE` | `D_end` | be | aggregate / policy-month |
| `decrements_lives_dpf_end_MC` | `D_end` | mc | aggregate / policy-month |
| `decrements_lives_funded_begin_BE` | `F_begin` | be | aggregate / policy-month |
| `decrements_lives_funded_begin_MC` | `F_begin` | mc | aggregate / policy-month |
| `decrements_lives_funded_end_BE` | `F_end` | be | aggregate / policy-month |
| `decrements_lives_funded_end_MC` | `F_end` | mc | aggregate / policy-month |
| `decrements_lives_paid_up_begin_BE` | `R_begin` | be | aggregate / policy-month |
| `decrements_lives_paid_up_begin_MC` | `R_begin` | mc | aggregate / policy-month |
| `decrements_lives_paid_up_end_BE` | `R_end` | be | aggregate / policy-month |
| `decrements_lives_paid_up_end_MC` | `R_end` | mc | aggregate / policy-month |
| `decrements_lives_settlement_begin_BE` | `S_begin` | be | aggregate / policy-month |
| `decrements_lives_settlement_begin_MC` | `S_begin` | mc | aggregate / policy-month |
| `decrements_lives_settlement_end_BE` | `S_end` | be | aggregate / policy-month |
| `decrements_lives_settlement_end_MC` | `S_end` | mc | aggregate / policy-month |
| `decrements_lives_total_end_BE` | `lives_end` | be | aggregate / policy-month |
| `decrements_lives_total_end_MC` | `lives_end` | mc | aggregate / policy-month |
| `decrements_maturities_BE` | `maturities` | be | aggregate / policy-month |
| `decrements_maturities_MC` | `maturities` | mc | aggregate / policy-month |
| `decrements_maturities_active_BE` | `maturities_A` | be | aggregate / policy-month |
| `decrements_maturities_active_MC` | `maturities_A` | mc | aggregate / policy-month |
| `decrements_maturities_funded_BE` | `maturities_F` | be | aggregate / policy-month |
| `decrements_maturities_funded_MC` | `maturities_F` | mc | aggregate / policy-month |
| `decrements_maturities_paid_up_BE` | `maturities_R` | be | aggregate / policy-month |
| `decrements_maturities_paid_up_MC` | `maturities_R` | mc | aggregate / policy-month |
| `decrements_maturities_settlement_BE` | `S_last` | be | aggregate / policy-month |
| `decrements_maturities_settlement_MC` | `S_last` | mc | aggregate / policy-month |
| `decrements_surrenders_active_BE` | `surrenders_A` | be | aggregate / policy-month |
| `decrements_surrenders_active_MC` | `surrenders_A` | mc | aggregate / policy-month |
| `decrements_surrenders_paid_up_BE` | `surrenders_R` | be | aggregate / policy-month |
| `decrements_surrenders_paid_up_MC` | `surrenders_R` | mc | aggregate / policy-month |
| `decrements_transfers_to_dpf_BE` | `to_dpf` | be | aggregate / policy-month |
| `decrements_transfers_to_dpf_MC` | `to_dpf` | mc | aggregate / policy-month |
| `decrements_transfers_to_paid_up_BE` | `to_rpu` | be | aggregate / policy-month |
| `decrements_transfers_to_paid_up_MC` | `to_rpu` | mc | aggregate / policy-month |
| `decrements_transfers_to_settlement_BE` | `to_settlement` | be | aggregate / policy-month |
| `decrements_transfers_to_settlement_MC` | `to_settlement` | mc | aggregate / policy-month |
| `cashflows_annuity_purchase_BE` | `annuity_purchase` | be | aggregate / policy-month |
| `cashflows_annuity_purchase_MC` | `annuity_purchase` | mc | aggregate / policy-month |
| `cashflows_be_net_cf_BE` | `be_net_cf` | be | aggregate / policy-month |
| `cashflows_be_reserves_BE` | `be_reserves` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_active_death_BE` | `death_non_unit_A` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_active_maturity_top_up_BE` | `maturity_guarantee_A` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_additions_BE` | `addition_outgo` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_dpf_guarantee_BE` | `dpf_guarantee_cost` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_funded_maturity_top_up_BE` | `maturity_guarantee_F` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_funded_maturity_top_up_MC` | `maturity_guarantee_F` | mc | aggregate / policy-month |
| `cashflows_benefits_non_unit_paid_up_death_BE` | `death_non_unit_R` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_paid_up_maturity_top_up_BE` | `maturity_guarantee_R` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_pfb_lump_sum_BE` | `pfb_lump_sum` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_pfb_lump_sum_MC` | `pfb_lump_sum` | mc | aggregate / policy-month |
| `cashflows_benefits_non_unit_return_of_charges_BE` | `return_of_charges` | be | aggregate / policy-month |
| `cashflows_benefits_non_unit_total_BE` | `non_unit_benefit_outgo` | be | aggregate / policy-month |
| `cashflows_benefits_unit_active_death_BE` | `death_unit_A` | be | aggregate / policy-month |
| `cashflows_benefits_unit_active_discontinuance_BE` | `surrender_unit_A` | be | aggregate / policy-month |
| `cashflows_benefits_unit_active_maturity_BE` | `maturity_unit_A` | be | aggregate / policy-month |
| `cashflows_benefits_unit_dpf_death_BE` | `dpf_death_paid` | be | aggregate / policy-month |
| `cashflows_benefits_unit_dpf_release_BE` | `dpf_lockin_paid` | be | aggregate / policy-month |
| `cashflows_benefits_unit_funded_maturity_BE` | `maturity_unit_F` | be | aggregate / policy-month |
| `cashflows_benefits_unit_funded_maturity_MC` | `maturity_unit_F` | mc | aggregate / policy-month |
| `cashflows_benefits_unit_paid_up_death_BE` | `death_unit_R` | be | aggregate / policy-month |
| `cashflows_benefits_unit_paid_up_expiry_BE` | `expiry_unit_R` | be | aggregate / policy-month |
| `cashflows_benefits_unit_paid_up_maturity_BE` | `maturity_unit_R` | be | aggregate / policy-month |
| `cashflows_benefits_unit_paid_up_surrender_BE` | `surrender_unit_R` | be | aggregate / policy-month |
| `cashflows_benefits_unit_settlement_death_BE` | `settlement_death_outgo` | be | aggregate / policy-month |
| `cashflows_benefits_unit_settlement_death_MC` | `settlement_death_outgo` | mc | aggregate / policy-month |
| `cashflows_benefits_unit_settlement_instalment_BE` | `settlement_instalment_outgo` | be | aggregate / policy-month |
| `cashflows_benefits_unit_settlement_instalment_MC` | `settlement_instalment_outgo` | mc | aggregate / policy-month |
| `cashflows_benefits_unit_total_BE` | `unit_benefit_outgo` | be | aggregate / policy-month |
| `cashflows_benefits_unit_withdrawals_BE` | `partial_withdrawal_outgo` | be | aggregate / policy-month |
| `cashflows_charges_administration_BE` | `admin_income` | be | aggregate / policy-month |
| `cashflows_charges_allocation_BE` | `pac_income` | be | aggregate / policy-month |
| `cashflows_charges_discontinuance_BE` | `disc_charge_income` | be | aggregate / policy-month |
| `cashflows_charges_end_of_month_BE` | `charges_end` | be | aggregate / policy-month |
| `cashflows_charges_fmc_active_BE` | `fmc_income_A` | be | aggregate / policy-month |
| `cashflows_charges_fmc_dpf_BE` | `dpf_fmc` | be | aggregate / policy-month |
| `cashflows_charges_fmc_paid_up_BE` | `rpu_fmc_total` | be | aggregate / policy-month |
| `cashflows_charges_fmc_settlement_BE` | `settlement_fmc_income` | be | aggregate / policy-month |
| `cashflows_charges_fmc_settlement_MC` | `settlement_fmc_income` | mc | aggregate / policy-month |
| `cashflows_charges_funded_BE` | `pfb_charge_income` | be | aggregate / policy-month |
| `cashflows_charges_funded_MC` | `pfb_charge_income` | mc | aggregate / policy-month |
| `cashflows_charges_guarantee_BE` | `gc_income` | be | aggregate / policy-month |
| `cashflows_charges_mortality_BE` | `mc_income` | be | aggregate / policy-month |
| `cashflows_charges_start_of_month_BE` | `charges_start` | be | aggregate / policy-month |
| `cashflows_charges_total_BE` | `charge_income` | be | aggregate / policy-month |
| `cashflows_claim_expenses_BE` | `claim_expenses` | be | aggregate / policy-month |
| `cashflows_commissions_BE` | `commissions` | be | aggregate / policy-month |
| `cashflows_cost_of_capital_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `cashflows_fund_expenses_BE` | `fund_expenses` | be | aggregate / policy-month |
| `cashflows_funded_premiums_BE` | `pfb_premium_outgo` | be | aggregate / policy-month |
| `cashflows_funded_premiums_MC` | `pfb_premium_outgo` | mc | aggregate / policy-month |
| `cashflows_funds_active_BE` | `unit_reserve_A` | be | aggregate / policy-month |
| `cashflows_funds_dpf_BE` | `dpf_close` | be | aggregate / policy-month |
| `cashflows_funds_funded_BE` | `pfb_close_total` | be | aggregate / policy-month |
| `cashflows_funds_funded_MC` | `pfb_close_total` | mc | aggregate / policy-month |
| `cashflows_funds_paid_up_BE` | `rpu_close_total` | be | aggregate / policy-month |
| `cashflows_funds_settlement_BE` | `stl_close_total` | be | aggregate / policy-month |
| `cashflows_funds_settlement_MC` | `stl_close_total` | mc | aggregate / policy-month |
| `cashflows_gf_reserve_dcf_BE` | `gf_reserve_dcf` | be | aggregate / policy-month |
| `cashflows_gf_reserve_floor_BE` | `gf_reserve_floor` | be | aggregate / policy-month |
| `cashflows_gf_reserve_held_BE` | `gf_reserve_held` | be | aggregate / policy-month |
| `cashflows_gf_reserve_pp_BE` | `gf_reserve_pp` | be | aggregate / policy-month |
| `cashflows_increase_in_reserves_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `cashflows_increase_in_solvency_capital_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `cashflows_initial_expense_BE` | `initial_expense` | be | aggregate / policy-month |
| `cashflows_interest_on_cashflows_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_interest_on_reserves_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `cashflows_interest_on_solvency_capital_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `cashflows_net_cashflows_BE` | `net_cashflows` | be | aggregate / policy-month |
| `cashflows_net_profit_after_sm_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `cashflows_net_profit_before_sm_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `cashflows_non_unit_reserve_BE` | `non_unit_reserve` | be | aggregate / policy-month |
| `cashflows_non_unit_reserve_pp_BE` | `non_unit_reserve_pp` | be | aggregate / policy-month |
| `cashflows_non_unit_segment_profit_BE` | `non_unit_segment_profit` | be | aggregate / policy-month |
| `cashflows_part1_sm_BE` | `part1_sm` | be | aggregate / policy-month |
| `cashflows_part2_sm_BE` | `part2_sm` | be | aggregate / policy-month |
| `cashflows_pfb_remaining_premium_annuity_pp_BE` | `pfb_annuity_pp` | be | aggregate / policy-month |
| `cashflows_pfb_remaining_premium_annuity_pp_MC` | `pfb_annuity_pp` | mc | aggregate / policy-month |
| `cashflows_premiums_BE` | `premium_income` | be | aggregate / policy-month |
| `cashflows_premiums_allocated_BE` | `allocated_premiums` | be | aggregate / policy-month |
| `cashflows_profit_before_tax_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `cashflows_profit_transfer_BE` | `profit_transfer` | be | aggregate / policy-month |
| `cashflows_renewal_expenses_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `cashflows_required_solvency_capital_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `cashflows_residual_additions_BE` | `residual_additions` | be | aggregate / policy-month |
| `cashflows_revival_provision_BE` | `revival_provision` | be | aggregate / policy-month |
| `cashflows_sum_at_risk_BE` | `sum_at_risk` | be | aggregate / policy-month |
| `cashflows_tax_BE` | `tax` | be | aggregate / policy-month |
| `cashflows_total_profit_BE` | `total_profit` | be | aggregate / policy-month |
| `cashflows_total_reserve_BE` | `total_reserve` | be | aggregate / policy-month |
| `cashflows_total_reserve_pp_BE` | `total_reserve_pp` | be | aggregate / policy-month |
| `cashflows_unit_reserve_BE` | `unit_reserve` | be | aggregate / policy-month |
| `cashflows_unit_segment_profit_BE` | `unit_segment_profit` | be | aggregate / policy-month |
| `cashflows_vesting_commutation_BE` | `vesting_commutation` | be | aggregate / policy-month |
| `cashflows_vesting_commutation_MC` | `vesting_commutation` | mc | aggregate / policy-month |
| `MCEV_bel_MC` | `bel` | mc | aggregate / policy-month |
| `MCEV_bel_pp_MC` | `bel_pp` | mc | aggregate / policy-month |
| `MCEV_crnhr_MC` | `crnhr` | mc | aggregate / policy-month |
| `MCEV_crnhr_charge_MC` | `crnhr_charge` | mc | aggregate / policy-month |
| `MCEV_fcc_MC` | `fcc` | mc | aggregate / policy-month |
| `MCEV_frictional_cost_MC` | `frictional_cost` | mc | aggregate / policy-month |
| `MCEV_gf_bel_MC` | `gf_bel` | mc | aggregate / policy-month |
| `MCEV_increase_in_reserves_MC` | `mc_increase_in_reserves` | mc | aggregate / policy-month |
| `MCEV_interest_on_reserve_MC` | `mcev_interest_on_reserve` | mc | aggregate / policy-month |
| `MCEV_interest_on_sm_MC` | `interest_on_sm_mc` | mc | aggregate / policy-month |
| `MCEV_net_cf_MC` | `mc_net_cf` | mc | aggregate / policy-month |
| `MCEV_net_profit_MC` | `mcev_net_profit` | mc | aggregate / policy-month |
| `MCEV_profit_before_tax_MC` | `mcev_profit_before_tax` | mc | aggregate / policy-month |
| `MCEV_profit_transfer_MC` | `mcev_profit_transfer` | mc | aggregate / policy-month |
| `MCEV_pv_premium_MC` | `pv_premium` | mc | aggregate / policy-month |
| `MCEV_pvfp_MC` | `pvfp` | mc | aggregate / policy-month |
| `MCEV_required_solvency_capital_MC` | `required_solvency_capital` | mc | aggregate / policy-month |
| `MCEV_reserves_MC` | `mc_reserves` | mc | aggregate / policy-month |
| `MCEV_tax_MC` | `mcev_tax` | mc | aggregate / policy-month |
| `MCEV_vif_MC` | `vif` | mc | aggregate / policy-month |
| `cashflows_unit_reserve_reserving` | `unit_reserve` | reserving | seriatim step 0 |
| `cashflows_gf_reserve_held_reserving` | `gf_reserve_held` | reserving | seriatim step 0 |
| `cashflows_total_reserve_reserving` | `total_reserve` | reserving | seriatim step 0 |
| `MCEV_bel_MC` | `bel` | mc | seriatim step 0 |
| `MCEV_pvfp_MC` | `pvfp` | mc | seriatim step 0 |
| `MCEV_vif_MC` | `vif` | mc | seriatim step 0 |
| `cashflows_sum_at_risk_BE` | `sum_at_risk` | be | seriatim step 0 |
| `Annualised_premium` | `annualised_premium` | - | seriatim step 0 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_gf_reserve_pp_reserving` | `gf_reserve_held` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_non_unit_reserve_pp_reserving` | `non_unit_reserve` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_total_reserve_pp_reserving` | `total_reserve` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_gf_reserve_pp_BE` | `gf_reserve_held` | `eligible_reserve_lives` | be | 1 |
| `cashflows_non_unit_reserve_pp_BE` | `non_unit_reserve` | `eligible_reserve_lives` | be | 1 |
| `cashflows_total_reserve_pp_BE` | `total_reserve` | `eligible_reserve_lives` | be | 1 |
| `MCEV_bel_pp_MC` | `bel` | `eligible_reserve_lives` | mc | 1 |

## UNIVERSAL_LIFE

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `Modal_Factor` | `modal_factor` | - | key |
| `contract_premium_load_charge` | `premium_load_charge` | - | key |
| `contract_policy_fee_charge` | `policy_fee_charge` | - | key |
| `contract_net_amount_at_risk` | `net_amount_at_risk` | - | key |
| `contract_coi_rate` | `coi_rate` | - | key |
| `contract_coi_charge` | `coi_charge` | - | key |
| `contract_charges_due` | `charges_due` | - | key |
| `contract_charge_shortfall` | `charge_shortfall` | - | key |
| `contract_grace_months` | `grace_months` | - | key |
| `contract_declared_rate` | `declared_rate` | - | key |
| `contract_credited_rate` | `credited_rate` | - | key |
| `contract_floor_binds` | `floor_binds` | - | key |
| `contract_floor_credit` | `floor_credit` | - | key |
| `contract_death_benefit_pp` | `death_benefit_pp` | - | key |
| `contract_surrender_value_pp` | `surrender_value_pp` | - | key |
| `decrements_deaths_reserving` | `deaths` | reserving | aggregate / policy-month |
| `decrements_depletion_lapses_reserving` | `depletion_lapses` | reserving | aggregate / policy-month |
| `decrements_lives_so_begin_reserving` | `lives_begin` | reserving | aggregate / policy-month |
| `decrements_lives_so_end_reserving` | `lives_end` | reserving | aggregate / policy-month |
| `decrements_maturities_reserving` | `maturities` | reserving | aggregate / policy-month |
| `decrements_surrenders_reserving` | `surrenders` | reserving | aggregate / policy-month |
| `cashflows_claim_expenses_reserving` | `claim_expenses` | reserving | aggregate / policy-month |
| `cashflows_commissions_reserving` | `commissions` | reserving | aggregate / policy-month |
| `cashflows_death_benefits_reserving` | `death_benefits` | reserving | aggregate / policy-month |
| `cashflows_discounted_net_cf_reserving` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_initial_expense_reserving` | `initial_expense` | reserving | aggregate / policy-month |
| `cashflows_interest_on_cashflows_reserving` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `cashflows_maturity_benefits_reserving` | `maturity_benefits` | reserving | aggregate / policy-month |
| `cashflows_net_cashflows_reserving` | `net_cashflows` | reserving | aggregate / policy-month |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `cashflows_premiums_reserving` | `premiums` | reserving | aggregate / policy-month |
| `cashflows_renewal_expenses_reserving` | `renewal_expenses` | reserving | aggregate / policy-month |
| `cashflows_surrender_benefits_reserving` | `surrender_benefits` | reserving | aggregate / policy-month |
| `decrements_deaths_BE` | `deaths` | be | aggregate / policy-month |
| `decrements_depletion_lapses_BE` | `depletion_lapses` | be | aggregate / policy-month |
| `decrements_lives_so_begin_BE` | `lives_begin` | be | aggregate / policy-month |
| `decrements_lives_so_end_BE` | `lives_end` | be | aggregate / policy-month |
| `decrements_maturities_BE` | `maturities` | be | aggregate / policy-month |
| `decrements_surrenders_BE` | `surrenders` | be | aggregate / policy-month |
| `cashflows_be_claim_expenses_BE` | `claim_expenses` | be | aggregate / policy-month |
| `cashflows_be_commissions_BE` | `commissions` | be | aggregate / policy-month |
| `cashflows_be_death_benefits_BE` | `death_benefits` | be | aggregate / policy-month |
| `cashflows_be_initial_expense_BE` | `initial_expense` | be | aggregate / policy-month |
| `cashflows_be_interest_on_cashflows_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `cashflows_be_maturity_benefits_BE` | `maturity_benefits` | be | aggregate / policy-month |
| `cashflows_be_net_cf_BE` | `be_net_cf` | be | aggregate / policy-month |
| `cashflows_be_premiums_BE` | `premiums` | be | aggregate / policy-month |
| `cashflows_be_renewal_expenses_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `cashflows_be_reserves_BE` | `be_reserves` | be | aggregate / policy-month |
| `cashflows_be_surrender_benefits_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `cashflows_cost_of_capital_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `cashflows_discounted_net_cf_BE` | `discounted_net_cf` | be | aggregate / policy-month |
| `cashflows_gross_reserve_pp_BE` | `gross_reserve_pp` | be | aggregate / policy-month |
| `cashflows_gross_sar_BE` | `gross_sar` | be | aggregate / policy-month |
| `cashflows_increase_in_reserves_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `cashflows_increase_in_solvency_capital_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `cashflows_interest_on_reserves_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `cashflows_interest_on_solvency_capital_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `cashflows_net_profit_after_sm_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `cashflows_net_profit_before_sm_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `cashflows_net_sar_BE` | `net_sar` | be | aggregate / policy-month |
| `cashflows_part1_sm_BE` | `part1_sm` | be | aggregate / policy-month |
| `cashflows_part2_sm_BE` | `part2_sm` | be | aggregate / policy-month |
| `cashflows_profit_before_tax_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `cashflows_profit_transfer_BE` | `profit_transfer` | be | aggregate / policy-month |
| `cashflows_required_solvency_capital_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `cashflows_tax_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_bel_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_bel_pp_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_coc_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_fcc_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_interest_on_cashflows_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_interest_on_reserve_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_interest_on_sm_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_net_cf_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_net_profit_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_profit_before_tax_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_profit_transfer_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_profit_transfer_interest_on_sm_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_pv_premium_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_pvfp_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_tax_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_tax_interest_on_sm_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `ledger_account_begin_in_force_BE` | `account_begin_in_force` | be | aggregate / policy-month |
| `ledger_account_begin_in_force_reserving` | `account_begin_in_force` | reserving | aggregate / policy-month |
| `ledger_account_begin_pp` | `account_begin` | - | aggregate / policy-month |
| `ledger_account_charge_in_force_BE` | `account_charge_in_force` | be | aggregate / policy-month |
| `ledger_account_charge_in_force_reserving` | `account_charge_in_force` | reserving | aggregate / policy-month |
| `ledger_account_charge_pp` | `account_charge` | - | aggregate / policy-month |
| `ledger_account_credit_in_force_BE` | `account_credit_in_force` | be | aggregate / policy-month |
| `ledger_account_credit_in_force_reserving` | `account_credit_in_force` | reserving | aggregate / policy-month |
| `ledger_account_credit_pp` | `account_credit` | - | aggregate / policy-month |
| `ledger_account_deposit_in_force_BE` | `account_deposit_in_force` | be | aggregate / policy-month |
| `ledger_account_deposit_in_force_reserving` | `account_deposit_in_force` | reserving | aggregate / policy-month |
| `ledger_account_deposit_pp` | `account_deposit` | - | aggregate / policy-month |
| `ledger_account_end_in_force_BE` | `account_end_in_force` | be | aggregate / policy-month |
| `ledger_account_end_in_force_reserving` | `account_end_in_force` | reserving | aggregate / policy-month |
| `ledger_account_end_pp` | `account_end` | - | aggregate / policy-month |
| `ledger_account_exits_in_force_BE` | `account_exits_in_force` | be | aggregate / policy-month |
| `ledger_account_exits_in_force_reserving` | `account_exits_in_force` | reserving | aggregate / policy-month |
| `ledger_account_withdrawal_in_force_BE` | `account_withdrawal_in_force` | be | aggregate / policy-month |
| `ledger_account_withdrawal_in_force_reserving` | `account_withdrawal_in_force` | reserving | aggregate / policy-month |
| `ledger_account_withdrawal_pp` | `account_withdrawal` | - | aggregate / policy-month |
| `ledger_floor_credit_in_force_BE` | `floor_credit_in_force` | be | aggregate / policy-month |
| `ledger_floor_credit_in_force_reserving` | `floor_credit_in_force` | reserving | aggregate / policy-month |
| `ledger_opening_account` | `account_begin` | - | seriatim step 0 |
| `MCEV_pvfp_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_pv_premium_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_bel_BE` | `bel` | be | seriatim step 0 |
| `MCEV_fcc_BE` | `fcc` | be | seriatim step 0 |
| `cashflows_opening_reserve_pp_reserving` | `ceding_reserve_pp` | reserving | seriatim step 0 |
| `cashflows_opening_reserve_pp_BE` | `ceding_reserve_pp` | be | seriatim step 0 |
| `Annualised_premium` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `cashflows_gross_reserve_pp_reserving` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_net_reserve_pp_reserving` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `cashflows_gross_reserve_pp_BE` | `gross_reserve_amount` | `eligible_reserve_lives` | be | 1 |
| `MCEV_bel_pp_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `ledger_account_begin_pp` | `account_begin_in_force` | `lives_begin` | be | 1 |
| `ledger_account_deposit_pp` | `account_deposit_in_force` | `lives_begin` | be | 1 |
| `ledger_account_credit_pp` | `account_credit_in_force` | `lives_begin` | be | 1 |
| `ledger_account_charge_pp` | `account_charge_in_force` | `lives_begin` | be | 1 |
| `ledger_account_withdrawal_pp` | `account_withdrawal_in_force` | `lives_begin` | be | 1 |
| `ledger_account_end_pp` | `account_end_in_force` | `lives_end` | be | 1 |

## Term cases reporting tables

### TERM_Base_aggregate_output.parquet

`Projection_Step`, `decrements_deaths_reserving`, `decrements_lapses_reserving`, `decrements_lives_so_begin_reserving`, `decrements_lives_so_end_reserving`, `decrements_maturities_reserving`, `cashflows_claim_expenses_reserving`, `cashflows_commissions_reserving`, `cashflows_death_benefits_reserving`, `cashflows_discounted_cf_with_reins_reserving`, `cashflows_discounted_net_cf_reserving`, `cashflows_gross_reserve_pp_reserving`, `cashflows_initial_expense_reserving`, `cashflows_interest_on_cashflows_reserving`, `cashflows_net_cashflows_reserving`, `cashflows_net_cf_with_reinsurance_reserving`, `cashflows_net_reserve_pp_reserving`, `cashflows_premiums_reserving`, `cashflows_reins_premiums_reserving`, `cashflows_reins_recoveries_reserving`, `cashflows_reins_sum_assured_reserving`, `cashflows_renewal_expenses_reserving`, `cashflows_surrender_benefits_reserving`, `decrements_deaths_BE`, `decrements_lapses_BE`, `decrements_lives_so_begin_BE`, `decrements_lives_so_end_BE`, `decrements_maturities_BE`, `cashflows_be_claim_expenses_BE`, `cashflows_be_commissions_BE`, `cashflows_be_death_benefits_BE`, `cashflows_be_initial_expense_BE`, `cashflows_be_interest_on_cashflows_BE`, `cashflows_be_net_cf_BE`, `cashflows_be_premiums_BE`, `cashflows_be_reinsurance_premiums_BE`, `cashflows_be_reinsurance_recoveries_BE`, `cashflows_be_renewal_expenses_BE`, `cashflows_be_reserves_BE`, `cashflows_be_surrender_benefits_BE`, `cashflows_cost_of_capital_BE`, `cashflows_gross_sar_BE`, `cashflows_increase_in_reserves_BE`, `cashflows_increase_in_solvency_capital_BE`, `cashflows_interest_on_reserves_BE`, `cashflows_interest_on_solvency_capital_BE`, `cashflows_net_cf_with_reinsurance_BE`, `cashflows_net_profit_after_sm_BE`, `cashflows_net_profit_before_sm_BE`, `cashflows_net_sar_BE`, `cashflows_part1_sm_BE`, `cashflows_part2_sm_BE`, `cashflows_profit_before_tax_BE`, `cashflows_profit_transfer_BE`, `cashflows_reins_premiums_BE`, `cashflows_reins_recoveries_BE`, `cashflows_reins_sum_assured_BE`, `cashflows_required_solvency_capital_BE`, `cashflows_tax_BE`, `MCEV_bel_BE`, `MCEV_bel_pp_BE`, `MCEV_coc_BE`, `MCEV_fcc_BE`, `MCEV_ifrs_bel_BE`, `MCEV_ifrs_bel_pp_BE`, `MCEV_ifrs_expense_capital_BE`, `MCEV_interest_on_cashflows_BE`, `MCEV_interest_on_reserve_BE`, `MCEV_interest_on_sm_BE`, `MCEV_net_cf_BE`, `MCEV_net_profit_BE`, `MCEV_profit_before_tax_BE`, `MCEV_profit_transfer_BE`, `MCEV_profit_transfer_interest_on_sm_BE`, `MCEV_pv_premium_BE`, `MCEV_pvfp_BE`, `MCEV_tax_BE`, `MCEV_tax_interest_on_sm_BE`

### cases_impact.parquet

`Product`, `Case`, `cashflows_gross_reserve_pp_reserving`, `cashflows_gross_reserve_pp_reserving_change`, `cashflows_gross_reserve_pp_reserving_change_pct`, `cashflows_net_reserve_pp_reserving`, `cashflows_net_reserve_pp_reserving_change`, `cashflows_net_reserve_pp_reserving_change_pct`, `cashflows_be_reserves_BE`, `cashflows_be_reserves_BE_change`, `cashflows_be_reserves_BE_change_pct`, `MCEV_bel_BE`, `MCEV_bel_BE_change`, `MCEV_bel_BE_change_pct`, `MCEV_pvfp_BE`, `MCEV_pvfp_BE_change`, `MCEV_pvfp_BE_change_pct`, `MCEV_pv_premium_BE`, `MCEV_pv_premium_BE_change`, `MCEV_pv_premium_BE_change_pct`, `MCEV_fcc_BE`, `MCEV_fcc_BE_change`, `MCEV_fcc_BE_change_pct`, `MCEV_ifrs_bel_BE`, `MCEV_ifrs_bel_BE_change`, `MCEV_ifrs_bel_BE_change_pct`, `cashflows_required_solvency_capital_BE`, `cashflows_required_solvency_capital_BE_change`, `cashflows_required_solvency_capital_BE_change_pct`

### TERM_mortality increase_aggregate_output.parquet

`Projection_Step`, `decrements_deaths_reserving`, `decrements_lapses_reserving`, `decrements_lives_so_begin_reserving`, `decrements_lives_so_end_reserving`, `decrements_maturities_reserving`, `cashflows_claim_expenses_reserving`, `cashflows_commissions_reserving`, `cashflows_death_benefits_reserving`, `cashflows_discounted_cf_with_reins_reserving`, `cashflows_discounted_net_cf_reserving`, `cashflows_gross_reserve_pp_reserving`, `cashflows_initial_expense_reserving`, `cashflows_interest_on_cashflows_reserving`, `cashflows_net_cashflows_reserving`, `cashflows_net_cf_with_reinsurance_reserving`, `cashflows_net_reserve_pp_reserving`, `cashflows_premiums_reserving`, `cashflows_reins_premiums_reserving`, `cashflows_reins_recoveries_reserving`, `cashflows_reins_sum_assured_reserving`, `cashflows_renewal_expenses_reserving`, `cashflows_surrender_benefits_reserving`, `decrements_deaths_BE`, `decrements_lapses_BE`, `decrements_lives_so_begin_BE`, `decrements_lives_so_end_BE`, `decrements_maturities_BE`, `cashflows_be_claim_expenses_BE`, `cashflows_be_commissions_BE`, `cashflows_be_death_benefits_BE`, `cashflows_be_initial_expense_BE`, `cashflows_be_interest_on_cashflows_BE`, `cashflows_be_net_cf_BE`, `cashflows_be_premiums_BE`, `cashflows_be_reinsurance_premiums_BE`, `cashflows_be_reinsurance_recoveries_BE`, `cashflows_be_renewal_expenses_BE`, `cashflows_be_reserves_BE`, `cashflows_be_surrender_benefits_BE`, `cashflows_cost_of_capital_BE`, `cashflows_gross_sar_BE`, `cashflows_increase_in_reserves_BE`, `cashflows_increase_in_solvency_capital_BE`, `cashflows_interest_on_reserves_BE`, `cashflows_interest_on_solvency_capital_BE`, `cashflows_net_cf_with_reinsurance_BE`, `cashflows_net_profit_after_sm_BE`, `cashflows_net_profit_before_sm_BE`, `cashflows_net_sar_BE`, `cashflows_part1_sm_BE`, `cashflows_part2_sm_BE`, `cashflows_profit_before_tax_BE`, `cashflows_profit_transfer_BE`, `cashflows_reins_premiums_BE`, `cashflows_reins_recoveries_BE`, `cashflows_reins_sum_assured_BE`, `cashflows_required_solvency_capital_BE`, `cashflows_tax_BE`, `MCEV_bel_BE`, `MCEV_bel_pp_BE`, `MCEV_coc_BE`, `MCEV_fcc_BE`, `MCEV_ifrs_bel_BE`, `MCEV_ifrs_bel_pp_BE`, `MCEV_ifrs_expense_capital_BE`, `MCEV_interest_on_cashflows_BE`, `MCEV_interest_on_reserve_BE`, `MCEV_interest_on_sm_BE`, `MCEV_net_cf_BE`, `MCEV_net_profit_BE`, `MCEV_profit_before_tax_BE`, `MCEV_profit_transfer_BE`, `MCEV_profit_transfer_interest_on_sm_BE`, `MCEV_pv_premium_BE`, `MCEV_pvfp_BE`, `MCEV_tax_BE`, `MCEV_tax_interest_on_sm_BE`

## Term capital reporting tables

### TERM_StressCapital_aggregate_output.parquet

`Projection_Step`, `capital_mortality`, `capital_lapse up`, `capital_lapse down`, `capital_mass lapse`, `capital_expense`, `capital_life catastrophe`, `capital_lapse`, `diversified_capital`, `combined_capital`, `operational_risk`, `total_capital`, `cost_of_capital`, `pv_cost_of_capital`

### cases_impact.parquet

`Product`, `Case`, `combined_capital`, `operational_risk`, `total_capital`, `cost_of_capital`, `pv_cost_of_capital`, `combined_capital_change`, `operational_risk_change`, `total_capital_change`, `cost_of_capital_change`, `pv_cost_of_capital_change`, `combined_capital_change_pct`, `operational_risk_change_pct`, `total_capital_change_pct`, `cost_of_capital_change_pct`, `pv_cost_of_capital_change_pct`

## Term measurement reporting tables

### TERM_Base_aggregate_output.parquet

`IFRS17_acquisition`, `IFRS17_bel_current`, `IFRS17_bel_locked`, `IFRS17_claim_expense`, `IFRS17_claims`, `IFRS17_coverage_units`, `IFRS17_fulfilment_cashflow`, `IFRS17_maintenance`, `IFRS17_premiums`, `IFRS17_pv_acquisition`, `IFRS17_pv_claims`, `IFRS17_pv_coverage_units`, `IFRS17_pv_maintenance`, `IFRS17_pv_premiums`, `IFRS17_pv_recoveries`, `IFRS17_ra_current`, `IFRS17_ra_locked`, `IFRS17_ri_bel_current`, `IFRS17_ri_bel_locked`, `IFRS17_ri_cashflow`, `IFRS17_ri_premiums`, `IFRS17_ri_ra_current`, `IFRS17_ri_ra_locked`, `IFRS17_ri_recoveries`

### TERM_IFRS17_group_output.parquet

`portfolio`, `cohort`, `profitability`, `premiums`, `claims`, `acquisition`, `maintenance`, `claim_expense`, `coverage_units`, `ri_premiums`, `ri_recoveries`, `fulfilment_cashflow`, `ri_cashflow`, `bel_current`, `ra_current`, `ri_bel_current`, `ri_ra_current`, `bel_locked`, `ra_locked`, `ri_bel_locked`, `ri_ra_locked`, `pv_claims`, `pv_premiums`, `pv_acquisition`, `pv_maintenance`, `pv_recoveries`, `pv_coverage_units`, `coverage_units_total`, `recognition_bel`, `recognition_ra`, `recognition_fcf`, `csm_at_recognition`, `loss_component`, `csm_interest`, `ri_csm_at_recognition`, `loss_recovery_component`, `ri_csm_interest`, `policies`

### cases_impact.parquet

`Product`, `Case`, `bel_current`, `ra_current`, `csm_at_recognition`, `loss_component`, `ri_bel_current`, `ri_ra_current`, `ri_csm_at_recognition`, `loss_recovery_component`, `bel_current_change`, `ra_current_change`, `csm_at_recognition_change`, `loss_component_change`, `ri_bel_current_change`, `ri_ra_current_change`, `ri_csm_at_recognition_change`, `loss_recovery_component_change`, `bel_current_change_pct`, `ra_current_change_pct`, `csm_at_recognition_change_pct`, `loss_component_change_pct`, `ri_bel_current_change_pct`, `ri_ra_current_change_pct`, `ri_csm_at_recognition_change_pct`, `loss_recovery_component_change_pct`

## Term rollforward reporting tables

### IFRS17_rollforward.parquet

`Product`, `portfolio`, `cohort`, `profitability`, `csm_opening`, `loss_component_opening`, `ri_csm_opening`, `loss_recovery_component_opening`, `csm_new_business`, `loss_component_new_business`, `ri_csm_new_business`, `loss_recovery_component_new_business`, `csm_interest`, `loss_component_interest`, `ri_csm_interest`, `loss_recovery_component_interest`, `csm_experience`, `loss_component_experience`, `ri_csm_experience`, `loss_recovery_component_experience`, `csm_assumptions`, `loss_component_assumptions`, `ri_csm_assumptions`, `loss_recovery_component_assumptions`, `csm_release`, `loss_component_release`, `ri_csm_release`, `loss_recovery_component_release`, `csm_closing`, `loss_component_closing`, `ri_csm_closing`, `loss_recovery_component_closing`, `bel_current`, `ra_current`, `ri_bel_current`, `ri_ra_current`, `provided_coverage_units`, `future_coverage_units`, `release_fraction`, `released_outflows`, `future_outflows`, `loss_release_fraction`

## UNIT_LINKED capital reporting tables

### UNIT_LINKED_StressCapital_aggregate_output.parquet

`Projection_Step`, `capital_mortality`, `capital_lapse up`, `capital_lapse down`, `capital_mass lapse`, `capital_expense`, `capital_life catastrophe`, `capital_equity`, `capital_interest`, `capital_lapse`, `diversified_capital`, `combined_capital`, `operational_risk`, `total_capital`, `cost_of_capital`, `pv_cost_of_capital`

### cases_impact.parquet

`Product`, `Case`, `combined_capital`, `operational_risk`, `total_capital`, `cost_of_capital`, `pv_cost_of_capital`, `combined_capital_change`, `operational_risk_change`, `total_capital_change`, `cost_of_capital_change`, `pv_cost_of_capital_change`, `combined_capital_change_pct`, `operational_risk_change_pct`, `total_capital_change_pct`, `cost_of_capital_change_pct`, `pv_cost_of_capital_change_pct`

## UNIT_LINKED measurement reporting tables

### UNIT_LINKED_Base_aggregate_output.parquet

`IFRS17_premiums`, `IFRS17_claims`, `IFRS17_acquisition`, `IFRS17_maintenance`, `IFRS17_claim_expense`, `IFRS17_coverage_units`, `IFRS17_ri_premiums`, `IFRS17_ri_recoveries`, `IFRS17_fulfilment_cashflow`, `IFRS17_ri_cashflow`, `IFRS17_bel_current`, `IFRS17_ra_current`, `IFRS17_ri_bel_current`, `IFRS17_ri_ra_current`, `IFRS17_bel_locked`, `IFRS17_ra_locked`, `IFRS17_ri_bel_locked`, `IFRS17_ri_ra_locked`, `IFRS17_pv_claims`, `IFRS17_pv_premiums`, `IFRS17_pv_acquisition`, `IFRS17_pv_maintenance`, `IFRS17_pv_recoveries`, `IFRS17_pv_coverage_units`, `IFRS17_claims_start`, `IFRS17_underlying_items`, `IFRS17_entity_share`, `IFRS17_variable_fee`

### UNIT_LINKED_IFRS17_group_output.parquet

`portfolio`, `cohort`, `profitability`, `premiums`, `claims`, `acquisition`, `maintenance`, `claim_expense`, `coverage_units`, `ri_premiums`, `ri_recoveries`, `fulfilment_cashflow`, `ri_cashflow`, `bel_current`, `ra_current`, `ri_bel_current`, `ri_ra_current`, `bel_locked`, `ra_locked`, `ri_bel_locked`, `ri_ra_locked`, `pv_claims`, `pv_premiums`, `pv_acquisition`, `pv_maintenance`, `pv_recoveries`, `pv_coverage_units`, `claims_start`, `underlying_items`, `entity_share`, `variable_fee`, `coverage_units_total`, `recognition_bel`, `recognition_ra`, `recognition_fcf`, `csm_at_recognition`, `loss_component`, `csm_interest`, `ri_csm_at_recognition`, `loss_recovery_component`, `ri_csm_interest`, `policies`

### cases_impact.parquet

`Product`, `Case`, `bel_current`, `ra_current`, `csm_at_recognition`, `loss_component`, `ri_bel_current`, `ri_ra_current`, `ri_csm_at_recognition`, `loss_recovery_component`, `bel_current_change`, `ra_current_change`, `csm_at_recognition_change`, `loss_component_change`, `ri_bel_current_change`, `ri_ra_current_change`, `ri_csm_at_recognition_change`, `loss_recovery_component_change`, `bel_current_change_pct`, `ra_current_change_pct`, `csm_at_recognition_change_pct`, `loss_component_change_pct`, `ri_bel_current_change_pct`, `ri_ra_current_change_pct`, `ri_csm_at_recognition_change_pct`, `loss_recovery_component_change_pct`

## UNIT_LINKED rollforward reporting tables

### IFRS17_rollforward.parquet

`Product`, `portfolio`, `cohort`, `profitability`, `csm_opening`, `loss_component_opening`, `ri_csm_opening`, `loss_recovery_component_opening`, `csm_new_business`, `loss_component_new_business`, `ri_csm_new_business`, `loss_recovery_component_new_business`, `csm_interest`, `loss_component_interest`, `ri_csm_interest`, `loss_recovery_component_interest`, `csm_experience`, `loss_component_experience`, `ri_csm_experience`, `loss_recovery_component_experience`, `csm_assumptions`, `loss_component_assumptions`, `ri_csm_assumptions`, `loss_recovery_component_assumptions`, `csm_release`, `loss_component_release`, `ri_csm_release`, `loss_recovery_component_release`, `csm_closing`, `loss_component_closing`, `ri_csm_closing`, `loss_recovery_component_closing`, `bel_current`, `ra_current`, `ri_bel_current`, `ri_ra_current`, `provided_coverage_units`, `future_coverage_units`, `release_fraction`, `released_outflows`, `future_outflows`, `loss_release_fraction`

## PARTICIPATING capital reporting tables

### PARTICIPATING_StressCapital_aggregate_output.parquet

`Projection_Step`, `capital_mortality_level`, `capital_mortality_catastrophe`, `capital_lapse_up`, `capital_lapse_down`, `capital_expense_level`, `capital_expense_inflation`, `capital_equity`, `capital_interest_up`, `capital_interest_down`, `capital_module_mortality`, `capital_module_discontinuance`, `capital_module_expense`, `capital_module_equity`, `capital_module_interest`, `capital_undiversified_full`, `capital_diversified_full`, `capital_diversification_benefit_full`, `capital_undiversified_nonhedgeable`, `capital_diversified_nonhedgeable`, `capital_diversification_benefit_nonhedgeable`, `capital_undiversified_nonfinancial`, `capital_diversified_nonfinancial`, `capital_diversification_benefit_nonfinancial`, `diversified_capital`, `combined_capital`, `operational_risk`, `total_capital`, `cost_of_capital`, `pv_cost_of_capital`

### PARTICIPATING_StressCapital_seriatim_output.parquet

`Policy_Number`, `capital_mortality_level`, `capital_mortality_catastrophe`, `capital_lapse_up`, `capital_lapse_down`, `capital_expense_level`, `capital_expense_inflation`, `capital_equity`, `capital_interest_up`, `capital_interest_down`, `capital_module_mortality`, `capital_module_discontinuance`, `capital_module_expense`, `capital_module_equity`, `capital_module_interest`, `capital_undiversified_full`, `capital_diversified_full`, `capital_diversification_benefit_full`, `capital_undiversified_nonhedgeable`, `capital_diversified_nonhedgeable`, `capital_diversification_benefit_nonhedgeable`, `capital_undiversified_nonfinancial`, `capital_diversified_nonfinancial`, `capital_diversification_benefit_nonfinancial`, `diversified_capital`, `combined_capital`, `operational_risk`, `total_capital`, `cost_of_capital`, `pv_cost_of_capital`, `liability_Base`, `liability_mortality_level`, `liability_mortality_catastrophe`, `liability_lapse_up`, `liability_lapse_down`, `liability_expense_level`, `liability_expense_inflation`, `liability_equity`, `liability_interest_up`, `liability_interest_down`

### cases_impact.parquet

`Product`, `Case`, `combined_capital`, `operational_risk`, `total_capital`, `cost_of_capital`, `pv_cost_of_capital`, `combined_capital_change`, `operational_risk_change`, `total_capital_change`, `cost_of_capital_change`, `pv_cost_of_capital_change`, `combined_capital_change_pct`, `operational_risk_change_pct`, `total_capital_change_pct`, `cost_of_capital_change_pct`, `pv_cost_of_capital_change_pct`

## PARTICIPATING measurement reporting tables

### PARTICIPATING_Base_aggregate_output.parquet

`IFRS17_acquisition`, `IFRS17_bel_current`, `IFRS17_bel_locked`, `IFRS17_claim_expense`, `IFRS17_claims`, `IFRS17_coverage_units`, `IFRS17_csm`, `IFRS17_csm_accretion_rate`, `IFRS17_csm_release`, `IFRS17_entity_share`, `IFRS17_finance_expense`, `IFRS17_fulfilment_cashflow`, `IFRS17_i17_fcf`, `IFRS17_i17_fcf_unwind`, `IFRS17_insurance_revenue`, `IFRS17_investment_component`, `IFRS17_loss_component`, `IFRS17_lrc`, `IFRS17_maintenance`, `IFRS17_nf_requirement`, `IFRS17_premiums`, `IFRS17_pv_acquisition`, `IFRS17_pv_claims`, `IFRS17_pv_coverage_units`, `IFRS17_pv_maintenance`, `IFRS17_pv_premiums`, `IFRS17_pv_recoveries`, `IFRS17_ra_charge`, `IFRS17_ra_current`, `IFRS17_ra_locked`, `IFRS17_ra_release`, `IFRS17_ra_unwind`, `IFRS17_ri_bel_current`, `IFRS17_ri_bel_locked`, `IFRS17_ri_cashflow`, `IFRS17_ri_premiums`, `IFRS17_ri_ra_current`, `IFRS17_ri_ra_locked`, `IFRS17_ri_recoveries`, `IFRS17_service_expense`, `IFRS17_service_result`, `IFRS17_underlying_items`, `IFRS17_variable_fee`, `IFRS17_variable_fee_change`

### PARTICIPATING_Base_seriatim_output.parquet

`Policy_Number`, `policy_month`, `reserve`, `raw_gpv`, `reserve_floor_code`, `surrender_value`, `sv_binding`, `asset_share`, `bel`, `mc_liability`, `required_margin`, `capital_held`, `traditional_vif`, `pvfp`, `frictional_cost`, `crnhr`, `vif_before_tvog`, `mcev_before_tvog`, `vnb_before_tvog`, `sum_at_risk`, `annualised_premium`, `sum_assured`, `ssv_first_special_step`, `vested_bonus`, `time_in_projection`, `time_premium_due`, `time_bonus_vests`, `time_maturity`, `payout_ratio`, `cost_of_guarantee`, `cost_of_smoothing`, `ifrs17_fcf`, `ifrs17_risk_adjustment`, `ifrs17_recognition_margin`, `ifrs17_csm`, `ifrs17_loss_component`, `ifrs17_profitability_code`

### PARTICIPATING_IFRS17_group_output.parquet

`portfolio`, `cohort`, `profitability`, `premiums`, `claims`, `acquisition`, `maintenance`, `claim_expense`, `coverage_units`, `ri_premiums`, `ri_recoveries`, `fulfilment_cashflow`, `ri_cashflow`, `bel_current`, `ra_current`, `ri_bel_current`, `ri_ra_current`, `bel_locked`, `ra_locked`, `ri_bel_locked`, `ri_ra_locked`, `pv_claims`, `pv_premiums`, `pv_acquisition`, `pv_maintenance`, `pv_recoveries`, `pv_coverage_units`, `csm_accretion_rate`, `underlying_items`, `entity_share`, `variable_fee`, `coverage_units_total`, `recognition_bel`, `recognition_ra`, `recognition_fcf`, `csm_at_recognition`, `loss_component`, `csm_interest`, `ri_csm_at_recognition`, `loss_recovery_component`, `ri_csm_interest`, `policies`

### PARTICIPATING_IFRS17_policy_output.parquet

`Policy_Number`, `start`, `portfolio`, `cohort`, `profitability`, `recognised_new_business`, `recognised`, `premiums`, `claims`, `acquisition`, `maintenance`, `claim_expense`, `coverage_units`, `ri_premiums`, `ri_recoveries`, `fulfilment_cashflow`, `ri_cashflow`, `bel_current`, `ra_current`, `ri_bel_current`, `ri_ra_current`, `bel_locked`, `ra_locked`, `ri_bel_locked`, `ri_ra_locked`, `pv_claims`, `pv_premiums`, `pv_acquisition`, `pv_maintenance`, `pv_recoveries`, `pv_coverage_units`, `csm_accretion_rate`, `underlying_items`, `entity_share`, `variable_fee`, `coverage_units_total`, `recognition_bel`, `recognition_ra`, `recognition_fcf`, `csm_at_recognition`, `loss_component`, `csm_interest`, `ri_csm_at_recognition`, `loss_recovery_component`, `ri_csm_interest`

### cases_impact.parquet

`Product`, `Case`, `bel_current`, `ra_current`, `csm_at_recognition`, `loss_component`, `ri_bel_current`, `ri_ra_current`, `ri_csm_at_recognition`, `loss_recovery_component`, `bel_current_change`, `ra_current_change`, `csm_at_recognition_change`, `loss_component_change`, `ri_bel_current_change`, `ri_ra_current_change`, `ri_csm_at_recognition_change`, `loss_recovery_component_change`, `bel_current_change_pct`, `ra_current_change_pct`, `csm_at_recognition_change_pct`, `loss_component_change_pct`, `ri_bel_current_change_pct`, `ri_ra_current_change_pct`, `ri_csm_at_recognition_change_pct`, `loss_recovery_component_change_pct`

Capital risk labels come from the selected stress set and can include morbidity
for riders. The tables above show the public Term and UNIT_LINKED demos.
The selected factory and run record identify the actual output contract.
