# Savings products

Two savings products share the policy [account ledger](#the-policy-account):

- [NONPAR_SAVINGS](#non-participating-endowment-nonpar_savings), a non-participating
  endowment;
- [DEFERRED_ANNUITY](#deferred-annuity-deferred_annuity), a deferred annuity whose account
  buys a lifetime income at vesting.

## Non-participating endowment (NONPAR_SAVINGS)

NONPAR_SAVINGS values a non-participating endowment. The policyholder pays a level premium
for the premium payment term. The policy pays a guaranteed maturity benefit to lives that
survive to the end of the term, a guaranteed death benefit on earlier death and a surrender
value on surrender. No bonus or other discretionary benefit exists: the contract fixes every
benefit amount.

Each policy keeps an account of the premiums it has paid. The account opens at the valuation
date with **Premiums Paid to Date** from the policy table. The projection never re-derives
this in-force state. Every instalment paid adds to the account. The death benefit and the
surrender value read it. The [account ledger](#the-policy-account) reconciles every month for
every policy and for the book.

Run the invented demo:

```powershell
uv run avk demo generate "$HOME\avk-work\demo-savings" --product NONPAR_SAVINGS --count 10000 --seed 209
uv run avk check "$HOME\avk-work\demo-savings\valuation.json"
uv run avk run "$HOME\avk-work\demo-savings\valuation.json"
```

The demo folder also holds `cases.json`: a Valuation with a mortality case and a surrender
case. Results are in `output/valuation`. The held reserve is `cashflows_be_reserves_BE`, and
`*_pp` aggregates are book ratios.

### Capabilities

| Run mode | reserving | be | Notes |
|---|---|---|---|
| Valuation | yes | yes | Deterministic path (supplied scenario sets use the shared machinery; not separately tested for this product). |
| Cases (Valuation or Sensitivities with `Cases`) | yes | yes | Mortality, lapse (surrender), expense, inflation and interest shocks. |
| StressCapital | no | no | Rejected by `avk check` and preflight, before any input is read. |
| IFRS17, IFRS17 roll-forward | no | no | Rejected by `avk check` and preflight, before any input is read. |

The product declares these capabilities in the shared matrix (`avk capabilities`). An
unsupported run mode fails with
`NONPAR_SAVINGS does not support StressCapital; it supports Valuation, Cases (StressCapital
and IFRS 17 need a capital and a measurement contract for savings first)`.

### Policy table `policies_nonpar_savings`

Each row is one policy. Every column is required.

| Column | Type and rule |
|---|---|
| Policy Number | Nonblank text, unique. |
| Policy Start Date | Date. The policy must not have matured before the valuation date. |
| Policy Term (Years) | Whole number, positive. |
| Premium Payment Term | Whole number, positive, at most the policy term. It is a key of `surrender_values_nonpar_savings`. |
| Age at Policy Start | Whole years, nonnegative. Entry and attained ages must be at or above the first age of `mortality`. |
| Gender | `M`, `F`, `Male` or `Female`. |
| Distribution Channel | Integer. It is a key of `surrender_rates_nonpar_savings` and `commissions_nonpar_savings`. |
| Premium Amount | Annual premium before the modal factor, nonnegative. |
| Premium Frequency | 1, 2, 3, 4, 6 or 12 instalments a year. The number must be a key of `premium_frequency_factors`. |
| Maturity Sum Assured | Guaranteed maturity benefit, nonnegative. A zero value produces a warning. |
| Death Sum Assured | Guaranteed death sum assured, nonnegative. |
| Premiums Paid to Date | The opening account, nonnegative. It may not exceed the instalments scheduled to the valuation date, and is 0 for a policy issued after it. |
| Product Code or Product_Code | Optional. Use `NONPAR_SAVINGS` when present. |
| Policy Status or Policy_Status | Optional and ignored. A value other than 1 or blank warns because every row is projected as in force. |

Durations follow the family-wide convention: the valuation month counts. A policy issued in
the valuation month is in policy month 1 at the valuation date. Projection month `t` is
policy month `duration + t`. A policy whose maturity month is the valuation month matures at
step 0, with no future cashflow. A policy that matured earlier is rejected.

### Basis

| Table | Format | Content |
|---|---|---|
| `mortality` | `avk_mortality_v1` | Annual mortality by age and sex (shared). |
| `surrender_rates_nonpar_savings` | `avk_lapse_v1` | Annual surrender rate by policy year and channel. |
| `commissions_nonpar_savings` | `avk_commission_v1` | Commission rate on premiums by policy year and channel. |
| `surrender_values_nonpar_savings` | `avk_ul_year_key_v1` | Surrender value factor on premiums paid, by policy year and premium payment term (field `surrender_value_factor`). |
| `expenses_nonpar_savings` | `avk_expenses_v1` | Initial expense: fixed amount, share of annual premium and share of maturity sum assured, interpolated by maturity sum assured. Renewal expense: fixed amount, share of premium, and the claim expense share. |
| `premium_frequency_factors` | `avk_frequencies_v1` | Instalment per unit of annual premium (column `nonpar_savings`). |
| `interest_rates`, `ifrs17_interest_rates` | `avk_curves_v1` | VROI (reserving), ROI (best estimate), the reference curve and the IFRS reference curve used by the FCC. |

Product parameters (`product_parameters`, column `NONPAR_SAVINGS`):

- `prudent_margin_mortality`, `prudent_margin_lapse` and `prudent_margin_expense`: the
  reserving basis loads each rate by (1 + margin).
- `death_benefit_premium_multiple`: the minimum death benefit as a multiple of premiums paid.
- `lapses_after_payment_term`: 1 allows surrenders after the premium payment term.
- `renewal_premium_expense_after_payment_term`: 1 keeps the premium-related renewal expense
  after the premium payment term.
- `Inflation`, `Tax Rate`, `profit_transfer_rate`, and the capital factors and floors read
  by the shared profit and capital chain.

### Benefits and the monthly order of events

Benefits per policy in force:

- **Maturity:** the Maturity Sum Assured.
- **Surrender:** `surrender_value_factor(policy year, premium payment term)` times the
  account after the month's instalment.
- **Death:** the largest of the Death Sum Assured, `death_benefit_premium_multiple` times
  the account, and the surrender value.

Each month runs in this order. This is the documented precedence:

1. At the start of the month, lives in force pay the instalment due, and it is added to
   their accounts. Commission and initial and renewal expenses are paid.
2. During the month, deaths come out of the opening lives. The death benefit is paid at the
   end of the month on the account after the month's instalment.
3. At the end of the month, surrenders come out of the survivors of death. Each surrender is
   paid the surrender value at the surrender year's factor.
4. At the end of the maturity month, every remaining life is paid the maturity benefit.
   **No surrender happens in the maturity month.** A death in that month is paid the death
   benefit, never the maturity benefit.

Instalments fall due in the first month of each payment period from policy month 1, within
the premium payment term. Surrenders may happen in any month after issue except the maturity
month. The annual rate converts to a monthly rate as `1 - (1 - rate)^(1/12)`. The claim
expense is the claim share of each death and maturity benefit paid. The product holds no
reinsurance.

Reserves follow the engine's convention. The net cashflow is outgo less income, discounted
backwards with the cashflow at the end of the month. The gross reserve per policy divides by
the lives still in force plus those maturing. On the reserving basis the reserve uses VROI
and margins. On the best-estimate basis it uses ROI without margins
(`cashflows_gross_reserve_pp_BE`). The seriatim file reports each policy's reserve at the
valuation date on both bases (`cashflows_opening_reserve_pp_*`).

The best-estimate profit chain holds the reserving net reserve **from the valuation date**.
A savings book in force already holds its opening reserve, and that reserve backs the first
month's profit and earns interest. Setting it up is therefore not a loss of the first
projected month. PVFP, BEL and FCC follow the shared market-consistent components.

### The policy account

`products/common/ledger.py` keeps one policy's account. Each month it opens at last month's
closing value. At the valuation instant it opens at Premiums Paid to Date. The deposit is
added and charges are deducted at the start of the month. Crediting applies to the rest.
Withdrawals are paid at the end of the month:

    account_end = account_begin + account_deposit + account_credit
                  - account_charge - account_withdrawal

The endowment's account is the premiums-paid ledger, so it has no crediting, charges or
withdrawals. The same component serves products that credit interest and deduct charges.

Outputs:

- `ledger_account_*_pp`: the account per policy in force, in the per-policy-month file.
  The aggregate file shows the average over the best-estimate lives in force.
- `ledger_account_*_in_force_{reserving,BE}`: the same items for the expected lives in
  force, plus `account_exits_in_force`, the closing accounts of the lives that exit. The book
  closes every month:
  `begin + deposit + credit - charge - withdrawal - exits = end`.
- `ledger_opening_account` (seriatim, step 0): the opening account of each policy.

### Worked examples

Both examples are reproduced by `tests/savings/test_endowment.py`. An independent
plain-Python calculator (`tests/savings/oracle.py`) agrees with the engine on every policy
month and on the book, on both bases.

**1. The ledger closes at 1,100.** The policy has an annual premium of 100, has paid ten
premiums (Premiums Paid to Date 1,000), and its eleventh premium falls due in projection
month 1. Mortality and surrender rates are set to zero. In month 1, the account opens at
1,000, receives a deposit of 100 with no crediting, charge or withdrawal, and closes at
**1,100**. No life exits, so the in-force account on both bases is also 1,100.

**2. Surrender before maturity and death in the maturity month.** The policy has a 10-year
term, ten annual premiums of 1,000 paid (account 10,000), entry age 60, a male life, a
Maturity Sum Assured of 13,000 and a Death Sum Assured of 10,000. Its last month before
maturity is projection month 1 (policy month 119), and it matures in month 2.

- **Month 1:** the year-10 surrender value factor is 62%, so the surrender value is
  0.62 × 10,000 = **6,200**. On the best-estimate basis, 0.002534 of a life surrenders
  (15.71 paid) and 0.000384 dies. Each death is paid max(10,000, 1.05 × 10,000, 6,200) =
  **10,500**.
- **Month 2 (maturity):** nobody surrenders. Of the 0.997082 lives at the start of the month,
  0.000383 die and are paid 10,500 each. The other 0.996698 mature and are paid 13,000 each
  (12,957.08 in total). No life remains after the month.
- **Reserve:** the best-estimate opening reserve is 12,929.75 per policy at ROI 4%. The
  reserving basis gives 12,948.66 at VROI 3.2%, with margins.

### Demo

The demo basis and book are invented teaching values. The demo
[basis note](../../src/avk/demo/README.md#savings-endowment-nonpar_savings) lists the rates.

### Decisions for the maintainer

The following are documented defaults that need the maintainer's sign-off:

- The event order: death, then surrender, then maturity. Surrenders are tested every month
  but not in the maturity month.
- The guaranteed amounts: the death benefit floor of 1.05 times premiums paid and the
  surrender value floor.
- The surrender value basis: a factor on premiums paid by policy year and premium payment
  term.
- The product holds no reinsurance.
- The opening reserve is held from the valuation date in the profit chain.

## Deferred annuity (DEFERRED_ANNUITY)

DEFERRED_ANNUITY values a deferred annuity. During the deferral period the policyholder pays
premiums into a policy account. The account earns a guaranteed crediting rate and pays an
annual management charge and a monthly policy fee. A death in deferral pays the larger of
the account and the premiums paid. A surrender pays the account less a surrender charge. At
the end of the vesting month the account of each surviving life buys a level monthly
income for life, with an optional guaranteed period, at the product's guaranteed annuity
factor:

    monthly income = account at vesting / annuity factor(age at vesting, guarantee months)

From the next month the contract is an annuity in payment. The shared payout components
(`products/common/payout.py`: `PayoutLives`, `PayoutCashflows`, `PayoutReserves`) project
it as they project the [immediate annuity](immediate-annuity.md). The deferred annuity
extends three of their columns and copies none:

- `alive_end`: vested lives join the annuitants alive at the end of the vesting month;
- `certain_begin`: a policy starts with no guarantee-only contract unless its status is
  `Guarantee Only`;
- `contract_exits`: vesting counts as an entry, so a vesting is not an exit.

At the valuation date a policy is in deferral, in payment, or paying only the guarantee
after the annuitant's death.

Run the invented demo:

```powershell
uv run avk demo generate "$HOME\avk-work\demo-deferred" --product DEFERRED_ANNUITY --count 10000 --seed 209
uv run avk check "$HOME\avk-work\demo-deferred\valuation.json"
uv run avk run "$HOME\avk-work\demo-deferred\valuation.json"
```

The demo folder also holds `cases.json`, with a mortality decrease (× 0.85) and a surrender
increase (× 1.5). The held reserve is `cashflows_reserve_{reserving,BE}`. In the aggregate
file `cashflows_reserve_pp_*` is the reserve per contract in force.

### Capabilities

| Run mode | reserving | be | Notes |
|---|---|---|---|
| Valuation | yes | yes | Deterministic path. |
| Cases (Valuation or Sensitivities with `Cases`) | yes | yes | Mortality, lapse (surrender), expense, inflation and interest shocks. Cases compare the reserves at the valuation date. |
| StressCapital | no | no | Rejected by `avk check` and preflight, before any input is read. |
| IFRS17, IFRS17 roll-forward | no | no | Rejected by `avk check` and preflight, before any input is read. |

An unsupported run mode fails with
`DEFERRED_ANNUITY does not support IFRS17; it supports Valuation, Cases (StressCapital and
IFRS 17 need a capital and a measurement contract for savings and longevity business first)`.

### Policy table `policies_deferred_annuity`

Each row is one policy. Every column is required.

| Column | Type and rule |
|---|---|
| Policy Number | Nonblank text, unique. |
| Policy Start Date | Date. |
| Age at Policy Start | Whole years, nonnegative. Entry and attained ages must be at or above the first age of `annuitant_mortality`. |
| Gender | `M`, `F`, `Male` or `Female`. |
| Distribution Channel | Integer. It is a key of the surrender rate, surrender charge and commission tables. |
| Deferral Period (Years) | Whole number, positive. The vesting month is policy month 12 × deferral years. The age at vesting (entry age plus deferral years) must be an age of `annuity_factors_deferred_annuity` and below the terminal age. |
| Premium Amount | Annual premium before the modal factor, nonnegative. |
| Premium Frequency | 1, 2, 3, 4, 6 or 12 instalments a year. The number must be a key of `premium_frequency_factors`. |
| Premium Payment Term | Whole number of years, nonnegative, at most the deferral period. |
| Guaranteed Crediting Rate | Annual rate credited to the account in deferral as a fraction, above -1. A rate of 0.25 or more warns. |
| Account Value | The account at the valuation date, nonnegative. It is read for a policy in deferral. For a policy in payment it is ignored, with a warning when nonzero. |
| Premiums Paid to Date | Nonnegative: the death benefit's guaranteed minimum. For a policy in deferral it may not exceed the instalments scheduled to the valuation date, and it is 0 for a policy issued after it. |
| Guarantee Period (Months) | Whole number, nonnegative. It is a key of `annuity_factors_deferred_annuity`. The first payments after vesting, up to this many, are paid whether or not the annuitant lives. |
| Payment Timing | `Advance` (start of the month) or `Arrears` (end of the month). |
| Policy Status | `Deferred`, `In Payment` or `Guarantee Only` (the annuitant has died and guaranteed payments remain). |
| Monthly Income | The income in payment, at most two decimals. It must be positive for a policy in payment. For a policy in deferral it is ignored, with a warning when nonzero: vesting sets the income. |
| Product Code or Product_Code | Optional. Use `DEFERRED_ANNUITY` when present. |

Durations follow the family-wide convention: the valuation month counts. These state rules
are checked before projection:

- A `Deferred` policy must not be past its vesting month. A policy whose vesting month is the
  valuation month is still `Deferred`: it vests at step 0 and is paid from step 1.
- An `In Payment` or `Guarantee Only` policy must be past its vesting month.
- A `Guarantee Only` policy needs a guaranteed payment after the valuation date.
- A living annuitant must be below the terminal age.
- `Projection_Term` must reach every policy's last possible payment: the terminal age for
  a life income.

### Basis

| Table | Format | Content |
|---|---|---|
| `annuitant_mortality` | `avk_mortality_v1` | Annual mortality by age and sex, in deferral and in payment (the immediate annuity's table). |
| `surrender_rates_deferred_annuity` | `avk_lapse_v1` | Annual surrender rate by policy year and channel. |
| `surrender_charges_deferred_annuity` | `avk_lapse_v1` | The share of the account kept on surrender, by policy year and channel. |
| `commissions_deferred_annuity` | `avk_commission_v1` | Commission rate on premiums by policy year and channel. |
| `annuity_factors_deferred_annuity` | `avk_ul_year_key_v1` | The guaranteed price of an income of 1 a month, by age at vesting (`year`, consecutive from 1) and guarantee months (`key`), field `annuity_factor`. |
| `premium_frequency_factors` | `avk_frequencies_v1` | Instalment per unit of annual premium (column `deferred_annuity`). |
| `interest_rates` | `avk_curves_v1` | VROI (reserving) and the reference forward curve (best estimate). |

Product parameters (`product_parameters`, column `DEFERRED_ANNUITY`):

- `annual_management_charge`: a twelfth is deducted each month in deferral, on the account
  after the deposit. `monthly_policy_fee` is deducted with it. Together they never take
  more than the account.
- `initial_expense`: paid once, in policy month 1. `deferral_expense`: a year, spread
  monthly over the deferral period and inflated. `expense_per_payment`: paid with each
  payment and inflated. `Inflation` inflates both from the valuation date.
- `annuity_terminal_age`: annuitants surviving the month in which they reach it leave at
  its end.
- `prudent_margin_mortality`, `prudent_margin_lapse` and `prudent_margin_expense`: the
  reserving basis loads each rate by (1 + margin). A negative mortality margin (lighter
  mortality) is prudent for the income, and it also applies in deferral.

### The monthly order of events

In deferral, each month runs in this order. This is the documented precedence:

1. At the start of the month, the lives in deferral pay the instalment due, and it is
   deposited in their accounts. The management charge and the policy fee are deducted.
   Commission and the initial and deferral expenses are paid.
2. The account after charges is credited a month's interest at the policy's guaranteed rate,
   `(1 + rate)^(1/12) - 1`.
3. During the month, deaths come out of the lives in deferral. Each death is paid the larger
   of the account and the premiums paid, at the end of the month.
4. At the end of the month, surrenders come out of the survivors of death. Each surrender is
   paid the account less the surrender charge of the policy year. **No surrender happens in
   the vesting month.**
5. At the end of the vesting month, every remaining life vests. The account converts into
   the income, and no cash is paid: `cashflows_vesting_proceeds_*` reports the converted
   accounts. A death in the vesting month is paid the death benefit and does not vest.

In payment, from the month after vesting, the payout contract applies. Annuitants die
during the month. A death within the guarantee moves the contract to the guarantee-only
state. A payment in advance goes to the annuitants alive at the start of the month and to
the guarantee-only contracts. A payment in arrears goes to the annuitants surviving the
month and, while the payment is guaranteed, to the guarantee-only contracts and the month's
deaths. Each payment carries `expense_per_payment`.

Annual rates convert to monthly rates as `1 - (1 - rate)^(1/12)`. Nothing exits at the
valuation instant (step 0).

### Conversion, reserves and outputs

The age at vesting is the entry age plus the deferral years. The annuity factor is read at
that age and at the policy's guarantee, and the income is the account at vesting divided by
the factor. The income is then fixed. The seriatim file reports each policy's
`Vesting_Month` and `Annuity_Factor`. A test checks the conversion through these: the
payment per paid life times the factor equals the account per vested life.

Two cashflow streams are discounted backwards at the basis's rate, with each cashflow at the
end of the month. Reserving uses VROI with margins, and best estimate uses the reference
forward rate. The streams are:

- deferral: premiums less commission and expenses, paid at the start of the month with a
  month's interest, then death and surrender benefits;
- payout: payments and their expenses.

`cashflows_deferral_reserve_*` and `cashflows_payout_reserve_*` are their present values at
the end of each month, and `cashflows_reserve_*` is their sum. The split follows the
cashflow stream, not the state: the payout reserve of a policy in deferral already holds the
income its account will buy. The reserve is not floored at the account or the surrender
value.

Outputs:

- `decrements_*` cover the lives in deferral (`lives_so_begin`, `deferral_deaths`,
  `surrenders`, `vestings`, `lives_so_end`), the annuitants (`annuitants_begin`,
  `annuitant_deaths`, `terminal_exits`, `annuitants_end`) and the guarantee-only contracts
  (`guarantee_begin`, `guarantee_end`). They also give `paid_lives`, `in_payment_end`, and
  `in_force_end`: every contract with something still to come.
- `cashflows_*` give the items above, interest, the net cashflows of each stream and in
  total, the reserves and `reserve_pp`.
- The [ledger](#the-policy-account) columns follow the lives in deferral. After vesting,
  the per-policy account columns keep the converted amount, with no further flows. The
  in-force account columns are zero after vesting.
- The seriatim file holds `ledger_opening_account`, `cashflows_reserve_{reserving,BE}` at
  the valuation date, `Vesting_Month` and `Annuity_Factor`.

### Worked examples

Both examples are reproduced by `tests/savings/test_deferred.py`. An independent
plain-Python calculator (`tests/savings/deferred_oracle.py`) agrees with the engine on every
policy month and on the book, on both bases.

**1. The ledger closes at 1,100.** The policy in deferral has a 15-year deferral period. It
pays 100 a year and has paid ten premiums (Account Value and Premiums Paid to Date both
1,000), and its eleventh premium falls due in projection month 1. Mortality, surrender
rates, the management charge, the policy fee and the crediting rate are all set to zero. In
month 1 the account opens at 1,000, receives a deposit of 100 and closes at **1,100**.

**2. Surrender before vesting and death in the vesting month.** The life is male, aged 60
at entry, with a 5-year deferral and 1,200 a year for 5 years. All five premiums are paid
(Premiums Paid to Date 6,000), the account is 5,500 at the valuation date, crediting is 2%,
and payment is in arrears with no guarantee. The demo basis charges 0.75% a year and a fee
of 2 a month. Month 1 is policy month 59, and the policy vests at the end of month 2 (policy
month 60), at age 65. The best-estimate figures are:

- **Month 1:** the account opens at 5,500.00. The charge is 5,500 × 0.75% / 12 + 2 = 5.44,
  and crediting adds 9.07, so the account closes at 5,503.64. The year-5 surrender charge is
  1%, so each surrender is paid 5,448.60 (0.003394 of a life surrenders: 18.49). Each death
  (0.000602) is paid the premiums paid, 6,000, because the account is smaller.
- **Month 2 (vesting):** nobody surrenders. 0.000599 die and are paid 6,000 each. The other
  0.995405 vest with an account of 5,507.28 each (5,481.97 in total).
- **Month 3:** the annuity factor for age 65 without a guarantee is 206.9827, so the income
  is 5,507.28 / 206.9827 = **26.61** a month. The 0.994739 annuitants who survive the month
  are paid 26.47 in total.
- **Reserve:** at the valuation date it is 4,963.78 on best estimate (reference forward
  3.8%) and 5,486.90 on reserving (VROI 3.2%, margins). Both are below the account of 5,500:
  the demo prices the guaranteed income at 2% interest, and the reserve discounts it at
  higher rates.

### Demo

The demo basis and book are invented teaching values. The demo
[basis note](../../src/avk/demo/README.md#deferred-annuity-deferred_annuity) lists the
rates and the annuity factor formula.

### Decisions for the maintainer

The following are documented defaults that need the maintainer's sign-off:

- The event order in deferral: premium, charges and crediting first, then death, then
  surrender. Vesting happens at the end of the vesting month, with no surrender in that
  month. A death in the vesting month is paid the death benefit and is not converted.
- The guaranteed amounts: the death benefit floor of premiums paid, the surrender value
  (the account less a charge by policy year) and the crediting rate guaranteed per policy.
- The conversion: a guaranteed annuity factor table by age at vesting and guarantee, with
  the age at vesting taken as entry age plus deferral years. Advance and arrears share one
  income. The policyholder has no cash or guarantee option at vesting.
- The same mortality table and margin apply in deferral and in payment.
- The reserve is not floored at the account or the surrender value, and it is split by
  cashflow stream, not by state.
- After vesting, the per-policy account columns keep the converted amount.
- The deferral expense, charges and crediting also apply in the vesting month. The
  per-payment expense starts with the first payment.
