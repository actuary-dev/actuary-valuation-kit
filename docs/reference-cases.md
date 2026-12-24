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

Credit life and the three riders have no product page yet. Their calculators follow the input
reference and the written description of each figure in the model, so they prove the arithmetic but
not that the description is what your company needs.

For a shock, the calculator knows nothing about shocks. The test changes the rate in the input
table, the calculator reads the changed table, and AVK applies the shock while it projects.

## What a case does not prove

- That a product or a basis suits your company. All policies and rates here are invented.
- That a method meets a regulation or a company's own rules. Nobody has signed these cases.
- Anything marked **open**. Do not rely on an open figure before it has a case.
- Products and runs that are not on this page. The [validation report](validation-report.md) shows
  every product, run and basis with the checks behind it, and the faults that are open.

## Points to know

- The order of a shock is: add, multiply, then keep a death or surrender rate between 0 and 1.
  The prudence margin comes last.
- A multiplying expense shock moves every expense, including claim expense and expenses that are a
  share of premium. An added amount moves the fixed amounts only. Commission does not move.
- An inflation shock that ends leaves prices at the level they reached.
- A mortality shock does not move the cost of insurance charged by a universal life contract.
- A mass lapse is refused for the annuities and participating contracts, which have no such exit.
- For a rider, a mortality shock moves deaths and not the rate of the rider's own event. A morbidity
  shock moves that event and the reinsurer's rate. Smoking status moves no rider rate.
- After a critical illness or disability claim, the base premium is waived from the next month until
  the premium term ends. Payment stops earlier if the claimant dies.
- The flat death rate of credit life is prescribed for each basis. A mortality shock does not move it.
  The same shock does move the reinsurer's rate, so the ceded premium changes.

## The cases

The evidence is one of four kinds:

- **independent calculator**: the second calculation agrees;
- **same as a proven value**: another spelling or a label gives the same figures as a proven one;
- **refused**: the check stops the run before anything is calculated;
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

78 of 79 proven, 1 open.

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
| case setting | mass_lapse | This share of the survivors leaves in the first month. | refused |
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

56 of 58 proven, 2 open.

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
| case setting | mass_lapse | This share of the survivors leaves in the first month. | refused |
| case setting | maximum_decrease | The largest fall of a surrender rate. | refused |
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

### CREDIT_LIFE

91 of 128 proven, 37 open.

| Option | Value or state | What it means | Evidence |
| --- | --- | --- | --- |
| Gender | F | Female. | independent calculator |
| Gender | Female | Female, written in full. | same as a proven value |
| Gender | M | Male. | independent calculator |
| Gender | Male | Male, written in full. | same as a proven value |
| Interest Accrue | 0 | No interest is added to the insured loan. | independent calculator |
| Interest Accrue | 1 | Interest is added each month. | independent calculator |
| Mode | 1 | One single premium. | independent calculator |
| Mortality Table Loading Flag | 0 | The prescribed flat death rate. | independent calculator |
| Mortality Table Loading Flag | 1 | The death table times the loading for sex and smoking. | independent calculator |
| Policy Status | 1 | A label. It does not enter the projection. | same as a proven value |
| Product Code | CREDIT_LIFE | A label. It does not enter the projection. | same as a proven value |
| Reducing SA | 0 | Cover stays at the loan amount. | independent calculator |
| Reducing SA | 1 | Cover follows the outstanding loan. | independent calculator |
| Smoker | NS | Non-smoker. | independent calculator |
| Smoker | Non-Smoker | Non-smoker, written in full. | same as a proven value |
| Smoker | S | Smoker. | independent calculator |
| Smoker | Smoker | Smoker, written in full. | same as a proven value |
| case setting | additive | An amount added to the rate. | independent calculator |
| case setting | end | Last projection month of a shock. | independent calculator |
| case setting | mass_lapse | This share of the survivors leaves in the first month. | independent calculator |
| case setting | maximum_decrease | The largest fall of a surrender rate. | independent calculator |
| case setting | multiplicative | A factor on the rate. | independent calculator |
| case setting | overrides | Another input table for one case. Not proven yet. Which tables do users replace? | open |
| case setting | start | First projection month of a shock. | independent calculator |
| case setting | windows | Several periods for one shock. | independent calculator |
| parameter | Capital Expense Inflation Addition | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Capital Expense Multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Catastrophe Risk Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Cost of Capital Charge | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Diversification Floor Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 RA Ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 RI RA Ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 stress expense | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 stress inflation | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Addition Renewal Expenses | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Multiplier Initial Commission | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Multiplier Renewal Expenses | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Inflation | Yearly growth of expenses. | independent calculator |
| parameter | Int rate to calculate PV of WOP | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Mass Lapse Stress Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Max term for which UPR to be held (months) | Longest term for which the unearned premium is a floor under the reserve. | independent calculator |
| parameter | Minimum SA Multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Operational Risk Charge - Earned Premium | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Operational risk charge - Technical provisions | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Qx Mortality Proportion | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Reinsurance Retention Limit abs | Cover kept before anything is ceded. | independent calculator |
| parameter | Reinsurance Retention Limit proportion | Share of the cover above the limit that is ceded. | independent calculator |
| parameter | Reserving Method | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Setback in years | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Tax Rate | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Use Male Mortality for Female | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | flat_mortality_be | Prescribed yearly death rate, best estimate. No shock moves it. | independent calculator |
| parameter | flat_mortality_reserving | Prescribed yearly death rate, reserving basis. No shock moves it. | independent calculator |
| parameter | ifrs_initial_expense_multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | lapses_after_payment_term | Switch: surrenders continue after the last premium. Both settings are proven. | independent calculator |
| parameter | profit_transfer_rate | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | prudent_margin_expense | Margin on expenses, reserving basis only. | independent calculator |
| parameter | prudent_margin_lapse | Margin on surrender rates, reserving basis only. | independent calculator |
| parameter | prudent_margin_morbidity | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | prudent_margin_mortality | No effect here: the loading table carries the margin. | independent calculator |
| parameter | renewal_premium_expense_after_payment_term | No effect here: the renewal expense has no premium share. | independent calculator |
| parameter | reserve_capital_factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | reserve_reinsurance_credit_floor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | sum_at_risk_capital_factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | sum_at_risk_reinsurance_credit_floor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | target_capital_ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| policy column | Age at Policy Start | Read from each policy of the test book. | independent calculator |
| policy column | Currency | A label. It does not enter the projection. | same as a proven value |
| policy column | Distribution Channel | Read from each policy of the test book. | independent calculator |
| policy column | EMI amount | Read from each policy of the test book. | independent calculator |
| policy column | Gender | Read from each policy of the test book. | independent calculator |
| policy column | Interest Accrue | Read from each policy of the test book. | independent calculator |
| policy column | Interest Rate | Read from each policy of the test book. | independent calculator |
| policy column | Loan Amount | Read from each policy of the test book. | independent calculator |
| policy column | Mode | Read from each policy of the test book. | independent calculator |
| policy column | Moratorium Period (months) | Read from each policy of the test book. | independent calculator |
| policy column | Mortality Table Loading Flag | Read from each policy of the test book. | independent calculator |
| policy column | Policy ID | Read from each policy of the test book. | independent calculator |
| policy column | Policy Status | A label. It does not enter the projection. | same as a proven value |
| policy column | Policy Term (Years) | Read from each policy of the test book. | independent calculator |
| policy column | Policy start date | Read from each policy of the test book. | independent calculator |
| policy column | Premium | Read from each policy of the test book. | independent calculator |
| policy column | Product Code | A label. It does not enter the projection. | same as a proven value |
| policy column | Reducing SA | Read from each policy of the test book. | independent calculator |
| policy column | Smoker | Read from each policy of the test book. | independent calculator |
| run mode | Cases, be | The figures are reported on this basis. | independent calculator |
| run mode | Cases, reserving | The figures are reported on this basis. | independent calculator |
| run mode | IFRS17 roll-forward, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17 roll-forward, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | StressCapital, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | StressCapital, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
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
| shock | morbidity, be | This product has no illness rate. | refused |
| shock | morbidity, reserving | This product has no illness rate. | refused |
| shock | mortality, be | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| shock | mortality, reserving | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| state | entry age 0 | A life insured from birth. | independent calculator |
| state | entry age 100 | The oldest life in the test book. | independent calculator |
| state | flat death rate under a mortality shock | The prescribed rate and the deaths stay the same, and the ceded premium moves. | independent calculator |
| state | initial expense between two bands | The rate is read on a straight line between bands. | independent calculator |
| state | last month of cover | One month left. | independent calculator |
| state | last month of the payment holiday | Repayment starts in the next month. | independent calculator |
| state | level cover | The whole loan stays insured. | independent calculator |
| state | loan below the retention limit | Nothing is ceded. | independent calculator |
| state | loan far above the retention limit | Most of the cover is ceded. | independent calculator |
| state | loan interest rate of zero | Each instalment repays the loan only. | independent calculator |
| state | loan repaid before the cover ends | The cover falls to nothing and stays there. | independent calculator |
| state | payment holiday for the whole term | Nothing is repaid before the cover ends. | independent calculator |
| state | payment holiday over | Repayment started before the valuation date. | independent calculator |
| state | payment holiday running, interest added | The insured loan grows until repayment starts. | independent calculator |
| state | payment holiday running, no interest | The insured loan stays level until repayment starts. | independent calculator |
| state | premium in the valuation month | The policy starts in the valuation month, so the premium falls at step 0. | independent calculator |
| state | shock in months 13 to 24 only | Deaths, surrenders, expenses, inflation and interest change in those months. Prices reached stay. | independent calculator |
| state | start in the month after the valuation date | The premium falls in the first projection month. | independent calculator |
| state | start several months after the valuation date | No cash flow before the loan starts, although the policy can lapse. | independent calculator |
| state | term of five and a half years | A part year counts in whole months. | independent calculator |
| state | term of one year, reducing and level | The unearned premium is a floor under the reserve. | independent calculator |

### ACCIDENTAL_DEATH_RIDER

84 of 120 proven, 36 open.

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
| Product Code | ACCIDENTAL_DEATH_RIDER | A label. It does not enter the projection. | same as a proven value |
| Product Code | Accidental Death | A label. It does not enter the projection. | same as a proven value |
| Rider Option | 1 | Accidental death. | independent calculator |
| Smoking Status | NS | Non-smoker. No rider rate depends on it. | independent calculator |
| Smoking Status | Non-Smoker | Non-smoker, written in full. No rider rate depends on it. | same as a proven value |
| Smoking Status | S | Smoker. No rider rate depends on it. | independent calculator |
| Smoking Status | Smoker | Smoker, written in full. No rider rate depends on it. | same as a proven value |
| case setting | additive | An amount added to the rate. | independent calculator |
| case setting | end | Last projection month of a shock. | independent calculator |
| case setting | mass_lapse | This share of the survivors leaves in the first month. | independent calculator |
| case setting | maximum_decrease | The largest fall of a surrender rate. | independent calculator |
| case setting | multiplicative | A factor on the rate. | independent calculator |
| case setting | overrides | Another input table for one case. Not proven yet. Which tables do users replace? | open |
| case setting | start | First projection month of a shock. | independent calculator |
| case setting | windows | Several periods for one shock. | independent calculator |
| parameter | Capital Expense Inflation Addition | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Capital Expense Multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Catastrophe Risk Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Cost of Capital Charge | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Diversification Floor Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 RA Ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 RI RA Ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 stress expense | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 stress inflation | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Addition Renewal Expenses | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Multiplier Initial Commission | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Multiplier Renewal Expenses | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Inflation | Yearly growth of expenses. | independent calculator |
| parameter | Int rate to calculate PV of WOP | No effect here: this rider waives no premium. | independent calculator |
| parameter | Mass Lapse Stress Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Max term for which UPR to be held (months) | Longest term for which the unearned premium is a floor under the reserve. | independent calculator |
| parameter | Minimum SA Multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Operational Risk Charge - Earned Premium | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Operational risk charge - Technical provisions | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Qx Mortality Proportion | Share of the table death rate that applies. | independent calculator |
| parameter | Reinsurance Retention Limit abs | Cover kept before anything is ceded. | independent calculator |
| parameter | Reinsurance Retention Limit proportion | Share of the cover above the limit that is ceded. | independent calculator |
| parameter | Reserving Method | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Setback in years | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Tax Rate | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Use Male Mortality for Female | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | flat_mortality_be | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | flat_mortality_reserving | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | ifrs_initial_expense_multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | lapses_after_payment_term | Switch: surrenders continue after the last premium. Both settings are proven. | independent calculator |
| parameter | profit_transfer_rate | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | prudent_margin_expense | Margin on expenses, reserving basis only. | independent calculator |
| parameter | prudent_margin_lapse | Margin on surrender rates, reserving basis only. | independent calculator |
| parameter | prudent_margin_morbidity | Margin on the rate of the rider event, reserving basis only. | independent calculator |
| parameter | prudent_margin_mortality | Margin on death rates, reserving basis only. | independent calculator |
| parameter | renewal_premium_expense_after_payment_term | Switch: the premium share of renewal expense continues after the last premium. Both settings are proven. | independent calculator |
| parameter | reserve_capital_factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | reserve_reinsurance_credit_floor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | sum_at_risk_capital_factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | sum_at_risk_reinsurance_credit_floor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | target_capital_ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| policy column | Age at Policy Start | Read from each policy of the test book. | independent calculator |
| policy column | Base Premium | Read from each policy of the test book. | independent calculator |
| policy column | Currency | A label. It does not enter the projection. | same as a proven value |
| policy column | Distribution Channel | Read from each policy of the test book. | independent calculator |
| policy column | Gender | Read from each policy of the test book. | independent calculator |
| policy column | Policy Number | Read from each policy of the test book. | independent calculator |
| policy column | Policy Start Date | Read from each policy of the test book. | independent calculator |
| policy column | Policy Status | A label. It does not enter the projection. | same as a proven value |
| policy column | Policy Term (Years) | Read from each policy of the test book. | independent calculator |
| policy column | Premium Frequency | Read from each policy of the test book. | independent calculator |
| policy column | Premium Payment Term | Read from each policy of the test book. | independent calculator |
| policy column | Product Code | A label. It does not enter the projection. | same as a proven value |
| policy column | Rider Option | Read from each policy of the test book. | independent calculator |
| policy column | Rider Premium | Read from each policy of the test book. | independent calculator |
| policy column | Smoking Status | Read from each policy of the test book. | independent calculator |
| policy column | Sum Assured | Read from each policy of the test book. | independent calculator |
| run mode | Cases, be | The figures are reported on this basis. | independent calculator |
| run mode | Cases, reserving | The figures are reported on this basis. | independent calculator |
| run mode | IFRS17 roll-forward, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17 roll-forward, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | StressCapital, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | StressCapital, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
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
| shock | morbidity, be | Up and down by a fifth, and an added amount. | independent calculator |
| shock | morbidity, reserving | Up and down by a fifth, and an added amount. | independent calculator |
| shock | mortality, be | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| shock | mortality, reserving | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| state | added morbidity shock that takes the rate to 1 | The rate after the prudence margin passes 1. The run stops before it projects anything and names the rate. With the usual margin of 15%, keep the shocked yearly rate at 0.86 or below. | refused |
| state | cover below the retention limit | Nothing is ceded. | independent calculator |
| state | cover far above the retention limit | Most of the cover is ceded. | independent calculator |
| state | entry age 0 | A life insured from birth. | independent calculator |
| state | entry age 90 | The oldest life in the test book. | independent calculator |
| state | initial expense between two bands | The rate is read on a straight line between bands. | independent calculator |
| state | issue after the valuation date | No cash flow before the issue month. | independent calculator |
| state | issue in the month after the valuation date | The first premium falls in the first projection month. | independent calculator |
| state | last month of cover | One month left. | independent calculator |
| state | last premium year | Premiums end inside the projection. | independent calculator |
| state | month of issue | The valuation month is the first policy month. | independent calculator |
| state | premiums finished | Cover continues without premium. | independent calculator |
| state | premiums for the whole term | Cover and premiums end together. | independent calculator |
| state | shock in months 13 to 24 only | Deaths, surrenders, expenses, inflation and interest change in those months. Prices reached stay. | independent calculator |
| state | single premium | One payment, then cover without premium. | independent calculator |

### CRITICAL_ILLNESS_RIDER

89 of 126 proven, 37 open.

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
| Product Code | CRITICAL_ILLNESS_RIDER | A label. It does not enter the projection. | same as a proven value |
| Product Code | Critical Illness | A label. It does not enter the projection. | same as a proven value |
| Rider Option | 2 | Critical illness. | independent calculator |
| Smoking Status | NS | Non-smoker. No rider rate depends on it. | independent calculator |
| Smoking Status | Non-Smoker | Non-smoker, written in full. No rider rate depends on it. | same as a proven value |
| Smoking Status | S | Smoker. No rider rate depends on it. | independent calculator |
| Smoking Status | Smoker | Smoker, written in full. No rider rate depends on it. | same as a proven value |
| case setting | additive | An amount added to the rate. | independent calculator |
| case setting | end | Last projection month of a shock. | independent calculator |
| case setting | mass_lapse | This share of the survivors leaves in the first month. | independent calculator |
| case setting | maximum_decrease | The largest fall of a surrender rate. | independent calculator |
| case setting | multiplicative | A factor on the rate. | independent calculator |
| case setting | overrides | Another input table for one case. Not proven yet. Which tables do users replace? | open |
| case setting | start | First projection month of a shock. | independent calculator |
| case setting | windows | Several periods for one shock. | independent calculator |
| parameter | Capital Expense Inflation Addition | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Capital Expense Multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Catastrophe Risk Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Cost of Capital Charge | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Diversification Floor Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 RA Ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 RI RA Ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 stress expense | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 stress inflation | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Addition Renewal Expenses | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Multiplier Initial Commission | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Multiplier Renewal Expenses | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Inflation | Yearly growth of expenses. | independent calculator |
| parameter | Int rate to calculate PV of WOP | Interest rate that values the waived premiums for the reinsurance cover. | independent calculator |
| parameter | Mass Lapse Stress Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Max term for which UPR to be held (months) | Longest term for which the unearned premium is a floor under the reserve. | independent calculator |
| parameter | Minimum SA Multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Operational Risk Charge - Earned Premium | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Operational risk charge - Technical provisions | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Qx Mortality Proportion | Share of the table death rate that applies. | independent calculator |
| parameter | Reinsurance Retention Limit abs | Cover kept before anything is ceded. | independent calculator |
| parameter | Reinsurance Retention Limit proportion | Share of the cover above the limit that is ceded. | independent calculator |
| parameter | Reserving Method | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Setback in years | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Tax Rate | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Use Male Mortality for Female | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | flat_mortality_be | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | flat_mortality_reserving | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | ifrs_initial_expense_multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | lapses_after_payment_term | Switch: surrenders continue after the last premium. Both settings are proven. | independent calculator |
| parameter | profit_transfer_rate | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | prudent_margin_expense | Margin on expenses, reserving basis only. | independent calculator |
| parameter | prudent_margin_lapse | Margin on surrender rates, reserving basis only. | independent calculator |
| parameter | prudent_margin_morbidity | Margin on the rate of the rider event, reserving basis only. | independent calculator |
| parameter | prudent_margin_mortality | Margin on death rates, reserving basis only. | independent calculator |
| parameter | renewal_premium_expense_after_payment_term | Switch: the premium share of renewal expense continues after the last premium. Both settings are proven. | independent calculator |
| parameter | reserve_capital_factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | reserve_reinsurance_credit_floor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | sum_at_risk_capital_factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | sum_at_risk_reinsurance_credit_floor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | target_capital_ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| policy column | Age at Policy Start | Read from each policy of the test book. | independent calculator |
| policy column | Base Premium | Read from each policy of the test book. | independent calculator |
| policy column | Currency | A label. It does not enter the projection. | same as a proven value |
| policy column | Distribution Channel | Read from each policy of the test book. | independent calculator |
| policy column | Gender | Read from each policy of the test book. | independent calculator |
| policy column | Policy Number | Read from each policy of the test book. | independent calculator |
| policy column | Policy Start Date | Read from each policy of the test book. | independent calculator |
| policy column | Policy Status | A label. It does not enter the projection. | same as a proven value |
| policy column | Policy Term (Years) | Read from each policy of the test book. | independent calculator |
| policy column | Premium Frequency | Read from each policy of the test book. | independent calculator |
| policy column | Premium Payment Term | Read from each policy of the test book. | independent calculator |
| policy column | Product Code | A label. It does not enter the projection. | same as a proven value |
| policy column | Rider Option | Read from each policy of the test book. | independent calculator |
| policy column | Rider Premium | Read from each policy of the test book. | independent calculator |
| policy column | Smoking Status | Read from each policy of the test book. | independent calculator |
| policy column | Sum Assured | Read from each policy of the test book. | independent calculator |
| run mode | Cases, be | The figures are reported on this basis. | independent calculator |
| run mode | Cases, reserving | The figures are reported on this basis. | independent calculator |
| run mode | IFRS17 roll-forward, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17 roll-forward, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | StressCapital, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | StressCapital, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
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
| shock | morbidity, be | Up and down by a fifth, and an added amount. | independent calculator |
| shock | morbidity, reserving | Up and down by a fifth, and an added amount. | independent calculator |
| shock | mortality, be | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| shock | mortality, reserving | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| state | added morbidity shock that takes the rate to 1 | The rate after the prudence margin passes 1. The run stops before it projects anything and names the rate. With the usual margin of 15%, keep the shocked yearly rate at 0.86 or below. | refused |
| state | base premium above the cover | The waived premiums are worth more than the lump sum. | independent calculator |
| state | cover below the retention limit | Nothing is ceded. | independent calculator |
| state | cover far above the retention limit | Most of the cover is ceded. | independent calculator |
| state | death after a claim | Claimants die at the same rate as active lives, which ends the waiver. | independent calculator |
| state | entry age 0 | A life insured from birth. | independent calculator |
| state | entry age 90 | The oldest life in the test book. | independent calculator |
| state | first month of the waiver | The base premium is waived from the month after the claim. Checked by hand. | independent calculator |
| state | initial expense between two bands | The rate is read on a straight line between bands. | independent calculator |
| state | issue after the valuation date | No cash flow before the issue month. | independent calculator |
| state | issue in the month after the valuation date | The first premium falls in the first projection month. | independent calculator |
| state | last month of cover | One month left. | independent calculator |
| state | last month of the waiver | The waiver ends with the premium term. Checked by hand. | independent calculator |
| state | last premium year | Premiums end inside the projection. | independent calculator |
| state | month of issue | The valuation month is the first policy month. | independent calculator |
| state | no base premium | A claim waives nothing. | independent calculator |
| state | premiums finished | Cover continues without premium. | independent calculator |
| state | premiums for the whole term | Cover and premiums end together. | independent calculator |
| state | recovery and return to work | The model has neither, so a claimant stays a claimant until death or the end of the cover. Does your product let a claimant recover, or restore the cover? | open |
| state | shock in months 13 to 24 only | Deaths, surrenders, expenses, inflation and interest change in those months. Prices reached stay. | independent calculator |
| state | single premium | One payment, then cover without premium. | independent calculator |

### DISABILITY_RIDER

89 of 126 proven, 37 open.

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
| Product Code | DISABILITY_RIDER | A label. It does not enter the projection. | same as a proven value |
| Product Code | Disability Rider | A label. It does not enter the projection. | same as a proven value |
| Rider Option | 3 | Disability. | independent calculator |
| Smoking Status | NS | Non-smoker. No rider rate depends on it. | independent calculator |
| Smoking Status | Non-Smoker | Non-smoker, written in full. No rider rate depends on it. | same as a proven value |
| Smoking Status | S | Smoker. No rider rate depends on it. | independent calculator |
| Smoking Status | Smoker | Smoker, written in full. No rider rate depends on it. | same as a proven value |
| case setting | additive | An amount added to the rate. | independent calculator |
| case setting | end | Last projection month of a shock. | independent calculator |
| case setting | mass_lapse | This share of the survivors leaves in the first month. | independent calculator |
| case setting | maximum_decrease | The largest fall of a surrender rate. | independent calculator |
| case setting | multiplicative | A factor on the rate. | independent calculator |
| case setting | overrides | Another input table for one case. Not proven yet. Which tables do users replace? | open |
| case setting | start | First projection month of a shock. | independent calculator |
| case setting | windows | Several periods for one shock. | independent calculator |
| parameter | Capital Expense Inflation Addition | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Capital Expense Multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Catastrophe Risk Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Cost of Capital Charge | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Diversification Floor Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 RA Ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 RI RA Ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 stress expense | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS 17 stress inflation | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Addition Renewal Expenses | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Multiplier Initial Commission | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | IFRS17 Multiplier Renewal Expenses | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Inflation | Yearly growth of expenses. | independent calculator |
| parameter | Int rate to calculate PV of WOP | Interest rate that values the waived premiums for the reinsurance cover. | independent calculator |
| parameter | Mass Lapse Stress Factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Max term for which UPR to be held (months) | Longest term for which the unearned premium is a floor under the reserve. | independent calculator |
| parameter | Minimum SA Multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Operational Risk Charge - Earned Premium | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Operational risk charge - Technical provisions | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Qx Mortality Proportion | Share of the table death rate that applies. | independent calculator |
| parameter | Reinsurance Retention Limit abs | Cover kept before anything is ceded. | independent calculator |
| parameter | Reinsurance Retention Limit proportion | Share of the cover above the limit that is ceded. | independent calculator |
| parameter | Reserving Method | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Setback in years | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Tax Rate | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | Use Male Mortality for Female | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | flat_mortality_be | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | flat_mortality_reserving | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | ifrs_initial_expense_multiplier | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | lapses_after_payment_term | Switch: surrenders continue after the last premium. Both settings are proven. | independent calculator |
| parameter | profit_transfer_rate | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | prudent_margin_expense | Margin on expenses, reserving basis only. | independent calculator |
| parameter | prudent_margin_lapse | Margin on surrender rates, reserving basis only. | independent calculator |
| parameter | prudent_margin_morbidity | Margin on the rate of the rider event, reserving basis only. | independent calculator |
| parameter | prudent_margin_mortality | Margin on death rates, reserving basis only. | independent calculator |
| parameter | renewal_premium_expense_after_payment_term | Switch: the premium share of renewal expense continues after the last premium. Both settings are proven. | independent calculator |
| parameter | reserve_capital_factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | reserve_reinsurance_credit_floor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | sum_at_risk_capital_factor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | sum_at_risk_reinsurance_credit_floor | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| parameter | target_capital_ratio | Used for capital, shareholder value, tax or IFRS 17, or not read. The calculator stops at the net reserve. Which of these figures should an independent case follow, and by which method? | open |
| policy column | Age at Policy Start | Read from each policy of the test book. | independent calculator |
| policy column | Base Premium | Read from each policy of the test book. | independent calculator |
| policy column | Currency | A label. It does not enter the projection. | same as a proven value |
| policy column | Distribution Channel | Read from each policy of the test book. | independent calculator |
| policy column | Gender | Read from each policy of the test book. | independent calculator |
| policy column | Policy Number | Read from each policy of the test book. | independent calculator |
| policy column | Policy Start Date | Read from each policy of the test book. | independent calculator |
| policy column | Policy Status | A label. It does not enter the projection. | same as a proven value |
| policy column | Policy Term (Years) | Read from each policy of the test book. | independent calculator |
| policy column | Premium Frequency | Read from each policy of the test book. | independent calculator |
| policy column | Premium Payment Term | Read from each policy of the test book. | independent calculator |
| policy column | Product Code | A label. It does not enter the projection. | same as a proven value |
| policy column | Rider Option | Read from each policy of the test book. | independent calculator |
| policy column | Rider Premium | Read from each policy of the test book. | independent calculator |
| policy column | Smoking Status | Read from each policy of the test book. | independent calculator |
| policy column | Sum Assured | Read from each policy of the test book. | independent calculator |
| run mode | Cases, be | The figures are reported on this basis. | independent calculator |
| run mode | Cases, reserving | The figures are reported on this basis. | independent calculator |
| run mode | IFRS17 roll-forward, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17 roll-forward, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | IFRS17, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | StressCapital, be | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
| run mode | StressCapital, reserving | The figures of this run type. The calculator stops at the net reserve. Which method should an independent case follow for these figures? | open |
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
| shock | morbidity, be | Up and down by a fifth, and an added amount. | independent calculator |
| shock | morbidity, reserving | Up and down by a fifth, and an added amount. | independent calculator |
| shock | mortality, be | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| shock | mortality, reserving | Up and down by a fifth, an added amount, and a rate held at 1. | independent calculator |
| state | added morbidity shock that takes the rate to 1 | The rate after the prudence margin passes 1. The run stops before it projects anything and names the rate. With the usual margin of 15%, keep the shocked yearly rate at 0.86 or below. | refused |
| state | base premium above the cover | The waived premiums are worth more than the lump sum. | independent calculator |
| state | cover below the retention limit | Nothing is ceded. | independent calculator |
| state | cover far above the retention limit | Most of the cover is ceded. | independent calculator |
| state | death after a claim | Claimants die at the same rate as active lives, which ends the waiver. | independent calculator |
| state | entry age 0 | A life insured from birth. | independent calculator |
| state | entry age 90 | The oldest life in the test book. | independent calculator |
| state | first month of the waiver | The base premium is waived from the month after the claim. Checked by hand. | independent calculator |
| state | initial expense between two bands | The rate is read on a straight line between bands. | independent calculator |
| state | issue after the valuation date | No cash flow before the issue month. | independent calculator |
| state | issue in the month after the valuation date | The first premium falls in the first projection month. | independent calculator |
| state | last month of cover | One month left. | independent calculator |
| state | last month of the waiver | The waiver ends with the premium term. Checked by hand. | independent calculator |
| state | last premium year | Premiums end inside the projection. | independent calculator |
| state | month of issue | The valuation month is the first policy month. | independent calculator |
| state | no base premium | A claim waives nothing. | independent calculator |
| state | premiums finished | Cover continues without premium. | independent calculator |
| state | premiums for the whole term | Cover and premiums end together. | independent calculator |
| state | recovery and return to work | The model has neither, so a claimant stays a claimant until death or the end of the cover. Does your product let a claimant recover, or restore the cover? | open |
| state | shock in months 13 to 24 only | Deaths, surrenders, expenses, inflation and interest change in those months. Prices reached stay. | independent calculator |
| state | single premium | One payment, then cover without premium. | independent calculator |

<!-- cases: end -->

## Run the checks

```sh
uv run pytest tests/reference_cases tests/savings tests/immediate_annuity \
  tests/universal_life tests/credit_life tests/riders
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
