# US GAAP for long-duration contracts

Start with [the US product files](united-states.md). Choose `USGAAP` for any of the five
built-in US products. This run does not cover extensions of those products.

* For level term, whole life without dividends and single-premium income annuities,
  read the liability for future policy benefits (LFPB) and deferred profit liability (DPL).
* For [universal life and fixed deferred annuities](#universal-life-and-fixed-deferred-annuities),
  read the full account balance. For universal life add the no-lapse liability.

All five report deferred acquisition costs (DAC). Give the earlier run's folder
to explain the change since that date.

**What is left out.** Participating contracts, market risk benefits, reinsurance recoverable,
deferred tax, unearned revenue and the premium deficiency test.
Costs after the premium period are left out too, apart from claim settlement. The standard names
them but excludes maintenance (944-40-30-15), so check whether your contracts have any.
Remove contracts with extra guaranteed living or minimum death benefits beyond the account.
Keep the ordinary universal life death cover and no-lapse guarantee. Leave out `US_7702`.
This run cannot project the higher death benefit or its insurance charges.
Account projections exclude policy loans and partial withdrawals. Remove contracts
that need either feature. There is no DAC impairment test. Only a run with `Opening_Folder`
writes off DAC for [more exits than expected](#more-exits-than-expected).
AVK cannot detect sales missing from both your records and the closing file.
L0 does not implement transition rules. AVK does not select a market
curve, decide which costs qualify or produce a complete financial statement.

## Try it

```sh
avk demo generate example --product US_TERM --count 100 --seed 209
avk check example/us_gaap.json
avk run example/us_gaap.json
```

Try `US_WHOLE_LIFE`, `US_INCOME_ANNUITY`, `US_UNIVERSAL_LIFE` or
`US_FIXED_ANNUITY` in another folder. The rates, history and
costs are invented. Replace them before using the figures. Read `us_gaap_closing.csv`
first. For a policy with an account check `Account_Balance` against your records
before surrender charges. For the other products compare `LFPB_Locked` with
`LFPB_Current`. A larger current liability gives a
positive adjustment to the liability. It reduces equity.
The column named `AOCI` shows that closing liability adjustment. Reverse its sign
for the equity effect before tax. For the period change, compare the two closing
adjustments. The movement starts at the locked amount and adds the full closing
adjustment in `Discount_Rate`.

## Rules and sources

The paragraphs are those of ASC 944 as amended by ASU 2018-12, read in January 2027.
Check them against your edition. The monthly conventions, split of
movements, file layouts and examples below are AVK choices.

| Rule | Paragraphs | How to apply it |
|---|---|---|
| Grouping | 944-40-30-7 | Keep each product and calendar year of issue separate. Split further for contracts with different risks. |
| Cash flows | 944-40-30-7, 944-40-30-15 and 944-40-35-5 | Use current best estimates before reinsurance. Include claim settlement costs. Leave maintenance, overhead, commissions and acquisition costs out of LFPB. |
| Net premiums and losses | 944-40-25-11, 944-40-30-7A, 944-40-35-6A and 944-40-35-7A | Combine actual history with revised estimates at the original rate. Update on each run. Cap the net share at 100%. Recognise any shortfall now. |
| Opening at transition | 944-40-65-2(d) in ASU 2018-12, since removed from the codification | Reconcile opening balances separately. The L0 shortcut below does not implement the transition requirements. |
| Rates and floors | 944-40-30-9, 944-40-35-5, 944-40-35-6A and 944-40-35-7B | Use the original rate for income and a current upper-medium-grade fixed income curve for the balance sheet. Apply the group zero floor separately on each basis. Take the difference to other comprehensive income. |
| Limited payments | 944-605-25-4A, 944-605-30-2A and 944-605-35-1 through 35-1C | Defer gross less net premium. Revise the release over the whole life of the group when experience or estimates change. |
| Acquisition costs | 944-30-25-1A and 944-30-35-3A through 35-3C | Mark only qualifying costs. Spread them at a constant amount per unit of service, without interest. Reduce the balance for more terminations than expected. Revise the remaining schedule prospectively. |
| Accounts | 944-40-25-14, 944-40-30-16 and 944-40-30-17 | Hold the full account before surrender charges. |
| No-lapse protection | 944-40-25-27A, 944-40-30-20 through 30-24, 944-40-35-9 and 944-40-35-10 | Needed where early profits are followed by later losses from the cover. Spread the excess benefits over all assessments and use a range of scenarios. The ratio may exceed 100%. The liability cannot fall below zero. |
| Changes in balances | 944-40-50-6, 944-40-50-7A and 944-30-50-2B | Reconcile each opening balance to the closing balance. Review assumption and experience changes separately. |

## Set up the run

Keep the valuation file's product assumptions and projection term. Include only policies
in force at the valuation date. For life, supply the usual statutory tables for each
issue year from 2020, even though this run uses best estimates. Allow enough
years for the last payment. Remove Cases. Choose a fresh output folder.
For the two products with accounts, use the [account settings below](#universal-life-and-fixed-deferred-annuities).
For term, whole life and income use one deterministic path and add a block like this one.

```yaml
Run_Type: USGAAP
US_GAAP:
  Locked_Rates: {"2024": 0.04, "2025": 0.042}
  Current_Curve: [0.038, 0.039, 0.04]
  Group_Field: Gender
  Opening_Table: history.csv
  Actuals: experience.csv
```

The three invented spots illustrate a three-year projection. Supply one annual effective
single-A spot rate per year of the projection at the valuation date. Use finite decimal
rates above -1. Give a locked annual effective rate for each issue year. Keep it unchanged.
Files are relative to the run file. Omit `Group_Field` for no further split.
Use a stable column such as `Gender` and keep the same split at both dates.
Give each policy a unique, permanent policy number within its product. With
`Opening_Folder`, AVK checks the grouping column and the group of each continuing
policy. An opening table alone cannot verify policy assignments.
AVK uses one flat locked rate per issue year. Check that this approximation works
for the timing of your cash flows. Use a separate group for limited-payment whole
life if it needs its own net premium ratio. A mixed group shares one ratio.
The average rate of a year that is still selling can move, but AVK refuses a changed
locked rate. Value such a year in a run of its own until its rate is final. Set `Opening_Date`
before its first sale and give all its actuals.

* **First valuation.** Supply an opening table at the valuation date with the history
  already accumulated. Alternatively supply it at an earlier month end and give the monthly
  actuals since then. For an entirely new book omit the table. Set `Opening_Date` to the
  month end before sales began (default is the preceding month end). History starts at zero.
* **Next valuation.** Give `Opening_Table` as the previous `us_gaap_closing.csv`.
  For a movement replace `Opening_Table` with `Opening_Folder` naming that run's output
  folder. Keep its policy files with the table. Supply `Actuals` for the intervening months.
  A policy issued in the valuation month has already completed one month.
* **Check the dates.** Use month ends and ISO dates such as `2025-12-31`. One opening
  date applies to the book. Keep fully terminated groups in the actuals for their final
  settlement. Keep rows with zero Policies in the closing table. AVK carries their
  history forward without requiring further existing-business rows. After settlement
  it adds locked interest for traditional products and no interest for accounts.
  Later sales under the same key reuse that history. Use a different group for a new cohort.
  As for other AVK runs, each product needs at least one policy in the closing file.
  This run cannot process the final exit of an entire product.

For example, to value one term group at 31 January 2025 with the split above, use
these two files. Use a projection term and curve long enough for all the cover.

`history.csv`

```csv
Product,Issue_Year,Group,Date,AccB,AccP,DAC
US_TERM,2024,F,2024-12-31,200,2000,300
```

`experience.csv`

```csv
Product,Issue_Year,Group,Date,Premiums,Advance,Benefits,Units,Deferrable
US_TERM,2024,F,2025-01-31,87.50,0,20,100000,15
```

## The calculation in symbols

### Group and history arrays

All CSV files have headers. Leave a cell blank only where a default is given. A group key is `Product,Issue_Year,Group`. Product is
`US_TERM`, `US_WHOLE_LIFE`, `US_INCOME_ANNUITY`, `US_UNIVERSAL_LIFE` or
`US_FIXED_ANNUITY`. Derive the year from
`Policy Start Date`. Group is the extra column as text, or `All`. Even identical
group names in different years have separate histories, caps and floors.

Let D be the number of month ends after opening through valuation. For each policy
set duration = 12 × (valuation year − issue year) + valuation month − issue month + 1.
It is existing business if duration > D. Otherwise it is a new sale in elapsed month
D − duration + 1, numbering months from 1. The day of issue does not change the timing.

For accounts go to [Universal life and fixed deferred annuities](#universal-life-and-fixed-deferred-annuities).
The next calculations cover term, whole life and income.
Opening has one row per existing key. Give `Date` and either `AccB,AccP` or `L0`.
For a carrying amount L0 set AccB = -L0 and AccP = 0. AccB may therefore be negative.
If the shortcut gives a negative net premium ratio, the run stops. Supply
reconciled AccB and AccP. Check the result at opening before rolling it forward. With future premiums, the
shortcut recovers a nonnegative L0 only if the ratio cap does not bind. Without
future premiums the locked liability is the value of future benefits, whatever L0.
For example, an opening amount of 900 and remaining benefits worth 1,320 give
1,320. Reconcile the difference separately. L0 alone supplies no deferred profit history.
For a new group there is no opening row. A group containing any policy issued on or
before the opening date must have a row. Never use zero history to fill a missing year.

AccB includes claim expenses. AccP includes all gross premiums. Both include
interest through opening. For an opening from a previous run, check that
`Locked_Rate` agrees with `Locked_Rates` for that year.
Also give the following balances where applicable. For whole life with limited
payments, supply both AccLP and AccU with the accumulated history. Give explicit
zeros if there is no deferred profit history. For a carrying amount alone, both
start at zero. For income, AccLP defaults to AccP and AccU to max(0,AccB), since the
payments are also the release units. Other missing balances start at zero.

| Opening column | Amount at the opening date |
|---|---|
| `AccLP` | Accumulated gross premiums on limited-payment policies only. For annuities it is AccP. |
| `AccU` | Accumulated release units of those policies, at the locked rate |
| `DAC` | Cost still to amortise, without interest |

Actuals have the group key, `Date` and the following columns. Give one row for each
month after opening through valuation for existing business. For new sales give rows
from the first issue month. In a group with both, separate the two sets of rows using
`New` (1 for contracts issued after opening, 0 otherwise). With only one set the flag
can be omitted. Give amounts before discounting, positive or zero, including zero months.
For the next period all surviving policies are existing business.
For every key with sales, enter `First_Sale` on at least one actuals row.
Use the month end of the first sale since opening from your sales records.
Leave it blank on other rows or repeat the same date. Include sales that have
already ended, even for groups with no survivors. Reconcile the file to the sales
records. AVK cannot identify missing sales from the closing policies alone.

For example, if January sales all exit and February sales remain, enter both rows.

```csv
Product,Issue_Year,Group,Date,First_Sale,Premiums,Advance,Benefits,Units
US_TERM,2025,F,2025-01-31,2025-01-31,500,0,400,100000
US_TERM,2025,F,2025-02-28,,500,0,0,100000
```

| Actual column | Meaning |
|---|---|
| `Premiums` | Gross premium at the start, including any single premium at issue |
| `Advance` | Annuity benefits at the start, zero for life |
| `Benefits` | End payments including claim expenses |
| `Units` | Life sum assured in force at the start, or Advance + Benefits for income |
| `Limited_Premiums`, `Limited_Units` | Required for groups with limited-pay whole life. Give the limited parts of Premiums and Units, including cover after premiums stop. Omit for term (zero) and income (all). |
| `Deferrable` | Costs marked for deferral at the start. Omit for zero. |

Let g = (1 + Locked_Rate)^(1/12). For each elapsed month, add the two sets of actuals
and update in date order. Use X for Premiums, A for Advance, B for Benefits, U for Units,
Y for Limited_Premiums and V for Limited_Units. For income split V into A at the start
and B at the end. For life put all V at the start.

```text
AccB  <- (AccB  + A)       g + B
AccP  <- (AccP  + X)       g
AccLP <- (AccLP + Y)       g
AccU  <- (AccU  + V_start) g + V_end
```

### Future monthly arrays

Month 0 is the valuation instant, with no flows. Sum the following **be** amounts for
the closing policies of each key for months t = 1 through 12 times Projection_Term
minus 1. The final month of cover or income must fit, including on the opening
projection. Use zeros after the last flow. Form the same arrays
X, A, B, U, Y, V_start, V_end as for actuals. There is no future deferrable cost.
Use the following product inputs, with no prudent margins. Each table uses its last
row beyond the last age or duration. Let M = duration + t, k = 1 + floor((M-1)/12),
age = age at entry + k - 1. Read these inputs for each policy.

| Symbols | Policy file columns, in order |
|---|---|
| Issue date, age at entry, sex | `Policy Start Date`, `Age at Policy Start`, `Gender` |
| Life S, H, f, h, T | `Sum Assured`, `Premium Amount`, `Premium Frequency`, `Premium Payment Term`, `Policy Term (Years)` |
| Life channel, smoking status, r | `Distribution Channel`, `Smoking Status`, `Mortality Rating` |
| Term n, fee | `Level Period (Years)`, `Policy Fee` (zero if omitted) |
| Income I, G, timing, status | `Monthly Income`, `Guarantee Period (Months)`, `Payment Timing`, `Annuitant Status` |

In the policy file use `M` or `F`, `NS` or `S`, and a numeric channel that
matches the lapse table. Use `Advance` or `Arrears` and `Alive` or `Deceased`.
Deceased means the beneficiary still receives guaranteed payments. Remove the
policy after the last payment. Keep its final payment in actuals.
The life files require entry age at most 119 and a positive statutory rate.
Term requires at least six level years.

**Life.** Start with one life N. Use sum assured S, annual premium H, premium frequency
f (instalments a year), modal factor m[f], premium term h and cover term T in years.
For term h = T and n is the level period in years. For whole life T = 121 − entry age.
Use mortality q[age,class], the policy rating r (default 1), annual
lapse w[k,channel], and claim expense share c. Class is sex and smoking status.
For term after year n use selection factor F[k-n,n] and renewal rate R[age,class]
per thousand plus policy fee. Use extra lapse E[k-n+1,n] at year ends from k=n.
Elsewhere F=1 and E=0. For whole life use the surrender table for w. Respect the
product switch for lapses after h. A bracket equals 1 if true and 0 otherwise.

```text
U = S N
X = N m[f] (H if level or whole life else R S / 1000 + fee)
    [M <= 12h] [(M-1) mod (12/f) = 0]
deaths = N (1 - (1 - min(1,q r F))^(1/12))
lapse probability = (1 - (1-w)^(1/f) (1-E)) [M mod (12/f) = 0] [M < 12T]
exits = (N - deaths) lapse probability
maturities = (N - deaths - exits) [M = 12T]
B = S (deaths + maturities [whole life]) (1+c) + exits CV(M)
A = 0
N <- max(0,N - deaths - exits - maturities)
```

Stop after maturity. CV is zero for term. For whole life use the policy's cash value
rate j and prescribed mortality Q[k] at attained age and class times r, capped at 1.
Set j to 125% of the statutory issue rate rounded to the nearest quarter percentage
point (ties up), raised to the supplied cash value interest floor if needed.
Calculate the adjusted premium J at issue and work backwards from maturity.

```text
a[1] = 1
a[k+1] = a[k] (1-Q[k]) / (1+j)
W = S (sum over k=1..T of (a[k] Q[k]/(1+j)) + a[T+1])
b = sum of a[k] for k=1..h
J = (W + 0.01 S + 1.25 min(W/b,0.04 S))/b
Z[T] = S
Z[k-1] = (S Q[k] + (1-Q[k]) Z[k]) / (1+j) - J [k<=h]
fraction = (M-12(k-1))/12
CV(M) = (1-fraction) max(0,Z[k-1]) + fraction max(0,Z[k])
```

Only for whole life with `h<T` take Y=X and V_start=U. Other limited amounts are zero.

**Income.** Use monthly income I, guarantee length G in months, payment timing,
terminal age, annuitant mortality q[age,sex] and annual improvement d. Start with
N=1 for a living annuitant or 0 for a beneficiary, C=1-N. The single premium
is already in the actuals. Each month calculate

```text
deaths = N (1 - (1 - min(1,q (1-d)^floor((t-1)/12)))^(1/12))
exit = (N-deaths) [M = 12 (terminal age - entry age)]
A = I (N + C [M<=G]) if paid in advance, else 0
B = I (N-deaths + (C+deaths) [M<=G]) if paid in arrears, else 0
C <- (C + deaths + exit) [M<G]
N <- max(0,N-deaths-exit)
X = Y = 0, U = A+B, V_start = A, V_end = B
```

The per-payment expense is maintenance. It is excluded. Do not project the original
single premium again. For a new issue put its receipt in Premiums in the actuals file.

**Which tables to read.** Use `us_mortality` for life q and `annuitant_mortality`
for income q. Read d from `future_mortality_improvement` and the terminal age from
`annuity_terminal_age`. Life m is `premium_frequency_factors` for the product.
Read c from the renewal claim row of `expenses_us_term` or `expenses_us_whole_life`.
Read w from `lapse_rates_us_term` or `surrender_rates_us_whole_life`. Set w to zero
after 12h if `lapses_after_payment_term` is off. Use `renewal_premiums_us_term`
for R, `level_end_mortality_us_term` for F and `level_end_lapses_us_term` for E.
Use `us_valuation_mortality` for Q. The statutory rate for j comes from
`us_valuation_rates` for the issue year and term band (through 10 years, through
20 or longer). The minimum for j is `cash_value_interest_floor`. No statutory
reserve or scenario return enters the GAAP values.

Use one row per cell in the demo basis files. The last column is `value`.

| Table | Columns before value |
|---|---|
| Mortality and renewal premiums | `age,field`. Life fields are male_nonsmoker, female_nonsmoker, male_smoker and female_smoker. Income fields are male and female. |
| Ordinary lapses and surrenders | `year,channel`, starting at policy year 1 |
| Extra lapses and selection | `year,key,field`. The key is the level period. Use extra_lapse_rate or mortality_factor. Start at row year 1 as defined above. |
| Statutory rates | `year,key,field`. Use issue year, band key 10, 20 or 30 and valuation_rate. |
| Instalment factors | `frequency,field`. Use the product code in lower case. |
| Expenses | `section,index,field`. Use renewal, 0 and claim_expenses for c. |
| Product settings | `product,parameter` |

AVK assumes the same settlement cost share on death and maturity, with none
on surrender. Check this against the costs you expect to pay.

### Values at the valuation date

Read `Locked_Rate` from `Locked_Rates` by issue year. Read spot[k] from entry k
of `Current_Curve`, starting at 1. Set v[0]=1. Locked v[t]=g^(-t).
Current v[12k]=(1+spot[k])^(-k). Interpolate linearly in log v between yearly
points, including time zero. In year k the monthly growth factor is
(v[12(k−1)] / v[12k])^(1/12). Discount one month at a time.
Sum over all future months. Calculate the ratio only once, on locked values.

```text
PVP = sum X[t] v[t-1]
PVB = sum (A[t] v[t-1] + B[t] v[t])
Net_Premium_Ratio = min(1,(AccB + PVB_Locked)/(AccP + PVP_Locked))
LFPB_Locked  = max(0,PVB_Locked  - Net_Premium_Ratio PVP_Locked)
LFPB_Current = max(0,PVB_Current - Net_Premium_Ratio PVP_Current)
AOCI = LFPB_Current - LFPB_Locked
```

If no premiums remain and AccP is zero use 1 for the ratio. The liability then equals
the value of remaining benefits. For a paid-up transition L0 alone cannot recreate a
deferred profit. Supply full history to preserve one. AVK rejects a negative ratio.

For deferred profit use only limited payments and their units, at locked rates.
Apply the group's ratio even if some policies pay for life.

```text
PVLP = sum Y[t] v[t-1]
PVU  = sum (V_start[t] v[t-1] + V_end[t] v[t])
Release_Rate = (1-Net_Premium_Ratio) (AccLP+PVLP)/(AccU+PVU)
DPL = max(0,(1-Net_Premium_Ratio) AccLP - Release_Rate AccU)
```

Set Release_Rate to zero for a zero denominator. Set DPL to zero if PVU is zero.
Recompute both from history on every run.

For DAC use **undiscounted** units on all contracts, including those still insured
after premiums stop. Calculate DAC separately for existing business and new sales.
Use opening DAC for existing business and zero for sales. Use only the costs and
units for that set of contracts. Add the two closing balances. For each set, take R as
the sum of future U. For each elapsed month i from 1 to D, in order, calculate

```text
service[i] = R + sum of actual U from i through D inclusive
available = DAC + Deferrable[i]
charge = available × U[i] / service[i] if service[i] > 0, else available
DAC = available − charge
```

Write off any remaining DAC if R is zero. If all opening policies exit, none
of their DAC passes to new issues.
Changes affect only the cost left at opening and later additions. Never reopen
charges from a closed period. Neither DAC nor DPL changes with the current curve.

#### More exits than expected

The formula above pools the cost: contracts that stay carry the cost of those that left.
With `Opening_Folder`, AVK writes that part off instead. This applies to all five products.

Let H be the units U of the first month after valuation for the opening policies still held.
Let E be the units of that same month in the opening projection: the opening policies
projected from the opening date with today's best estimates. If H is below E:

```text
S = DAC from the formula above, with the units of the opening projection
    for the elapsed months and for R
DAC = S × H / E
Exit_Write_Off = −(S − DAC)
```

For example, 100 of DAC has one of two equal months behind it, so S is 50. If one of ten
expected contracts remains, keep 5 and write off 45. If H is not below E, keep the pooled
result and write nothing off. The comparison covers the whole period, so use monthly
snapshots to recognise exits monthly. Sales and runs without opening snapshots
use the pooled formula only. Check their exits separately.

### The files and the movement

`us_gaap_closing.csv` contains the key, Date, Policies (closing count), Locked_Rate, AccB, AccP, AccLP, AccU,
PVB_Locked, PVP_Locked, PVB_Current, PVP_Current, Net_Premium_Ratio, LFPB_Locked,
LFPB_Current, AOCI, PVLP, PVU, Release_Rate, DPL, DAC and Note. Keep full precision.
`<Product>_us_gaap_policies.csv` stores Policy_Number, Group_Field (blank for no
split), Group, Issue_Year, Age_at_Entry and Duration_in_Months. Protect it as you
protect the policy file. Recreate older snapshots from the previous run inputs
if they lack these fields. The remaining fields are below.

| Product | Fields |
|---|---|
| Both life products | Policy_Term, Premium_Payment_Term, Sum_Assured, Premium_Amount, Premium_Frequency, Distribution_Channel, Risk_Class, Mortality_Rating |
| Term | Level_Period, Policy_Fee |
| Whole life | Adjusted_Premium, Cash_Value_Interest |
| Income | Gender_Code, Monthly_Income, Guarantee_Months, Payment_Advance, Annuitant_Alive, Terminal_Age |

Gender_Code is 0 for male and 1 for female. Risk_Class adds 2 for a smoker.
Payment_Advance and Annuitant_Alive are 1 when true, otherwise 0. For the revaluation
AVK uses today's claim cost share. Keep the earlier J and j.
Keep the same terminal age, entry age and guarantee. Living annuitants must
be below the terminal age at opening. A beneficiary cannot become a living annuitant.
For a deceased annuitant the guarantee must still have payments left at opening.
The cash value recursion reads the prescribed mortality table supplied with the
new run. Keep that table unchanged to reproduce the original contract values.
Keep every field listed above. AVK checks that each numeric field
is present and finite.

For example, take a single premium of 3,000 and 24 guaranteed payments of 100.
Assume no payments after the guarantee and zero interest. After 12 payments
AccP and AccLP are 3,000. AccB, AccU, PVB and PVU are each 1,200. PVP and PVLP
are zero. The ratio is 80%. LFPB is 1,200. Each payment of 100 releases 25
(0.25 per dollar of income),
so DPL is 600 less 300 already released. If DAC is 120, one more payment reduces
DAC by 10, LFPB by 100 and DPL by 25.

With Opening_Folder, `us_gaap_movement.csv` gives the key and `Balance` (LFPB, DPL
or DAC). Positive amounts increase that balance. Read the columns in this order.

1. `Opening` is the earlier LFPB_Locked, DPL or DAC, zero for a new group.
   Reproject the earlier policies at their
   earlier durations with today's best estimates, keeping their contract terms.
   Restart the income mortality improvement index at t=1 for this projection. Revalue
   with the earlier accumulators. `Assumptions` is this value less Opening. For DAC
   this is zero. Call the revised ratio p and release rate z.
2. Calculate closing once for existing policies alone (including only their actuals)
   and once for all. `New_Business` is the latter less the former, including the
   change in the group's ratio. It includes all movements on new issues.
3. Roll the revised opening balances through existing actuals. For LFPB add p X to
   `Net_Premiums`, subtract A+B in `Benefits`. For DPL add (1-p) Y in Net_Premiums
   and subtract z (V_start+V_end) in `Release`. In each case `Interest` is (g-1)
   times that month's opening plus additions less start payments or start releases.
   Carry the result after interest and end payments into the next month without a
   monthly floor. For DAC use actual `Deferrable` and negative `Amortisation`, with no interest.
   Amortise on the opening projection of units: this gives S above. Add `Exit_Write_Off`
   if more contracts left than expected. Any other difference goes to Experience.
4. `Experience` is existing closing less that roll. It includes unexpected exits,
   the retrospective revision for actual cash flows and the effect of floors.
   The sum of Opening and all changes so far equals `Closing_Locked`.
5. Add `Discount_Rate` (closing AOCI for LFPB, zero otherwise) to obtain
   `Closing_Current`. Unused steps are zero. The movement is in currency units
   to two decimals. Take differences of rounded balances and put any rounding
   remainder in Experience so both totals agree to the cent. Round by multiplying
   by 100 and taking the nearest integer, with ties to the even cent. Sum each
   flow over the period before rounding. Derive Discount_Rate as rounded current
   less rounded locked. Derive Amortisation as rounded expected closing DAC less
   rounded opening DAC and rounded additions.

Check each row in cents. A negative Benefits, Release or Amortisation already
has the correct sign for addition.

```text
Closing_Locked = Opening + Assumptions + Experience + New_Business + Interest
               + Net_Premiums + Benefits + Release + Deferrable + Amortisation + Exit_Write_Off
Closing_Current = Closing_Locked + Discount_Rate
```

### Universal life and fixed deferred annuities

Use the same month ends, keys, duration, opening options and sales records as above.
Choose `US_UNIVERSAL_LIFE` or `US_FIXED_ANNUITY`. For example, start with

```yaml
Run_Type: USGAAP
US_GAAP:
  Opening_Table: history.csv
  Actuals: experience.csv
  No_Lapse_Only: true
  Earned_Rate: 0.05
```

For universal life, set `No_Lapse_Only` to true only after checking every
contract. The only excess benefit valued is death cover when the ordinary
account is exhausted and no-lapse protection holds. Exclude any contract
that needs an additional liability for funded cover or another feature.
The confirmation defaults to false. Omit it for fixed annuities.
AVK calculates the no-lapse liability for every universal life group. Decide yourself
whether a contract needs one: the test looks for early profits followed by later losses.

`Earned_Rate` is optional. It is a single annual effective investment yield for
future universal life margins. Omit it to exclude the margin. Zero means a yield
of zero and includes the cost of crediting. Use decimal rates above −1.
Neither account uses `Locked_Rates` or `Current_Curve`. Keep those inputs
if the run also includes term, whole life or income.

**Check the contracts.** Mark any extra guarantee beyond the account in the policy
file with `Guaranteed Living Benefit` or `Guaranteed Minimum Death Benefit`.
Use Yes for present and No for absent. Omission means absent. AVK refuses
these market risk benefits. It also recognises GMDB, GMLB, GMWB, GMIB and GMAB.
Map other names before running. AVK cannot detect an undisclosed rider.
The fixed rate guarantee, minimum crediting rate and ordinary insured face
amount are part of the base contracts.

**History and actuals.** For example, for 31 January 2026 use these rows in
`history.csv` and `experience.csv` respectively. Use the rows for your product.

```csv
Product,Issue_Year,Group,Date,DAC,AccE,AccA,Margin_Included
US_UNIVERSAL_LIFE,2024,All,2025-12-31,90,20,200,1
US_FIXED_ANNUITY,2024,All,2025-12-31,75,,,
```

```csv
Product,Issue_Year,Group,Date,Units,Deferrable,Deposits,Interest,Account_Exits,Credited_Rate,Charges,Surrender_Charges,Interest_Margin,Excess
US_UNIVERSAL_LIFE,2024,All,2026-01-31,100000,10,100,5,0,0.03,12,0,3,0
US_FIXED_ANNUITY,2024,All,2026-01-31,1,0,0,5,0,,,,,
```

Supply one opening row per existing key. DAC defaults to zero. For universal
life supply both accumulators, including interest to the opening date. Enter
explicit zeros when appropriate. A new group starts with zero history.
For a movement give `Opening_Folder` in place of `Opening_Table`.
Keep its closing table and policy snapshots together.

For universal life give `Margin_Included` as 1 if opening assessments
include the interest margin and 0 otherwise. It must match whether you
supply `Earned_Rate`. To change that choice, recalculate opening AccA
from the underlying records and rerun the opening date. For an older
file, verify its basis before adding the flag. Restore damaged snapshots
from the original run. AVK checks policy ranges and contract terms again.

For each elapsed month give one row for existing policies and, from the first
sale, one for new issues. Use `New` and `First_Sale` as above. Report amounts
for the whole set. Enter zero months too. Amounts are nonnegative except
for signed interest, margins and accumulated assessments.

| Actual | What to enter |
|---|---|
| `Units` | Start-of-month face amount in force for life or count in force for annuities. Include issues that month. |
| `Deferrable` | Eligible cost added at the start. Defaults to zero. |
| `Deposits`, `Interest`, `Account_Exits` | Gross receipts, interest credited in money and full accounts removed on death, surrender or maturity. Each defaults to zero. Supply them for a movement or the unexplained change goes to Experience. |
| `Credited_Rate` | Life only. Annual effective rate actually credited that month. Use one rate across both sets in a key. Split different rates with Group_Field. |
| `Charges` | Life only. Loads, fees and insurance costs actually deducted at the start. Exclude waived amounts. |
| `Surrender_Charges` | Life only. Charges retained on surrender at the end. |
| `Interest_Margin` | Life only when Earned_Rate is supplied. Actual investment earnings less credited interest on the post-charge account. Give the signed amount at the end. |
| `Excess` | Life only. Full death payments at the end while the account was exhausted and the guarantee held. Include no other payments or expenses. |

For life, in each elapsed month let g = (1 + Credited_Rate)^(1/12).
Add the two sets of amounts. Take J = Surrender_Charges + Interest_Margin,
with the margin zero when excluded. Update in date order.

```text
AccE <- AccE g + Excess
AccA <- (AccA + Charges) g + J
```

**Projection for both products.** At valuation take `Account_Balance` as the
sum of `Account Value` on the closing policies. Deduct no surrender charge.
Start each policy with N = 1 in force. For each path project months t = 1
through maturity. Use zeros thereafter. As above M = duration + t,
k = 1 + floor((M−1)/12) and age = entry age + k − 1. Use the last table
row beyond the last year or age. Read parameters from `product_parameters`
for the product. Use the best estimate without margins.

Read the monthly return r[t] from `roi` in the scenario at step t, skipping
step zero. Set R = (1+r[t])^12 − 1. Without scenarios, use the annual
`roi` curve in `interest_rates` converted to monthly rates, starting at
step 1. One path does not cover a range of outcomes. To supply several,
use [Inputs.Scenarios](scenarios.md) on the account product. For example,
place this entry inside Inputs for a scenario file with the product's variables.

```yaml
Scenarios:
  Source: parquet
  Path: paths.parquet
  Settings: {Measure: real_world}
```

Use a deterministic path or equal-weight `real_world` paths. AVK refuses
risk-neutral paths and unequal weights. Use the arithmetic mean. Average
monthly service units before computing DAC. For life average the two
present values separately before computing the ratio.

**Life account and guarantee.** Start B at Account Value, H at Guarantee
Account and L at Grace Months Elapsed. Use F = Face Amount, f = Premium
Frequency, h = Premium Payment Term, T = Policy Term (Years) and G =
Guarantee Term (Years). Use `Death Benefit Option` to define risk(x) as
F for Increasing or max(0,F − max(0,x)) for Level.

Read the following tables with suffix `_us_universal_life`. Use
`coi_rates` and `guarantee_coi_rates` for c and b at age by sex and
smoking class. Use `premium_patterns` at k and Premium Pattern for p,
and `surrender_charges` at k and Distribution Channel for s.
Take m[f] from `premium_frequency_factors`. Brackets are 1 when true
and 0 otherwise. Amounts below are per policy until multiplied by lives.

```text
X = Planned Premium × m[f] p [M <= 12h] [(M−1) mod (12/f) = 0]
fee = premium_load X + monthly_policy_fee
C = min(B + X, fee + risk(B + X − fee) c/12)
P = B + X − C
i = R − crediting_spread
if crediting_floor_applies: i = max(i, Minimum Credited Rate)
g = (1 + max(−0.99,i))^(1/12)
B <- P g

Y = H + X (1 − guarantee_premium_load) − Guarantee Monthly Charge
Z = Y − risk(Y) b/12
protected = [M <= 12G] [Z > −0.005]
H <- [M <= 12G] Z (1 + guarantee_interest_rate)^(1/12)
L <- L + 1 if a charge went unpaid and protection is absent, else 0
```

Read q from `us_mortality` at age and class. Multiply by Mortality Rating
(default 1) and cap at 1. Use annual w from `guarantee_lapses` when
protected with B(1−s) = 0, otherwise `surrender_rates`, at k and channel.
Set w to zero after 12h if `lapses_after_payment_term` is off.

```text
U = N F
D = N (1 − (1−q)^(1/12))
S = (N−D) (1 − (1−w)^(1/12)) [L < grace_period_months] [M < 12T]
E = D F [B = 0] protected
A_start = N C
A_end = S B s
if Earned_Rate supplied: A_end += N P ((1+Earned_Rate)^(1/12) − g)
N <- max(0,N−D−S) [L < grace_period_months] [M < 12T]
```

S counts voluntary surrenders. Exhaustion without protection gives no E,
even during grace. A surrender value of zero alone is insufficient.
Include all assessments through maturity, even after protection ends.
Start v[0] = 1 separately for each policy and path. Use the ordinary
credited rate even when B is zero. The guarantee account rate only affects H.

```text
v[t] = v[t−1] / g
PVE = mean over paths of sum over policies and months of E v[t]
PVA = mean over paths of sum over policies and months of (A_start v[t−1] + A_end v[t])
Benefit_Ratio = (AccE + PVE) / (AccA + PVA)
Additional_Liability = max(0, Benefit_Ratio AccA − AccE)
```

Recalculate from the whole group's history and revised future amounts at
each valuation. There is no cap on the ratio. At settlement, with no
future service or amounts, report zero for both ratio and liability
regardless of history. Otherwise use zero if both totals are zero.
AVK stops for negative total assessments or zero assessments with benefits.
Check the charges and history. Resolve any remaining case outside this run.
With no future amounts the additional liability is zero.

**Fixed deferred annuity.** Use U = N. Take G and T from Guarantee Period
(Years) and Contract Period (Years). Start i at Credited Rate. Keep it
through 12G. After that, at the first month of each contract year, reset
i to max(Minimum Rate, R − crediting_spread). Hold it between resets.
Use the income mortality and improvement rule above for q at age and sex.
Read annual w and charge s by k and channel from `surrender_rates_us_fixed_annuity`
and `surrender_charges_us_fixed_annuity`. Set s to zero from month 12G.
Take e from row 1 of `guarantee_end_surrenders_us_fixed_annuity` for key G.

```text
gap = max(0,R − i − rate_threshold)
w = min(surrender_rate_maximum, w + rate_response gap max(0,1 − charge_deterrent s))
D = N (1 − (1−q)^(1/12))
S = (N−D) (1 − (1−w)^(1/12) (1 − e [M = 12G])) [M < 12T]
N <- max(0,N−D−S) [M < 12T]
```

**DAC and files.** Sum U over policies each month. Apply the undiscounted
DAC calculation above separately to existing policies and sales. For example,
one contract with 90 opening DAC, 10 added and one month of service used
out of two equal months leaves 50.

The rule for [more exits than expected](#more-exits-than-expected) applies here too.

In `us_gaap_closing.csv` read the key, Date, Policies, Paths, Account_Balance,
DAC and Note. Life also gives AccE, AccA, PVE, PVA, Benefit_Ratio and
Additional_Liability and Margin_Included. Keep the policy snapshot with its identifiers,
durations, contract terms and opening account states for the next run.

The movement file uses the same signed steps, rounding and DAC calculation
as above. Read one row per balance. Reproject the opening policies with
today's assumptions and paths from step 1. Recalculate the opening guarantee
with opening AccE and AccA. Put the change in Assumptions. Use that revised
ratio p for the following steps on existing business.

* For Account_Balance add Deposits and Interest. Subtract Charges and Account_Exits.
  Exits already include the part kept as a surrender charge.
* For Additional_Liability start with the revised amount W. For each month
  add p(Charges + J) to Assessments, subtract Excess in Benefits and add
  (W + p Charges)(g−1) to Interest. Carry W = (W + p Charges)g + p J − Excess
  without a monthly floor.
* Experience brings each roll to the remeasured closing for existing contracts.
  New_Business is the full closing less that existing closing, including any
  change in the group ratio. Sum all signed movements with Opening for
  Closing_Locked. Discount_Rate is zero. Closing_Current equals Closing_Locked.
