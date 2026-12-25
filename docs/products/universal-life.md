# Universal life (UNIVERSAL_LIFE)

UNIVERSAL_LIFE values universal life policies with a minimum crediting guarantee. The
policyholder pays flexible premiums into a policy account. Each month the account pays a
premium load, a policy fee and a cost of insurance, and earns interest at a declared rate
that follows the return on investments less a spread. The contract guarantees that the
credited rate is never below the policy's **minimum credited rate** (the floor). The policy
pays a death benefit, a surrender value or the account at maturity.

The account is the shared [account ledger](savings.md#the-policy-account): it opens at the
valuation date with the in-force **Account Value** from the policy table, and it reconciles
every month for every policy and for the book.

[`avk guarantee-cost`](#the-cost-of-the-floor) values the floor: it projects the same run
with the floor on and off on identical scenario paths and reports the paired difference,
its standard error and the scenarios that drive it.

Run the invented demo:

```powershell
uv run avk demo generate "$HOME\avk-work\demo-ul" --product UNIVERSAL_LIFE --count 10000 --seed 209
uv run avk check "$HOME\avk-work\demo-ul\valuation.json"
uv run avk run "$HOME\avk-work\demo-ul\valuation.json"
uv run avk guarantee-cost "$HOME\avk-work\demo-ul\guarantee.json"
```

The demo folder also holds `cases.json` (a mortality case and a surrender case) and
`guarantee.json` (200 risk-neutral Hull-White paths, aggregate output only).

## Capabilities

| Run mode | reserving | be | Notes |
|---|---|---|---|
| Valuation | yes | yes | Deterministic, generated or supplied scenario paths. |
| Cases (Valuation or Sensitivities with `Cases`) | yes | yes | Mortality, lapse (surrender), expense, inflation and interest shocks. |
| StressCapital | no | no | Rejected by `avk check` and preflight, before any input is read. |
| IFRS17, IFRS17 roll-forward | no | no | Rejected by `avk check` and preflight, before any input is read. |

An unsupported run mode fails with `UNIVERSAL_LIFE does not support StressCapital; it
supports Valuation, Cases (...)`.

## The month

Every amount is per policy in force. The account, its charges, its crediting and its grace
state belong to the contract and are the same on both bases; decrements, expenses and
discounting are on each basis. In one month, in this order:

1. **Premium.** The premium paid is the planned instalment falling due times the premium
    pattern's fraction for the policy year, and is deposited at the start of the month.
    Commission, the initial expense (policy month 1 only) and renewal expenses are paid.
2. **Charges**, deducted at the start of the month:
    - the premium load, a share of the premium deposited;
    - the monthly policy fee, from issue to maturity;
    - the cost of insurance: `NAR * COI rate / 12`. The net amount at risk `NAR` is the
      face amount for the increasing option, and for the level option the face amount less
      the account after the premium load and the fee, never below zero. The annual COI rate
      comes from `coi_rates_universal_life` by attained age and sex.

    The account pays the charges due up to the account after the deposit, and never falls
    below zero. A charge it cannot pay is a **shortfall**, never collected later.

3. **Crediting.** Interest is credited on the account after the deposit and charges:

    ```text
    declared rate (annual) = (1 + roi(t))^12 - 1 - crediting_spread
    credited rate (annual) = max(declared, minimum credited rate)   floor on
                          = declared                               floor off
    credited rate          = max(credited rate, -99%)
    monthly crediting rate = (1 + credited rate)^(1/12) - 1
    ```

    `roi(t)` is the scenario's monthly return on investments for the month (the demo curve,
    or a generated path). The declared rate may be negative. The floor applies to the
    credited rate. With the floor off the declared rate is credited as it is, negative
    included, down to the technical bound of -99% a year (never reached on the demo bases).
    `CONTRACT_FLOOR_CREDIT` is the interest the floor adds: the account before crediting
    times the monthly rate in excess of the unfloored rate.

4. **Deaths** come from the opening lives during the month and are paid the death benefit
    at its end: the larger of the face amount and the closing account (level option), or the
    face amount plus the closing account (increasing option).
5. **Surrenders** come from the survivors of death at the end of the month and are paid the
    closing account less the surrender charge for the policy year and channel.
6. **Depletion lapse.** A month with a shortfall is a month in grace. When the consecutive
    months in grace reach `grace_period_months`, every survivor of death lapses at the end
    of that month, with the empty account and no benefit. A month without a shortfall ends
    the grace. A no-lapse guarantee is not offered.
7. **Maturity.** At the end of the maturity month every remaining life is paid the closing
    account. Nobody surrenders or lapses in the maturity month; a death in it is paid the
    death benefit. After maturity the account is neither charged nor credited.

Partial withdrawals are not modelled. The product holds no reinsurance. The shared
components project the net cashflow, the reserves, the best-estimate profit signature,
solvency capital and the market-consistent present values (as for
[NONPAR_SAVINGS](savings.md)). The reserve is the prospective gross premium reserve, floored
at zero; a book in force holds its opening reserve from the valuation date.

### Bases

| Basis | Decrements | Expenses | Discount and interest |
|---|---|---|---|
| reserving | mortality and surrender rates loaded by `prudent_margin_mortality` and `prudent_margin_lapse` | loaded by `prudent_margin_expense` | `vroi` |
| be | table rates | table amounts | `roi`; the market-consistent values use `reference_forward` |

The account is credited at the declared rate from `roi` on both bases.

## Policy table `policies_universal_life`

Each row is one policy. Every column is required.

| Column | Type and rule |
|---|---|
| Policy Number | Nonblank text, unique. |
| Policy Start Date | Date. The policy must not have matured before the valuation date. |
| Policy Term (Years) | Whole number, positive. The projection must reach the maturity month. |
| Premium Payment Term | Whole number of years of planned premiums, at most the policy term. |
| Age at Policy Start | Whole years, nonnegative. Entry and attained ages must be at or above the first age of `mortality` and `coi_rates_universal_life`. |
| Gender | `M`, `F`, `Male` or `Female`. |
| Distribution Channel | Integer key of the surrender rate, surrender charge and commission tables. |
| Face Amount | Positive. |
| Death Benefit Option | `Level` or `Increasing`. |
| Planned Premium | The planned annual premium, nonnegative (0: no premium). |
| Premium Frequency | 1, 2, 3, 4, 6 or 12 instalments a year. The number must be a key of `premium_frequency_factors`. |
| Premium Pattern | Integer key of `premium_patterns_universal_life`. |
| Account Value | The account at the valuation date, nonnegative; 0 for a policy not yet issued. |
| Minimum Credited Rate | The contractual floor as an annual fraction, above -0.5 and below 0.25. |
| Grace Months Elapsed | Whole number of consecutive months in grace at the valuation date, below `grace_period_months`. Above 0 needs an Account Value of 0; 0 for a policy not yet issued. |
| Product Code or Product_Code | Optional. Use `UNIVERSAL_LIFE` when present. |
| Policy Status or Policy_Status | Optional and ignored. A value other than 1 or blank warns because every row is projected as in force. |

The opening account and grace state are the in-force state: the projection never re-derives
them.

## Assumption tables and parameters

| Table | Format | Contents |
|---|---|---|
| `mortality` | `avk_mortality_v1` | shared decrement mortality by age and sex |
| `coi_rates_universal_life` | `avk_mortality_v1` | annual cost-of-insurance rate per unit of net amount at risk |
| `surrender_rates_universal_life` | `avk_lapse_v1` | annual surrender rate by policy year and channel |
| `surrender_charges_universal_life` | `avk_lapse_v1` | surrender charge as a share of the account, by policy year and channel |
| `commissions_universal_life` | `avk_commission_v1` | commission on premiums paid, by policy year and channel |
| `premium_patterns_universal_life` | `avk_ul_year_key_v1` | the share of the planned premium paid, by policy year and pattern (`premium_fraction`, nonnegative) |
| `expenses_universal_life` | `avk_expenses_v1` | initial expenses by face amount; renewal fixed, premium share and claim expense |
| `premium_frequency_factors` | `avk_frequencies_v1` | the `universal_life` column: instalment per unit of annual premium |
| `interest_rates`, `ifrs17_interest_rates` | `avk_curves_v1` | `roi`, `vroi` and the reference curves |

Product parameters (`product_parameters`, column `UNIVERSAL_LIFE`), beside the shared
margins, profit transfer, tax and capital factors:

| Parameter | Demo | Meaning |
|---|---|---|
| `premium_load` | 0.05 | share of each premium charged to the account |
| `monthly_policy_fee` | 6.0 | fee charged to the account each month |
| `crediting_spread` | 0.015 | annual spread deducted from the annualised `roi` |
| `crediting_floor_applies` | 1 | 1 credits at least the minimum credited rate; 0 removes the floor |
| `grace_period_months` | 2 | consecutive months in grace that end the policy |
| `lapses_after_payment_term` | 1 | surrenders continue after the planned premium term |

## Outputs

The aggregate and per-policy-month files hold decrements (`DECREMENTS_SURRENDERS_*` and
`DECREMENTS_DEPLETION_LAPSES_*` separately), cashflows and reserves on both bases, the
best-estimate profit chain, capital and market-consistent values (`MCEV_*_BE`), and the
ledger (`LEDGER_*_pp` per policy, `LEDGER_*_in_force_*` for the lives in force, with
`LEDGER_FLOOR_CREDIT_IN_FORCE_*`). The per-policy-month file also leads each row with the
contract's own columns, which the aggregate file does not sum: `CONTRACT_PREMIUM_LOAD_CHARGE`,
`CONTRACT_POLICY_FEE_CHARGE`, `CONTRACT_NET_AMOUNT_AT_RISK`, `CONTRACT_COI_RATE`,
`CONTRACT_COI_CHARGE`, `CONTRACT_CHARGES_DUE`, `CONTRACT_CHARGE_SHORTFALL`,
`CONTRACT_GRACE_MONTHS`, `CONTRACT_DECLARED_RATE`, `CONTRACT_CREDITED_RATE`,
`CONTRACT_FLOOR_BINDS`, `CONTRACT_FLOOR_CREDIT`, `CONTRACT_DEATH_BENEFIT_PP` and
`CONTRACT_SURRENDER_VALUE_PP`. The seriatim file holds each policy's opening account,
opening reserves and present values at step 0 and its annualised premium at step 1.

## The cost of the floor

```powershell
uv run avk guarantee-cost "$HOME\avk-work\demo-ul\guarantee.json" --top 10
```

or `avk.api.guarantee_cost(run_file, output=..., top=10)`. The run file is a Valuation of
UNIVERSAL_LIFE without Cases, usually with generated scenario paths. The run is projected
twice, with `crediting_floor_applies` 1 and 0, every other input unchanged. A generated
scenario set depends only on its settings and the curves, so both projections see identical
paths. Each leg checks the source fingerprints against the initial check before projecting
and stops if an input changed.

**Liability.** For each path `k` the liability is the negative of the best-estimate liability
output at the valuation date, `-MCEV_BEL_BE` at step 0: the present value, discounted on the
path's own reference rates, of benefits, expenses and commission less premiums. The path's
guarantee cost is the liability with the floor less the liability without it:

```text
c(k) = L_on(k) - L_off(k)
cost = sum(w(k) c(k))                                     (w(k) the path probabilities)
standard error = sample standard deviation of the unit means / sqrt(number of units)
```

The standard error requires equal path weights and at least two independent simulation
units of the same size. Each independent path is one unit. With antithetic paths, average
the two costs in each pair first and use those pair means. The report gives a reason when
the sampling design does not support a standard error. The path CSV gives the unit for
each path in `Simulation_Unit` when the source states it. The report also gives each
liability's mean and standard error, and the correlation of the liabilities across paths. Each
path's contribution `w(k) c(k)` ranks the driving scenarios; each is described by its average
annual return on investments over ten years (`roi_average_10y`), its lowest twelve-month
return (`roi_lowest_12m`), the interest the floor added to the accounts in force
(`Floor_Credit`, undiscounted) and the months the floor bound (`Floor_Binding_Months`).

Files under `<Output_path>/guarantee_cost` (or `--output`): `floor_on/` and `floor_off/` hold
each projection's aggregate output; `guarantee_cost_paths.csv` (one row per path),
`guarantee_cost_drivers.csv` (the largest contributions with their cumulative share) and
`guarantee_cost_summary.json`.

**Measure.** Under `risk_neutral` paths the cost is a market-consistent value. Under
`real_world` paths it is a real-world expectation of pathwise-discounted amounts, labelled as
such and not a market price. On the single deterministic path it is the floor's intrinsic
value, with no standard error.

**Policyholder behaviour, before reading the number.** Surrender rates do not respond to the
credited rate: there is no dynamic lapse, so policyholders do not stay longer when the floor
is in the money or leave when market rates rise. Premiums follow each policy's premium
pattern on every path, so nobody pays more into an account earning the floor. Both
behaviours would raise the cost; the figure is therefore the cost of the floor for a book
that behaves as its assumptions say on every path. Policies issued after the valuation date
have no present value at step 0 (the shared market-consistent convention) and are not in the
cost.

### Demo result

The 10,000-policy demo book (`guarantee.json`: 200 risk-neutral Hull-White paths, mean
reversion 0.05, volatility 0.01 a year, seed 2026), both projections in about 4.5 minutes
on a laptop:

| | Mean | Standard error |
|---|---:|---:|
| Liability with the floor | 310,802,496 | 1,445,606 |
| Liability without the floor | 293,722,762 | 142,770 |
| Guarantee cost (paired) | 17,079,733 | 1,566,253 |

The floor costs about 5.8% of the floored liability. Every path's cost is positive (the
smallest is 26,125). The paths with persistently low returns drive it: the cost's
correlation with the ten-year average return is -0.81, and with the lowest twelve-month
return -0.72. The three largest contributions come from paths averaging 1.3% to 1.8% a year
over ten years, against a median path of 4.1%, and the ten largest make up 25% of the cost.
Without the floor the account follows the market, so that liability moves little with the
path; the floor carries most of the variance, the two liabilities are negatively
correlated (-0.83), and the standard error of the paired difference is close to that of the
floored liability. More paths shrink it at the usual rate of one over the square root of
their number.

## Evidence

- `tests/universal_life/oracle.py`, an independent plain-Python calculator reading the basis
  CSV files, agrees per policy month and for the book on both bases, with the floor on and
  off, on the deterministic path and on generated Hull-White paths.
- Hand-reconciled years where the floor binds (3%) and never binds (1% against a declared
  2.5%), with the closed form `A = 10000 g^12 - 6 (g + ... + g^12)`.
- Zero premium, zero charges, a depleted fund (grace, depletion lapse, a cure), surrender,
  simultaneous death, surrender and depletion, and maturity (including an empty account in
  the maturity month).
- Floor dominance: with the same balance before crediting, the floored credit is at least
  the unfloored credit, strictly when the floor binds; the floored account is never below
  the unfloored one on any path.
- The paired cost equals the mean of the path differences, with the standard error formula
  above; with floors that never bind every path's cost is exactly zero.
- Every capability cell and every validation rule.

## Decisions for the maintainer

The defaults above are in force until decided:

- **Charge timing:** charges are deducted at the start of the month before crediting, the
  cost of insurance on the net amount at risk after the premium load and fee; a charge the
  account cannot pay is waived, not carried to the death benefit or recovered later.
- **Guarantee basis:** the floor is an annual effective rate applied to the annualised
  declared rate each month (`roi` compounded to a year less the spread), converted to a
  monthly rate; the floor-off counterfactual credits negative declared rates.
- **Liability definition:** the guarantee cost reads the best-estimate market-consistent
  liability (`MCEV_BEL_BE`) at the valuation date; the reserve is the prospective gross
  premium reserve floored at zero, not floored at the surrender value or the account.
