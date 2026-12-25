# Family income plan: the figures by hand

## Inputs

- The sum assured (`cover`): 1000000, policies, Policy Number HAND
- The yearly premium (`premium`): 2400, policies, Policy Number HAND
- Yearly death rate in the last policy year (`death_44`): 0.0008074115416, mortality, age 44, field male
- Yearly death rate in the first projected month (`death_42`): 0.0007116605969, mortality, age 42, field male
- Reserving interest in projection year 3 (`interest`): 0.032, interest_rates, year 3, field vroi
- Fixed expense a year (`fixed`): 24, expenses_term, section renewal, index 0, field fixed_expenses
- Expense as a share of premium (`share`): 0.015, expenses_term, section renewal, index 0, field of_prem
- Claim expense, percent of the claim (`claiming`): 0.0075, expenses_term, section renewal, index 0, field claim_expenses
- Margin on deaths (`prudence`): 0.12, product_parameters, parameter prudent_margin_mortality
- Margin on expenses (`margin`): 0.1, product_parameters, parameter prudent_margin_expense
- Inflation (`inflation`): 0.025, product_parameters, parameter Inflation

## Steps

1. One monthly payment: 1% of the sum assured
   `income = cover * 0.01` = **10000**
2. The income paid in month 1 to the families of that month's deaths
   `paid_first = income * (1 - (1 - death_42) ** (1 / 12))` = **0.5932440253**
3. A month's growth at the reserving interest
   `one_month = (1 + interest) ** (1 / 12)` = **1.002628337**
4. A death with two payments left: one now, one a month later
   `value_two = income + income / one_month` = **19973.78553**
5. The monthly death rate with its margin
   `monthly = 1 - (1 - death_44 * (1 + prudence)) ** (1 / 12)` = **7.53896625e-05**
6. One payment for a death in the last month, with the claim expense
   `claims = income * monthly * (1 + claiming / 100)` = **0.7539531673**
7. The last month's expenses, with inflation and margin
   `costs = (fixed + share * premium) / 12 * (1 + inflation) ** (29 / 12) * (1 + margin)` = **5.838196356**
8. The reserve with one month left
   `reserve = claims / one_month + costs` = **6.590173075**

## Figures compared with the product

- CASHFLOWS_FAMILY_INCOME_PAID_BE, policy HAND, step 1: **0.5932440253**
- CASHFLOWS_INCOME_VALUE_PP_RESERVING, policy HAND, step 29: **19973.78553**
- CASHFLOWS_INCOME_VALUE_PP_BE, policy HAND, step 30: **10000**
- CASHFLOWS_GROSS_RESERVE_PP_RESERVING, policy HAND, step 29: **6.590173075**
