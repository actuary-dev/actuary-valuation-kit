# Independent reference cases

Use this page to see which options of a product have been checked by a second calculation,
and which have not.

## What a case is

An independent case values the same policies twice: once with AVK, and once with a short
calculator that shares no code with it. The calculator is plain Python, written from the
[product pages](products/savings.md), and reads the same input tables. The two must agree policy
by policy, on the reserving and the best-estimate basis, within the tolerances used for
saved results. For the immediate annuity the comparison is the reserve at the valuation date. For
the other products it is every monthly decrement, cash flow and account figure as well.

For a shock, the calculator knows nothing about shocks. The test changes the rate in the input
table, the calculator reads the changed table, and AVK applies the shock while it projects.

## What a case does not prove

- That a product or a basis suits your company. All policies and rates here are invented.
- That a method meets a regulation or a company's own rules. Nobody has signed these cases.
- Anything marked **open**. Do not rely on an open figure before it has a case.
- Products that are not on this page. See the [Term validation scope](term-validation-scope.md) for
  Term. Credit life and the riders have regression tests but no complete list yet.

## Points to know

- The order of a shock is: add, multiply, then keep a death or surrender rate between 0 and 1.
  The prudence margin comes last.
- A multiplying expense shock moves every expense, including claim expense and expenses that are a
  share of premium. An added amount moves the fixed amounts only. Commission does not move.
- An inflation shock that ends leaves prices at the level they reached.
- A mortality shock does not move the cost of insurance charged by a universal life contract.

## The cases

The evidence is one of three kinds:

- **independent calculator**: the second calculation agrees;
- **same as a proven value**: another spelling or a label gives the same figures as a proven one;
- **open**: not proven, with the question to answer.

<!-- cases: start -->

### NONPAR_SAVINGS

68 of 77 proven, 9 open.

| Option | Value or state | What it means | Evidence |
| --- | --- | --- | --- |
| Gender | F | Female. | independent calculator |
| Gender | Female | Female, written in full. | same as a proven value |
| Gender | M | Male. | independent calculator |
| Gender | Male | Male, written in full. | same as a proven value |
| Policy Status | 1 | A label. It does not enter the projection. | same as a proven value |
| Premium Frequency | 1 | One premium a year. | independent calculator |
| Premium Frequency | 12 | Premiums 12 times a year. | independent calculator |
| Premium Frequency | 2 | Premiums 2 times a year. | independent calculator |
| Premium Frequency | 3 | Premiums 3 times a year. | independent calculator |
| Premium Frequency | 4 | Premiums 4 times a year. | independent calculator |
| Premium Frequency | 6 | Premiums 6 times a year. | independent calculator |
| Product Code | NONPAR_SAVINGS | A label. It does not enter the projection. | same as a proven value |
| case setting | additive | An amount added to the rate. | independent calculator |
| case setting | end | Last projection month of a shock. | independent calculator |
| case setting | mass_lapse | This share of the survivors leaves in the first month. | independent calculator |
| case setting | maximum_decrease | The largest fall of a surrender rate. | independent calculator |
| case setting | multiplicative | A factor on the rate. | independent calculator |
| case setting | overrides | Another input table for one case. Not proven yet. Which tables do users replace? | open |
| case setting | start | First projection month of a shock. | independent calculator |
| case setting | windows | Several periods for one shock. | independent calculator |
| parameter | Inflation | Yearly growth of expenses. | independent calculator |
| parameter | Tax Rate | Tax on profits. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | death_benefit_premium_multiple | Death pays at least this multiple of the premiums paid. | independent calculator |
| parameter | lapses_after_payment_term | Switch: surrenders continue after the last premium. Both settings are proven. | independent calculator |
| parameter | profit_transfer_rate | Share of profit passed to shareholders. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | prudent_margin_expense | Margin on expenses, reserving basis only. | independent calculator |
| parameter | prudent_margin_lapse | Margin on surrender rates, reserving basis only. | independent calculator |
| parameter | prudent_margin_mortality | Margin on death rates, reserving basis only. | independent calculator |
| parameter | renewal_premium_expense_after_payment_term | Switch: the premium share of renewal expense continues after the last premium. Both settings are proven. | independent calculator |
| parameter | reserve_capital_factor | Capital per unit of reserve. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | reserve_reinsurance_credit_floor | Lowest share of reserve left after reinsurance. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | sum_at_risk_capital_factor | Capital per unit of sum at risk. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | sum_at_risk_reinsurance_credit_floor | Lowest share of sum at risk left after reinsurance. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | target_capital_ratio | Capital held against the required amount. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| policy column | Age at Policy Start | Read from each policy of the test book. | independent calculator |
| policy column | Currency | A label. It does not enter the projection. | same as a proven value |
| policy column | Death Sum Assured | Read from each policy of the test book. | independent calculator |
| policy column | Distribution Channel | Read from each policy of the test book. | independent calculator |
| policy column | Gender | Read from each policy of the test book. | independent calculator |
| policy column | Maturity Sum Assured | Read from each policy of the test book. | independent calculator |
| policy column | Policy Number | Read from each policy of the test book. | independent calculator |
| policy column | Policy Start Date | Read from each policy of the test book. | independent calculator |
| policy column | Policy Status | A label. It does not enter the projection. | same as a proven value |
| policy column | Policy Term (Years) | Read from each policy of the test book. | independent calculator |
| policy column | Premium Amount | Read from each policy of the test book. | independent calculator |
| policy column | Premium Frequency | Read from each policy of the test book. | independent calculator |
| policy column | Premium Payment Term | Read from each policy of the test book. | independent calculator |
| policy column | Premiums Paid to Date | Read from each policy of the test book. | independent calculator |
| policy column | Product Code | A label. It does not enter the projection. | same as a proven value |
| run mode | Cases, be | The figures are reported on this basis. | independent calculator |
| run mode | Cases, reserving | The figures are reported on this basis. | independent calculator |
| run mode | Valuation, be | The figures are reported on this basis. | independent calculator |
| run mode | Valuation, reserving | The figures are reported on this basis. | independent calculator |
| shock | expense, be | Up and down by a fifth, and an added fixed amount. | independent calculator |
| shock | expense, reserving | Up and down by a fifth, and an added fixed amount. | independent calculator |
| shock | inflation, be | Up and down by a fifth. | independent calculator |
| shock | inflation, reserving | Up and down by a fifth. | independent calculator |
| shock | interest, be | Up and down by a fifth, and an added amount. | independent calculator |
| shock | interest, reserving | Up and down by a fifth, and an added amount. | independent calculator |
| shock | lapse, be | Up and down by a fifth. | independent calculator |
| shock | lapse, reserving | Up and down by a fifth. | independent calculator |
| shock | mortality, be | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| shock | mortality, reserving | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| state | death benefit set by the premium multiple | The premiums paid times the multiple exceed the sum assured. | independent calculator |
| state | entry age 0 | A life insured from birth. | independent calculator |
| state | entry age 95, cover beyond age 109 | The oldest life in the test book. | independent calculator |
| state | initial expense between two bands | The rate is read on a straight line between bands. | independent calculator |
| state | issue after the valuation date | No cash flow before the issue month. | independent calculator |
| state | last month of cover | One month left to maturity. | independent calculator |
| state | last premium month | The valuation month is the last month of the premium term. | independent calculator |
| state | mass lapse in the month of maturity | The model lets the share leave before maturity is paid. The product page does not say. Should a policy that matures in the first month be able to leave? | open |
| state | maturity in the valuation month | Nothing remains to be paid. | independent calculator |
| state | month of issue | The valuation month is the first policy month. | independent calculator |
| state | premiums finished | Cover continues without premiums. | independent calculator |
| state | shock in months 13 to 24 only | Deaths, surrenders, expenses, inflation and interest change in those months. Prices reached stay. | independent calculator |
| state | single premium | A premium term of one year. | independent calculator |
| state | very large sum assured | A sum assured of 5 million. | independent calculator |

### DEFERRED_ANNUITY

77 of 79 proven, 2 open.

| Option | Value or state | What it means | Evidence |
| --- | --- | --- | --- |
| Gender | F | Female. | independent calculator |
| Gender | Female | Female, written in full. | same as a proven value |
| Gender | M | Male. | independent calculator |
| Gender | Male | Male, written in full. | same as a proven value |
| Payment Timing | Advance | Paid at the start of each month. | independent calculator |
| Payment Timing | Arrears | Paid at the end of each month. | independent calculator |
| Policy Status | Deferred | Before vesting. | independent calculator |
| Policy Status | Guarantee Only | The life has died and certain payments remain. | independent calculator |
| Policy Status | In Payment | The life receives the income. | independent calculator |
| Premium Frequency | 1 | One premium a year. | independent calculator |
| Premium Frequency | 12 | Premiums 12 times a year. | independent calculator |
| Premium Frequency | 2 | Premiums 2 times a year. | independent calculator |
| Premium Frequency | 3 | Premiums 3 times a year. | independent calculator |
| Premium Frequency | 4 | Premiums 4 times a year. | independent calculator |
| Premium Frequency | 6 | Premiums 6 times a year. | independent calculator |
| Product Code | DEFERRED_ANNUITY | A label. It does not enter the projection. | same as a proven value |
| case setting | additive | An amount added to the rate. | independent calculator |
| case setting | end | Last projection month of a shock. | independent calculator |
| case setting | mass_lapse | This share of the survivors leaves in the first month. The run accepts it and it changes nothing. Should it be refused, as an unsupported shock is? | open |
| case setting | maximum_decrease | The largest fall of a surrender rate. | independent calculator |
| case setting | multiplicative | A factor on the rate. | independent calculator |
| case setting | overrides | Another input table for one case. Not proven yet. Which tables do users replace? | open |
| case setting | start | First projection month of a shock. | independent calculator |
| case setting | windows | Several periods for one shock. | independent calculator |
| parameter | Inflation | Yearly growth of expenses. | independent calculator |
| parameter | annual_management_charge | Yearly charge on the account. | independent calculator |
| parameter | annuity_terminal_age | Age at which every annuitant is taken to have died. | independent calculator |
| parameter | deferral_expense | Yearly expense before vesting. | independent calculator |
| parameter | expense_per_payment | Expense of each annuity payment. | independent calculator |
| parameter | initial_expense | Expense in the month of issue. | independent calculator |
| parameter | monthly_policy_fee | Fixed monthly charge. | independent calculator |
| parameter | prudent_margin_expense | Margin on expenses, reserving basis only. | independent calculator |
| parameter | prudent_margin_lapse | Margin on surrender rates, reserving basis only. | independent calculator |
| parameter | prudent_margin_mortality | Margin on death rates, reserving basis only. | independent calculator |
| policy column | Account Value | Read from each policy of the test book. | independent calculator |
| policy column | Age at Policy Start | Read from each policy of the test book. | independent calculator |
| policy column | Currency | A label. It does not enter the projection. | same as a proven value |
| policy column | Deferral Period (Years) | Read from each policy of the test book. | independent calculator |
| policy column | Distribution Channel | Read from each policy of the test book. | independent calculator |
| policy column | Gender | Read from each policy of the test book. | independent calculator |
| policy column | Guarantee Period (Months) | Read from each policy of the test book. | independent calculator |
| policy column | Guaranteed Crediting Rate | Read from each policy of the test book. | independent calculator |
| policy column | Monthly Income | Read from each policy of the test book. | independent calculator |
| policy column | Payment Timing | Read from each policy of the test book. | independent calculator |
| policy column | Policy Number | Read from each policy of the test book. | independent calculator |
| policy column | Policy Start Date | Read from each policy of the test book. | independent calculator |
| policy column | Policy Status | Read from each policy of the test book. | independent calculator |
| policy column | Premium Amount | Read from each policy of the test book. | independent calculator |
| policy column | Premium Frequency | Read from each policy of the test book. | independent calculator |
| policy column | Premium Payment Term | Read from each policy of the test book. | independent calculator |
| policy column | Premiums Paid to Date | Read from each policy of the test book. | independent calculator |
| policy column | Product Code | A label. It does not enter the projection. | same as a proven value |
| run mode | Cases, be | The figures are reported on this basis. | independent calculator |
| run mode | Cases, reserving | The figures are reported on this basis. | independent calculator |
| run mode | Valuation, be | The figures are reported on this basis. | independent calculator |
| run mode | Valuation, reserving | The figures are reported on this basis. | independent calculator |
| shock | expense, be | Up and down by a fifth, and an added fixed amount. | independent calculator |
| shock | expense, reserving | Up and down by a fifth, and an added fixed amount. | independent calculator |
| shock | inflation, be | Up and down by a fifth. | independent calculator |
| shock | inflation, reserving | Up and down by a fifth. | independent calculator |
| shock | interest, be | Up and down by a fifth, and an added amount. | independent calculator |
| shock | interest, reserving | Up and down by a fifth, and an added amount. | independent calculator |
| shock | lapse, be | Up and down by a fifth. | independent calculator |
| shock | lapse, reserving | Up and down by a fifth. | independent calculator |
| shock | mortality, be | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| shock | mortality, reserving | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| state | crediting floor of zero and of 6% | Below and above the earned rate. | independent calculator |
| state | death before the valuation date, guarantee running | Only the certain payments remain. | independent calculator |
| state | guarantee ended | Every payment depends on survival. | independent calculator |
| state | inside the guarantee | Payments are certain, whether or not the life survives. | independent calculator |
| state | issue after the valuation date | No cash flow before the issue month. | independent calculator |
| state | last guaranteed payment | One certain payment left. | independent calculator |
| state | month after vesting | Already in payment, in arrears and in advance. | independent calculator |
| state | month before vesting | One month of deferral left. | independent calculator |
| state | month of issue | The valuation month is the first policy month. | independent calculator |
| state | no guarantee | Payments stop at death. | independent calculator |
| state | one month before the terminal age | The last possible payment. | independent calculator |
| state | shock in months 13 to 24 only | Deaths, surrenders, expenses, inflation and interest change in those months. Prices reached stay. | independent calculator |
| state | vesting in the valuation month | Income starts in the next month. | independent calculator |

### IMMEDIATE_ANNUITY

54 of 58 proven, 4 open.

| Option | Value or state | What it means | Evidence |
| --- | --- | --- | --- |
| Annuitant Status | Alive | The life receives the income. | independent calculator |
| Annuitant Status | Deceased | The life has died and certain payments remain. | independent calculator |
| Gender | F | Female. | independent calculator |
| Gender | Female | Female, written in full. | independent calculator |
| Gender | M | Male. | independent calculator |
| Gender | Male | Male, written in full. | independent calculator |
| Payment Timing | Advance | Paid at the start of each month. | independent calculator |
| Payment Timing | Arrears | Paid at the end of each month. | independent calculator |
| Policy Status | 1 | A label. It does not enter the projection. | same as a proven value |
| Product Code | IMMEDIATE_ANNUITY | A label. It does not enter the projection. | same as a proven value |
| case setting | additive | An amount added to the rate. | independent calculator |
| case setting | end | Last projection month of a shock. | independent calculator |
| case setting | mass_lapse | This share of the survivors leaves in the first month. The run accepts it and it changes nothing. Should it be refused, as an unsupported shock is? | open |
| case setting | maximum_decrease | The largest fall of a surrender rate. This product has no surrenders and refuses a surrender shock. Nothing to prove unless surrenders are added. Will they be? | open |
| case setting | multiplicative | A factor on the rate. | independent calculator |
| case setting | overrides | Another input table for one case. Not proven yet. Which tables do users replace? | open |
| case setting | start | First projection month of a shock. | independent calculator |
| case setting | windows | Several periods for one shock. | independent calculator |
| parameter | Inflation | Yearly growth of expenses. | independent calculator |
| parameter | annuity_terminal_age | Age at which every annuitant is taken to have died. | independent calculator |
| parameter | expense_per_payment | Expense of each annuity payment. | independent calculator |
| parameter | prudent_margin_expense | Margin on expenses, reserving basis only. | independent calculator |
| parameter | prudent_margin_mortality | Margin on death rates, reserving basis only. | independent calculator |
| policy column | Age at Policy Start | Read from each policy of the test book. | independent calculator |
| policy column | Annuitant Status | Read from each policy of the test book. | independent calculator |
| policy column | Currency | A label. It does not enter the projection. | same as a proven value |
| policy column | Gender | Read from each policy of the test book. | independent calculator |
| policy column | Guarantee Period (Months) | Read from each policy of the test book. | independent calculator |
| policy column | Monthly Income | Read from each policy of the test book. | independent calculator |
| policy column | Payment Timing | Read from each policy of the test book. | independent calculator |
| policy column | Policy Number | Read from each policy of the test book. | independent calculator |
| policy column | Policy Start Date | Read from each policy of the test book. | independent calculator |
| policy column | Policy Status | A label. It does not enter the projection. | same as a proven value |
| policy column | Product Code | A label. It does not enter the projection. | same as a proven value |
| run mode | Cases, be | The figures are reported on this basis. | independent calculator |
| run mode | Cases, reserving | The figures are reported on this basis. | independent calculator |
| run mode | Valuation, be | The figures are reported on this basis. | independent calculator |
| run mode | Valuation, reserving | The figures are reported on this basis. | independent calculator |
| shock | expense, be | Up and down by a fifth, and an added fixed amount. | independent calculator |
| shock | expense, reserving | Up and down by a fifth, and an added fixed amount. | independent calculator |
| shock | inflation, be | Up and down by a fifth. | independent calculator |
| shock | inflation, reserving | Up and down by a fifth. | independent calculator |
| shock | interest, be | Up and down by a fifth, and an added amount. | independent calculator |
| shock | interest, reserving | Up and down by a fifth, and an added amount. | independent calculator |
| shock | mortality, be | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| shock | mortality, reserving | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| state | death before the valuation date, guarantee running | Only the certain payments remain. | independent calculator |
| state | death or interest shock in months 13 to 24 only | The rate returns to the table afterwards. | independent calculator |
| state | entry age 0 | An annuitant from birth to the terminal age. | independent calculator |
| state | expense or inflation shock in some months only | The calculator gives one present value, not monthly figures. Not proven yet. It needs a calculator that lists the expense of each month. | open |
| state | guarantee beyond the terminal age | Certain payments continue after the last age. | independent calculator |
| state | guarantee ended | The guarantee ended a month ago. | independent calculator |
| state | inside the guarantee | Payments are certain. | independent calculator |
| state | last guaranteed payment made | Every later payment depends on survival. | independent calculator |
| state | last month before the terminal age | The last possible payment. | independent calculator |
| state | no guarantee | Payments stop at death. | independent calculator |
| state | one payment before the guarantee ends | The last certain payment. | independent calculator |
| state | one year before the terminal age | The oldest life the basis covers. | independent calculator |

### UNIVERSAL_LIFE

83 of 92 proven, 9 open.

| Option | Value or state | What it means | Evidence |
| --- | --- | --- | --- |
| Death Benefit Option | Increasing | Death pays the face amount and the account. | independent calculator |
| Death Benefit Option | Level | Death pays the face amount, or the account if higher. | independent calculator |
| Gender | F | Female. | independent calculator |
| Gender | Female | Female, written in full. | same as a proven value |
| Gender | M | Male. | independent calculator |
| Gender | Male | Male, written in full. | same as a proven value |
| Policy Status | 1 | A label. It does not enter the projection. | same as a proven value |
| Premium Frequency | 1 | One premium a year. | independent calculator |
| Premium Frequency | 12 | Premiums 12 times a year. | independent calculator |
| Premium Frequency | 2 | Premiums 2 times a year. | independent calculator |
| Premium Frequency | 3 | Premiums 3 times a year. | independent calculator |
| Premium Frequency | 4 | Premiums 4 times a year. | independent calculator |
| Premium Frequency | 6 | Premiums 6 times a year. | independent calculator |
| Product Code | UNIVERSAL_LIFE | A label. It does not enter the projection. | same as a proven value |
| case setting | additive | An amount added to the rate. | independent calculator |
| case setting | end | Last projection month of a shock. | independent calculator |
| case setting | mass_lapse | This share of the survivors leaves in the first month. | independent calculator |
| case setting | maximum_decrease | The largest fall of a surrender rate. | independent calculator |
| case setting | multiplicative | A factor on the rate. | independent calculator |
| case setting | overrides | Another input table for one case. Not proven yet. Which tables do users replace? | open |
| case setting | start | First projection month of a shock. | independent calculator |
| case setting | windows | Several periods for one shock. | independent calculator |
| parameter | Inflation | Yearly growth of expenses. | independent calculator |
| parameter | Tax Rate | Tax on profits. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | crediting_floor_applies | Switch: the minimum credited rate applies. Both settings are proven. | independent calculator |
| parameter | crediting_spread | Deduction from the earned rate before crediting. | independent calculator |
| parameter | grace_period_months | Months an empty account is kept before the policy lapses. Proven at 1, 2 and 6. | independent calculator |
| parameter | lapses_after_payment_term | Switch: surrenders continue after the last premium. Both settings are proven. | independent calculator |
| parameter | monthly_policy_fee | Fixed monthly charge. | independent calculator |
| parameter | premium_load | Share taken from each premium. | independent calculator |
| parameter | profit_transfer_rate | Share of profit passed to shareholders. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | prudent_margin_expense | Margin on expenses, reserving basis only. | independent calculator |
| parameter | prudent_margin_lapse | Margin on surrender rates, reserving basis only. | independent calculator |
| parameter | prudent_margin_mortality | Margin on death rates, reserving basis only. | independent calculator |
| parameter | renewal_premium_expense_after_payment_term | No effect here: the expense is a share of the premiums collected. | independent calculator |
| parameter | reserve_capital_factor | Capital per unit of reserve. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | reserve_reinsurance_credit_floor | Lowest share of reserve left after reinsurance. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | sum_at_risk_capital_factor | Capital per unit of sum at risk. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | sum_at_risk_reinsurance_credit_floor | Lowest share of sum at risk left after reinsurance. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| parameter | target_capital_ratio | Capital held against the required amount. The calculator stops at the reserve and the best estimate. Which capital and shareholder value method should an independent case follow? | open |
| policy column | Account Value | Read from each policy of the test book. | independent calculator |
| policy column | Age at Policy Start | Read from each policy of the test book. | independent calculator |
| policy column | Currency | A label. It does not enter the projection. | same as a proven value |
| policy column | Death Benefit Option | Read from each policy of the test book. | independent calculator |
| policy column | Distribution Channel | Read from each policy of the test book. | independent calculator |
| policy column | Face Amount | Read from each policy of the test book. | independent calculator |
| policy column | Gender | Read from each policy of the test book. | independent calculator |
| policy column | Grace Months Elapsed | Read from each policy of the test book. | independent calculator |
| policy column | Minimum Credited Rate | Read from each policy of the test book. | independent calculator |
| policy column | Planned Premium | Read from each policy of the test book. | independent calculator |
| policy column | Policy Number | Read from each policy of the test book. | independent calculator |
| policy column | Policy Start Date | Read from each policy of the test book. | independent calculator |
| policy column | Policy Status | A label. It does not enter the projection. | same as a proven value |
| policy column | Policy Term (Years) | Read from each policy of the test book. | independent calculator |
| policy column | Premium Frequency | Read from each policy of the test book. | independent calculator |
| policy column | Premium Pattern | Read from each policy of the test book. | independent calculator |
| policy column | Premium Payment Term | Read from each policy of the test book. | independent calculator |
| policy column | Product Code | A label. It does not enter the projection. | same as a proven value |
| run mode | Cases, be | The figures are reported on this basis. | independent calculator |
| run mode | Cases, reserving | The figures are reported on this basis. | independent calculator |
| run mode | Valuation, be | The figures are reported on this basis. | independent calculator |
| run mode | Valuation, reserving | The figures are reported on this basis. | independent calculator |
| shock | expense, be | Up and down by a fifth, and an added fixed amount. | independent calculator |
| shock | expense, reserving | Up and down by a fifth, and an added fixed amount. | independent calculator |
| shock | inflation, be | Up and down by a fifth. | independent calculator |
| shock | inflation, reserving | Up and down by a fifth. | independent calculator |
| shock | interest, be | Up and down by a fifth, and an added amount. | independent calculator |
| shock | interest, reserving | Up and down by a fifth, and an added amount. | independent calculator |
| shock | lapse, be | Up and down by a fifth. | independent calculator |
| shock | lapse, reserving | Up and down by a fifth. | independent calculator |
| shock | mortality, be | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| shock | mortality, reserving | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| state | account above the face amount | No amount at risk under level cover. | independent calculator |
| state | account runs out during the projection | Charges are cut short, then the grace period starts. | independent calculator |
| state | cost of insurance under a mortality shock | The charge is set by the contract, so the shock does not move it. | independent calculator |
| state | entry age 0 | A life insured from birth. | independent calculator |
| state | entry age 90 | The oldest life in the test book. | independent calculator |
| state | initial expense between two bands | The rate is read on a straight line between bands. | independent calculator |
| state | issue after the valuation date | No cash flow before the issue month. | independent calculator |
| state | last month of cover | One month left to maturity. | independent calculator |
| state | last month of grace | The policy lapses in the next month. | independent calculator |
| state | mass lapse in the month of maturity | The model lets the share leave before maturity is paid. The product page does not say. Should a policy that matures in the first month be able to leave? | open |
| state | minimum credited rate binding | The floor is above the declared rate. | independent calculator |
| state | minimum credited rate of zero | The floor never binds. | independent calculator |
| state | minimum credited rate switched off | Every state again, without the floor. | independent calculator |
| state | month of issue | The valuation month is the first policy month. | independent calculator |
| state | premium holidays | Each premium pattern of the invented basis, 0 to 3. | independent calculator |
| state | premiums finished | The account continues without premiums. | independent calculator |
| state | random interest paths | Three generated paths, month by month. | independent calculator |
| state | shock in months 13 to 24 only | Deaths, surrenders, expenses, inflation and interest change in those months. Prices reached stay. | independent calculator |
| state | surrender charge ended | The value paid is the whole account. | independent calculator |
| state | surrender charge running | The value paid is below the account. | independent calculator |

<!-- cases: end -->

## Run the checks

```sh
uv run pytest tests/reference_cases tests/savings tests/immediate_annuity tests/universal_life
```

## Add a case

1. Add the policy or shock to `test_reference_cases.py` in the product's test folder. If the
   calculator does not know the option, extend the calculator from the product page, not from the model.
2. If the two disagree, find out which one follows the product page. Do not change one to fit
   the other.
3. Add an entry to `tests/reference_cases/coverage.json` and run
   `python tests/reference_cases/render.py`.

A new accepted value, policy column, parameter, shock or run mode fails
`tests/reference_cases/test_coverage.py` until it has an entry.
