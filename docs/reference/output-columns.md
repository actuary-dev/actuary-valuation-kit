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
| `MODAL_FACTOR` | `modal_factor` | - | key |
| `DECREMENTS_ADB_RESERVING` | `rider_event` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_RESERVING` | `deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_LAPSES_RESERVING` | `lapses` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_RESERVING` | `lives_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_RESERVING` | `lives_end` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_RESERVING` | `maturities` | reserving | aggregate / policy-month |
| `CASHFLOWS_ADB_BENEFIT_RESERVING` | `adb_benefit` | reserving | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSES_RESERVING` | `claim_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_RESERVING` | `commissions` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_CF_RESERVING_RESERVING` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_CF_WITH_REINS_RESERVING` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_RESERVING` | `initial_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CF_WITH_REINSURANCE_RESERVING` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_RESERVING` | `premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_RESERVING` | `reins_premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_RESERVING` | `reins_recoveries` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_RESERVING` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `CASHFLOWS_RENEWAL_EXPENSES_RESERVING` | `renewal_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_BENEFITS_RESERVING` | `surrender_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_UPR_RESERVING` | `upr` | reserving | aggregate / policy-month |
| `DECREMENTS_ADB_BE` | `rider_event` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_BE` | `deaths` | be | aggregate / policy-month |
| `DECREMENTS_LAPSES_BE` | `lapses` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_BE` | `lives_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_BE` | `lives_end` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_BE` | `maturities` | be | aggregate / policy-month |
| `CASHFLOWS_BE_ADB_BENEFIT_BE` | `adb_benefit` | be | aggregate / policy-month |
| `CASHFLOWS_BE_CLAIM_EXPENSES_BE` | `claim_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_COMMISSIONS_BE` | `commissions` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INITIAL_EXPENSE_BE` | `initial_expense` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INTEREST_ON_CASHFLOWS_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_BE_NET_CF_BE` | `be_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_BE_PREMIUMS_BE` | `premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RENEWAL_EXPENSES_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RESERVES_BE` | `be_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_BE_SURRENDER_BENEFITS_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_COST_OF_CAPITAL_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `CASHFLOWS_GROSS_SAR_BE` | `gross_sar` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_RESERVES_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_SOLVENCY_CAPITAL_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_RESERVES_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_SOLVENCY_CAPITAL_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_NET_CF_WITH_REINSURANCE_BE` | `net_cf_with_reinsurance` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_AFTER_SM_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_BEFORE_SM_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_SAR_BE` | `net_sar` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_BEFORE_TAX_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_TRANSFER_BE` | `profit_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_BEL_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_BEL_PP_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_COC_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_FCC_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_IFRS_EXPENSE_CAPITAL_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_CASHFLOWS_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_RESERVE_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_SM_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_NET_CF_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_NET_PROFIT_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_PROFIT_BEFORE_TAX_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_INTEREST_ON_SM_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_TAX_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_TAX_INTEREST_ON_SM_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_BEL_BE` | `bel` | be | seriatim step 0 |
| `MCEV_FCC_BE` | `fcc` | be | seriatim step 0 |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | seriatim step 0 |
| `ANNUALISED_PREMIUM` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_BEL_PP_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## CREDIT_LIFE

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `MODAL_FACTOR` | `modal_factor` | - | key |
| `DECREMENTS_DEATHS_RESERVING` | `deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_LAPSES_RESERVING` | `lapses` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_RESERVING` | `lives_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_RESERVING` | `lives_end` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_RESERVING` | `maturities` | reserving | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSES_RESERVING` | `claim_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_RESERVING` | `commissions` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEATH_BENEFITS_RESERVING` | `death_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_CF_RESERVING_RESERVING` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_CF_WITH_REINS_RESERVING` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_RESERVING` | `initial_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CF_WITH_REINSURANCE_RESERVING` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_RESERVING` | `premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_RESERVING` | `reins_premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_RESERVING` | `reins_recoveries` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_RESERVING` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `CASHFLOWS_RENEWAL_EXPENSES_RESERVING` | `renewal_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_BENEFITS_RESERVING` | `surrender_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_SV_RESERVING` | `sv` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_BE` | `deaths` | be | aggregate / policy-month |
| `DECREMENTS_LAPSES_BE` | `lapses` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_BE` | `lives_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_BE` | `lives_end` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_BE` | `maturities` | be | aggregate / policy-month |
| `CASHFLOWS_BE_CLAIM_EXPENSES_BE` | `claim_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_COMMISSIONS_BE` | `commissions` | be | aggregate / policy-month |
| `CASHFLOWS_BE_DEATH_BENEFITS_BE` | `death_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INITIAL_EXPENSE_BE` | `initial_expense` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INTEREST_ON_CASHFLOWS_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_BE_NET_CF_BE` | `be_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_BE_PREMIUMS_BE` | `premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RENEWAL_EXPENSES_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RESERVES_BE` | `be_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_BE_SURRENDER_BENEFITS_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_COST_OF_CAPITAL_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `CASHFLOWS_GROSS_SAR_BE` | `gross_sar` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_RESERVES_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_SOLVENCY_CAPITAL_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_RESERVES_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_SOLVENCY_CAPITAL_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_AFTER_SM_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_BEFORE_SM_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_SAR_BE` | `net_sar` | be | aggregate / policy-month |
| `CASHFLOWS_PART1_SM_BE` | `part1_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PART2_SM_BE` | `part2_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_BEFORE_TAX_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_TRANSFER_BE` | `profit_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_BEL_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_BEL_PP_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_COC_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_FCC_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_IFRS_EXPENSE_CAPITAL_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_CASHFLOWS_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_RESERVE_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_SM_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_NET_CF_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_NET_PROFIT_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_PROFIT_BEFORE_TAX_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_INTEREST_ON_SM_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_TAX_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_TAX_INTEREST_ON_SM_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_BEL_BE` | `bel` | be | seriatim step 0 |
| `MCEV_FCC_BE` | `fcc` | be | seriatim step 0 |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | seriatim step 0 |
| `ANNUALISED_PREMIUM` | `premiums` | be | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_BEL_PP_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## CRITICAL_ILLNESS_RIDER

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `MODAL_FACTOR` | `modal_factor` | - | key |
| `DECREMENTS_CRITICAL_ILLNESS_RESERVING` | `rider_event` | reserving | aggregate / policy-month |
| `DECREMENTS_CUMULATIVE_CRITICAL_ILLNESS_RESERVING` | `cumulative_claims` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_OUT_OF_CRITICAL_ILLNESS_RESERVING` | `stock_deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_RESERVING` | `deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_LAPSES_RESERVING` | `lapses` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_RESERVING` | `lives_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_RESERVING` | `lives_end` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_RESERVING` | `maturities` | reserving | aggregate / policy-month |
| `DECREMENTS_NET_CUMULATIVE_CRITICAL_ILLNESS_RESERVING` | `claim_stock` | reserving | aggregate / policy-month |
| `CASHFLOWS_CI_BENEFIT_RESERVING` | `event_benefit` | reserving | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSES_RESERVING` | `claim_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_RESERVING` | `commissions` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_CF_RESERVING_RESERVING` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_CF_WITH_REINS_RESERVING` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_RESERVING` | `initial_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CF_WITH_REINSURANCE_RESERVING` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_RESERVING` | `premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_RESERVING` | `reins_premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_RESERVING` | `reins_recoveries` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_RESERVING` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `CASHFLOWS_RENEWAL_EXPENSES_RESERVING` | `renewal_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_BENEFITS_RESERVING` | `surrender_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_UPR_RESERVING` | `upr` | reserving | aggregate / policy-month |
| `CASHFLOWS_WOP_BENEFIT_RESERVING` | `wop_benefit` | reserving | aggregate / policy-month |
| `DECREMENTS_CRITICAL_ILLNESS_BE` | `rider_event` | be | aggregate / policy-month |
| `DECREMENTS_CUMULATIVE_CRITICAL_ILLNESS_BE` | `cumulative_claims` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_BE` | `deaths` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_OUT_OF_CRITICAL_ILLNESS_BE` | `stock_deaths` | be | aggregate / policy-month |
| `DECREMENTS_LAPSES_BE` | `lapses` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_BE` | `lives_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_BE` | `lives_end` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_BE` | `maturities` | be | aggregate / policy-month |
| `DECREMENTS_NET_CUMULATIVE_CRITICAL_ILLNESS_BE` | `claim_stock` | be | aggregate / policy-month |
| `CASHFLOWS_BE_CI_BENEFIT_BE` | `event_benefit` | be | aggregate / policy-month |
| `CASHFLOWS_BE_CLAIM_EXPENSES_BE` | `claim_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_COMMISSIONS_BE` | `commissions` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INITIAL_EXPENSE_BE` | `initial_expense` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INTEREST_ON_CASHFLOWS_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_BE_NET_CF_BE` | `be_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_BE_PREMIUMS_BE` | `premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RENEWAL_EXPENSES_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RESERVES_BE` | `be_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_BE_SURRENDER_BENEFITS_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_BE_WOP_BENEFIT_BE` | `wop_benefit` | be | aggregate / policy-month |
| `CASHFLOWS_COST_OF_CAPITAL_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `CASHFLOWS_GROSS_SAR_BE` | `gross_sar` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_RESERVES_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_SOLVENCY_CAPITAL_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_RESERVES_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_SOLVENCY_CAPITAL_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_NET_CF_WITH_REINSURANCE_BE` | `net_cf_with_reinsurance` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_AFTER_SM_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_BEFORE_SM_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_SAR_BE` | `net_sar` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_BEFORE_TAX_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_TRANSFER_BE` | `profit_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_BEL_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_BEL_PP_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_COC_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_FCC_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_IFRS_EXPENSE_CAPITAL_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_CASHFLOWS_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_RESERVE_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_SM_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_NET_CF_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_NET_PROFIT_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_PROFIT_BEFORE_TAX_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_INTEREST_ON_SM_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_TAX_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_TAX_INTEREST_ON_SM_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_BEL_BE` | `bel` | be | seriatim step 0 |
| `MCEV_FCC_BE` | `fcc` | be | seriatim step 0 |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | seriatim step 0 |
| `ANNUALISED_PREMIUM` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_BEL_PP_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## DEFERRED_ANNUITY

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `DECREMENTS_ANNUITANT_DEATHS_RESERVING` | `deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_ANNUITANTS_BEGIN_RESERVING` | `alive_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_ANNUITANTS_END_RESERVING` | `alive_end` | reserving | aggregate / policy-month |
| `DECREMENTS_DEFERRAL_DEATHS_RESERVING` | `deferral_deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_GUARANTEE_BEGIN_RESERVING` | `certain_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_GUARANTEE_END_RESERVING` | `certain_end` | reserving | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_END_RESERVING` | `total_in_force_end` | reserving | aggregate / policy-month |
| `DECREMENTS_IN_PAYMENT_END_RESERVING` | `in_force_end` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_RESERVING` | `lives_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_RESERVING` | `lives_end` | reserving | aggregate / policy-month |
| `DECREMENTS_PAID_LIVES_RESERVING` | `paid_lives` | reserving | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_RESERVING` | `surrenders` | reserving | aggregate / policy-month |
| `DECREMENTS_TERMINAL_EXITS_RESERVING` | `terminal_exits` | reserving | aggregate / policy-month |
| `DECREMENTS_VESTINGS_RESERVING` | `vestings` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_RESERVING` | `commissions` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEATH_BENEFITS_RESERVING` | `death_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEFERRAL_EXPENSES_RESERVING` | `deferral_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEFERRAL_INTEREST_RESERVING` | `deferral_interest` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEFERRAL_NET_CASHFLOWS_RESERVING` | `deferral_net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEFERRAL_RESERVE_RESERVING` | `deferral_reserve` | reserving | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_RESERVING` | `initial_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `total_net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_PAYMENT_EXPENSES_RESERVING` | `expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_PAYMENTS_RESERVING` | `payments` | reserving | aggregate / policy-month |
| `CASHFLOWS_PAYOUT_INTEREST_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_PAYOUT_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_PAYOUT_RESERVE_RESERVING` | `reserve` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_RESERVING` | `premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_RESERVE_PP_RESERVING` | `total_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_RESERVE_RESERVING` | `total_reserve` | reserving | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_BENEFITS_RESERVING` | `surrender_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_VESTING_PROCEEDS_RESERVING` | `vesting_proceeds` | reserving | aggregate / policy-month |
| `DECREMENTS_ANNUITANT_DEATHS_BE` | `deaths` | be | aggregate / policy-month |
| `DECREMENTS_ANNUITANTS_BEGIN_BE` | `alive_begin` | be | aggregate / policy-month |
| `DECREMENTS_ANNUITANTS_END_BE` | `alive_end` | be | aggregate / policy-month |
| `DECREMENTS_DEFERRAL_DEATHS_BE` | `deferral_deaths` | be | aggregate / policy-month |
| `DECREMENTS_GUARANTEE_BEGIN_BE` | `certain_begin` | be | aggregate / policy-month |
| `DECREMENTS_GUARANTEE_END_BE` | `certain_end` | be | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_END_BE` | `total_in_force_end` | be | aggregate / policy-month |
| `DECREMENTS_IN_PAYMENT_END_BE` | `in_force_end` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_BE` | `lives_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_BE` | `lives_end` | be | aggregate / policy-month |
| `DECREMENTS_PAID_LIVES_BE` | `paid_lives` | be | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_BE` | `surrenders` | be | aggregate / policy-month |
| `DECREMENTS_TERMINAL_EXITS_BE` | `terminal_exits` | be | aggregate / policy-month |
| `DECREMENTS_VESTINGS_BE` | `vestings` | be | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_BE` | `commissions` | be | aggregate / policy-month |
| `CASHFLOWS_DEATH_BENEFITS_BE` | `death_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_DEFERRAL_EXPENSES_BE` | `deferral_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_DEFERRAL_INTEREST_BE` | `deferral_interest` | be | aggregate / policy-month |
| `CASHFLOWS_DEFERRAL_NET_CASHFLOWS_BE` | `deferral_net_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_DEFERRAL_RESERVE_BE` | `deferral_reserve` | be | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_BE` | `initial_expense` | be | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_BE` | `total_net_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_PAYMENT_EXPENSES_BE` | `expenses` | be | aggregate / policy-month |
| `CASHFLOWS_PAYMENTS_BE` | `payments` | be | aggregate / policy-month |
| `CASHFLOWS_PAYOUT_INTEREST_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_PAYOUT_NET_CASHFLOWS_BE` | `net_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_PAYOUT_RESERVE_BE` | `reserve` | be | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_BE` | `premiums` | be | aggregate / policy-month |
| `CASHFLOWS_RESERVE_BE` | `total_reserve` | be | aggregate / policy-month |
| `CASHFLOWS_RESERVE_PP_BE` | `total_reserve_pp` | be | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_BENEFITS_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_VESTING_PROCEEDS_BE` | `vesting_proceeds` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_BEGIN_IN_FORCE_BE` | `account_begin_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_BEGIN_IN_FORCE_RESERVING` | `account_begin_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_BEGIN_PP` | `account_begin` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_CHARGE_IN_FORCE_BE` | `account_charge_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_CHARGE_IN_FORCE_RESERVING` | `account_charge_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_CHARGE_PP` | `account_charge` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_CREDIT_IN_FORCE_BE` | `account_credit_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_CREDIT_IN_FORCE_RESERVING` | `account_credit_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_CREDIT_PP` | `account_credit` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_DEPOSIT_IN_FORCE_BE` | `account_deposit_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_DEPOSIT_IN_FORCE_RESERVING` | `account_deposit_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_DEPOSIT_PP` | `account_deposit` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_END_IN_FORCE_BE` | `account_end_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_END_IN_FORCE_RESERVING` | `account_end_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_END_PP` | `account_end` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_EXITS_IN_FORCE_BE` | `account_exits_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_EXITS_IN_FORCE_RESERVING` | `account_exits_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_WITHDRAWAL_IN_FORCE_BE` | `account_withdrawal_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_WITHDRAWAL_IN_FORCE_RESERVING` | `account_withdrawal_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_WITHDRAWAL_PP` | `account_withdrawal` | - | aggregate / policy-month |
| `LEDGER_OPENING_ACCOUNT` | `account_begin` | - | seriatim step 0 |
| `CASHFLOWS_RESERVE_RESERVING` | `total_reserve` | reserving | seriatim step 0 |
| `CASHFLOWS_RESERVE_BE` | `total_reserve` | be | seriatim step 0 |
| `VESTING_MONTH` | `vesting_month` | - | seriatim step 0 |
| `ANNUITY_FACTOR` | `annuity_factor` | - | seriatim step 0 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_RESERVE_PP_RESERVING` | `total_reserve` | `total_in_force_end` | reserving | 1 |
| `CASHFLOWS_RESERVE_PP_BE` | `total_reserve` | `total_in_force_end` | be | 1 |
| `LEDGER_ACCOUNT_BEGIN_PP` | `account_begin_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_DEPOSIT_PP` | `account_deposit_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_CREDIT_PP` | `account_credit_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_CHARGE_PP` | `account_charge_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_WITHDRAWAL_PP` | `account_withdrawal_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_END_PP` | `account_end_in_force` | `lives_end` | be | 1 |

## DISABILITY_RIDER

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `MODAL_FACTOR` | `modal_factor` | - | key |
| `DECREMENTS_CUMULATIVE_DISABILITY_RESERVING` | `cumulative_claims` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_OUT_OF_DISABILITY_RESERVING` | `stock_deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_RESERVING` | `deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_DISABILITY_RESERVING` | `rider_event` | reserving | aggregate / policy-month |
| `DECREMENTS_LAPSES_RESERVING` | `lapses` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_RESERVING` | `lives_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_RESERVING` | `lives_end` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_RESERVING` | `maturities` | reserving | aggregate / policy-month |
| `DECREMENTS_NET_CUMULATIVE_DISABILITY_RESERVING` | `claim_stock` | reserving | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSES_RESERVING` | `claim_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_RESERVING` | `commissions` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_CF_RESERVING_RESERVING` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_CF_WITH_REINS_RESERVING` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_RESERVING` | `initial_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CF_WITH_REINSURANCE_RESERVING` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_RESERVING` | `premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_RESERVING` | `reins_premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_RESERVING` | `reins_recoveries` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_RESERVING` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `CASHFLOWS_RENEWAL_EXPENSES_RESERVING` | `renewal_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_BENEFITS_RESERVING` | `surrender_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_TPD_BENEFIT_RESERVING` | `event_benefit` | reserving | aggregate / policy-month |
| `CASHFLOWS_UPR_RESERVING` | `upr` | reserving | aggregate / policy-month |
| `CASHFLOWS_WOP_BENEFIT_RESERVING` | `wop_benefit` | reserving | aggregate / policy-month |
| `DECREMENTS_CUMULATIVE_DISABILITY_BE` | `cumulative_claims` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_BE` | `deaths` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_OUT_OF_DISABILITY_BE` | `stock_deaths` | be | aggregate / policy-month |
| `DECREMENTS_DISABILITY_BE` | `rider_event` | be | aggregate / policy-month |
| `DECREMENTS_LAPSES_BE` | `lapses` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_BE` | `lives_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_BE` | `lives_end` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_BE` | `maturities` | be | aggregate / policy-month |
| `DECREMENTS_NET_CUMULATIVE_DISABILITY_BE` | `claim_stock` | be | aggregate / policy-month |
| `CASHFLOWS_BE_CLAIM_EXPENSES_BE` | `claim_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_COMMISSIONS_BE` | `commissions` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INITIAL_EXPENSE_BE` | `initial_expense` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INTEREST_ON_CASHFLOWS_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_BE_NET_CF_BE` | `be_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_BE_PREMIUMS_BE` | `premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RENEWAL_EXPENSES_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RESERVES_BE` | `be_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_BE_SURRENDER_BENEFITS_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_BE_TPD_BENEFIT_BE` | `event_benefit` | be | aggregate / policy-month |
| `CASHFLOWS_BE_WOP_BENEFIT_BE` | `wop_benefit` | be | aggregate / policy-month |
| `CASHFLOWS_COST_OF_CAPITAL_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `CASHFLOWS_GROSS_SAR_BE` | `gross_sar` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_RESERVES_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_SOLVENCY_CAPITAL_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_RESERVES_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_SOLVENCY_CAPITAL_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_NET_CF_WITH_REINSURANCE_BE` | `net_cf_with_reinsurance` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_AFTER_SM_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_BEFORE_SM_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_SAR_BE` | `net_sar` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_BEFORE_TAX_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_TRANSFER_BE` | `profit_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_BEL_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_BEL_PP_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_COC_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_FCC_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_IFRS_EXPENSE_CAPITAL_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_CASHFLOWS_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_RESERVE_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_SM_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_NET_CF_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_NET_PROFIT_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_PROFIT_BEFORE_TAX_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_INTEREST_ON_SM_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_TAX_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_TAX_INTEREST_ON_SM_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_BEL_BE` | `bel` | be | seriatim step 0 |
| `MCEV_FCC_BE` | `fcc` | be | seriatim step 0 |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | seriatim step 0 |
| `ANNUALISED_PREMIUM` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_BEL_PP_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## IMMEDIATE_ANNUITY

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `DECREMENTS_ANNUITANTS_BEGIN_RESERVING` | `alive_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_ANNUITANTS_END_RESERVING` | `alive_end` | reserving | aggregate / policy-month |
| `DECREMENTS_CONTRACT_EXITS_RESERVING` | `contract_exits` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_RESERVING` | `deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_GUARANTEE_BEGIN_RESERVING` | `certain_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_GUARANTEE_END_RESERVING` | `certain_end` | reserving | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_END_RESERVING` | `in_force_end` | reserving | aggregate / policy-month |
| `DECREMENTS_PAID_LIVES_RESERVING` | `paid_lives` | reserving | aggregate / policy-month |
| `DECREMENTS_TERMINAL_EXITS_RESERVING` | `terminal_exits` | reserving | aggregate / policy-month |
| `CASHFLOWS_EXPENSES_RESERVING` | `expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_PAYMENTS_RESERVING` | `payments` | reserving | aggregate / policy-month |
| `CASHFLOWS_RESERVE_PP_RESERVING` | `reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_RESERVE_RESERVING` | `reserve` | reserving | aggregate / policy-month |
| `DECREMENTS_ANNUITANTS_BEGIN_BE` | `alive_begin` | be | aggregate / policy-month |
| `DECREMENTS_ANNUITANTS_END_BE` | `alive_end` | be | aggregate / policy-month |
| `DECREMENTS_CONTRACT_EXITS_BE` | `contract_exits` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_BE` | `deaths` | be | aggregate / policy-month |
| `DECREMENTS_GUARANTEE_BEGIN_BE` | `certain_begin` | be | aggregate / policy-month |
| `DECREMENTS_GUARANTEE_END_BE` | `certain_end` | be | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_END_BE` | `in_force_end` | be | aggregate / policy-month |
| `DECREMENTS_PAID_LIVES_BE` | `paid_lives` | be | aggregate / policy-month |
| `DECREMENTS_TERMINAL_EXITS_BE` | `terminal_exits` | be | aggregate / policy-month |
| `CASHFLOWS_EXPENSES_BE` | `expenses` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_BE` | `net_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_PAYMENTS_BE` | `payments` | be | aggregate / policy-month |
| `CASHFLOWS_RESERVE_BE` | `reserve` | be | aggregate / policy-month |
| `CASHFLOWS_RESERVE_PP_BE` | `reserve_pp` | be | aggregate / policy-month |
| `CASHFLOWS_RESERVE_RESERVING` | `reserve` | reserving | seriatim step 0 |
| `CASHFLOWS_RESERVE_BE` | `reserve` | be | seriatim step 0 |
| `MONTHLY_INCOME` | `payment_amount` | - | seriatim step 0 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_RESERVE_PP_RESERVING` | `reserve` | `in_force_end` | reserving | 1 |
| `CASHFLOWS_RESERVE_PP_BE` | `reserve` | `in_force_end` | be | 1 |

## NONPAR_SAVINGS

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `MODAL_FACTOR` | `modal_factor` | - | key |
| `DECREMENTS_DEATHS_RESERVING` | `deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_RESERVING` | `lives_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_RESERVING` | `lives_end` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_RESERVING` | `maturities` | reserving | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_RESERVING` | `lapses` | reserving | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSES_RESERVING` | `claim_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_RESERVING` | `commissions` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEATH_BENEFITS_RESERVING` | `death_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_NET_CF_RESERVING` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_RESERVING` | `initial_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_MATURITY_BENEFITS_RESERVING` | `maturity_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_RESERVING` | `premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_RENEWAL_EXPENSES_RESERVING` | `renewal_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_BENEFITS_RESERVING` | `surrender_benefits` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_BE` | `deaths` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_BE` | `lives_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_BE` | `lives_end` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_BE` | `maturities` | be | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_BE` | `lapses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_CLAIM_EXPENSES_BE` | `claim_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_COMMISSIONS_BE` | `commissions` | be | aggregate / policy-month |
| `CASHFLOWS_BE_DEATH_BENEFITS_BE` | `death_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INITIAL_EXPENSE_BE` | `initial_expense` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INTEREST_ON_CASHFLOWS_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_BE_MATURITY_BENEFITS_BE` | `maturity_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_BE_NET_CF_BE` | `be_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_BE_PREMIUMS_BE` | `premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RENEWAL_EXPENSES_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RESERVES_BE` | `be_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_BE_SURRENDER_BENEFITS_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_COST_OF_CAPITAL_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_NET_CF_BE` | `discounted_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_GROSS_RESERVE_PP_BE` | `gross_reserve_pp` | be | aggregate / policy-month |
| `CASHFLOWS_GROSS_SAR_BE` | `gross_sar` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_RESERVES_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_SOLVENCY_CAPITAL_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_RESERVES_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_SOLVENCY_CAPITAL_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_AFTER_SM_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_BEFORE_SM_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_SAR_BE` | `net_sar` | be | aggregate / policy-month |
| `CASHFLOWS_PART1_SM_BE` | `part1_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PART2_SM_BE` | `part2_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_BEFORE_TAX_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_TRANSFER_BE` | `profit_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_BEL_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_BEL_PP_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_COC_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_FCC_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_CASHFLOWS_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_RESERVE_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_SM_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_NET_CF_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_NET_PROFIT_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_PROFIT_BEFORE_TAX_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_INTEREST_ON_SM_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_TAX_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_TAX_INTEREST_ON_SM_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_BEGIN_IN_FORCE_BE` | `account_begin_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_BEGIN_IN_FORCE_RESERVING` | `account_begin_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_BEGIN_PP` | `account_begin` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_CHARGE_IN_FORCE_BE` | `account_charge_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_CHARGE_IN_FORCE_RESERVING` | `account_charge_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_CHARGE_PP` | `account_charge` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_CREDIT_IN_FORCE_BE` | `account_credit_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_CREDIT_IN_FORCE_RESERVING` | `account_credit_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_CREDIT_PP` | `account_credit` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_DEPOSIT_IN_FORCE_BE` | `account_deposit_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_DEPOSIT_IN_FORCE_RESERVING` | `account_deposit_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_DEPOSIT_PP` | `account_deposit` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_END_IN_FORCE_BE` | `account_end_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_END_IN_FORCE_RESERVING` | `account_end_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_END_PP` | `account_end` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_EXITS_IN_FORCE_BE` | `account_exits_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_EXITS_IN_FORCE_RESERVING` | `account_exits_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_WITHDRAWAL_IN_FORCE_BE` | `account_withdrawal_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_WITHDRAWAL_IN_FORCE_RESERVING` | `account_withdrawal_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_WITHDRAWAL_PP` | `account_withdrawal` | - | aggregate / policy-month |
| `LEDGER_OPENING_ACCOUNT` | `account_begin` | - | seriatim step 0 |
| `MCEV_PVFP_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_BEL_BE` | `bel` | be | seriatim step 0 |
| `MCEV_FCC_BE` | `fcc` | be | seriatim step 0 |
| `CASHFLOWS_OPENING_RESERVE_PP_RESERVING` | `ceding_reserve_pp` | reserving | seriatim step 0 |
| `CASHFLOWS_OPENING_RESERVE_PP_BE` | `ceding_reserve_pp` | be | seriatim step 0 |
| `ANNUALISED_PREMIUM` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_GROSS_RESERVE_PP_BE` | `gross_reserve_amount` | `eligible_reserve_lives` | be | 1 |
| `MCEV_BEL_PP_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `LEDGER_ACCOUNT_BEGIN_PP` | `account_begin_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_DEPOSIT_PP` | `account_deposit_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_CREDIT_PP` | `account_credit_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_CHARGE_PP` | `account_charge_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_WITHDRAWAL_PP` | `account_withdrawal_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_END_PP` | `account_end_in_force` | `lives_end` | be | 1 |

## PARTICIPATING

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `DECREMENTS_ACTIVE_BEGIN_RESERVING` | `active_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_ACTIVE_END_RESERVING` | `active_end` | reserving | aggregate / policy-month |
| `DECREMENTS_CONVERSIONS_RESERVING` | `conversions` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_ACTIVE_RESERVING` | `deaths_active` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_PAID_UP_RESERVING` | `deaths_paid_up` | reserving | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_BEGIN_RESERVING` | `in_force_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_END_RESERVING` | `in_force_end` | reserving | aggregate / policy-month |
| `DECREMENTS_LAPSES_NV_RESERVING` | `lapses_nv` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_ACTIVE_RESERVING` | `maturities_active` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_PAID_UP_RESERVING` | `maturities_paid_up` | reserving | aggregate / policy-month |
| `DECREMENTS_PAID_UP_BEGIN_RESERVING` | `paid_up_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_PAID_UP_END_RESERVING` | `paid_up_end` | reserving | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_ACTIVE_RESERVING` | `surrenders_active` | reserving | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_PAID_UP_RESERVING` | `surrenders_paid_up` | reserving | aggregate / policy-month |
| `CASHFLOWS_ACQUISITION_COST_RESERVING` | `acquisition_cost` | reserving | aggregate / policy-month |
| `CASHFLOWS_ACQUISITION_EXPENSE_RESERVING` | `acquisition_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_ASSET_SHARE_IF_RESERVING` | `asset_share_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFIT_OUTGO_RESERVING` | `benefit_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_BONUS_COST_IF_RESERVING` | `bonus_cost_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_BONUS_FUND_COST_IF_RESERVING` | `bonus_fund_cost_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_BONUS_VESTING_IF_RESERVING` | `bonus_vesting_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSE_OUTGO_RESERVING` | `claim_expense_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSION_RESERVING` | `commission` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEATH_OUTGO_RESERVING` | `death_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_END_NET_RESERVING` | `end_net` | reserving | aggregate / policy-month |
| `CASHFLOWS_EXPENSE_OUTGO_RESERVING` | `expense_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_LIABILITY_IF_RESERVING` | `liability_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_LIABILITY_PP_RESERVING` | `liability_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_LIABILITY_SUMMED_RESERVING` | `liability_summed` | reserving | aggregate / policy-month |
| `CASHFLOWS_LIVES_SERVICED_RESERVING` | `lives_serviced` | reserving | aggregate / policy-month |
| `CASHFLOWS_MAINTENANCE_EXPENSE_RESERVING` | `maintenance_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_MATURITY_OUTGO_RESERVING` | `maturity_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_OUTGO_RESERVING` | `net_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUM_INCOME_RESERVING` | `premium_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_PUP_RB_STOCK_RESERVING` | `pup_rb_stock` | reserving | aggregate / policy-month |
| `CASHFLOWS_PUP_SA_STOCK_RESERVING` | `pup_sa_stock` | reserving | aggregate / policy-month |
| `CASHFLOWS_RES_FLOOR_ADJUSTMENT_RESERVING` | `res_floor_adjustment` | reserving | aggregate / policy-month |
| `CASHFLOWS_RES_HELD_IF_RESERVING` | `res_held_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_RES_RAW_IF_RESERVING` | `res_raw_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_RES_RAW_PP_RESERVING` | `res_raw_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_RES_UNFLOORED_IF_RESERVING` | `res_unfloored_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_RESERVE_PP_RESERVING` | `reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_SAR_IF_RESERVING` | `sar_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_SH_TRANSFER_IF_RESERVING` | `sh_transfer_if` | reserving | aggregate / policy-month |
| `CASHFLOWS_START_INTEREST_RESERVING` | `start_interest` | reserving | aggregate / policy-month |
| `CASHFLOWS_START_NET_RESERVING` | `start_net` | reserving | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_OUTGO_RESERVING` | `surrender_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_VESTED_BONUS_IF_RESERVING` | `vested_bonus_if` | reserving | aggregate / policy-month |
| `DECREMENTS_ACTIVE_BEGIN_BE` | `active_begin` | be | aggregate / policy-month |
| `DECREMENTS_ACTIVE_BEGIN_MC` | `active_begin` | mc | aggregate / policy-month |
| `DECREMENTS_ACTIVE_END_BE` | `active_end` | be | aggregate / policy-month |
| `DECREMENTS_ACTIVE_END_MC` | `active_end` | mc | aggregate / policy-month |
| `DECREMENTS_CONVERSIONS_BE` | `conversions` | be | aggregate / policy-month |
| `DECREMENTS_CONVERSIONS_MC` | `conversions` | mc | aggregate / policy-month |
| `DECREMENTS_DEATHS_ACTIVE_BE` | `deaths_active` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_ACTIVE_MC` | `deaths_active` | mc | aggregate / policy-month |
| `DECREMENTS_DEATHS_PAID_UP_BE` | `deaths_paid_up` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_PAID_UP_MC` | `deaths_paid_up` | mc | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_BEGIN_BE` | `in_force_begin` | be | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_BEGIN_MC` | `in_force_begin` | mc | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_END_BE` | `in_force_end` | be | aggregate / policy-month |
| `DECREMENTS_IN_FORCE_END_MC` | `in_force_end` | mc | aggregate / policy-month |
| `DECREMENTS_LAPSES_NV_BE` | `lapses_nv` | be | aggregate / policy-month |
| `DECREMENTS_LAPSES_NV_MC` | `lapses_nv` | mc | aggregate / policy-month |
| `DECREMENTS_MATURITIES_ACTIVE_BE` | `maturities_active` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_ACTIVE_MC` | `maturities_active` | mc | aggregate / policy-month |
| `DECREMENTS_MATURITIES_PAID_UP_BE` | `maturities_paid_up` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_PAID_UP_MC` | `maturities_paid_up` | mc | aggregate / policy-month |
| `DECREMENTS_PAID_UP_BEGIN_BE` | `paid_up_begin` | be | aggregate / policy-month |
| `DECREMENTS_PAID_UP_BEGIN_MC` | `paid_up_begin` | mc | aggregate / policy-month |
| `DECREMENTS_PAID_UP_END_BE` | `paid_up_end` | be | aggregate / policy-month |
| `DECREMENTS_PAID_UP_END_MC` | `paid_up_end` | mc | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_ACTIVE_BE` | `surrenders_active` | be | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_ACTIVE_MC` | `surrenders_active` | mc | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_PAID_UP_BE` | `surrenders_paid_up` | be | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_PAID_UP_MC` | `surrenders_paid_up` | mc | aggregate / policy-month |
| `CASHFLOWS_ACQUISITION_COST_BE` | `acquisition_cost` | be | aggregate / policy-month |
| `CASHFLOWS_ACQUISITION_COST_MC` | `acquisition_cost` | mc | aggregate / policy-month |
| `CASHFLOWS_ACQUISITION_EXPENSE_BE` | `acquisition_expense` | be | aggregate / policy-month |
| `CASHFLOWS_ACQUISITION_EXPENSE_MC` | `acquisition_expense` | mc | aggregate / policy-month |
| `CASHFLOWS_ASSET_SHARE_IF_BE` | `asset_share_if` | be | aggregate / policy-month |
| `CASHFLOWS_ASSET_SHARE_IF_MC` | `asset_share_if` | mc | aggregate / policy-month |
| `CASHFLOWS_ASSET_SHARES_IF_BE` | `asset_shares_if` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFIT_OUTGO_BE` | `benefit_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFIT_OUTGO_MC` | `benefit_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_BONUS_COST_IF_BE` | `bonus_cost_if` | be | aggregate / policy-month |
| `CASHFLOWS_BONUS_COST_IF_MC` | `bonus_cost_if` | mc | aggregate / policy-month |
| `CASHFLOWS_BONUS_FUND_COST_IF_BE` | `bonus_fund_cost_if` | be | aggregate / policy-month |
| `CASHFLOWS_BONUS_FUND_COST_IF_MC` | `bonus_fund_cost_if` | mc | aggregate / policy-month |
| `CASHFLOWS_BONUS_VESTING_IF_BE` | `bonus_vesting_if` | be | aggregate / policy-month |
| `CASHFLOWS_BONUS_VESTING_IF_MC` | `bonus_vesting_if` | mc | aggregate / policy-month |
| `CASHFLOWS_CAPITAL_IF_BE` | `capital_if` | be | aggregate / policy-month |
| `CASHFLOWS_CAPITAL_INCREASE_BE` | `capital_increase` | be | aggregate / policy-month |
| `CASHFLOWS_CAPITAL_INTEREST_BE` | `capital_interest` | be | aggregate / policy-month |
| `CASHFLOWS_CAPITAL_PP_BE` | `capital_pp` | be | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSE_OUTGO_BE` | `claim_expense_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSE_OUTGO_MC` | `claim_expense_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_COMMISSION_BE` | `commission` | be | aggregate / policy-month |
| `CASHFLOWS_COMMISSION_MC` | `commission` | mc | aggregate / policy-month |
| `CASHFLOWS_CONTINGENCY_APPROPRIATION_BE` | `contingency_appropriation` | be | aggregate / policy-month |
| `CASHFLOWS_DEATH_OUTGO_BE` | `death_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_DEATH_OUTGO_MC` | `death_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_DISTRIBUTABLE_DISCOUNTED_BE` | `distributable_discounted` | be | aggregate / policy-month |
| `CASHFLOWS_DISTRIBUTABLE_PROFIT_BE` | `distributable_profit` | be | aggregate / policy-month |
| `CASHFLOWS_END_NET_BE` | `end_net` | be | aggregate / policy-month |
| `CASHFLOWS_END_NET_MC` | `end_net` | mc | aggregate / policy-month |
| `CASHFLOWS_ESTATE_BE` | `estate` | be | aggregate / policy-month |
| `CASHFLOWS_EXPENSE_OUTGO_BE` | `expense_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_EXPENSE_OUTGO_MC` | `expense_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_FUND_ASSETS_BE` | `fund_assets` | be | aggregate / policy-month |
| `CASHFLOWS_FUND_COST_TOTAL_BE` | `fund_cost_total` | be | aggregate / policy-month |
| `CASHFLOWS_FUND_IDENTITY_BE` | `fund_identity` | be | aggregate / policy-month |
| `CASHFLOWS_LIABILITY_IF_BE` | `liability_if` | be | aggregate / policy-month |
| `CASHFLOWS_LIABILITY_IF_MC` | `liability_if` | mc | aggregate / policy-month |
| `CASHFLOWS_LIABILITY_PP_BE` | `liability_pp` | be | aggregate / policy-month |
| `CASHFLOWS_LIABILITY_PP_MC` | `liability_pp` | mc | aggregate / policy-month |
| `CASHFLOWS_LIABILITY_SUMMED_BE` | `liability_summed` | be | aggregate / policy-month |
| `CASHFLOWS_LIABILITY_SUMMED_MC` | `liability_summed` | mc | aggregate / policy-month |
| `CASHFLOWS_LIVES_SERVICED_BE` | `lives_serviced` | be | aggregate / policy-month |
| `CASHFLOWS_LIVES_SERVICED_MC` | `lives_serviced` | mc | aggregate / policy-month |
| `CASHFLOWS_MAINTENANCE_EXPENSE_BE` | `maintenance_expense` | be | aggregate / policy-month |
| `CASHFLOWS_MAINTENANCE_EXPENSE_MC` | `maintenance_expense` | mc | aggregate / policy-month |
| `CASHFLOWS_MATURITY_OUTGO_BE` | `maturity_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_MATURITY_OUTGO_MC` | `maturity_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_NET_OUTGO_BE` | `net_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_NET_OUTGO_MC` | `net_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_PH_DISTRIBUTION_BE` | `ph_distribution` | be | aggregate / policy-month |
| `CASHFLOWS_PREMIUM_INCOME_BE` | `premium_income` | be | aggregate / policy-month |
| `CASHFLOWS_PREMIUM_INCOME_MC` | `premium_income` | mc | aggregate / policy-month |
| `CASHFLOWS_PROFIT_AFTER_APPROPRIATION_BE` | `profit_after_appropriation` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_AFTER_TAX_BE` | `profit_after_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_BEFORE_TAX_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_TRANSFER_BE` | `profit_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_PUP_RB_STOCK_BE` | `pup_rb_stock` | be | aggregate / policy-month |
| `CASHFLOWS_PUP_RB_STOCK_MC` | `pup_rb_stock` | mc | aggregate / policy-month |
| `CASHFLOWS_PUP_SA_STOCK_BE` | `pup_sa_stock` | be | aggregate / policy-month |
| `CASHFLOWS_PUP_SA_STOCK_MC` | `pup_sa_stock` | mc | aggregate / policy-month |
| `CASHFLOWS_RES_CLOSE_HELD_BE` | `res_close_held` | be | aggregate / policy-month |
| `CASHFLOWS_RES_INTEREST_BE` | `res_interest` | be | aggregate / policy-month |
| `CASHFLOWS_RES_OPEN_HELD_BE` | `res_open_held` | be | aggregate / policy-month |
| `CASHFLOWS_RSM_IF_BE` | `rsm_if` | be | aggregate / policy-month |
| `CASHFLOWS_RSM_PP_BE` | `rsm_pp` | be | aggregate / policy-month |
| `CASHFLOWS_SH_TRANSFER_FUND_BE` | `sh_transfer_fund` | be | aggregate / policy-month |
| `CASHFLOWS_SH_TRANSFER_IF_BE` | `sh_transfer_if` | be | aggregate / policy-month |
| `CASHFLOWS_SH_TRANSFER_IF_MC` | `sh_transfer_if` | mc | aggregate / policy-month |
| `CASHFLOWS_SHAREHOLDER_GUARANTEE_COST_BE` | `shareholder_guarantee_cost` | be | aggregate / policy-month |
| `CASHFLOWS_SHAREHOLDER_TAX_BE` | `shareholder_tax` | be | aggregate / policy-month |
| `CASHFLOWS_START_INTEREST_BE` | `start_interest` | be | aggregate / policy-month |
| `CASHFLOWS_START_INTEREST_MC` | `start_interest` | mc | aggregate / policy-month |
| `CASHFLOWS_START_NET_BE` | `start_net` | be | aggregate / policy-month |
| `CASHFLOWS_START_NET_MC` | `start_net` | mc | aggregate / policy-month |
| `CASHFLOWS_SURPLUS_ARISING_BE` | `surplus_arising` | be | aggregate / policy-month |
| `CASHFLOWS_SURPLUS_EXPENSE_BE` | `surplus_expense` | be | aggregate / policy-month |
| `CASHFLOWS_SURPLUS_FLOORING_BE` | `surplus_flooring` | be | aggregate / policy-month |
| `CASHFLOWS_SURPLUS_INVESTMENT_BE` | `surplus_investment` | be | aggregate / policy-month |
| `CASHFLOWS_SURPLUS_MATURITY_BE` | `surplus_maturity` | be | aggregate / policy-month |
| `CASHFLOWS_SURPLUS_MORTALITY_BE` | `surplus_mortality` | be | aggregate / policy-month |
| `CASHFLOWS_SURPLUS_RESIDUAL_BE` | `surplus_residual` | be | aggregate / policy-month |
| `CASHFLOWS_SURPLUS_SURRENDER_BE` | `surplus_surrender` | be | aggregate / policy-month |
| `CASHFLOWS_SURPLUS_TRANSFER_BE` | `surplus_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_OUTGO_BE` | `surrender_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_OUTGO_MC` | `surrender_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_TAX_LOSS_BF_BE` | `tax_loss_bf` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_LOSS_CF_BE` | `tax_loss_cf` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_RELIEF_USED_BE` | `tax_relief_used` | be | aggregate / policy-month |
| `CASHFLOWS_TAXABLE_PROFIT_BE` | `taxable_profit` | be | aggregate / policy-month |
| `CASHFLOWS_VESTED_BONUS_IF_BE` | `vested_bonus_if` | be | aggregate / policy-month |
| `CASHFLOWS_VESTED_BONUS_IF_MC` | `vested_bonus_if` | mc | aggregate / policy-month |
| `CASHFLOWS_VIF_TRADITIONAL_BE` | `vif_traditional` | be | aggregate / policy-month |
| `MCEV_ANW_MC` | `anw` | mc | aggregate / policy-month |
| `MCEV_CAPITAL_EXPENSE_MC` | `capital_expense` | mc | aggregate / policy-month |
| `MCEV_CAPITAL_MOVEMENT_MC` | `capital_movement` | mc | aggregate / policy-month |
| `MCEV_CAPITAL_MOVEMENT_DISC_MC` | `capital_movement_disc` | mc | aggregate / policy-month |
| `MCEV_CAPITAL_RF_RETURN_MC` | `capital_rf_return` | mc | aggregate / policy-month |
| `MCEV_CAPITAL_RF_RETURN_DISC_MC` | `capital_rf_return_disc` | mc | aggregate / policy-month |
| `MCEV_CAPITAL_RF_TAX_MC` | `capital_rf_tax` | mc | aggregate / policy-month |
| `MCEV_CRNHR_MC` | `crnhr` | mc | aggregate / policy-month |
| `MCEV_CRNHR_DISC_MC` | `crnhr_disc` | mc | aggregate / policy-month |
| `MCEV_CRNHR_FLOW_MC` | `crnhr_flow` | mc | aggregate / policy-month |
| `MCEV_DIRECT_DISC_MC` | `direct_disc` | mc | aggregate / policy-month |
| `MCEV_DIRECT_FLOW_MC` | `direct_flow` | mc | aggregate / policy-month |
| `MCEV_DIRECT_VALUE_MC` | `direct_value` | mc | aggregate / policy-month |
| `MCEV_FRICTIONAL_COST_MC` | `frictional_cost` | mc | aggregate / policy-month |
| `MCEV_FRICTIONAL_DISC_MC` | `frictional_disc` | mc | aggregate / policy-month |
| `MCEV_FRICTIONAL_FLOW_MC` | `frictional_flow` | mc | aggregate / policy-month |
| `MCEV_MC_GUARANTEE_COST_MC` | `mc_guarantee_cost` | mc | aggregate / policy-month |
| `MCEV_MCEV_BEFORE_TVOG_MC` | `mcev_before_tvog` | mc | aggregate / policy-month |
| `MCEV_MCEV_CAPITAL_MC` | `mcev_capital` | mc | aggregate / policy-month |
| `MCEV_MCEV_TRANSFER_MC` | `mcev_transfer` | mc | aggregate / policy-month |
| `MCEV_MCEV_TRANSFER_AFTER_TAX_MC` | `mcev_transfer_after_tax` | mc | aggregate / policy-month |
| `MCEV_MCEV_TRANSFER_TAX_MC` | `mcev_transfer_tax` | mc | aggregate / policy-month |
| `MCEV_NH_DRIVER_MC` | `nh_driver` | mc | aggregate / policy-month |
| `MCEV_NH_REQUIREMENT_MC` | `nh_requirement` | mc | aggregate / policy-month |
| `MCEV_PV_CAPITAL_MOVEMENTS_MC` | `pv_capital_movements` | mc | aggregate / policy-month |
| `MCEV_PV_CAPITAL_RF_RETURN_MC` | `pv_capital_rf_return` | mc | aggregate / policy-month |
| `MCEV_PVFP_MC` | `pvfp` | mc | aggregate / policy-month |
| `MCEV_PVFP_FLOW_MC` | `pvfp_flow` | mc | aggregate / policy-month |
| `MCEV_VIF_BEFORE_TVOG_MC` | `vif_before_tvog` | mc | aggregate / policy-month |
| `MCEV_VNB_BEFORE_TVOG_MC` | `vnb_before_tvog` | mc | aggregate / policy-month |
| `TIME_BONUS_VESTS` | `bonus_vests` | - | aggregate / policy-month |
| `TIME_IN_PROJECTION` | `in_projection` | - | aggregate / policy-month |
| `TIME_MATURITY` | `maturity` | - | aggregate / policy-month |
| `TIME_PREMIUM_DUE` | `premium_due` | - | aggregate / policy-month |
| `POLICY_MONTH` | `policy_month` | - | seriatim step 0 |
| `RESERVE` | `reserve_pp` | - | seriatim step 0 |
| `RAW_GPV` | `res_raw_pp` | - | seriatim step 0 |
| `RESERVE_FLOOR_CODE` | `reserve_floor_code` | - | seriatim step 0 |
| `SURRENDER_VALUE` | `sv_pp` | be | seriatim step 0 |
| `SV_BINDING` | `sv_binding` | be | seriatim step 0 |
| `ASSET_SHARE` | `as_close` | be | seriatim step 0 |
| `BEL` | `liability_pp` | be | seriatim step 0 |
| `MC_LIABILITY` | `liability_pp` | mc | seriatim step 0 |
| `REQUIRED_MARGIN` | `rsm_pp` | - | seriatim step 0 |
| `CAPITAL_HELD` | `capital_pp` | - | seriatim step 0 |
| `TRADITIONAL_VIF` | `vif_traditional` | - | seriatim step 0 |
| `PVFP` | `pvfp` | - | seriatim step 0 |
| `FRICTIONAL_COST` | `frictional_cost` | - | seriatim step 0 |
| `CRNHR` | `crnhr` | - | seriatim step 0 |
| `VIF_BEFORE_TVOG` | `vif_before_tvog` | - | seriatim step 0 |
| `MCEV_BEFORE_TVOG` | `mcev_before_tvog` | - | seriatim step 0 |
| `VNB_BEFORE_TVOG` | `vnb_before_tvog` | - | seriatim step 0 |
| `SUM_AT_RISK` | `sar_pp` | - | seriatim step 0 |
| `ANNUALISED_PREMIUM` | `annualised_premium` | - | seriatim step 0 |
| `SUM_ASSURED` | `sum_assured` | - | seriatim step 0 |
| `SSV_FIRST_SPECIAL_STEP` | `ssv_first_special_step` | be | seriatim step 0 |
| `VESTED_BONUS` | `rb_vested` | be | seriatim step 0 |
| `TIME_IN_PROJECTION` | `in_projection` | - | seriatim step 0 |
| `TIME_PREMIUM_DUE` | `premium_due` | - | seriatim step 0 |
| `TIME_BONUS_VESTS` | `bonus_vests` | - | seriatim step 0 |
| `TIME_MATURITY` | `maturity` | - | seriatim step 0 |
| `PAYOUT_RATIO` | `payout_ratio` | be | seriatim step 0 |
| `COST_OF_GUARANTEE` | `cost_of_guarantee` | be | seriatim step 0 |
| `COST_OF_SMOOTHING` | `cost_of_smoothing` | be | seriatim step 0 |
| `IFRS17_FCF` | `i17_fcf` | - | seriatim step 0 |
| `IFRS17_RISK_ADJUSTMENT` | `risk_adjustment` | - | seriatim step 0 |
| `IFRS17_RECOGNITION_MARGIN` | `recognition_margin` | - | seriatim step 0 |
| `IFRS17_CSM` | `csm` | - | seriatim step 0 |
| `IFRS17_LOSS_COMPONENT` | `loss_component` | - | seriatim step 0 |
| `IFRS17_PROFITABILITY_CODE` | `profitability_code` | - | seriatim step 0 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_LIABILITY_PP_RESERVING` | `liability_if` | `in_force_end` | reserving | 1 |
| `CASHFLOWS_RES_RAW_PP_RESERVING` | `res_raw_if` | `res_in_force` | reserving | 1 |
| `CASHFLOWS_RESERVE_PP_RESERVING` | `res_held_if` | `res_in_force` | reserving | 1 |
| `CASHFLOWS_CAPITAL_PP_BE` | `capital_if` | `pf_in_force` | be | 1 |
| `CASHFLOWS_LIABILITY_PP_BE` | `liability_if` | `in_force_end` | be | 1 |
| `CASHFLOWS_LIABILITY_PP_MC` | `liability_if` | `in_force_end` | mc | 1 |
| `CASHFLOWS_RSM_PP_BE` | `rsm_if` | `pf_in_force` | be | 1 |

## TERM

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `MODAL_FACTOR` | `modal_factor` | - | key |
| `DECREMENTS_DEATHS_RESERVING` | `deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_LAPSES_RESERVING` | `lapses` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_RESERVING` | `lives_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_RESERVING` | `lives_end` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_RESERVING` | `maturities` | reserving | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSES_RESERVING` | `claim_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_RESERVING` | `commissions` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEATH_BENEFITS_RESERVING` | `death_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_CF_WITH_REINS_RESERVING` | `discounted_cf_with_reins` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_NET_CF_RESERVING` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_RESERVING` | `initial_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CF_WITH_REINSURANCE_RESERVING` | `net_cf_with_reinsurance` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_RESERVING` | `premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_RESERVING` | `reins_premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_RESERVING` | `reins_recoveries` | reserving | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_RESERVING` | `reins_sum_assured` | reserving | aggregate / policy-month |
| `CASHFLOWS_RENEWAL_EXPENSES_RESERVING` | `renewal_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_BENEFITS_RESERVING` | `surrender_benefits` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_BE` | `deaths` | be | aggregate / policy-month |
| `DECREMENTS_LAPSES_BE` | `lapses` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_BE` | `lives_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_BE` | `lives_end` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_BE` | `maturities` | be | aggregate / policy-month |
| `CASHFLOWS_BE_CLAIM_EXPENSES_BE` | `claim_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_COMMISSIONS_BE` | `commissions` | be | aggregate / policy-month |
| `CASHFLOWS_BE_DEATH_BENEFITS_BE` | `death_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INITIAL_EXPENSE_BE` | `initial_expense` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INTEREST_ON_CASHFLOWS_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_BE_NET_CF_BE` | `be_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_BE_PREMIUMS_BE` | `premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_REINSURANCE_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RENEWAL_EXPENSES_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RESERVES_BE` | `be_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_BE_SURRENDER_BENEFITS_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_COST_OF_CAPITAL_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `CASHFLOWS_GROSS_SAR_BE` | `gross_sar` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_RESERVES_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_SOLVENCY_CAPITAL_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_RESERVES_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_SOLVENCY_CAPITAL_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_NET_CF_WITH_REINSURANCE_BE` | `net_cf_with_reinsurance` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_AFTER_SM_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_BEFORE_SM_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_SAR_BE` | `net_sar` | be | aggregate / policy-month |
| `CASHFLOWS_PART1_SM_BE` | `part1_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PART2_SM_BE` | `part2_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_BEFORE_TAX_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_TRANSFER_BE` | `profit_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_PREMIUMS_BE` | `reins_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_RECOVERIES_BE` | `reins_recoveries` | be | aggregate / policy-month |
| `CASHFLOWS_REINS_SUM_ASSURED_BE` | `reins_sum_assured` | be | aggregate / policy-month |
| `CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_BEL_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_BEL_PP_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_COC_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_FCC_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_BE` | `ifrs_bel` | be | aggregate / policy-month |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel_pp` | be | aggregate / policy-month |
| `MCEV_IFRS_EXPENSE_CAPITAL_BE` | `ifrs_expense_capital` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_CASHFLOWS_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_RESERVE_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_SM_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_NET_CF_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_NET_PROFIT_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_PROFIT_BEFORE_TAX_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_INTEREST_ON_SM_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_TAX_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_TAX_INTEREST_ON_SM_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_BEL_BE` | `bel` | be | seriatim step 0 |
| `MCEV_FCC_BE` | `fcc` | be | seriatim step 0 |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | seriatim step 0 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | seriatim step 0 |
| `ANNUALISED_PREMIUM` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `MCEV_BEL_PP_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `MCEV_IFRS_BEL_PP_BE` | `ifrs_bel` | `eligible_reserve_lives` | be | 1 |

## UNIT_LINKED

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `DECREMENTS_CESSATIONS_ACTIVE_RESERVING` | `cessations_A` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_ACTIVE_RESERVING` | `deaths_A` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_DPF_RESERVING` | `deaths_D` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_PAID_UP_RESERVING` | `deaths_R` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_PFB_RESERVING` | `deaths_pfb` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_SETTLEMENT_RESERVING` | `deaths_S` | reserving | aggregate / policy-month |
| `DECREMENTS_EXITS_ACTIVE_PAID_RESERVING` | `paid_out_A` | reserving | aggregate / policy-month |
| `DECREMENTS_EXITS_DPF_LOCK_IN_RESERVING` | `lockin_exits_D` | reserving | aggregate / policy-month |
| `DECREMENTS_EXITS_FUNDED_RESERVING` | `maturity_exits_F` | reserving | aggregate / policy-month |
| `DECREMENTS_EXITS_SETTLEMENT_RESERVING` | `settlement_exits` | reserving | aggregate / policy-month |
| `DECREMENTS_EXPIRIES_PAID_UP_RESERVING` | `expiries_R` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_ACTIVE_BEGIN_RESERVING` | `A_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_ACTIVE_END_RESERVING` | `A_end` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_DPF_BEGIN_RESERVING` | `D_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_DPF_END_RESERVING` | `D_end` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_FUNDED_BEGIN_RESERVING` | `F_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_FUNDED_END_RESERVING` | `F_end` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_PAID_UP_BEGIN_RESERVING` | `R_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_PAID_UP_END_RESERVING` | `R_end` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SETTLEMENT_BEGIN_RESERVING` | `S_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SETTLEMENT_END_RESERVING` | `S_end` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_TOTAL_END_RESERVING` | `lives_end` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_ACTIVE_RESERVING` | `maturities_A` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_FUNDED_RESERVING` | `maturities_F` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_PAID_UP_RESERVING` | `maturities_R` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_RESERVING` | `maturities` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_SETTLEMENT_RESERVING` | `S_last` | reserving | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_ACTIVE_RESERVING` | `surrenders_A` | reserving | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_PAID_UP_RESERVING` | `surrenders_R` | reserving | aggregate / policy-month |
| `DECREMENTS_TRANSFERS_TO_DPF_RESERVING` | `to_dpf` | reserving | aggregate / policy-month |
| `DECREMENTS_TRANSFERS_TO_PAID_UP_RESERVING` | `to_rpu` | reserving | aggregate / policy-month |
| `DECREMENTS_TRANSFERS_TO_SETTLEMENT_RESERVING` | `to_settlement` | reserving | aggregate / policy-month |
| `CASHFLOWS_ANNUITY_PURCHASE_RESERVING` | `annuity_purchase` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_ACTIVE_DEATH_RESERVING` | `death_non_unit_A` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_ACTIVE_MATURITY_TOP_UP_RESERVING` | `maturity_guarantee_A` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_ADDITIONS_RESERVING` | `addition_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_DPF_GUARANTEE_RESERVING` | `dpf_guarantee_cost` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_FUNDED_MATURITY_TOP_UP_RESERVING` | `maturity_guarantee_F` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_PAID_UP_DEATH_RESERVING` | `death_non_unit_R` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_PAID_UP_MATURITY_TOP_UP_RESERVING` | `maturity_guarantee_R` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_PFB_LUMP_SUM_RESERVING` | `pfb_lump_sum` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_RETURN_OF_CHARGES_RESERVING` | `return_of_charges` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_TOTAL_RESERVING` | `non_unit_benefit_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_ACTIVE_DEATH_RESERVING` | `death_unit_A` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_ACTIVE_DISCONTINUANCE_RESERVING` | `surrender_unit_A` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_ACTIVE_MATURITY_RESERVING` | `maturity_unit_A` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_DPF_DEATH_RESERVING` | `dpf_death_paid` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_DPF_RELEASE_RESERVING` | `dpf_lockin_paid` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_FUNDED_MATURITY_RESERVING` | `maturity_unit_F` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_PAID_UP_DEATH_RESERVING` | `death_unit_R` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_PAID_UP_EXPIRY_RESERVING` | `expiry_unit_R` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_PAID_UP_MATURITY_RESERVING` | `maturity_unit_R` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_PAID_UP_SURRENDER_RESERVING` | `surrender_unit_R` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_SETTLEMENT_DEATH_RESERVING` | `settlement_death_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_SETTLEMENT_INSTALMENT_RESERVING` | `settlement_instalment_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_TOTAL_RESERVING` | `unit_benefit_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_WITHDRAWALS_RESERVING` | `partial_withdrawal_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_ADMINISTRATION_RESERVING` | `admin_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_ALLOCATION_RESERVING` | `pac_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_DISCONTINUANCE_RESERVING` | `disc_charge_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_END_OF_MONTH_RESERVING` | `charges_end` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FMC_ACTIVE_RESERVING` | `fmc_income_A` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FMC_DPF_RESERVING` | `dpf_fmc` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FMC_PAID_UP_RESERVING` | `rpu_fmc_total` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FMC_SETTLEMENT_RESERVING` | `settlement_fmc_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FUNDED_RESERVING` | `pfb_charge_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_GUARANTEE_RESERVING` | `gc_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_MORTALITY_RESERVING` | `mc_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_START_OF_MONTH_RESERVING` | `charges_start` | reserving | aggregate / policy-month |
| `CASHFLOWS_CHARGES_TOTAL_RESERVING` | `charge_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSES_RESERVING` | `claim_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_RESERVING` | `commissions` | reserving | aggregate / policy-month |
| `CASHFLOWS_FUND_EXPENSES_RESERVING` | `fund_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_FUNDED_PREMIUMS_RESERVING` | `pfb_premium_outgo` | reserving | aggregate / policy-month |
| `CASHFLOWS_FUNDS_ACTIVE_RESERVING` | `unit_reserve_A` | reserving | aggregate / policy-month |
| `CASHFLOWS_FUNDS_DPF_RESERVING` | `dpf_close` | reserving | aggregate / policy-month |
| `CASHFLOWS_FUNDS_FUNDED_RESERVING` | `pfb_close_total` | reserving | aggregate / policy-month |
| `CASHFLOWS_FUNDS_PAID_UP_RESERVING` | `rpu_close_total` | reserving | aggregate / policy-month |
| `CASHFLOWS_FUNDS_SETTLEMENT_RESERVING` | `stl_close_total` | reserving | aggregate / policy-month |
| `CASHFLOWS_GF_RESERVE_DCF_RESERVING` | `gf_reserve_dcf` | reserving | aggregate / policy-month |
| `CASHFLOWS_GF_RESERVE_FLOOR_RESERVING` | `gf_reserve_floor` | reserving | aggregate / policy-month |
| `CASHFLOWS_GF_RESERVE_HELD_RESERVING` | `gf_reserve_held` | reserving | aggregate / policy-month |
| `CASHFLOWS_GF_RESERVE_PP_RESERVING` | `gf_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_RESERVING` | `initial_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NON_UNIT_RESERVE_PP_RESERVING` | `non_unit_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_NON_UNIT_RESERVE_RESERVING` | `non_unit_reserve` | reserving | aggregate / policy-month |
| `CASHFLOWS_PFB_REMAINING_PREMIUM_ANNUITY_PP_RESERVING` | `pfb_annuity_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_ALLOCATED_RESERVING` | `allocated_premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_RESERVING` | `premium_income` | reserving | aggregate / policy-month |
| `CASHFLOWS_RENEWAL_EXPENSES_RESERVING` | `renewal_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_RESIDUAL_ADDITIONS_RESERVING` | `residual_additions` | reserving | aggregate / policy-month |
| `CASHFLOWS_REVIVAL_PROVISION_RESERVING` | `revival_provision` | reserving | aggregate / policy-month |
| `CASHFLOWS_SUM_AT_RISK_RESERVING` | `sum_at_risk` | reserving | aggregate / policy-month |
| `CASHFLOWS_TOTAL_RESERVE_PP_RESERVING` | `total_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_TOTAL_RESERVE_RESERVING` | `total_reserve` | reserving | aggregate / policy-month |
| `CASHFLOWS_UNIT_RESERVE_RESERVING` | `unit_reserve` | reserving | aggregate / policy-month |
| `CASHFLOWS_VESTING_COMMUTATION_RESERVING` | `vesting_commutation` | reserving | aggregate / policy-month |
| `DECREMENTS_CESSATIONS_ACTIVE_BE` | `cessations_A` | be | aggregate / policy-month |
| `DECREMENTS_CESSATIONS_ACTIVE_MC` | `cessations_A` | mc | aggregate / policy-month |
| `DECREMENTS_DEATHS_ACTIVE_BE` | `deaths_A` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_ACTIVE_MC` | `deaths_A` | mc | aggregate / policy-month |
| `DECREMENTS_DEATHS_DPF_BE` | `deaths_D` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_DPF_MC` | `deaths_D` | mc | aggregate / policy-month |
| `DECREMENTS_DEATHS_PAID_UP_BE` | `deaths_R` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_PAID_UP_MC` | `deaths_R` | mc | aggregate / policy-month |
| `DECREMENTS_DEATHS_PFB_BE` | `deaths_pfb` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_PFB_MC` | `deaths_pfb` | mc | aggregate / policy-month |
| `DECREMENTS_DEATHS_SETTLEMENT_BE` | `deaths_S` | be | aggregate / policy-month |
| `DECREMENTS_DEATHS_SETTLEMENT_MC` | `deaths_S` | mc | aggregate / policy-month |
| `DECREMENTS_EXITS_ACTIVE_PAID_BE` | `paid_out_A` | be | aggregate / policy-month |
| `DECREMENTS_EXITS_ACTIVE_PAID_MC` | `paid_out_A` | mc | aggregate / policy-month |
| `DECREMENTS_EXITS_DPF_LOCK_IN_BE` | `lockin_exits_D` | be | aggregate / policy-month |
| `DECREMENTS_EXITS_DPF_LOCK_IN_MC` | `lockin_exits_D` | mc | aggregate / policy-month |
| `DECREMENTS_EXITS_FUNDED_BE` | `maturity_exits_F` | be | aggregate / policy-month |
| `DECREMENTS_EXITS_FUNDED_MC` | `maturity_exits_F` | mc | aggregate / policy-month |
| `DECREMENTS_EXITS_SETTLEMENT_BE` | `settlement_exits` | be | aggregate / policy-month |
| `DECREMENTS_EXITS_SETTLEMENT_MC` | `settlement_exits` | mc | aggregate / policy-month |
| `DECREMENTS_EXPIRIES_PAID_UP_BE` | `expiries_R` | be | aggregate / policy-month |
| `DECREMENTS_EXPIRIES_PAID_UP_MC` | `expiries_R` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_ACTIVE_BEGIN_BE` | `A_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_ACTIVE_BEGIN_MC` | `A_begin` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_ACTIVE_END_BE` | `A_end` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_ACTIVE_END_MC` | `A_end` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_DPF_BEGIN_BE` | `D_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_DPF_BEGIN_MC` | `D_begin` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_DPF_END_BE` | `D_end` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_DPF_END_MC` | `D_end` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_FUNDED_BEGIN_BE` | `F_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_FUNDED_BEGIN_MC` | `F_begin` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_FUNDED_END_BE` | `F_end` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_FUNDED_END_MC` | `F_end` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_PAID_UP_BEGIN_BE` | `R_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_PAID_UP_BEGIN_MC` | `R_begin` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_PAID_UP_END_BE` | `R_end` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_PAID_UP_END_MC` | `R_end` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_SETTLEMENT_BEGIN_BE` | `S_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SETTLEMENT_BEGIN_MC` | `S_begin` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_SETTLEMENT_END_BE` | `S_end` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SETTLEMENT_END_MC` | `S_end` | mc | aggregate / policy-month |
| `DECREMENTS_LIVES_TOTAL_END_BE` | `lives_end` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_TOTAL_END_MC` | `lives_end` | mc | aggregate / policy-month |
| `DECREMENTS_MATURITIES_BE` | `maturities` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_MC` | `maturities` | mc | aggregate / policy-month |
| `DECREMENTS_MATURITIES_ACTIVE_BE` | `maturities_A` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_ACTIVE_MC` | `maturities_A` | mc | aggregate / policy-month |
| `DECREMENTS_MATURITIES_FUNDED_BE` | `maturities_F` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_FUNDED_MC` | `maturities_F` | mc | aggregate / policy-month |
| `DECREMENTS_MATURITIES_PAID_UP_BE` | `maturities_R` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_PAID_UP_MC` | `maturities_R` | mc | aggregate / policy-month |
| `DECREMENTS_MATURITIES_SETTLEMENT_BE` | `S_last` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_SETTLEMENT_MC` | `S_last` | mc | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_ACTIVE_BE` | `surrenders_A` | be | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_ACTIVE_MC` | `surrenders_A` | mc | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_PAID_UP_BE` | `surrenders_R` | be | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_PAID_UP_MC` | `surrenders_R` | mc | aggregate / policy-month |
| `DECREMENTS_TRANSFERS_TO_DPF_BE` | `to_dpf` | be | aggregate / policy-month |
| `DECREMENTS_TRANSFERS_TO_DPF_MC` | `to_dpf` | mc | aggregate / policy-month |
| `DECREMENTS_TRANSFERS_TO_PAID_UP_BE` | `to_rpu` | be | aggregate / policy-month |
| `DECREMENTS_TRANSFERS_TO_PAID_UP_MC` | `to_rpu` | mc | aggregate / policy-month |
| `DECREMENTS_TRANSFERS_TO_SETTLEMENT_BE` | `to_settlement` | be | aggregate / policy-month |
| `DECREMENTS_TRANSFERS_TO_SETTLEMENT_MC` | `to_settlement` | mc | aggregate / policy-month |
| `CASHFLOWS_ANNUITY_PURCHASE_BE` | `annuity_purchase` | be | aggregate / policy-month |
| `CASHFLOWS_ANNUITY_PURCHASE_MC` | `annuity_purchase` | mc | aggregate / policy-month |
| `CASHFLOWS_BE_NET_CF_BE` | `be_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RESERVES_BE` | `be_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_ACTIVE_DEATH_BE` | `death_non_unit_A` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_ACTIVE_MATURITY_TOP_UP_BE` | `maturity_guarantee_A` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_ADDITIONS_BE` | `addition_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_DPF_GUARANTEE_BE` | `dpf_guarantee_cost` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_FUNDED_MATURITY_TOP_UP_BE` | `maturity_guarantee_F` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_FUNDED_MATURITY_TOP_UP_MC` | `maturity_guarantee_F` | mc | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_PAID_UP_DEATH_BE` | `death_non_unit_R` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_PAID_UP_MATURITY_TOP_UP_BE` | `maturity_guarantee_R` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_PFB_LUMP_SUM_BE` | `pfb_lump_sum` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_PFB_LUMP_SUM_MC` | `pfb_lump_sum` | mc | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_RETURN_OF_CHARGES_BE` | `return_of_charges` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_NON_UNIT_TOTAL_BE` | `non_unit_benefit_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_ACTIVE_DEATH_BE` | `death_unit_A` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_ACTIVE_DISCONTINUANCE_BE` | `surrender_unit_A` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_ACTIVE_MATURITY_BE` | `maturity_unit_A` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_DPF_DEATH_BE` | `dpf_death_paid` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_DPF_RELEASE_BE` | `dpf_lockin_paid` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_FUNDED_MATURITY_BE` | `maturity_unit_F` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_FUNDED_MATURITY_MC` | `maturity_unit_F` | mc | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_PAID_UP_DEATH_BE` | `death_unit_R` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_PAID_UP_EXPIRY_BE` | `expiry_unit_R` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_PAID_UP_MATURITY_BE` | `maturity_unit_R` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_PAID_UP_SURRENDER_BE` | `surrender_unit_R` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_SETTLEMENT_DEATH_BE` | `settlement_death_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_SETTLEMENT_DEATH_MC` | `settlement_death_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_SETTLEMENT_INSTALMENT_BE` | `settlement_instalment_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_SETTLEMENT_INSTALMENT_MC` | `settlement_instalment_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_TOTAL_BE` | `unit_benefit_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_BENEFITS_UNIT_WITHDRAWALS_BE` | `partial_withdrawal_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_ADMINISTRATION_BE` | `admin_income` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_ALLOCATION_BE` | `pac_income` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_DISCONTINUANCE_BE` | `disc_charge_income` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_END_OF_MONTH_BE` | `charges_end` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FMC_ACTIVE_BE` | `fmc_income_A` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FMC_DPF_BE` | `dpf_fmc` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FMC_PAID_UP_BE` | `rpu_fmc_total` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FMC_SETTLEMENT_BE` | `settlement_fmc_income` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FMC_SETTLEMENT_MC` | `settlement_fmc_income` | mc | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FUNDED_BE` | `pfb_charge_income` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_FUNDED_MC` | `pfb_charge_income` | mc | aggregate / policy-month |
| `CASHFLOWS_CHARGES_GUARANTEE_BE` | `gc_income` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_MORTALITY_BE` | `mc_income` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_START_OF_MONTH_BE` | `charges_start` | be | aggregate / policy-month |
| `CASHFLOWS_CHARGES_TOTAL_BE` | `charge_income` | be | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSES_BE` | `claim_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_BE` | `commissions` | be | aggregate / policy-month |
| `CASHFLOWS_COST_OF_CAPITAL_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `CASHFLOWS_FUND_EXPENSES_BE` | `fund_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_FUNDED_PREMIUMS_BE` | `pfb_premium_outgo` | be | aggregate / policy-month |
| `CASHFLOWS_FUNDED_PREMIUMS_MC` | `pfb_premium_outgo` | mc | aggregate / policy-month |
| `CASHFLOWS_FUNDS_ACTIVE_BE` | `unit_reserve_A` | be | aggregate / policy-month |
| `CASHFLOWS_FUNDS_DPF_BE` | `dpf_close` | be | aggregate / policy-month |
| `CASHFLOWS_FUNDS_FUNDED_BE` | `pfb_close_total` | be | aggregate / policy-month |
| `CASHFLOWS_FUNDS_FUNDED_MC` | `pfb_close_total` | mc | aggregate / policy-month |
| `CASHFLOWS_FUNDS_PAID_UP_BE` | `rpu_close_total` | be | aggregate / policy-month |
| `CASHFLOWS_FUNDS_SETTLEMENT_BE` | `stl_close_total` | be | aggregate / policy-month |
| `CASHFLOWS_FUNDS_SETTLEMENT_MC` | `stl_close_total` | mc | aggregate / policy-month |
| `CASHFLOWS_GF_RESERVE_DCF_BE` | `gf_reserve_dcf` | be | aggregate / policy-month |
| `CASHFLOWS_GF_RESERVE_FLOOR_BE` | `gf_reserve_floor` | be | aggregate / policy-month |
| `CASHFLOWS_GF_RESERVE_HELD_BE` | `gf_reserve_held` | be | aggregate / policy-month |
| `CASHFLOWS_GF_RESERVE_PP_BE` | `gf_reserve_pp` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_RESERVES_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_SOLVENCY_CAPITAL_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_BE` | `initial_expense` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_RESERVES_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_SOLVENCY_CAPITAL_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_BE` | `net_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_AFTER_SM_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_BEFORE_SM_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NON_UNIT_RESERVE_BE` | `non_unit_reserve` | be | aggregate / policy-month |
| `CASHFLOWS_NON_UNIT_RESERVE_PP_BE` | `non_unit_reserve_pp` | be | aggregate / policy-month |
| `CASHFLOWS_NON_UNIT_SEGMENT_PROFIT_BE` | `non_unit_segment_profit` | be | aggregate / policy-month |
| `CASHFLOWS_PART1_SM_BE` | `part1_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PART2_SM_BE` | `part2_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PFB_REMAINING_PREMIUM_ANNUITY_PP_BE` | `pfb_annuity_pp` | be | aggregate / policy-month |
| `CASHFLOWS_PFB_REMAINING_PREMIUM_ANNUITY_PP_MC` | `pfb_annuity_pp` | mc | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_BE` | `premium_income` | be | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_ALLOCATED_BE` | `allocated_premiums` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_BEFORE_TAX_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_TRANSFER_BE` | `profit_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_RENEWAL_EXPENSES_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_RESIDUAL_ADDITIONS_BE` | `residual_additions` | be | aggregate / policy-month |
| `CASHFLOWS_REVIVAL_PROVISION_BE` | `revival_provision` | be | aggregate / policy-month |
| `CASHFLOWS_SUM_AT_RISK_BE` | `sum_at_risk` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_BE` | `tax` | be | aggregate / policy-month |
| `CASHFLOWS_TOTAL_PROFIT_BE` | `total_profit` | be | aggregate / policy-month |
| `CASHFLOWS_TOTAL_RESERVE_BE` | `total_reserve` | be | aggregate / policy-month |
| `CASHFLOWS_TOTAL_RESERVE_PP_BE` | `total_reserve_pp` | be | aggregate / policy-month |
| `CASHFLOWS_UNIT_RESERVE_BE` | `unit_reserve` | be | aggregate / policy-month |
| `CASHFLOWS_UNIT_SEGMENT_PROFIT_BE` | `unit_segment_profit` | be | aggregate / policy-month |
| `CASHFLOWS_VESTING_COMMUTATION_BE` | `vesting_commutation` | be | aggregate / policy-month |
| `CASHFLOWS_VESTING_COMMUTATION_MC` | `vesting_commutation` | mc | aggregate / policy-month |
| `MCEV_BEL_MC` | `bel` | mc | aggregate / policy-month |
| `MCEV_BEL_PP_MC` | `bel_pp` | mc | aggregate / policy-month |
| `MCEV_CRNHR_MC` | `crnhr` | mc | aggregate / policy-month |
| `MCEV_CRNHR_CHARGE_MC` | `crnhr_charge` | mc | aggregate / policy-month |
| `MCEV_FCC_MC` | `fcc` | mc | aggregate / policy-month |
| `MCEV_FRICTIONAL_COST_MC` | `frictional_cost` | mc | aggregate / policy-month |
| `MCEV_GF_BEL_MC` | `gf_bel` | mc | aggregate / policy-month |
| `MCEV_INCREASE_IN_RESERVES_MC` | `mc_increase_in_reserves` | mc | aggregate / policy-month |
| `MCEV_INTEREST_ON_RESERVE_MC` | `mcev_interest_on_reserve` | mc | aggregate / policy-month |
| `MCEV_INTEREST_ON_SM_MC` | `interest_on_sm_mc` | mc | aggregate / policy-month |
| `MCEV_NET_CF_MC` | `mc_net_cf` | mc | aggregate / policy-month |
| `MCEV_NET_PROFIT_MC` | `mcev_net_profit` | mc | aggregate / policy-month |
| `MCEV_PROFIT_BEFORE_TAX_MC` | `mcev_profit_before_tax` | mc | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_MC` | `mcev_profit_transfer` | mc | aggregate / policy-month |
| `MCEV_PV_PREMIUM_MC` | `pv_premium` | mc | aggregate / policy-month |
| `MCEV_PVFP_MC` | `pvfp` | mc | aggregate / policy-month |
| `MCEV_REQUIRED_SOLVENCY_CAPITAL_MC` | `required_solvency_capital` | mc | aggregate / policy-month |
| `MCEV_RESERVES_MC` | `mc_reserves` | mc | aggregate / policy-month |
| `MCEV_TAX_MC` | `mcev_tax` | mc | aggregate / policy-month |
| `MCEV_VIF_MC` | `vif` | mc | aggregate / policy-month |
| `CASHFLOWS_UNIT_RESERVE_RESERVING` | `unit_reserve` | reserving | seriatim step 0 |
| `CASHFLOWS_GF_RESERVE_HELD_RESERVING` | `gf_reserve_held` | reserving | seriatim step 0 |
| `CASHFLOWS_TOTAL_RESERVE_RESERVING` | `total_reserve` | reserving | seriatim step 0 |
| `MCEV_BEL_MC` | `bel` | mc | seriatim step 0 |
| `MCEV_PVFP_MC` | `pvfp` | mc | seriatim step 0 |
| `MCEV_VIF_MC` | `vif` | mc | seriatim step 0 |
| `CASHFLOWS_SUM_AT_RISK_BE` | `sum_at_risk` | be | seriatim step 0 |
| `ANNUALISED_PREMIUM` | `annualised_premium` | - | seriatim step 0 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_GF_RESERVE_PP_RESERVING` | `gf_reserve_held` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_NON_UNIT_RESERVE_PP_RESERVING` | `non_unit_reserve` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_TOTAL_RESERVE_PP_RESERVING` | `total_reserve` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_GF_RESERVE_PP_BE` | `gf_reserve_held` | `eligible_reserve_lives` | be | 1 |
| `CASHFLOWS_NON_UNIT_RESERVE_PP_BE` | `non_unit_reserve` | `eligible_reserve_lives` | be | 1 |
| `CASHFLOWS_TOTAL_RESERVE_PP_BE` | `total_reserve` | `eligible_reserve_lives` | be | 1 |
| `MCEV_BEL_PP_MC` | `bel` | `eligible_reserve_lives` | mc | 1 |

## UNIVERSAL_LIFE

| Output | Source | Basis | Role / step |
|---|---|---|---|
| `Policy_Number` | `<policy number>` | - | key |
| `Policy_Month` | `policy_month` | - | key |
| `Calendar_Month` | `<calendar month>` | - | key |
| `Projection_Step` | `<projection step>` | - | key |
| `MODAL_FACTOR` | `modal_factor` | - | key |
| `CONTRACT_PREMIUM_LOAD_CHARGE` | `premium_load_charge` | - | key |
| `CONTRACT_POLICY_FEE_CHARGE` | `policy_fee_charge` | - | key |
| `CONTRACT_NET_AMOUNT_AT_RISK` | `net_amount_at_risk` | - | key |
| `CONTRACT_COI_RATE` | `coi_rate` | - | key |
| `CONTRACT_COI_CHARGE` | `coi_charge` | - | key |
| `CONTRACT_CHARGES_DUE` | `charges_due` | - | key |
| `CONTRACT_CHARGE_SHORTFALL` | `charge_shortfall` | - | key |
| `CONTRACT_GRACE_MONTHS` | `grace_months` | - | key |
| `CONTRACT_DECLARED_RATE` | `declared_rate` | - | key |
| `CONTRACT_CREDITED_RATE` | `credited_rate` | - | key |
| `CONTRACT_FLOOR_BINDS` | `floor_binds` | - | key |
| `CONTRACT_FLOOR_CREDIT` | `floor_credit` | - | key |
| `CONTRACT_DEATH_BENEFIT_PP` | `death_benefit_pp` | - | key |
| `CONTRACT_SURRENDER_VALUE_PP` | `surrender_value_pp` | - | key |
| `DECREMENTS_DEATHS_RESERVING` | `deaths` | reserving | aggregate / policy-month |
| `DECREMENTS_DEPLETION_LAPSES_RESERVING` | `depletion_lapses` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_RESERVING` | `lives_begin` | reserving | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_RESERVING` | `lives_end` | reserving | aggregate / policy-month |
| `DECREMENTS_MATURITIES_RESERVING` | `maturities` | reserving | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_RESERVING` | `surrenders` | reserving | aggregate / policy-month |
| `CASHFLOWS_CLAIM_EXPENSES_RESERVING` | `claim_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_COMMISSIONS_RESERVING` | `commissions` | reserving | aggregate / policy-month |
| `CASHFLOWS_DEATH_BENEFITS_RESERVING` | `death_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_NET_CF_RESERVING` | `discounted_net_cf` | reserving | aggregate / policy-month |
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_INITIAL_EXPENSE_RESERVING` | `initial_expense` | reserving | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_CASHFLOWS_RESERVING` | `interest_on_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_MATURITY_BENEFITS_RESERVING` | `maturity_benefits` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_CASHFLOWS_RESERVING` | `net_cashflows` | reserving | aggregate / policy-month |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_pp` | reserving | aggregate / policy-month |
| `CASHFLOWS_PREMIUMS_RESERVING` | `premiums` | reserving | aggregate / policy-month |
| `CASHFLOWS_RENEWAL_EXPENSES_RESERVING` | `renewal_expenses` | reserving | aggregate / policy-month |
| `CASHFLOWS_SURRENDER_BENEFITS_RESERVING` | `surrender_benefits` | reserving | aggregate / policy-month |
| `DECREMENTS_DEATHS_BE` | `deaths` | be | aggregate / policy-month |
| `DECREMENTS_DEPLETION_LAPSES_BE` | `depletion_lapses` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_BEGIN_BE` | `lives_begin` | be | aggregate / policy-month |
| `DECREMENTS_LIVES_SO_END_BE` | `lives_end` | be | aggregate / policy-month |
| `DECREMENTS_MATURITIES_BE` | `maturities` | be | aggregate / policy-month |
| `DECREMENTS_SURRENDERS_BE` | `surrenders` | be | aggregate / policy-month |
| `CASHFLOWS_BE_CLAIM_EXPENSES_BE` | `claim_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_COMMISSIONS_BE` | `commissions` | be | aggregate / policy-month |
| `CASHFLOWS_BE_DEATH_BENEFITS_BE` | `death_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INITIAL_EXPENSE_BE` | `initial_expense` | be | aggregate / policy-month |
| `CASHFLOWS_BE_INTEREST_ON_CASHFLOWS_BE` | `interest_on_cashflows` | be | aggregate / policy-month |
| `CASHFLOWS_BE_MATURITY_BENEFITS_BE` | `maturity_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_BE_NET_CF_BE` | `be_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_BE_PREMIUMS_BE` | `premiums` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RENEWAL_EXPENSES_BE` | `renewal_expenses` | be | aggregate / policy-month |
| `CASHFLOWS_BE_RESERVES_BE` | `be_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_BE_SURRENDER_BENEFITS_BE` | `surrender_benefits` | be | aggregate / policy-month |
| `CASHFLOWS_COST_OF_CAPITAL_BE` | `cost_of_capital` | be | aggregate / policy-month |
| `CASHFLOWS_DISCOUNTED_NET_CF_BE` | `discounted_net_cf` | be | aggregate / policy-month |
| `CASHFLOWS_GROSS_RESERVE_PP_BE` | `gross_reserve_pp` | be | aggregate / policy-month |
| `CASHFLOWS_GROSS_SAR_BE` | `gross_sar` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_RESERVES_BE` | `increase_in_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INCREASE_IN_SOLVENCY_CAPITAL_BE` | `increase_in_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_RESERVES_BE` | `interest_on_reserves` | be | aggregate / policy-month |
| `CASHFLOWS_INTEREST_ON_SOLVENCY_CAPITAL_BE` | `interest_on_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_AFTER_SM_BE` | `net_profit_after_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_PROFIT_BEFORE_SM_BE` | `net_profit_before_sm` | be | aggregate / policy-month |
| `CASHFLOWS_NET_SAR_BE` | `net_sar` | be | aggregate / policy-month |
| `CASHFLOWS_PART1_SM_BE` | `part1_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PART2_SM_BE` | `part2_sm` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_BEFORE_TAX_BE` | `profit_before_tax` | be | aggregate / policy-month |
| `CASHFLOWS_PROFIT_TRANSFER_BE` | `profit_transfer` | be | aggregate / policy-month |
| `CASHFLOWS_REQUIRED_SOLVENCY_CAPITAL_BE` | `required_solvency_capital` | be | aggregate / policy-month |
| `CASHFLOWS_TAX_BE` | `tax` | be | aggregate / policy-month |
| `MCEV_BEL_BE` | `bel` | be | aggregate / policy-month |
| `MCEV_BEL_PP_BE` | `bel_pp` | be | aggregate / policy-month |
| `MCEV_COC_BE` | `coc` | be | aggregate / policy-month |
| `MCEV_FCC_BE` | `fcc` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_CASHFLOWS_BE` | `mcev_interest_on_cashflows` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_RESERVE_BE` | `mcev_interest_on_reserve` | be | aggregate / policy-month |
| `MCEV_INTEREST_ON_SM_BE` | `interest_on_sm` | be | aggregate / policy-month |
| `MCEV_NET_CF_BE` | `mcev_net_cf` | be | aggregate / policy-month |
| `MCEV_NET_PROFIT_BE` | `mcev_net_profit` | be | aggregate / policy-month |
| `MCEV_PROFIT_BEFORE_TAX_BE` | `mcev_profit_before_tax` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_BE` | `mcev_profit_transfer` | be | aggregate / policy-month |
| `MCEV_PROFIT_TRANSFER_INTEREST_ON_SM_BE` | `profit_transfer_interest_on_sm` | be | aggregate / policy-month |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | aggregate / policy-month |
| `MCEV_PVFP_BE` | `pvfp` | be | aggregate / policy-month |
| `MCEV_TAX_BE` | `mcev_tax` | be | aggregate / policy-month |
| `MCEV_TAX_INTEREST_ON_SM_BE` | `tax_interest_on_sm` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_BEGIN_IN_FORCE_BE` | `account_begin_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_BEGIN_IN_FORCE_RESERVING` | `account_begin_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_BEGIN_PP` | `account_begin` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_CHARGE_IN_FORCE_BE` | `account_charge_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_CHARGE_IN_FORCE_RESERVING` | `account_charge_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_CHARGE_PP` | `account_charge` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_CREDIT_IN_FORCE_BE` | `account_credit_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_CREDIT_IN_FORCE_RESERVING` | `account_credit_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_CREDIT_PP` | `account_credit` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_DEPOSIT_IN_FORCE_BE` | `account_deposit_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_DEPOSIT_IN_FORCE_RESERVING` | `account_deposit_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_DEPOSIT_PP` | `account_deposit` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_END_IN_FORCE_BE` | `account_end_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_END_IN_FORCE_RESERVING` | `account_end_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_END_PP` | `account_end` | - | aggregate / policy-month |
| `LEDGER_ACCOUNT_EXITS_IN_FORCE_BE` | `account_exits_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_EXITS_IN_FORCE_RESERVING` | `account_exits_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_WITHDRAWAL_IN_FORCE_BE` | `account_withdrawal_in_force` | be | aggregate / policy-month |
| `LEDGER_ACCOUNT_WITHDRAWAL_IN_FORCE_RESERVING` | `account_withdrawal_in_force` | reserving | aggregate / policy-month |
| `LEDGER_ACCOUNT_WITHDRAWAL_PP` | `account_withdrawal` | - | aggregate / policy-month |
| `LEDGER_FLOOR_CREDIT_IN_FORCE_BE` | `floor_credit_in_force` | be | aggregate / policy-month |
| `LEDGER_FLOOR_CREDIT_IN_FORCE_RESERVING` | `floor_credit_in_force` | reserving | aggregate / policy-month |
| `LEDGER_OPENING_ACCOUNT` | `account_begin` | - | seriatim step 0 |
| `MCEV_PVFP_BE` | `pvfp` | be | seriatim step 0 |
| `MCEV_PV_PREMIUM_BE` | `pv_premium` | be | seriatim step 0 |
| `MCEV_BEL_BE` | `bel` | be | seriatim step 0 |
| `MCEV_FCC_BE` | `fcc` | be | seriatim step 0 |
| `CASHFLOWS_OPENING_RESERVE_PP_RESERVING` | `ceding_reserve_pp` | reserving | seriatim step 0 |
| `CASHFLOWS_OPENING_RESERVE_PP_BE` | `ceding_reserve_pp` | be | seriatim step 0 |
| `ANNUALISED_PREMIUM` | `annualised_premium` | - | seriatim step 1 |

Book ratio columns (held numerator / eligible lives; sign shown):

| Output | Numerator | Denominator | Basis | Sign |
|---|---|---|---|---|
| `CASHFLOWS_GROSS_RESERVE_PP_RESERVING` | `gross_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_NET_RESERVE_PP_RESERVING` | `net_reserve_amount` | `eligible_reserve_lives` | reserving | 1 |
| `CASHFLOWS_GROSS_RESERVE_PP_BE` | `gross_reserve_amount` | `eligible_reserve_lives` | be | 1 |
| `MCEV_BEL_PP_BE` | `bel` | `eligible_reserve_lives` | be | -1 |
| `LEDGER_ACCOUNT_BEGIN_PP` | `account_begin_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_DEPOSIT_PP` | `account_deposit_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_CREDIT_PP` | `account_credit_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_CHARGE_PP` | `account_charge_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_WITHDRAWAL_PP` | `account_withdrawal_in_force` | `lives_begin` | be | 1 |
| `LEDGER_ACCOUNT_END_PP` | `account_end_in_force` | `lives_end` | be | 1 |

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
