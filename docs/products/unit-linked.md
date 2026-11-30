# Unit-linked insurance (UNIT_LINKED)

UNIT_LINKED values unit-linked life insurance: premiums, less charges, buy units in
one or more funds; the policyholder carries the investment risk; cover and other
charges are met by cancelling units. One compiled product covers regular, limited
and single premium designs. Data switches design features on and off: the death
benefit type, the lock-in and Discontinued Policy Fund (DPF), reduced paid-up,
partial withdrawals, loyalty and booster additions, return of charges, a maturity
guarantee and regulatory caps.

**Status.** The first delivery values the units and general fund on three bases.
It reports reserves, the unit and non-unit profit signature, solvency capital and
market-consistent embedded value (MCEV). It includes reduction-in-yield checks,
residual additions and benefit illustrations (P3), scenario summaries, TVOG
and optional dynamic lapse (P4b part 1), and optional top-ups, lifecycle and
systematic transfer strategies, and a highest-NAV maturity guarantee (P6a).
Phase P5 adds StressCapital and IFRS 17 measurement and roll-forward under
the variable fee approach (VFA). P6b adds premium funding, settlement instalments
and pension vesting.
[Compliance tools](unit-linked-compliance.md) · [Stochastic tutorial](../unit-linked-stochastic.md)

Run the invented demo:

```powershell
uv run avk demo generate "$HOME\avk-work\demo-ul" --product UNIT_LINKED --count 10000 --seed 209
uv run avk check "$HOME\avk-work\demo-ul\valuation.json"
uv run avk run "$HOME\avk-work\demo-ul\valuation.json"
```

UNIT_LINKED supports `Valuation`, `StressCapital` and `IFRS17`. The three projection
bases are `reserving`, `be` (best estimate) and `mc` (market consistent).

## Stress capital

Run the generated `capital.json` to use the unit-linked teaching preset. It
combines mortality, catastrophe, lapse, expenses, equity and interest risk.
The engine takes the larger loss across the 39% and 49% equity falls and across
the +1 and −1 percentage-point flat interest shifts. The gains and losses
are calculated per policy. Portfolio capital uses the preset's single
correlation matrix and discounts the 6% annual cost of capital at
`reference_forward`.

Equity applies once to the opening active and paid-up funds before the first
month's transactions, in proportion to each fund's weight in the four equity
asset classes. New premiums buy units after that adjustment. First-month transfers
to funded and settlement units carry the resulting fund values. In the DPF the
fall reduces the return on opening assets and can increase the cost of the
minimum crediting rate. Interest shifts the interest-rate curve on which
market-consistent funds grow and cashflows are discounted. Lapse stresses
change the discontinuance rate, which governs both surrender and premium
cessation.

Own-funds losses come from increases in the market-consistent general fund BEL
per policy, since the unit assets and associated reserve move together. Mass
lapse uses the non-unit surrender payment, including the discontinuance charge
within lock-in. Funded and settling lives have zero non-unit surrender value.
PFB death strain includes the lump sum and the value of the remaining base premiums.
Operational risk, when configured, uses the total liability.
The valuation run continues to calculate factor-based solvency capital and
MCEV cost of residual non-hedgeable risk.

## IFRS 17 measurement and recognition

The illustrated contract identifies the held funds in its terms, passes a
substantial share of their investment performance to policyholders, and has
benefit payments that largely vary with the fund values. The VFA path takes
that assessment as an input and requires `Measurement Model = VFA`.

Measurement uses the market-consistent projection at `reference_forward`
with `mc_fund_return_source = 0`. It measures the maturity guarantee and DPF
floor on a certainty-equivalent path, excluding stochastic time value.
Fulfilment cashflows include external premiums, unit-funded payouts, non-unit
benefits and directly attributable expenses and commission. Partial withdrawals
are start-of-month benefits. External benefits include the PFB lump sum, the funded
maturity and guarantee, settlement instalments and settlement deaths. Charges,
funded premiums, anniversary additions, residual additions and the DPF guarantee
cost are transfers between the unit and general funds.
The IFRS best estimate liability (BEL) equals the sum of the market-consistent
unit reserve and general fund BEL.

The present value of expected charges, discounted at their start- or end-of-month
timing, is reported as `entity_share`. The variable fee equals the underlying
items less the BEL and risk adjustment (RA). Ratio RA applies to death top-ups,
maintenance expenses and claim expenses. For cost-of-capital RA, use the
life-risk-only `solvency_ii_unit_linked_ifrs.yaml` preset, which revalues the
non-unit BEL. Coverage units use in-force fund values across all five states.
Set `ifrs_coverage_units_basis` to 1 to include insurance sum at risk as well.

Groups use Portfolio, Issue Cohort and the three profitability classes.
In-force contracts are measured from the valuation date as a transition
simplification. For each issue month in the reporting period, the recognition
snapshot starts those policies with nil funds and history and credits the
first premium in projection month 1. The snapshot uses their reported fund
elections as issue allocations. A new contract already reported in the DPF
requires issue allocation information that the DPF-only holdings row cannot
supply. The engine raises an input error for that case.

At recognition, positive BEL plus RA creates a loss component and assigns the
contract to the onerous class. Otherwise the surplus establishes the CSM and
a contract with an input class of no significant possibility retains that
classification. VFA uses the current curve for values labelled `locked` in
the common output and accrues recognition interest on the recognition curve.

## IFRS 17 roll-forward

Run the generated `measurement.json` for valuation-date results and
`rollforward.json` for a six-month bridge. Use `Roll_Forward.Opening.Policy_Data`
to supply both `policies_ul` and `policy_funds_ul` at the opening month end.
Use `Opening_Balances` for the carried CSM and loss component by group.

The bridge reports opening balances and movements for new business, interest,
experience, assumption changes and release. The opening current curve governs
interest. The changes in future service use the fulfilment cashflows less the
underlying items, so investment experience can move the CSM through the
expected non-unit margin on the updated fund balance. CSM releases on
the provided share of discounted coverage units. The loss component releases
on the expected outflows and risk adjustment released in the period.

## Timing conventions

Policies mature in the final month of their term. A policy whose term ends in the
valuation month matures at the valuation date, and step 0 holds its maturity value
in the unit reserve.
The policy settles at the end of projection month 1, with the applicable return of
charges and maturity guarantee. Because the payment is made at the month's end, the
active, paid-up and DPF balances earn the basis's return less the fund management
charge for that month (the DPF at least its guaranteed rate). No premiums, other
charges, decrements, rebalancing or additions apply in that settlement month.

The Discontinued Policy Fund (DPF) releases at the earlier of lock-in end and term
end. A balance already due at valuation is paid in projection month 1. An
anniversary addition requires either a positive fund balance after deductions or
positive allocation weights. Without either, both the unit credit and the
general-fund cost are zero.

## Premium funding benefit

An active life on a PFB variant can die before the end of the recurring premium
payment term. The general fund pays the higher of the effective sum assured and
the premium-based death floor. The closing units and premium history transfer
to the funded state (F). The mortality charge includes the annuity-due value
of the base instalments still scheduled after that month, discounted at
`pfb_sar_rate`. A zero rate values the instalments at their undiscounted total.
PFB requires regular or limited premium payments and Type I death cover.
Pension variants and highest-NAV holdings are incompatible with PFB.

The general fund pays the remaining base premiums at the start of each due month.
The funded slots take allocation, administration, guarantee and fund management
charges. Funded lives receive no loyalty, booster, guaranteed or residual
additions and no return of charges. The funded state has no mortality charge,
withdrawals, deaths or discontinuances. At maturity it pays the unit fund and any
guaranteed top-up based on premiums paid, including funded premiums.

## Settlement option

At maturity, the elected share of active, paid-up and funded lives enters the
settlement state (S). The elected units pay the first instalment immediately.
Later instalments occur at the selected frequency. Each payment takes the fund
left after growth, fund management charges and deaths, and divides it by the count
of unpaid instalments. A settlement death pays its share of the fund. Settlement
offers scheduled instalments and death payments. Maturity guarantees, highest-NAV
top-ups and returned charges are paid in cash at maturity.

For a term ending in the valuation month, instalment 1 uses the step-1 fund
after its return and fund management charge. Future instalments are spaced
from step 1. The last payment must fit within `Projection_Term`. S retains
its basis growth and FMC until that payment.

## Pension vesting

A pension variant requires `gmmb_on = 1`, `rpu_mode = 1` and `pw_allowed = 0`
in every regime. After lock-in, active surrenders stop and a premium cessation
converts to paid-up. Paid-up surrenders are disabled. DPF-enabled variants retain
the existing lock-in transfer and regulatory release. A pension variant can have zero
sum assured and is exempt from the regime's minimum cover multiple.

The units and any cash top-ups and returned charges form the vesting benefit.
It splits into a commuted lump sum and an annuity purchase amount for the provider.
The projection ends the policy at vesting. Pension uses a zero sum-at-risk capital
factor and cannot elect settlement instalments.

## Policy table `policies_ul`

One row per policy. Contract and history columns are required. The feature
columns below state when they are optional. Dates are `YYYY-MM-DD` (or the other
layouts the policy readers accept).

| Column | Type | Meaning and rules |
|---|---|---|
| Policy Number | text | Unique |
| Product Code | text | `UNIT_LINKED` |
| Product Variant | text | A key of `ul_variants` (exact match) |
| Valuation Date | date | Equal to the run's valuation date |
| Policy Start Date | date | On or before the valuation date |
| Policy Term (Years) | integer | Positive. The valuation date may fall in the final month of the term. |
| Premium Payment Term (Years) | integer | 0 for single premium; at most the term |
| Premium Frequency | code | 0 single, 1, 2, 4 or 12; 0 if and only if the payment term is 0 and the variant is single premium |
| Annualised Premium | amount | The single premium for single-premium policies |
| Sum Assured | amount | Nonnegative. The regime's minimum cover multiple applies to capped life variants. |
| Distribution Channel | integer | A channel of the lapse, withdrawal and commission tables |
| Currency | text | One currency per run |
| Date of Birth | date | |
| Age at Policy Start | integer | Completed years from Date of Birth to Policy Start Date |
| Gender | code | M, F or T |
| Smoking Status | code | NS or S |
| Underwriting Class | integer | Nonnegative (not read yet) |
| EMR | number | Extra mortality multiple, positive; 1 standard |
| Flat Extra | amount | Per mille of sum at risk a year |
| Flat Extra Term (Years) | integer | |
| Policy Status | code | 0 premium paying or fully paid, 1 discontinued in the DPF, 2 reduced paid-up |
| Status Date | date | The date the current status began; Policy Start Date <= Status Date <= valuation date |
| Paid Up Sum Assured | amount | Positive if and only if Policy Status is 2 |
| Date Of Last Premium Paid | date | History (not read yet) |
| Fund Strategy | integer | Optional key of `ul_strategies`. An absent column or 0 selects no strategy. |

Variants with `topup_on = 1` require the following policy columns and the
`Top-Up Units` holding column. An off variant accepts absent top-up columns
or explicit zeros. Supplied top-up fields must be finite and nonnegative.

| Column | Type | Meaning and rules |
|---|---|---|
| Single Top-Up Premium | amount | Future one-off payment. Use 0 if absent. |
| Single Top-Up Policy Month | integer | Future policy month within term for a positive single top-up. Use 0 with a zero amount. |
| Regular Top-Up Premium | amount | Amount per remaining regular base premium due. Use 0 if absent. |
| Top-Up Premiums Paid To Date | amount | Historical gross top-ups included in Premiums Paid To Date |
| Last Top-Up Policy Month | integer | Last historical top-up month at or before valuation, or 0 for no top-up history |

History to date, for retrospective calculations (amounts, nonnegative): Premiums Paid
To Date (at least the sum of Premiums Allocated To Fund over the policy's holdings),
Instalments Paid (integer), Premium Allocation Charges To Date, Policy Administration
Charges To Date, Mortality Charges To Date, Guarantee Charges To Date, Loyalty
Additions To Date, Partial Withdrawals To Date, Withdrawals Current Policy Year,
Withdrawals Previous Policy Year, Fund Value Sum Current Policy Year (sum of
month-end fund values since the last anniversary), Discontinuance Charge Paid.

IFRS 17 fields: Portfolio (text), Issue Cohort (year), Profitability
Group (0 onerous at recognition, 1 no significant possibility of becoming onerous,
2 other), Transition Approach (0 full retrospective, 1 modified retrospective, 2 fair
value), Measurement Model (VFA or GMM), Legal Entity (text). The IFRS17 run
requires VFA and uses Portfolio, Issue Cohort and Profitability Group as its
grouping keys.

## Fund holdings table `policy_funds_ul`

One row per policy and fund held: a companion table of the policy table, read once
per run and joined to each batch of policies. Only `Top-Up Units` is conditional.

| Column | Meaning and rules |
|---|---|
| Policy Number | A policy of `policies_ul`; Policy Number + Fund Code is unique |
| Product Code | Equal to the policy's |
| Fund Code | A key of `ul_funds`, matched exactly (no trimming or case folding) |
| Valuation Date | Equal to the policy's |
| Units | Nonnegative; fund value = Units x unit price |
| Premium Allocation | Fraction of future premiums in [0, 1]; 0 for non-selectable funds; a premium-paying policy (status 0 within its payment term) sums to 1 within 1e-9 |
| Fund Entry Date | On or before the valuation date |
| Premiums Allocated To Fund, Units Allocated To Date, Units Cancelled To Date, Switches In To Date, Switches Out To Date | History, nonnegative (not read yet) |
| Guaranteed Unit Price | Opening highest NAV of a holding with an enabled highest-NAV guarantee. At least the current price in the window and 0 before the window. |
| Top-Up Units | Opening units funded by top-ups. Required when `topup_on = 1`. At most Units and 0 for a DPF holding. |

Every policy holds at least one row. A policy holds at most `MAX_FUND_SLOTS` (5)
funds outside the DPF. A status-1 policy holds exactly one row, in the DPF; other
policies hold none in the DPF. A holding whose policy is in no batch of the policy
table is reported once, after every batch has been read.

## Fund universe `ul_funds`

Format `avk_ul_keyed_v1` (key = Fund Code). Fields:

| Field | Rule | Meaning |
|---|---|---|
| unit_price | > 0 | Unit price at the valuation date |
| fmc | [0, 1) | Annual fund management charge |
| alpha | > -1 | Annual return over the asset mix (negative for tracking cost) |
| w_eq_large ... w_real_assets | [0, 1], sum 1 within 1e-12 | Asset mix over the ten asset classes |
| selectable | 0 or 1 | 1 the fund may receive premiums |
| is_dpf | 0 or 1 | Exactly one fund has 1, and it has selectable 0 |
| guarantee_type | 0, 1, 2 | 0 none, 1 highest NAV, 2 capital protection (later phase) |
| risk_class | 1 to 5 | |

Asset classes: eq_large, eq_mid, eq_small, eq_global, gov_long, gov_short,
corp_bond, money_market, gold, real_assets. The demo universe has 22 invented funds:
nine equity, four hybrid, three debt, a liquid fund, gold, real assets, two
guaranteed funds and the DPF.

## Variants `ul_variants`

Format `avk_ul_keyed_v1` (key = Product Variant). Every field is required:

| Field | Allowed | Meaning |
|---|---|---|
| variant_id | integer >= 0, unique | Key of `ul_charge_scales` |
| regime_id | integer | A regime of `ul_regulatory_caps` |
| single_premium | 0, 1 | 1 single premium; limited pay is a payment term below the term |
| death_benefit_type | 1, 2 | 1 Type I (higher of cover and fund), 2 Type II (cover plus fund) |
| min_db_premium_multiple | >= 0 | Death benefit floor as a multiple of premiums paid |
| lock_in_months | integer >= 0 | Discontinuance inside the lock-in goes to the DPF |
| dpf_enabled | 0, 1 | |
| rpu_mode | 0, 1, 2 | Cessation after the lock-in: 0 pays out, 1 paid-up to maturity, 2 paid-up until the end of the revival period |
| revival_period_months | integer >= 1 | |
| pw_allowed, pw_start_year, pw_reduces_sa | 0/1, integer >= 1, 0/1 | Partial withdrawals; withdrawals of the current and previous policy year reduce cover when pw_reduces_sa is 1 |
| loyalty_on, loyalty_basis, loyalty_start_year, loyalty_requires_full_premiums | 0/1, 1 or 2, integer >= 1, 0/1 | Loyalty additions on the average month-end fund (1) or the annualised premium (2) |
| guaranteed_addition_rate | [0, 1] | Of the annualised premium, each policy year |
| romc_fraction, ropac_fraction, roadmin_fraction | [0, 1] | Mortality, allocation and administration charges returned at maturity |
| gmmb_on, gmmb_premium_multiple, guarantee_charge | 0/1, >= 0, [0, 1) | Maturity guarantee and its annual charge |
| admin_escalation | [0, 1) | Annual escalation of the administration charge |
| mortality_charge_multiplier | >= 0 | Applied to `mortality_charges_ul` |
| disc_ap_threshold | >= 0 | Annualised premium above which the high discontinuance scale applies |
| auto_rebalance | 0, 1 | Rebalance to the premium allocation each anniversary |
| riy_additions_on | 0, 1 | Reduction-in-yield residual additions: allowed from policy year 6 ([compliance](unit-linked-compliance.md)) |
| topup_on, topup_sa_multiple, topup_lock_in_months | 0/1, >= 0, integer >= 0 | Top-up enablement, additional insured cover per unit of gross top-up premium, and partial withdrawal lock |
| switch_charge | >= 0 | Fixed charge per month with strategy sales, funded from the proceeds |
| highest_nav_start_month | integer >= 0 | First included policy month of the highest-NAV window. Use 0 to disable. |
| pfb_on | 0, 1 | Premium funding benefit. Use 0 to disable. |
| pfb_sar_rate | [0, 1) | Annual discount rate on the remaining funded premiums. Off setting 0. |
| settlement_on | 0, 1 | Offers instalments at maturity. Use 0 to disable. |
| settlement_instalments | integer >= 1 | Number of instalments. Use 1 when off. An enabled variant requires at least 2. |
| settlement_frequency | 1, 2, 4, 12 | Instalments per year. Off setting 12. |
| settlement_take_up | [0, 1] | Share of maturing lives electing instalments. Off setting 0. |
| pension_on | 0, 1 | Pension variant with a vesting benefit. Use 0 to disable. |
| pension_commutation_fraction | [0, 1] | Share of the vesting benefit paid as a lump sum. Off setting 1. |

## Charge scales and regulatory caps

`ul_charge_scales` (format `avk_ul_year_key_v1`, key = variant_id, policy years from
1): premium_allocation_rate, topup_allocation_rate, admin_charge_monthly, loyalty_rate, booster_rate,
disc_pct_low, disc_cap_low, disc_pct_high, disc_cap_high. Every variant_id has a
scale and every scale key is a variant_id.

`ul_regulatory_caps` (format `avk_ul_keyed_v1`, key = regime code): regime_id,
caps_apply, pac_max, pac_ratio_max_first5, admin_max_monthly, admin_escalation_max,
fmc_max, dpf_fmc_max, guarantee_charge_max, min_db_premium_multiple,
lock_in_months_min, dpf_min_rate, min_sa_multiple_regular_young,
min_sa_multiple_regular_old, regular_age_threshold, min_sa_multiple_single_young,
min_sa_multiple_single_old, single_age_threshold, switch_charge_max, pw_charge_max,
misc_charge_max. `ul_disc_charge_caps` (disc_pct_low, disc_cap_low, disc_pct_high,
disc_cap_high) and `ul_riy_caps` (riy_max) are keyed by regime_id and policy year.

When a variant's regime has caps_apply 1, `avk check` rejects (never clamps): an
allocation rate above pac_max; a first-five-year highest/lowest allocation ratio
above pac_ratio_max_first5 (a zero year fails the ratio unless all five are zero);
an administration charge above admin_max_monthly; admin_escalation above
admin_escalation_max; guarantee_charge above guarantee_charge_max;
min_db_premium_multiple or lock_in_months below the regime minimum; a discontinuance
scale above `ul_disc_charge_caps` in any year; a held fund whose FMC exceeds fmc_max
(the DPF: dpf_fmc_max); and a life variant's sum assured below the regime's minimum
cover multiple.
For a capped variant that can transfer to the DPF, the DPF FMC is checked before
projection even when the book starts with no DPF holdings.
The regime `UNCAPPED` sets caps_apply 0 and explicit non-binding values, so none of
these checks applies.

`topup_allocation_rate` is subject to `pac_max`. `switch_charge` is subject to
`switch_charge_max`. An existing assumption pack can adopt the off settings by
adding zero rows for the new variant fields and charge scale, and the strategy
table with key 0. The demo basis includes these settings.

The demo regime `IRDAI_2024` holds the caps of the Indian 2024 regulations as read
for this teaching example. Verify them against the regulation before any other use,
in particular the single-premium cover multiples (1.25 below age 45, 1.10 from 45).

## Rates, parameters and market variables

- `mortality` (shared experience table) and `mortality_charges_ul` (contractual
  charges per 1,000 of sum at risk by age; fields male_non_smoker, male_smoker,
  female_non_smoker, female_smoker, transgender_non_smoker, transgender_smoker).
- `lapse_rates_ul`, `partial_withdrawals_ul` and `commissions_ul`: annual rates by
  policy year and channel.
- `product_parameters`, column UNIT_LINKED: Inflation, Tax Rate, profit_transfer_rate,
  prudent margins (mortality, lapse, partial withdrawal, expense), fund_return_margin,
  experience_mortality_pct, smoker_mortality_loading, surrender_share, initial,
  renewal, claim and fund expenses, reserve_floor_days, revival strains, capital
  factors with and without guarantee, target_capital_ratio, cost_of_capital_rate and
  mc_fund_return_source.
- Scenario variables: roi, vroi and reference_forward from `interest_rates` (as Term),
  and ten monthly asset-class returns `ret_eq_large` ... `ret_real_assets` from
  `ul_asset_returns` (annual expected returns by year, one field per asset class). A
  deterministic run converts each to a monthly effective rate, lagged one month. A
  supplied scenario set carries exactly these columns.

Fund returns (phase P2a): on the best-estimate basis fund k grows at its asset-mix
weighted sum of the asset-class returns plus its monthly alpha; the reserving basis
adds the signed fund return margin; the market-consistent basis uses
reference_forward for every fund when mc_fund_return_source is 0 (certainty
equivalent) and the best-estimate formula when it is 1 (for risk-neutral sets).

## Model points

Preparation (vectorised) produces the fields the formulas read: the policy fields
(for example Duration_in_Months, Charge_Column = 2 x Gender_Code + Smoker_Code,
Instalment_Premium, Instalments_Payable and the history fields), `V_<field>` for each
variant feature, R_dpf_min_rate, R_dpf_fmc_max and R_caps_apply from the regime, the
DPF holding (DPF_Value, DPF_FMC, DPF_Alpha, `DPF_W_<asset>`) and five fund slots
`Fund_k_*` (Present, Fund_Index, Allocation, Value, FMC, Alpha, `W_<asset>`,
Premiums_Allocated, Guaranteed_Price, Topup_Value, Selectable, Unit_Price,
Guarantee_Type). Slots are filled in the order of the funds'
positions in `ul_funds` keys; empty slots hold zeros and Fund_Index -1.

## General fund cashflows

The general fund (the non-unit segment) receives every charge and pays the expenses
and the part of each benefit the units do not cover. Every item is an expected amount
for the basis's lives. Step 0 is the valuation instant and carries none.

- Income: allocation, administration, mortality and guarantee charges (start of month);
  fund management charges on all five states and discontinuance
  charges (end of month).
- Commission: the `commissions_ul` rate by policy year and channel times the premiums.
- Initial expense: `initial_fixed_expense` plus `initial_percent_premium_expense` of the
  premium plus `initial_percent_sa_expense` of the sum assured, in policy month 1 only.
- Renewal expense: `renewal_fixed_expense` a year, spread monthly from policy year 2 over
  every policy in force, inflated from the valuation date at `Inflation`.
- Fund expense: `fund_expense_rate` a year on the unit reserve at the start of the month.
- Claim expense: `claim_expense` per death in any state, inflated like renewal expenses.
- Benefits above the units: the death benefit over the closing fund, maturity guarantee
  top-ups, returned charges, loyalty, booster and guaranteed additions, the DPF guarantee
  cost, and residual additions. Funded premiums are internal general-fund outgo.

The reserving basis loads every expense, but not commission, by
`1 + prudent_margin_expense`. Case shocks act as for TERM: `expense_add` raises the
fixed initial and renewal amounts, `expense_mult` scales every expense, and an inflation
shock changes the escalation.

Start-of-month charges less acquisition costs, maintenance expenses, funded premiums
and anniversary additions earn a month's interest at the basis's rate: VROI (reserving), ROI (best
estimate) or the reference forward rate (market consistent). Loyalty, booster and
guaranteed additions are paid at the start of the month because the units receive them
before that month's growth; residual additions are credited after the fund management
charge and paid at the month's end. `net_cashflows` is outgo less income including that
interest, so it is positive when the general fund pays out.

## Reserves and floors

- Unit reserve: the expected closing value of the active, paid-up, DPF, funded
  and settlement funds.
- General fund reserve (DCF): the net cashflows discounted backwards at the basis's
  rate, `pv(t) = (pv(t + 1) + cf(t)) / (1 + i(t))`, reported at the end of each month
  (also at step 0). On a charge-funded contract it is usually negative.
- Floors: the held general fund reserve is
  `max(DCF, 0, reserve_floor_days / 365 x annual mortality charge)`, where the annual
  charge is twelve times next month's mortality charge on the lives in force. On the
  demo basis the zero or charge floor applies to most active policies.
- Revival provision: `revival_strain_dpf` of the DPF fund plus `revival_strain_rpu` of
  the paid-up funds.
- Non-unit reserve = held general fund reserve + revival provision; total reserve =
  unit reserve + non-unit reserve. Per-policy values divide by the lives in force plus
  those exiting at maturity or the last instalment in the month (at least 1e-6).
- Sum at risk: active cover above the units for the lives in force at the month's end,
  plus the paid-up cohort's cover scaled to its survivors. Eligible active PFB
  lives include the annuity value of the remaining premiums.

## Profit and segments

The profit signature is on the best-estimate basis, as for the other products:

```
profit before tax = BE net cashflow - increase in reserves + interest on the reserve
profit transfer   = profit before tax x profit_transfer_rate
tax               = (profit before tax - profit transfer) x Tax Rate
cost of capital   = increase in capital - interest on capital x (1 - profit_transfer_rate) x (1 - Tax Rate)
```

The BE net cashflow is the general fund's net cashflow, income positive. The reserve
is the reserving basis's non-unit reserve per policy held for the best-estimate lives.
Interest on it is at ROI.

The unit segment's profit, computed on every basis, is the allocated premium, the
additions and the investment return credited to the units (including the DPF credit),
less the charges, unit-funded benefits and withdrawals taken from them, less the
increase in the unit reserve. It is nil every month, so all of the insurer's profit
emerges in the general fund: `non_unit_segment_profit` is the profit before tax, and
`total_profit` adds the two.

The interest on capital in the cost of capital is treated like any other profit: the
profit transfer comes off first and tax is charged on the rest. (The shared
`ProfitSignature` of the other products charges tax on the interest before the transfer,
which overstates the leakage by Tax Rate x profit_transfer_rate of that interest; it is
left unchanged so their saved results do not move.)

## Solvency capital

Required capital on basis b (best estimate and market consistent) is
`max(factor1 x (unit reserve + non-unit reserve) + factor2 x sum at risk, 0) x
target_capital_ratio`. Here the non-unit reserve is the reserving basis's per-policy
reserve held for basis b's lives. The sum-at-risk part stops in the month of maturity.
Use `reserve_capital_factor_guarantee` and `sar_capital_factor_guarantee` when
`gmmb_on` is 1 or the policy holds a type-1 fund with a positive
`highest_nav_start_month`. This classification applies from valuation,
including before the window opens. All other policies use the `_no_guarantee`
factors. Capital is zero at the valuation instant and earns interest at the
basis's general-fund rate.

The demo uses the required solvency margin factors that IRDAI has long published for
linked life business: 0.8% of mathematical reserves and 0.2% of the sum at risk without
an investment guarantee, 1.8% and 0.2% with one, and a target of 150% (the control level
of solvency). Linked pension and annuity business takes 0% on the sum at risk. Confirm
the factors against the regulation and master circular in force before using them; no
reinsurance credit is modelled.

## Market-consistent embedded value

The `mc` basis projects the whole model again on the reference forward rate. When
`mc_fund_return_source` is 0, every fund and the DPF grow at that rate, and the general
fund earns it too. When it is 1, the funds take the best-estimate asset-mix returns
(for risk-neutral scenario sets). The BE path is not simply discounted again.

- PVFP: the present value at the reference rate of the mc profit after transfer and
  tax (end-of-month discounting). `pv_premium` uses start-of-month discounting.
- Frictional cost: `interest on mc capital x (Tax Rate + (1 - Tax Rate) x
  profit_transfer_rate)`, the leakage on the return earned by capital. FCC is its
  present value.
- CRNHR: `cost_of_capital_rate / 12` of the mc capital each month, discounted.
- VIF = PVFP - FCC - CRNHR.
- BEL = mc unit reserve + `gf_bel`. Here `gf_bel` is the present value of the mc
  general fund net cashflows, positive when the general fund owes. `bel_pp` divides by
  the mc lives and is empty after the last exit.

## Outputs

Aggregate entries, per layer `reserving`, `BE` and `MC`:

- `decrements_*` (every basis): lives by state at the start and end of the month,
  deaths, surrenders, cessations, paid exits, transfers to the DPF and paid-up, DPF
  releases, paid-up expiries and maturities.
- `cashflows_*` (reserving and BE): premiums, allocated premiums, each charge (and by
  timing), unit funds by state and `unit_reserve`, unit and general-fund benefits by
  kind, commission and each expense, residual additions, interest, `net_cashflows`,
  `gf_reserve_dcf`, `gf_reserve_floor`, `gf_reserve_held`, `revival_provision`,
  `non_unit_reserve`, `total_reserve`, the per-policy reserves and `sum_at_risk`.
- BE only: the profit chain, `unit_segment_profit`, `non_unit_segment_profit`,
  `total_profit`, `part1_sm`, `part2_sm` and the capital columns.
- `MCEV_*_MC`: the mc profit chain and capital, frictional cost, CRNHR, `pvfp`,
  `pv_premium`, `fcc`, `crnhr`, `vif`, `gf_bel`, `bel` and `bel_pp`.
- Feature cashflows (every basis): funded and settlement units, premiums, charges
  and payouts, the PFB lump sum and annuity term, and the vesting split. The
  state-specific maturity payments include instalment 1. The settlement instalment
  entry shows the entire schedule. Total unit benefits count instalment 1 once.
- Feature decrements (every basis): funded and settlement lives, elections, deaths,
  maturities and exits. `deaths_active` includes covered PFB deaths. Subtract
  `deaths_pfb` when counting policy exits. Total maturities count final exits,
  including the last settlement instalment.

The aggregate per-policy reserves and `bel_pp` are ratios of the held amounts to the
eligible lives. The seriatim file holds, per policy at step 0: the reserving unit
reserve, held general fund reserve and total reserve; the mc BEL, PVFP and VIF; the
BE sum at risk; and the annualised premium. `Output_seriatim_cf_flag` 1 writes every
entry per policy and month. The generated
[output column reference](../reference/output-columns.md) lists every name.

## Checks

The test suite holds the model specification's verification checks on a 1,000-policy
demo book: lives exhaust across the three states, the unit funds reconcile every
month, charge income equals the charges taken from the units item by item, the sum at
risk stays at or above zero and vanishes once the fund covers the death benefit floors,
there is no mortality charge without a sum at risk, the backward recursion equals
discounted summation, the floors hold, the reserve roll-forward ties, the reserving
reserve is at least the best-estimate liability, the DPF never credits below its
guaranteed rate, the funds are nil after maturity, the unit segment profit is nil and
the mc funds grow at the risk-free rate.

The reserving check compares the held reserve with the best-estimate basis's unit
reserve plus its unfloored general fund DCF, on the same real-world economics, so that
only the margins differ. The +20% lapse margin can favour a policy that refunds
allocation charges at maturity, because a lapse forfeits the refund. The comparison
uses the repository's money tolerance. The reserving reserve is not compared with the mc
BEL: the reserving basis takes credit for real-world fund growth less 0.5%, while the
mc basis grows funds at the risk-free rate. On the demo book, 33 of 1,000 policies
in return-of-charge variants sit a combined INR 77,512.53 below their mc BEL. The suite
reports this but does not assert it.

An independent scalar model in `tests/unit_linked/oracle.py` reimplements the product
from the design. It reconciles every output column for six legacy cases and three
feature cases, on every basis and month. The feature book extends the fund and
decrement checks to five states. Generate it with the [feature example](../../examples/ul-features/README.md).

## Stochastic use

One compiled kernel runs a supplied or generated multi-path scenario set (see
[economic scenarios](../scenarios.md)); outputs gain a leading `Scenario` column. With
`mc_fund_return_source` 0 the mc projection is the certainty equivalent and agrees on
every path. The mc profit chain and capital still vary by path, because they hold the
reserving basis's reserve, whose funds follow each path's returns. For a risk-neutral
set, set `mc_fund_return_source` 1 so that the mc funds follow the paths.
`avk.api.ul_tvog` compares the step-0 MC PVFP, BEL and VIF with a matched
certainty-equivalent valuation. [Stochastic tutorial](../unit-linked-stochastic.md)

## Performance

On the maintainer's Windows laptop (seed-209 demo, 372 months, three bases, one
scenario): a cold compile of the 815-column kernel takes about two minutes, and a
cached load takes about 8 seconds. A 10,000-policy valuation took 68 s wall time
(38 s projecting). A 100,000-policy valuation took 379 s (329 s projecting).

## Known simplifications

The model projects monthly, treats partial withdrawals as a continuous drawdown,
and pools the DPF, paid-up, funded and settlement states into one cohort each per
policy. Funded and settlement states start empty at valuation. Policies already
in either state at valuation fall outside the input contract. The permitted Policy
Status codes are 0, 1 and 2. Revival uses a strain provision and tax applies
symmetrically to profits and losses. Benefit illustrations cover the base policy
and omit the PFB, settlement and pension overlays.

## Top-up and strategy timing

Top-ups are paid by active policies and buy units across the existing premium
allocation weights after the separate top-up allocation charge. Any policy
with a future payment needs allocations summing to 1. Gross top-ups count
toward the premiums-paid floor and buy additional insured cover at the stated
multiple. The cover goes into the Type I or Type II benefit calculation and
continues at its full amount on conversion to paid-up. At valuation, the
Paid Up Sum Assured field is the base paid-up cover. The top-up history
supplies its associated cover separately.

Top-up units are tagged through charges, growth and internal switches.
The latest top-up starts one lock period for the entire top-up balance. For
an N-month lock, the payment month and the next N−1 months are locked.
Partial withdrawals are limited to unlocked units. Full exits follow the
existing benefit timing, with any discontinuance charge funded from the base
balance.

### Strategy table `ul_strategies`

Use `avk_ul_year_key_v1` with columns `year,key,field,value`. The key is the
numeric `Fund Strategy` code. Supply consecutive rows from year 1 for every key
and field. Key 0 has all fields zero. Other keys specify `mode`, `source_slot`,
`share`, `amount` and `target_1` through `target_5`. An active policy can
select a strategy. Slot numbers refer to the policy's holdings in sorted
fund-code order. Destination weights sum to 1, exclude the source, and reference
selectable held slots. Only `share` can vary by schedule row.

| Mode | Schedule and transfer |
|---|---|
| 1 | Lifecycle by attained age. Row 1 is age 0. `share` is the nonincreasing target equity share. |
| 2 | Lifecycle by years remaining, including the current policy year. Row 1 is the final year. `share` is the target equity share and falls as maturity approaches. |
| 3 | STP. Transfer the constant positive fraction `share` of the opening source value monthly. |
| 4 | STP. Transfer the positive `amount` monthly, limited by the opening source value. Use `share = 0`. |

Use zero `amount` in modes 1 through 3. Lifecycle strategies use a majority
equity source and majority debt targets. The last row applies beyond the
schedule. The first live step and each policy-year start move the designated
fund basket toward the target. Other holdings retain their balances. A strategy
replaces annual auto-rebalancing. Sales and net reinvestment take place before
premium allocation. The variant's switch charge is limited to gross sales and
enters general-fund charge income.

## Highest-NAV maturity guarantee

For an enabled variant and a type-1 fund, the engine evolves the monthly NAV
net of FMC for each basis and scenario path. It starts from the fund universe
unit price and records the maximum in the window through maturity, seeded
from the holding's Guaranteed Unit Price. The maturity uplift is the
shortfall per unit multiplied by the units maturing in the fund. It applies
to active and paid-up maturity units. The general fund pays the uplift and
counts it toward any policy-level minimum maturity benefit.

Valuations with an enabled type-1 holding show `benefits_non_unit_highest_nav`
with the usual basis suffixes. This amount is included in
`non_unit_benefit_outgo`. A policy maturing at valuation uses its carried
NAV and peak at step 1. Unit quantities use a positive opening NAV for any
month in which units are bought, cancelled or switched. Residual additions buy
units at the closing NAV.

## Not modelled

Planned later: discretionary switching behaviour, capital-protection guarantees,
tax on charges and reinsurance. Annuity payments after vesting and commutation
during settlement are outside the projection.
