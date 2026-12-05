# Participating endowment (PARTICIPATING)

PARTICIPATING values a with-profits endowment written in a participating fund. The
guarantee is the sum assured plus the reversionary bonus already vested; the bonus
compounds each year, an interim bonus covers deaths between declarations, and a terminal
bonus on top of vested bonus is paid at claim but is never guaranteed. Surrender pays the
higher of a guaranteed and a special surrender value. A policy that stops paying after
the regime's paid-up years becomes reduced paid-up and keeps its vested bonus. Surplus is
shared 90:10 between policyholders and shareholders: the shareholder transfer is one-ninth
of what policyholders receive. An asset share records what each policy has earned.

**Status.** The `Valuation` product projects cashflows, reserves, the participating
fund, shareholder profit and market-consistent embedded value before TVOG on three
bases. Bonus supportability and the supplied scenario library are P3. IFRS 17
and stress capital are P4.

Run the invented demo:

```powershell
uv run avk demo generate "$HOME\avk-work\demo-par" --product PARTICIPATING --count 10000 --seed 209
uv run avk check "$HOME\avk-work\demo-par\valuation.json"
uv run avk run "$HOME\avk-work\demo-par\valuation.json"
```

PARTICIPATING supports the `Valuation` run type. Other run types fail with
`PARTICIPATING supports the Valuation run type only`. The bases are `reserving`, `be`
(best estimate) and `mc` (market consistent).

## Policy table `policies_par`

One row per policy. Every column is required and no value is defaulted; only Revival
Date may be empty, and only when the policy is not revived.

| Group | Column | Type and rule |
|---|---|---|
| Keys | Policy Number | text, unique |
| | Product Code | `PARTICIPATING` |
| | Product Variant | a key of `par_variants` (exact: no trimming or case folding) |
| | Valuation Date | date, equal to the run's |
| Contract | Policy Start Date | date, not after the valuation date |
| | Policy Term (Years) | integer |
| | Premium Payment Term (Years) | integer: the term, or a limited term the variant offers below it |
| | Premium Frequency | 1, 2, 4 or 12 instalments a year |
| | Annualised Premium | amount before the modal factor |
| | Sum Assured | basic sum assured |
| | Distribution Channel | nonnegative integer; keys `lapse_rates_par` and `commissions_par` |
| | Currency | text, one per run |
| Life | Date of Birth | date |
| | Age at Policy Start | integer, age last birthday at the start date |
| | Gender | `M` or `F` |
| | Smoking Status | `NS` or `S` |
| | Underwriting Class | nonnegative integer (carried, not read) |
| | EMR | positive multiple of the table mortality |
| | Flat Extra | nonnegative extra mortality, per mille of sum at risk a year |
| | Flat Extra Term (Years) | nonnegative integer |
| Status | Policy Status | see [status codes](#status-codes) |
| | Status Date | date the current status began |
| | Revival Date | date of revival; required for status 2, empty otherwise |
| | Paid Up Sum Assured | status 1: Sum Assured x Instalments Paid / instalments payable; otherwise 0 |
| History | Premiums Paid To Date | Instalments Paid x instalment |
| | Instalments Paid | nonnegative integer |
| | Vested Reversionary Bonus | amount at the valuation date |
| | Opening Asset Share | amount at the valuation date |
| | Asset Share Scaling | positive; 1 unless the opening asset share was deliberately scaled (audit only) |
| IFRS 17 | Portfolio | text |
| | Issue Cohort | integer year |
| | Profitability Group | 0, 1 or 2 |
| | Transition Approach | 0, 1 or 2 |
| | Measurement Model | `VFA` |
| | Legal Entity | text |

Derived quantities:

- **Duration in months**: whole months from Policy Start Date to the valuation date, less
  one when the valuation day of the month comes before the start day. A policy written on
  the valuation date has duration 0 (UNIT_LINKED counts the start month as 1).
- **Instalment gap**: `12 / Premium Frequency` months; the instalment is
  `Annualised Premium x modal factor / Premium Frequency`; instalments payable are
  `Premium Frequency x Premium Payment Term`.
- **Instalments due to date**: `min(ceil(duration / gap), instalments payable)`; the
  premium for policy month `m` falls due at the start of that month.

### Status codes

| Code | Meaning | History rule |
|---|---|---|
| 0 | In force: premium paying, or fully paid under a limited premium term | Instalments Paid equals the instalments due to date |
| 1 | Reduced paid-up: no further premiums or reversionary bonus | Fewer instalments than due; at least the regime's paid-up years of premiums; Paid Up Sum Assured as above |
| 2 | Revived: projected as in force; the arrears were settled and bonuses for the unpaid years attach | Instalments Paid equals the instalments due; Status Date is when premiums first went unpaid; revived within the regime's revival years |

## Validation

The run checks the policy rows before preparation and the product tables before any
policy uses them. An invalid record is rejected, never dropped: the error names the table,
the rule and up to five failing Policy Numbers, for example
`policies_par: Age at Policy Start must lie within the variant's entry ages (min_entry_age to max_entry_age) (1 policy(ies): AGE0000001)`.

Row rules: required columns and values; numbers finite; dates parse; Policy Number
unique; Product Code; one Currency; Gender, Smoking Status and Measurement Model codes;
integer and code columns; amounts nonnegative; EMR and Asset Share Scaling positive; Age
at Policy Start agrees with the dates; Revival Date present exactly for status 2;
Valuation Date equals the run's; Policy Start Date <= Status Date <= valuation date;
Status Date <= Revival Date <= valuation date; no policy matured before the valuation date.

Eligibility and status rules (against the variant and the regime):

| Rule | Message starts |
|---|---|
| Variant exists | `Product Variant must exist in par_variants` |
| Entry age | `Age at Policy Start must lie within the variant's entry ages` |
| Maturity age | `Age at Policy Start plus Policy Term (Years) must not exceed the variant's max_maturity_age` |
| Term | `Policy Term (Years) must lie within the variant's terms` |
| Premium term | `Premium Payment Term (Years) must equal the term or a limited term the variant offers below it` |
| Minimum sum assured | `Sum Assured must be at least the variant's min_sum_assured` |
| Minimum premium for the mode | `Annualised Premium must be at least the variant's minimum for the premium mode` |
| Premiums paid | `Premiums Paid To Date must equal Instalments Paid x instalment` (1e-9 relative plus 0.01) |
| Instalments paid | `Instalments Paid must equal the instalments due to date for Policy Status 0 and 2, and be fewer for Policy Status 1` |
| Paid-up years | `a paid-up policy (Policy Status 1) must have paid the regime's paid_up_years of premiums` |
| Paid-up sum assured | `Paid Up Sum Assured must equal Sum Assured x Instalments Paid / instalments payable for Policy Status 1 and be 0 otherwise` |
| Revival period | `a revived policy (Policy Status 2) must be revived within the regime's revival_years of its Status Date` |
| New business | `a policy at duration 0 carries no Vested Reversionary Bonus or Opening Asset Share` |

Table rules: every field obeys its range below; `variant_id` and `regime_id` are unique;
every variant's regime exists; `par_bonus_rates` has exactly the variants; the year-keyed
tables have exactly the variant or regime ids; minimum ages and terms do not exceed the
maximums; limited terms lie below `max_term`; the death-multiple band ages increase;
`shareholder_fraction = (1 - policyholder_share) / policyholder_share` within 1e-12; the
GSV scale holds the prescribed years; the bonus scales cover every completed year up to
`max_term` and are nil below `terminal_bonus_first_year`; fund-mix weights sum to 1
within 1e-12; and `par_fund_curves.par_fund_return` equals the fund mix's expected net
return every year.

## Product and regulation tables

| Logical table | Format | Key | Content |
|---|---|---|---|
| `par_variants` | `avk_ul_keyed_v1` | Product Variant | eligibility limits, modal factors, bonus features |
| `par_bonus_rates` | `avk_ul_keyed_v1` | Product Variant | reversionary rate per basis and the switches |
| `par_regulation` | `avk_ul_keyed_v1` | regime code | prescribed constants |
| `par_fund_mix` | `avk_ul_keyed_v1` | asset class | the participating fund's asset mix |
| `par_bonus_scales` | `avk_ul_year_key_v1` | completed policy years from 1; `variant_id` | terminal bonus scales |
| `par_gsv_scales` | `avk_ul_year_key_v1` | policy year; `regime_id` | prescribed GSV rates of premiums |
| `par_declared_rates` | `avk_calendar_key_v1` | declaration (calendar) year; `variant_id` | historic declared reversionary rates |
| `par_fund_curves` | `avk_curves_v1` | projection year | `par_fund_return`, `expense_inflation_add` (annual) |
| `par_spot_rates` | `avk_curves_v1` | term in whole years | `risk_free`, `ifrs17` annual spot rates |
| `lapse_rates_par` | `avk_lapse_v1` | policy year, channel | annual discontinuance; the last year is the ultimate rate |
| `commissions_par` | `avk_commission_v1` | policy year, channel | commission as a fraction of premium |
| `mortality`, `interest_rates`, `product_parameters` | shared | | as for the other products |

Scales are contract data: an experience assumption never changes them. The terminal
scales are read by completed years with the axis clamped at both ends (completed year 0
reads year 1, which validation requires to be nil). The GSV premium rate for policy year
`y` of a term of `n` years is the scale's value for `y <= gsv_prescribed_years`,
`gsv_final_rate` in the last `gsv_final_years` years, and a straight line between the
last prescribed rate and the final rate otherwise. The surrender value of vested bonus is
nil before `bonus_sv_first_year` and grades linearly from `bonus_sv_start_rate` to
`bonus_sv_maturity_rate` at maturity.

## Fields

### `par_variants`

| Field | Allowed | Meaning |
|---|---|---|
| variant_id | integer >= 0 | Unique integer key of the variant; keys the year-keyed scales |
| regime_id | integer >= 0 | Regulatory regime (`regime_id` of `par_regulation`) |
| benefit_form | 1 | 1 endowment: benefit on death in the term and on survival to it |
| min_entry_age | integer >= 0 | Minimum age at entry, last birthday |
| max_entry_age | integer >= 0 | Maximum age at entry, last birthday |
| max_maturity_age | integer >= 0 | Maximum age at maturity: entry age plus term at most this |
| min_term | integer >= 1 | Minimum policy term, years |
| max_term | integer >= 1 | Maximum policy term, years |
| limited_ppt_1 | integer >= 0 | A limited premium payment term offered, years; 0 when the slot is unused |
| limited_ppt_2 | integer >= 0 | A limited premium payment term offered, years; 0 when the slot is unused |
| limited_ppt_3 | integer >= 0 | A limited premium payment term offered, years; 0 when the slot is unused |
| limited_ppt_4 | integer >= 0 | A limited premium payment term offered, years; 0 when the slot is unused |
| min_sum_assured | >= 0 | Minimum basic sum assured |
| min_premium_annual | >= 0 | Minimum annualised premium, annual mode |
| min_premium_half_yearly | >= 0 | Minimum annualised premium, half-yearly mode |
| min_premium_quarterly | >= 0 | Minimum annualised premium, quarterly mode |
| min_premium_monthly | >= 0 | Minimum annualised premium, monthly mode |
| modal_factor_annual | > 0 | Modal factor of the annual mode, applied to the annualised premium before it is divided into instalments |
| modal_factor_half_yearly | > 0 | Modal factor of the half-yearly mode, applied to the annualised premium before it is divided into instalments |
| modal_factor_quarterly | > 0 | Modal factor of the quarterly mode, applied to the annualised premium before it is divided into instalments |
| modal_factor_monthly | > 0 | Modal factor of the monthly mode, applied to the annualised premium before it is divided into instalments |
| interim_bonus_on | 0, 1 | 1 an interim bonus is paid on death between declarations |
| terminal_bonus_first_year | integer >= 1 | First completed policy year at which terminal bonus is payable |
| bonus_sv_first_year | integer >= 1 | First completed policy year with a surrender value of bonus |
| bonus_sv_start_rate | >= 0, <= 1 | Surrender value of vested bonus at its first completed year |
| bonus_sv_maturity_rate | >= 0, <= 1 | Surrender value of vested bonus at maturity |
| ssv_basis | 0, 1, 2 | Special surrender value: 0 asset share, 1 present value of paid-up benefits, 2 the greater of the two |

### `par_bonus_rates`

| Field | Allowed | Meaning |
|---|---|---|
| rate_reserving | >= 0, < 1 | Reversionary bonus rate projected on the reserving basis (valuation bonus rate) |
| rate_be | >= 0, < 1 | Reversionary bonus rate projected on the best-estimate basis (declared rate) |
| rate_be_derived | >= 0, < 1 | Externally calculated best-estimate rate. Required for all variants in the file when any variant uses bonus mode 1. |
| rate_mc | >= 0, < 1 | Reversionary bonus rate projected on the market-consistent basis |
| payout_target | > 0 | Aimed-for payout at maturity as a multiple of the asset share then |
| bonus_mode | 0, 1 | 0 the declared rate (`rate_be`); 1 the derived supportable rate |
| estate_absorbs | 0, 1 | Who bears the cost of guarantee: 0 the shareholder, 1 the estate |
| coverage_unit_basis | 0, 1 | IFRS 17 coverage units: 0 sum assured on death plus vested bonus, 1 total benefit including expected terminal bonus |

### `par_regulation`

| Field | Allowed | Meaning |
|---|---|---|
| regime_id | integer >= 0 | Unique integer key of the regime; keys `par_gsv_scales` |
| death_multiple_1 | > 0 | Minimum death benefit multiple of AP, entry ages below band 2 |
| death_multiple_age_2 | integer >= 1 | Entry age from which band 2 applies |
| death_multiple_2 | > 0 | Minimum death benefit multiple of AP, band 2 |
| death_multiple_age_3 | integer >= 1 | Entry age from which band 3 applies |
| death_multiple_3 | > 0 | Minimum death benefit multiple of AP, band 3 |
| death_premium_floor | > 0 | Minimum sum assured on death as a multiple of premiums paid |
| paid_up_years | integer >= 0 | Years of premiums after which a policy acquires a paid-up value |
| revival_years | integer >= 0 | Years from the first unpaid premium within which revival is allowed |
| policyholder_share | > 0, <= 1 | Policyholders' share of distributed surplus |
| shareholder_fraction | >= 0, <= 1 | Shareholder transfer as a fraction of the policyholder distribution |
| solvency_factor_reserve | >= 0, <= 1 | Required solvency margin, factor on the reserve |
| solvency_factor_sum_at_risk | >= 0, <= 1 | Required solvency margin, factor on the sum at risk |
| control_level | >= 1 | Control level of solvency, a multiple of the required margin |
| reserve_floor | >= 0 | Floor under the policy reserve (zero: no negative reserves) |
| gsv_prescribed_years | integer >= 1 | Policy years whose GSV premium rate the scale prescribes |
| gsv_final_rate | >= 0, <= 1 | GSV premium rate in the final policy years |
| gsv_final_years | integer >= 1 | Number of final policy years at the final GSV rate |

### `par_fund_mix`

| Field | Allowed | Meaning |
|---|---|---|
| weight | >= 0, <= 1 | Weight of the asset class in the participating fund |
| expected_return | > -1 | Expected annual return of the asset class, gross of investment expense |
| volatility | >= 0 | Annual volatility of the asset class (documentation; P3 reads it) |
| is_equity | 0, 1 | 1 equity: the equity stress and the scenario conversion use its weight |

### `par_bonus_scales`

| Field | Allowed | Meaning |
|---|---|---|
| terminal_in_force | >= 0, <= 1 | Terminal bonus rate on vested bonus, in-force policies |
| terminal_paid_up | >= 0, <= 1 | Terminal bonus rate on vested bonus, paid-up policies |

### `par_gsv_scales`

| Field | Allowed | Meaning |
|---|---|---|
| premium_rate | >= 0, <= 1 | GSV rate of total premiums paid, prescribed years |

### `par_declared_rates`

| Field | Allowed | Meaning |
|---|---|---|
| declared_rate | >= 0, < 1 | Reversionary bonus rate declared for the calendar year |

## Regimes

`par_regulation` holds one row per regime; a variant names its regime by `regime_id`.
The demo regime `IRDAI_2024` (regime_id 0) carries the values below as the maintainer read
the Indian regulations of 2024. Re-verify each against the primary text before relying on
it.

| Constant | Field | Demo value | Status |
|---|---|---|---|
| Minimum death benefit, multiple of annualised premium | death_multiple_1..3 | 7 at every entry age | Unverified: an age split may apply; add it as band data if confirmed |
| Minimum sum on death, multiple of premiums paid | death_premium_floor | 1.05 | Cited |
| Years of premium before a paid-up value | paid_up_years | 2 | Cited |
| Revival period | revival_years | 5 | Cited |
| Policyholders' share of surplus | policyholder_share | 0.9 | Cited |
| Shareholder transfer per unit distributed | shareholder_fraction | 1/9 | Cited (follows from the share) |
| Solvency margin factor on reserves | solvency_factor_reserve | 0.04 | Requires validation |
| Solvency margin factor on sum at risk | solvency_factor_sum_at_risk | 0.003 | Requires validation |
| Control level of solvency | control_level | 1.5 | Cited |
| Floor under negative reserves | reserve_floor | 0 | Cited |
| GSV rates, policy years 1 to 7 | `par_gsv_scales` | 0, 30%, 35%, 50%, 50%, 50%, 50% | Cited; the schedule boundaries require validation |
| GSV in the final two years | gsv_final_rate, gsv_final_years | 90%, 2 | Cited; the grading in between is a company scale |

## Rates, parameters and scenario variables

Bonus rates are inputs, one per basis (`par_bonus_rates`): `rate_reserving` (the valuation
bonus rate), `rate_be` (the declared rate) and `rate_mc` (the market-consistent rate). A
separate calibration run will solve for them; the projection never iterates on the rate.
The switches `bonus_mode`, `payout_target`, `estate_absorbs` and `coverage_unit_basis`
sit with them, and `ssv_basis` with the variant.

Scenario variables, each monthly effective, zero at step 0 (`lag` one month):

| Variable | Source | Meaning |
|---|---|---|
| `roi`, `vroi`, `reference_forward` | `interest_rates` | as for the other products |
| `par_fund_return` | `par_fund_curves` | the participating fund's return net of investment expense; deterministically `(1 + sum of weight x expected_return - investment_expense)^(1/12) - 1` |
| `expense_inflation_add` | `par_fund_curves` | addition to expense inflation (zero centrally); annual equivalent `(1 + x)^12 - 1` |

The central asset share earns the net expected return of the fund mix. The
best-estimate asset share earns the selected `par_fund_return` path. The
market-consistent asset share earns risk-free forwards implied by the discount
factors in `par_spot_rates`. Risk-free spots are interpolated linearly between
whole-year terms and held flat before the first term. The central and market-consistent
returns are independent of the selected fund-return path.

Product parameters (column `PARTICIPATING` of `product_parameters`): mortality
(`mortality_experience_pct`, `female_setback_years`, `smoker_loading`,
`reserving_margin_mortality`); discontinuance (`paid_up_surrender_rate`, `cash_take_up`,
`reserving_margin_lapse`, signed); expenses (`acquisition_expense_fixed`,
`acquisition_expense_pct_ap`, `maintenance_expense_pa`, `claim_expense`,
`expense_inflation`, `pricing_expense_uplift`, `reserving_margin_expense`,
`reserving_margin_inflation`); economics and value (`valuation_rate`,
`investment_expense`, `tax_rate`, `hurdle_rate`, `ifrs17_coc_rate`,
`ifrs17_ra_discount_rate`, `contingency_rate`, `ssv_comparator_rate`,
`opening_estate_per_policy`, `opening_estate_pct_reserve`, `nh_capital_flat`,
`nh_capital_ratio`, `historic_fund_return`);
stresses (`stress_mortality_level`, `stress_mortality_catastrophe`, `stress_lapse_up`,
`stress_lapse_down`, `stress_expense_level`, `stress_expense_inflation`, `stress_equity`,
`stress_interest_up`, `stress_interest_down`).

Mortality reads the `Male` column of the shared `mortality` table; females are set back by
`female_setback_years` (the prepared field `Mortality_Column` is 0 for every policy).

## Model points

Prepared fields (formulas read `self.policy.<name>`): Variant_Id, Regime_Id,
Duration_in_Months, Age_at_Entry, Gender_Code (0 M, 1 F), Smoker_Code (0 NS, 1 S),
Mortality_Column, Distribution_Channel, Policy_Term, Premium_Payment_Term,
Policy_Term_Months, Premium_Term_Months, Premium_Frequency, Instalment_Gap, Modal_Factor,
Annualised_Premium, Instalment_Premium, Instalments_Payable, Sum_Assured, EMR, Flat_Extra,
Flat_Extra_Term_Months, Policy_Status, Is_Paid_Up, Is_Revived, Paid_Up_Sum_Assured,
Paid_Up_Proportion, Premiums_Paid_To_Date, Instalments_Paid, Vested_Bonus,
Opening_Asset_Share, Asset_Share_Scaling and Death_Benefit_Multiple (the regime's band
for the entry age); `V_<field>` for every variant field except the ids, `B_<field>` for
every bonus-rate field, `R_<field>` for every regulation field except the id and the
death-multiple bands, and `F_equity_weight`, `F_expected_return` (gross of the investment
expense) from the fund mix.

## Clocks, flags and outputs

Projection step `t` counts months from the valuation date; step 0 carries no cashflow.
The policy month is `m = duration + t`; the policy year is `(m - 1) // 12 + 1` (0 at
`m = 0`); completed years are `m // 12`; attained age is the entry age plus
`max(0, (m - 1) // 12)`. Flags: in projection (`0 < m <= term months`), premium due
(`t > 0`, `m` within the premium term, `(m - 1) % gap = 0`, not paid-up at the
valuation date), bonus vests (`t > 0`, `m > 0`, `m % 12 = 0`, `m` within the term, not
paid-up) and maturity (`m` = term months).

The valuation files include `time_in_projection`, `time_premium_due`, `time_bonus_vests`
and `time_maturity`. The aggregate file gives monthly counts and the seriatim
file records each policy's flags at valuation.

## Projection engine

Vested reversionary bonus compounds on the basic sum assured and opening vested
bonus. Interim bonus on death uses the elapsed months since the last anniversary,
and terminal bonus uses the completed-year scale. The death sum assured includes
the contractual floors on annualised premium and cumulative premiums.

Deaths occur on opening lives. Discontinuances on survivors can lapse without
value, surrender for cash or transfer to the paid-up population. After the
premium payment term, active lives use the monthly paid-up surrender rate.
Reduced sums assured and vested bonus roll forward with surviving paid-up lives
and new conversions. Maturity settles the remaining lives.

The backward unit guarantee values later deaths, maturities and the contractual
surrender portion of vested bonus. Multiplying by this month's vesting gives the
declaration cost per active policy. The shareholder transfer is one-ninth of the
policyholder cost and the total fund cost is the policyholder cost divided by 0.9
under the demo regime.

Guaranteed surrender value combines the premium and bonus scales and uses
best-estimate vested bonus on all bases. Special surrender value uses the
claim-point asset share, the discounted paid-up benefit or the greater of those
amounts, according to the variant. The higher of the guaranteed and special
amounts is payable.

The asset share adds premium, deducts commission and expenses, and allocates the
net cost of exits, claim expenses, shareholder transfer and cost of capital across
survivors. The remaining balance earns investment return after tax. Asset shares
close to zero at maturity. The central path uses best-estimate decrements,
expenses, active benefits and shareholder transfer. The market-consistent path
uses best-estimate decrements and expenses with its own active benefits and
transfer. Each calculates surrender at its own claim point.

In Python, `avk.model.executor.project` with `OutputRequest(diagnostics=True)`
returns the monthly policy grids with a basis suffix on basis-specific columns.

## Cashflows and gross premium valuation

Premiums, commission, acquisition expenses and maintenance expenses fall at the
start of the month. The valuation accumulates their net amount for one month at
the discount rate, then adds death, maturity and surrender benefits, claim
expenses and the shareholder bonus transfer. Two calculations value future net
outgo at each month-end. One rolls the liability back month by month and the
other sums discounted flows using the basis's discount factors.

| Basis | Discount rate | Expense cashflows | Surrender values |
|---|---|---|---|
| Reserving | Flat valuation rate | Expense level and inflation margins | Central asset-share path |
| Best estimate | Expected net fund return, including an interest shift when applied | Experience costs, level stresses and inflation inputs | Selected asset-share path |
| Market consistent | Monthly forwards from the risk-free spot curve | Base expense levels and inflation | Market-consistent asset-share path |

The gross premium valuation (GPV) discounts next month's net outgo and held
reserve. The held reserve per policy is the largest of that raw GPV, the
regime's minimum, the surrender value and, for policies paid-up at valuation,
the present value of paid-up benefits. The reserve closes at maturity. The
reserving surrender value comes from the central asset-share path, so changing
the selected fund-return path leaves the reserve unchanged.

| Reserve floor code | Binding component |
|---:|---|
| 0 | Reserve closed |
| 1 | Raw GPV |
| 2 | Surrender value |
| 3 | Paid-up value |
| 4 | Regime minimum, zero in the demo |

The floor adjustment is held reserve less raw GPV, both weighted by reserving
lives. Rolling the held reserve forward gives next month's held reserve plus
that floor adjustment with one month's valuation interest.

## Fund, estate and shareholder profit

The fund starts with policy asset shares and the estate. Each policy's opening
estate is `opening_estate_per_policy + opening_estate_pct_reserve × opening reserve`.
The portfolio estate sums those amounts. The fund assets roll forward with fund
cashflows and the after-tax fund return. The estate earns the same return and
absorbs the maturity shortfall and costs left when the surviving population closes.
With `estate_absorbs = 0`, the shareholder pays the maturity guarantee shortfall
into the fund and charges it to profit. The remaining settlement costs stay in
the estate.

Monthly surplus is opening reserve plus fund earnings, less best-estimate net
outgo and closing reserve. The analysis attributes it to mortality, surrender and
lapse, maturity, expenses and premiums, investment, shareholder transfer and
release of reserve floors. A residual records the difference from the sum of
these sources.

The required solvency margin uses the held reserve and the floored sum at risk.
Sum at risk includes the vested bonus in the guaranteed death amount and excludes
terminal bonus. The demo uses a reserve factor of 4%, a sum-at-risk factor of 0.3%
and a capital control level of 150%. These illustrative factors have unverified
regulatory applicability. Capital held is the margin at the control level,
weighted by best-estimate surviving lives, including at step 0.

Shareholder profit starts with the best-estimate bonus transfer and fund earnings
on opening capital, after any shareholder guarantee charge. A loss is carried
forward and used against later positive profit. Tax is payable only on positive
profit after relief. The model carries losses without expiry. The contingency
appropriation is a share of positive after-tax profit. Distributable profit
deducts the increase in capital held, and its present value at the hurdle rate
is traditional value of in force.

## Market-consistent embedded value

The present value of future profit (PVFP) discounts after-tax shareholder
transfers on the market-consistent basis. Tax on risk-free earnings and
investment expense on opening capital give the frictional cost. The cost of
residual non-hedgeable risk (CRNHR) applies `ifrs17_coc_rate` to the opening
non-hedgeable capital, in monthly instalments. Step-one capital is
`nh_capital_flat + nh_capital_ratio × driver(1)`. The driver is the sum of
reserve and floored sum at risk, weighted by market-consistent lives, and later
capital runs off in proportion to it. The invented demo uses a 5% ratio and a
flat amount of zero.

VIF before TVOG equals PVFP less friction and CRNHR. MCEV before TVOG adds
adjusted net worth, represented by opening held capital. Opening capital plus
discounted movements less discounted risk-free earnings equals discounted
terminal capital. The direct build discounts actual shareholder cashflows and
ties to adjusted net worth plus PVFP less friction and discounted terminal
capital. It is calculated before risk charges. Reconciliation follows the live
valuation formulas, where TVOG enters VIF once. The after-TVOG values are P3.

## Valuation files and checks

The monthly aggregate contains `decrements_*` and `cashflows_*` on the
`_reserving`, `_BE` and `_MC` layers. The BE layer carries the fund and profit
signature, and `MCEV_*` supplies the market-consistent value and capital flows.
Book ratios divide held amounts by the corresponding surviving population and
are undefined once that population reaches zero. The optional detail export
gives policy-by-month values on the same layers.

Step-zero seriatim includes reserve and floor code, surrender value and binding
code (0 unavailable, 1 guaranteed, 2 special), asset share, both liabilities,
required margin, capital, traditional VIF, PVFP, frictional cost, CRNHR, VIF and
MCEV before TVOG, sum at risk, annualised premium, sum assured, first special
surrender crossover and vested bonus. VNB before TVOG is populated for policies
written at valuation.

The structural checks reconcile timing, liabilities, reserve roll-forward,
fund assets to asset shares plus estate, the 90:10 transfer, the surplus analysis,
the tax loss account and the two capital identities. Reserve adequacy against
best-estimate liability (P5) and the minimum of the estate path (P9) are product
checks. The public demo uses a 25% opening reserve allocation in addition to the
flat amount to keep the aggregate estate positive on its deterministic path.

## Demo

`avk demo generate --product PARTICIPATING` writes `policies.csv`, `valuation.json` and
`invalid_policies.csv` (one record per eligibility rule, named by no configuration). Two
invented variants, `PAR_ENDOWMENT` and `PAR_ENDOWMENT_PLUS`, share the `IRDAI_2024`
regime. The first twenty policies are fixed archetypes: new business, the 105% and 7x
floors, completed years either side of the terminal bonus threshold, limited pay after
its term, paid-up early and late, an 18-month duration, the special surrender value
crossover, maximum entry age, minimum age with maximum term, monthly, half-yearly and
quarterly modes, asset shares scaled below and above the guarantee, and a revival. The
rest are random within the eligibility limits. Opening vested bonus compounds the declared
rate of each anniversary's calendar year; the opening asset share accumulates premiums net
of commission and expenses at `historic_fund_return`. Every value is invented.

## Not modelled

Simple reversionary bonus, single premium, money-back benefits, whole life, cash bonus,
riders, policy loans, revival as a projected decrement, free look, grace periods and the
suicide exclusion.
