# Participating endowment (PARTICIPATING)

PARTICIPATING values a with-profits endowment written in a participating fund. The
guarantee is the sum assured plus the reversionary bonus already vested; the bonus
compounds each year, an interim bonus covers deaths between declarations, and a terminal
bonus on top of vested bonus is paid at claim but is never guaranteed. Surrender pays the
higher of a guaranteed and a special surrender value. A policy that stops paying after
the regime's paid-up years becomes reduced paid-up and keeps its vested bonus. Surplus is
shared 90:10 between policyholders and shareholders: the shareholder transfer is one-ninth
of what policyholders receive. An asset share records what each policy has earned.

The `Valuation` run projects cashflows, reserves, the participating fund,
shareholder profit and market-consistent embedded value on three bases.
`IFRS17` measures the contracts under the variable fee approach.
`StressCapital` revalues the best-estimate liability under nine configured
demo stresses. The supplied scenario library supports maturity cost analysis
and TVOG.

Run the invented demo:

```sh
uv run avk demo generate "$HOME/avk-work/demo-par" --product PARTICIPATING --count 10000 --seed 209
uv run avk check "$HOME/avk-work/demo-par/valuation.json"
uv run avk run "$HOME/avk-work/demo-par/valuation.json"
```

The demo folder also holds `measurement.json` (`IFRS17`) and `capital.json`
(`StressCapital`); run them the same way with a single path. The bases are `reserving`, `be` (best
estimate) and `mc` (market consistent).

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
| coverage_unit_basis | 0, 1 | IFRS 17 quantity of service. Basis 0 uses sum assured on death plus vested bonus. Basis 1 uses the maturity benefit. |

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
| volatility | >= 0 | Annual volatility of the asset class for use with an external path generator |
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
bonus rate), `rate_be` (the declared rate) and `rate_mc` (the market-consistent rate).
`avk par calibrate` solves for the rates outside the projection.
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
IFRS 17 and two-stage capital (`nf_capital_flat`, `nf_capital_ratio`,
`nsp_threshold`, `stress_capital_source`);
stresses (`stress_mortality_level`, `stress_mortality_catastrophe`, `stress_lapse_up`,
`stress_lapse_down`, `stress_expense_level`, `stress_expense_inflation`, `stress_equity`,
`stress_interest_up`, `stress_interest_down`).

The demo generator uses `historic_fund_return` to prepare opening asset shares
and the stress parameters to write `stress-source.json`. A run reads opening
asset shares from the policies and stress factors from its `Stress_Set`.
`pricing_expense_uplift` is retained in the parameter schema for compatibility.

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
file records each policy's flags at valuation. Multi-path valuations can also
write [supportability](#bonus-supportability-and-tvog) and
[annual management actions](#management-actions-and-dynamic-policyholder-behaviour).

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

Guaranteed surrender value combines the premium and bonus scales. The BE
basis uses its projected vested bonus, and the reserving and MC bases use
the static BE vested bonus. Special surrender value uses the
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

### Order and conventions within a month

`A(t)` is the asset share per policy in force at the end of month `t`, `B(t)` the vested
bonus after a declaration in that month, `S` the basic sum assured, `m` the policy
month, and `r(t)` the bonus rate in force after a declaration in that month. Shares of
lives are per life in force at the start of the month, active and paid-up together.

1. **Claim point.** `C(t) = A(t-1) + active share x (premium - commission) - acquisition
   expense - maintenance expense`. It comes before claims, charges and investment
   return. Every surrender value based on the asset share uses `C(t)`.
2. **Death** is paid on the opening bonus:

   ```text
   sum assured on death + B(t-1) x ( 1 + terminal rate )
     + r(t) x ( S + B(t-1) ) x ( (m - 1) mod 12 ) / 12        where the variant has an interim bonus
   ```

   A death in the month of an anniversary therefore gets 11 months of interim bonus at
   the new rate, and not the declaration itself. Maturity is paid on `B(t)`.
3. **Costs** fall on the survivors: `A before return = C(t) - cost / surviving share`, with

   ```text
   cost     =  deaths x ( benefit - C ) + surrenders x ( value - C ) - lapses without value x C
               + claim expenses + shareholder transfer + hurdle_rate / 12 x capital
   capital  =  control_level x ( solvency_factor_reserve x max( C, 0 )
               + solvency_factor_sum_at_risk x max( S + B(t) - C, 0 ) )
   ```

   All deaths and surrenders count with the benefit of an active policy, which has no
   interim bonus if the policy was paid-up at the valuation date. The shareholder
   transfer is `declaration x unit guarantee x active share x shareholder_fraction`.
4. **Return.** `A(t) = A before return x ( 1 + return x ( 1 - tax_rate ) )`.

The unit guarantee `U` of one unit of bonus counts active and paid-up lives `L` together:
`U(t) = [ deaths + maturities + surrenders x bonus scale, all of month t+1, + L(t+1) U(t+1) ]
/ L(t) / ( 1 + discount rate of month t+1 )`, and 1 at maturity.

**Surrender scales.** The premium scale is 0 in policy year 1 and follows the prescribed
table up to `gsv_prescribed_years`. In the last `gsv_final_years` years it is
`gsv_final_rate`. In between it runs in a straight line from the last prescribed rate and
reaches the final rate in policy year `term - gsv_final_years`. The bonus scale is 0
before `bonus_sv_first_year` completed years. From there it runs in a straight line, by
completed years, from `bonus_sv_start_rate` to `bonus_sv_maturity_rate` at the term.

**Discounted paid-up benefit** of an active policy: its reduced sum assured plus the
bonus of its guaranteed surrender value, times `V(t)`, the value of 1 paid at the end of
the month of death or at maturity, with best-estimate mortality `q`:
`V(t) = [ q(t+1) + ( 1 - q(t+1) ) V(t+1) ] / ( 1 + ssv_comparator_rate )^(1/12)`.

**Paid-up policies** carry the opening averages of their stock. The reduced sum assured is
`S` times instalments paid over instalments payable, and the premiums that belong to it are
`reduced sum assured / S x Instalments_Payable x Instalment_Premium`. Death pays the higher of
the reduced sum assured and the paid-premium floor on those premiums, maturity the reduced
sum assured, and both add the bonus times `1 + paid-up terminal rate`. Surrender pays the
higher of the guaranteed value on those averages and `C(t) x reduced sum assured / S`. A
policy that becomes paid-up takes the bonus of its guaranteed surrender value with it,
which on the market-consistent basis is the static best-estimate bonus.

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
valuation formulas, where the workbook TVOG enters VIF once.

## Valuation files and checks

The monthly aggregate contains `DECREMENTS_*` and `CASHFLOWS_*` on the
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
written at valuation. The maturity columns
show the best-estimate maturity payout ratio, guarantee cost and smoothing cost
on the selected path.

The structural checks reconcile timing, liabilities, reserve roll-forward,
fund assets to asset shares plus estate, the 90:10 transfer, the surplus analysis,
the tax loss account and the two capital identities. Reserve adequacy against
best-estimate liability (P5) and the minimum of the estate path (P9) are product
checks. The public demo uses a 5% opening reserve allocation in addition to the
flat amount. On the seeded 10,000-policy central run, the aggregate estate
reaches a minimum of INR 821 million in projection month 109.

## IFRS 17 variable fee measurement

`avk run measurement.json` measures the deterministic best-estimate cashflows.
The policyholder participates directly in the fund's surplus. The run reports
asset share weighted by in-force lives as the underlying items, and the
present value of projected shareholder transfers as the entity's share.

Start-of-month cashflows accrue for one month at the best-estimate discount
rate before they are combined with end-of-month items. The resulting net
outgo is discounted using the risk-free forwards implied by
`par_spot_rates.risk_free`. The demo measurement file selects
`Current_Curve: projected` and `RA_Method: projected`. VFA uses the current
curve throughout.

The risk adjustment runs off non-financial capital on the same reserve
plus floored sum-at-risk driver used for CRNHR. Each month's charge applies
`ifrs17_coc_rate / 12` to the opening requirement. The risk adjustment
discounts future charges at the monthly equivalent of
`ifrs17_ra_discount_rate`. The unwind uses that same rate, and the release
reconciles to the month's charge.

- Coverage basis 0 multiplies sum assured on death plus vested reversionary
  bonus by opening lives serviced.
- Coverage basis 1 uses the workbook's maturity benefit. Coverage units are
  zero before maturity, so this basis concentrates CSM release at maturity.

The CSM and loss component accrete at the best-estimate fund return. The
release fraction divides the current month's units by current units plus the
risk-free present value of future units. Expected surrender payments are
the investment component for revenue and expense presentation. The IFRS17
run reports the projected service and finance results by month.

The opening recognition margin is the negative of the sum of FCF and risk
adjustment. For a policy at issue, a negative margin is onerous. A
nonnegative margin of at least `nsp_threshold × Sum Assured` belongs to
`no_significant_possibility`. The default threshold is 1%. The remaining
issues belong to `other`. In-force policies use their supplied profitability
group. The run groups by portfolio, issue cohort and profitability. It
applies the CSM and loss floors to each group's summed margin.

In-force contracts are measured as if first recognised at the valuation date,
as in the workbook, and the run says so in a note. No transition balance is
modelled: the `Transition Approach` field is validated and carried, but no
modified retrospective or fair value CSM is derived from it. The opening
margin of an in-force contract therefore ignores the asset share already
built up, and most long-standing contracts show a loss component close to
their fulfilment cashflows plus risk adjustment. On the seed-209 demo the
in-force cohorts carry a loss component of about INR 22 billion against a CSM
of about INR 75 million, almost all of it on the 2025 issues. Treat in-force
group CSM and loss as a mechanical day-one test, not as transition balances.

The valuation seriatim output carries FCF, risk adjustment, recognition
margin, CSM, loss component and the opening profitability code (0 onerous,
1 no significant possibility, 2 other). The workbook reconciliation uses
live formulas for these balances and for CRNHR, TVOG, VIF and MCEV. Cached
book and group results can differ from the live figures.

## Stress capital

`avk run capital.json` revalues the best-estimate liability under each demo
stress. Each policy's capital for a stress is the positive excess of its
stressed liability over its base liability at step 0. The seriatim report
includes the ten liabilities, nine increases, five modules and three scopes.
The aggregate report sums the policy capital by month.

| Module | Revaluations | Within-module rule |
|---|---|---|
| Mortality | Level multiplier and an absolute catastrophe addition for months 1–12 | Root sum of squares |
| Discontinuance | Up and down multipliers, including paid-up surrender | Maximum |
| Expense | Expense level and expense inflation | Sum |
| Equity | First-month fund loss equal to the equity fall times its weight | Single increase |
| Interest | Parallel up and down shifts to best-estimate and risk-free discount curves | Maximum |

Interest stresses leave the reserving valuation rate fixed. The stress set's
`Module` and `Module_Rule` fields group revaluations before the labelled
correlation matrix is applied. The full scope uses all five modules.
`nonhedgeable` omits interest. `nonfinancial` omits interest and equity.
Each scope reports the sum of module requirements, the diversified
requirement and the difference between the two.

### Use stress capital for risk adjustment and CRNHR

The default `stress_capital_source = 0` sets each step-one requirement to its
flat amount plus its ratio times the month-one driver. The demo's flat amounts
are zero and its ratios are 5%. To use stress-based amounts, export the
step-zero seriatim capital from the first run.

```sh
avk run capital.json --write-policy-capital
```

The Python equivalent is `avk.api.run("capital.json", write_policy_capital=True)`.
Both write `par_policy_capital.csv` in the capital output folder. Use the file
for the same book and valuation date. Set `stress_capital_source = 1` in the
participating parameters and add the file to `Inputs.Replace` in the second
run's configuration.

```json
"par_policy_capital": {"Path": "output/capital/par_policy_capital.csv"}
```

The input has one row per `Policy_Number`, with `Nonfinancial_Capital`
for the risk adjustment and `Nonhedgeable_Capital` for CRNHR. The amounts
must be finite and nonnegative. The kernel treats the exported amounts as
step-one requirements and projects the same driver runoff. `Valuation`
uses them for the opening IFRS 17 and embedded value columns. `IFRS17`
also uses them in its policy and group measurement.

## Scenario library

Generate the participating scenario set from a deterministic valuation file.

```sh
avk scenarios participating valuation.json par-paths.parquet
```

Register the versioned table `par_scenario_paths` (`avk_par_scenario_paths_v1`)
in the run's input table list or `Inputs.Replace`. The demo generator registers
it automatically. Each row needs a unique positive integer `id`, a unique
`name` and one of the following kinds. Leave unused parameters blank.

| `kind` | Parameters | Effect |
|---|---|---|
| `central` | None | Expected fund return net of investment expense. Supply one central path. |
| `equity_shift` | `size` | Annual return shift applied to the equity allocation. |
| `crash` | `size`, `recovery_years` | First-month fund loss equals the equity fall times its weight. The annual return during recovery adds that loss spread over the specified years. |
| `flat` | `size` | Constant annual net fund return. |
| `fixed_income_shift` | `size` | Annual return shift applied to the non-equity allocation. |
| `inflation` | `size`, `expense_inflation_add` | Annual additions to fund return and expense inflation. |

The invented paths use equity return shifts of ?3 percentage points, a 25%
equity fall with four years of recovery, a 4.5% net flat path, non-equity return
shifts of ?1 percentage point, and an inflation path with extra fund return of
0.5 percentage points and extra expense inflation of 2 percentage points.
The library converts annual effective rates to monthly units. Month zero
has zero return and zero expense inflation addition.

The Parquet file retains the central scenario ID in its metadata and gives
each path equal weight. Reuse it by setting the run's `Inputs.Scenarios` to:

```yaml
Source: parquet
Path: par-paths.parquet
Settings:
  Measure: deterministic
```

The library can also take asset-class paths using
`avk.esg.participating.asset_class_to_fund`. Pass an array ordered by path,
month and asset, one weight per asset in the same order, and the annual
investment expense. The conversion annualises each monthly asset return,
weights the annual returns, deducts investment expense, and converts the
result back to a monthly rate.

## Bonus supportability and TVOG

The maturity payout adds contractual sum assured, vested bonus and terminal
bonus. `payout_ratio` divides that payout by the positive claim-point asset share
in the maturity month. `cost_of_guarantee` is the positive shortfall against sum
assured plus vested bonus. `cost_of_smoothing` is the signed balance between
the payout and asset share after allowing for that shortfall. These three
seriatim values describe an individual maturity. When the projection ends
before maturity the maturity values are zero. P10 counts the policies with
positive maturity asset share whose ratio lies within 0.15 of their target.
For a reduced paid-up contract, the workbook-parity diagnostic uses the original
sum assured and frozen vested bonus. Paid-up ratios are therefore reported
separately from premium-paying ratios. Actual paid-up settlements use the reduced
sum assured.

A multi-path valuation with a marked central path writes
`PARTICIPATING_supportability.csv`. It has one row per policy and a total row.
It reports each path's guarantee and smoothing cost, their weighted means and
their worst cases. The total-row worst case uses the largest portfolio cost
on a single path. P11 flags policies with zero central guarantee cost and a
positive guarantee cost on another path.

- `TVOG` follows the workbook's simplification. It is the weighted mean of
  the undiscounted maturity guarantee cost less that cost on the central
  path, with each cost expressed per maturing policy.
- `TVOG_DISCOUNTED` weights each maturity guarantee cost by the BE probability
  of reaching maturity and discounts it using the MC risk-free factor to the
  maturity month. It takes the path-weighted mean of those amounts and
  subtracts the corresponding central amount. The maturity probability
  includes active and paid-up lives.

The supportability file reports `VIF_AFTER_TVOG` and `MCEV_AFTER_TVOG` from
their central values. Each deducts `TVOG` once. `TVOG_DISCOUNTED` is a
separate output. The deterministic scenarios illustrate exposure to
guarantee costs.

## Management actions and dynamic policyholder behaviour

Two switches in `par_bonus_rates` apply by variant on the best-estimate
basis. Both take values 0 or 1. The standard demo sets them to 0.
`dynamic_bonus` enables the reversionary bonus rule. `dynamic_lapses` enables
the response to bonus changes and requires `dynamic_bonus = 1`.

At each projected anniversary, the rule compares the previous month's
closing asset share with a reference balance. Both balances start at the
opening asset share and take the same monthly cash movements before earnings.
The reference earns the expected net fund return after investment tax, before
any equity shock. The difference, divided by the sum assured plus vested bonus
before declaration, measures the investment gain or loss relative to the
guarantee it supports.

The target rate is the variant's base rate plus `rule_sensitivity` times that
measure. The base is `rate_be`, or `rate_be_derived` when `bonus_mode = 1`.
The rule clips the proposed change from the held rate to
`[-rule_max_cut, rule_max_rise]`, rounds it to the nearest `rule_rate_step`
with ties towards the higher change, then clips the resulting declaration to
`[rule_rate_floor, rule_rate_cap]`. Both change limits must be whole
multiples of the step, so rounding never exceeds them. The base rate must lie
inside that band.
The new rate applies in the anniversary month and carries through subsequent
interim bonus calculations until the next declaration. The terminal bonus
continues to follow the contractual scale. The demo uses a 10 basis point
step, a 20 basis point cut limit, a 10 basis point rise limit and a 3.85% cap.
The rounding leaves declarations unchanged on the central demo path.

The lapse response uses the difference between the base rate and the rate
held at the end of the preceding month. A cut increases the lapse multiplier
from 1 by `dyn_lapse_cut_slope` times the cut. A rise decreases it by
`dyn_lapse_rise_slope` times the rise. The resulting multiplier stays within
`dyn_lapse_mult_floor` and `dyn_lapse_mult_cap`. The four response parameters
are required in `product_parameters`. The multiplier acts on annual
discontinuance and paid-up surrender before their probability caps and after
the existing lapse stress factor. A month-12 declaration first affects the
month-13 rates.

Reserving and market-consistent calculations use static bonus and decrement
sources. The one exception is a `Guarantees` block of a
[Solvency II run](../solvency-ii.md#the-time-value-of-guarantees), where the bonus
rule answers on each path from `rate_mc`. The best-estimate cost of a declaration also uses expected static
decrements. Calibration solves the base rates with both switches set to 0.
The sensitivity grid uses the configured actions and reports rate trials
outside the enabled rule's band as `rate_out_of_range`. Investment-return
sensitivities move the path and its reference return together.

Actions flow through the best-estimate liabilities, IFRS 17 cashflows and
coverage units, and the liabilities used by StressCapital. They affect
market-consistent embedded value through TVOG. The kernel diagnostics include
the held rate, investment experience, reference asset share and lapse multiplier.

The generated configurations use the same seed-209, 200-policy book and the
same eight paths for both valuations.

```sh
avk demo generate demo-par --product PARTICIPATING --count 200 --seed 209
avk run demo-par/participating_static_paths.json
avk run demo-par/participating_dynamic.json
```

Read the total row of `PARTICIPATING_supportability.csv` in each output folder.
The bonus-only figures use `dynamic_lapses = 0` in the dynamic configuration's
bonus-rate table. Values below are in INR million.

| Controls | Central guarantee cost | Crash guarantee cost | TVOG | Discounted TVOG |
|---|---:|---:|---:|---:|
| Both off | 6.649 | 6.574 | 9.278 | 2.366 |
| Bonus rule on | 6.649 | 6.444 | 0.242 | 0.133 |
| Both on | 6.649 | 6.508 | 0.347 | 0.165 |

A `Valuation` with multiple paths writes `PARTICIPATING_actions.csv` when
any variant in the bonus-rate table enables `dynamic_bonus`. It reports the
whole book, including variants that keep the base rate. The static
configuration produces no actions file. With many paths the run projects
fewer policies per batch, so the report's working grids stay within 256 MiB;
the file's bytes do not depend on the batch size or thread count.

| Column | Meaning |
|---|---|
| `Scenario` | Path ID, in scenario order. |
| `Projection_Year` | Year 1 covers steps 1 to 12, year 2 covers steps 13 to 24, and so on. The last year uses the available months if the horizon ends before its twelfth step. |
| `BE_LIVES_IN_FORCE` | Expected active and reduced paid-up lives at the end of the year. |
| `BASE_BONUS_RATE`, `HELD_BONUS_RATE` | Closing rates for surviving active contracts still within the premium term, including its final month. The weight is closing active lives times (sum assured + closing vested bonus). |
| `CONTRACTS_BELOW_BASE`, `CONTRACTS_ABOVE_BASE` | Integer counts of those contracts whose held rate is strictly below or above their own base rate. |
| `INVESTMENT_EXPERIENCE` | Average investment experience at policy anniversaries with opening active lives, weighted by sum assured plus vested bonus before the anniversary declaration. Includes active contracts beyond their premium term. |
| `LAPSE_MULTIPLIER` | Average across all months of the year, weighted by opening active and reduced paid-up lives in each month. |
| `BE_VESTED_BONUS` | Total closing vested bonus on active and reduced paid-up lives. |

Rates, experience and multipliers are fractions. A weighted average is blank
when its exposure is zero.

## Calibration and sensitivities

```sh
avk par calibrate valuation.json --policy PAR0000001 --bonus-rates-output calibrated.csv
avk par sensitivities valuation.json --policy PAR0000001 --output sensitivity.csv
```

Omit `--policy` to select the first new-business policy. Calibration runs the normal
kernel on one policy per trial, using the BE payout formulas and solving for
the declared rate within [0, 20%]. Each basis uses its own flat fund return for
the solve. The BE path uses the expected net fund return, the reserving path
uses the valuation rate and the MC path uses the risk-free spot for the full
policy term. The output shows the solved rates, payout ratios and target. The
optional updated bonus table keeps the declared BE input and stores the
solved BE rate in `rate_be_derived`. Select bonus mode 1 to use it. The table
also writes the selected variant's solved reserving and MC rates.

Sensitivities report the held reserve, BE liability and payout ratio at
valuation. The bonus grid moves the reserving rate and active BE rate by
?200 to +200 basis points, in 25 bp increments. One-way cases vary terminal
bonus, investment return, equity weight, valuation interest, mortality,
discontinuance, maintenance expense and the reserving discontinuance margin.
Rows outside the valid bonus-rate or scale range have blank values. The
crossing is the lowest projected bonus step at or above the payout target.
The prudence count is the number of projected points with reserve below the
BE liability.

## Demo

`avk demo generate --product PARTICIPATING` writes `policies.csv`, `valuation.json`,
`capital.json` and `measurement.json`. The separate `invalid_policies.csv` illustrates
eligibility failures. Two
invented variants, `PAR_ENDOWMENT` and `PAR_ENDOWMENT_PLUS`, share the `IRDAI_2024`
regime. The first twenty policies are fixed archetypes: new business, the 105% and 7x
floors, completed years either side of the terminal bonus threshold, limited pay after
its term, paid-up early and late, an 18-month duration, the special surrender value
crossover, maximum entry age, minimum age with maximum term, monthly, half-yearly and
quarterly modes, asset shares scaled below and above the guarantee, and a revival. The
rest are drawn within the eligibility limits and priced at issue. The generator
solves for the sum assured that equates the present value of premiums after
commission and expenses with that of the death and maturity benefits.

- The annual effective pricing interest rate is 5%. It allows for investment tax
  and fund costs and leaves a margin against the central return. Pricing uses
  monthly cash flows and assumes the contract continues until death or maturity.
- Premiums follow the modal factor and payment term. The price deducts
  channel-specific commissions, acquisition expenses of INR 3,000 plus 12% of
  annualised premium, maintenance starting at INR 1,000 a year and escalating
  at 4.5%, and INR 2,000 per death claim.
- Mortality uses the demo BE scale, including the female age setback, smoking
  loading, individual rating and any flat extra. The death benefit includes
  the premium multiple and premiums-paid floors. Bonuses use the 3.75% compound
  BE rate and the variant's terminal scale.
- A seeded uniform adjustment of up to 3% in either direction is applied to the
  priced sum assured. The generator rounds to INR 10,000 and applies the variant
  minimum. Opening asset shares keep the existing 0.70 and 1.25 scaling draws.

Opening vested bonus compounds the declared rate of each anniversary's calendar
year. The opening asset share accumulates instalments at a 6% net historical
return after commission, expenses and the net cost of death cover. The cover
reduces at paid-up conversion, and the vested bonus freezes. Every company
value in the demo is invented.

| Variant | Reserving reversionary rate | BE reversionary rate | MC reversionary rate |
|---|---:|---:|---:|
| `PAR_ENDOWMENT` | 2.55% | 3.75% | 3.40% |
| `PAR_ENDOWMENT_PLUS` | 2.30% | 3.75% | 3.05% |

On the seed-209 central run of 10,000 policies, 7,905 of the 8,367
premium-paying policies meet P10. They represent 93.77% of their cohort's
contractual maturity payout weight. The payout-weighted median is 1.0002
against a target of 1.00. The 370 reduced paid-up contracts have a median of
1.6943 on the original-sum-assured diagnostic, with 34 in the band.
The aggregate estate reaches its minimum of INR 1.778 billion at step 0,
equal to 6.96% of the opening held reserve. The opening estate includes
5% of that reserve and INR 50,000 per policy.

## Not modelled

Simple reversionary bonus, single premium, money-back benefits, whole life, cash bonus,
riders, policy loans, revival as a projected decrement, free look, grace periods and the
suicide exclusion. IFRS 17 transition balances (modified retrospective or fair value
approach) for contracts in force at the valuation date.
