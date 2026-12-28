# Solvency II

This page is the method: what AVK calculates under Solvency II, which rule each step follows, and
where it simplifies. It is written so that a second person can recalculate a result from this page
and the inputs alone.

**AVK is not an approved regulatory tool.** It follows the standard formula as read here. An insurer
needs its own review, and its supervisor's approval where the rules ask for it.

## Which rules, and from when

| Name in the run file | Valuation dates | Law |
|---|---|---|
| `before_2027` | up to 29 January 2027 | Directive 2009/138/EC and Delegated Regulation (EU) 2015/35, as in force on 14 November 2024 |
| `from_2027` | from 30 January 2027 | The same, as amended by Directive (EU) 2025/2 and Delegated Regulation (EU) 2026/269 |

The version follows the valuation date. The run file can name the other version, for example to see
the effect of the change on today's book. Every output row carries the version used.

## Run it

Take a run file that already works as a `Valuation` and change two things: the run type, and a
`Solvency_II` block.

```yaml
Valuation_Date: 2026-12-31
Run_Type: SolvencyII
Solvency_II:
  Currency: EUR
  Curve:
    Path: EIOPA_RFR_20261231_Term_Structures.xlsx   # the workbook as EIOPA publishes it
    Column: EUR                                      # a currency or country of the workbook
  Volatility_Adjustment: published                   # leave out for none
  Reinsurer_Default_Probability: 0.002               # leave out for none
```

`avk check` reads the curve and every policy before anything is projected. The run writes:

| File | Contents |
|---|---|
| `solvency_ii_technical_provisions.csv` | One amount per product and item, and the total of the run |
| `solvency_ii_curve.csv` | The rates used: basic, adjusted, forward and discount factor for each year |
| `solvency_ii_capital.csv` | With a `Capital` block: the capital for each risk, by product and for the run |
| `solvency_ii_policies.csv` | Each policy's part of the best estimate, when `Output_seriatim_cf_flag` is 1 |

`Curve.Path` can also name a CSV with the columns `maturity`, `rate` and, for an adjusted curve,
`rate_with_adjustment`. Rates are fractions: `0.025` is 2.5%. `Curve.Phasing_In: true` picks the
phasing-in sheets of the workbook that EIOPA publishes for the rules from 2027.

From 30 January 2027 the adjustment depends on the insurer's own bonds, so it takes a block:

```yaml
  Volatility_Adjustment:
    Sensitivity_Ratio: 0.8          # CSSR, required
    First_Smoothing_Point: 20       # required with EIOPA's workbook, which does not state it
    Ultimate_Forward_Rate: 0.033    # the same
    Macro_Adjustment: 0.0           # euro only, optional
```

EIOPA's workbook states the spread and the liquid forward rate. With a CSV, give
`Risk_Corrected_Spread`, `Last_Liquid_Forward_Rate` and `Last_Forward_Weight` as well. AVK first rebuilds
the published basic curve from these settings and stops if the two differ by more than 0.002
percentage points.

For the capital requirement add a `Capital` block. Every line in it is optional:

```yaml
  Capital:
    Annuities_Open_To_Revision: [IMMEDIATE_ANNUITY]  # annuities that law or health can raise
    Group_Business: [TERM]                           # mass lapse of 70% instead of 40%
```

"DR" below is Delegated Regulation 2015/35 and "Dir" is Directive 2009/138/EC. A rule without a
version is the same in both.

## 1. Best estimate

**Rule.** The best estimate is the expected present value of all future cashflows, gross of
reinsurance, on the relevant risk-free curve (Dir 77(2), DR 28). It includes every expense of
servicing the contracts: administration, claims, acquisition and investment management (DR 31).
Amounts recoverable from reinsurers are valued separately (Dir 81, DR 41).

### The curve

The curve is an input. AVK reads the monthly file that EIOPA publishes, or a table of annual rates.
It never supplies a curve of its own, and the demo's rates are invented.

A published rate `r(m)` is an annual zero-coupon rate for a whole number of years `m`. AVK needs
monthly rates, so it holds the forward rate constant inside each year:

```text
D(0) = 1,   D(m) = (1 + r(m))^(-m)
F(k) = D(k-1) / D(k) - 1                 forward rate of year k
i(t) = (1 + F(k))^(1/12) - 1             month t, where k = ceiling(t / 12)
v(0) = 1,   v(t) = v(t-1) / (1 + i(t))   so v(12 m) = D(m) exactly
```

The same monthly rates replace every investment return in the projection: unit funds, credited
interest and the with-profits fund. Assets are therefore assumed to earn the risk-free rate, which
is what makes the value consistent with the market (Dir 75 and 76).

### The volatility adjustment

The adjustment is optional and needs the supervisor's approval in many cases (Dir 77d). It enters
the best estimate only. It never enters the discounting of the risk margin (DR 37(1)(d)).

- **`before_2027`.** EIOPA publishes the adjusted curve. AVK uses that curve as published.
- **`from_2027`.** The insurer's own ratio decides the amount (Dir 77d(3), DR 51a):
  `VA = 85% x CSSR x RCS`. `RCS` is the risk-corrected spread that EIOPA publishes for the currency.
  `CSSR` is the credit spread sensitivity ratio, between 0 and 1. It depends on the insurer's bonds,
  so the run file must state it: AVK has no default. A euro business may add the macro adjustment of
  its country as an amount (Dir 77d(4)).

From 2027 the adjusted curve has to be rebuilt, because the adjustment stops at the first smoothing
point and the rest is extrapolated again (DR 46(1a) to 46(2)). With `S` the first smoothing point,
`U` the ultimate forward rate, `L` the last liquid forward rate and `a` the speed (0.40 for the
Swedish krona, 0.11 for every other currency):

```text
up to S:    r'(m) = (1 + r(m)) (1 + VA) - 1
beyond S:   L' = L + w ln(1 + VA)
            f(h) = ln(1 + U) + (L' - ln(1 + U)) (1 - exp(-a h)) / (a h)
            r'(S + h) = ((1 + r'(S))^S exp(h f(h)))^(1 / (S + h)) - 1
```

`w` is the weight, inside `L`, of the last forward rate before `S`: only that part of `L` carries the
adjustment (DR 46(1c)). With `VA = 0` the same formula gives the basic curve.
`L` is continuously compounded, as EIOPA publishes it. `VA` is the whole adjustment: the macro part is
already in it.

### The cashflows

For each policy, in month `t`, weighted with the probability that the policy is still there:

| At the start of the month | At the end of the month |
|---|---|
| premiums `P`, expenses and commission `E` (all but claim expenses), premiums to the reinsurer `H` | benefits `B`, claim expenses `K`, recoveries from the reinsurer `R` |

```text
Gross best estimate  G(s) = sum over t > s of [ (E(t) - P(t)) v(t-1) + (B(t) + K(t)) v(t) ] / v(s)
Recoverable          A(s) = sum over t > s of [ R(t) v(t) - H(t) v(t-1) ] / v(s)
Net best estimate    N(s) = G(s) - A(s)
```

`s = 0` is the valuation date. A positive best estimate is a liability, so a profitable book can
have a negative one. That is allowed: there is no floor at zero or at the surrender value.

For unit-linked business `G` is the value of the units held plus the present value of the insurer's
own cashflows (charges, expenses, benefits above the fund), with the funds growing at `i(t)`.

### Default of the reinsurer

The recoverable is reduced for the expected loss if the reinsurer defaults (Dir 81, DR 42). AVK uses
the simplified formula that DR 61 allows:

```text
Adjustment = max( 0.5 x PD / (1 - PD) x M, 0 )
M = sum over t of [ (t/12) R(t) v(t) / (1 + z(t)) - ((t-1)/12) H(t) v(t-1) / (1 + z(t-1)) ]
z(t) = v(t)^(-12/t) - 1,   the t = 1 term of H is 0
```

`M` is the recoverable times its modified duration, summed over the policies of a product: each product
is one group with one reinsurer. `PD` is the reinsurer's probability of default over 12 months and
comes from the run file. Without a `PD` the adjustment is zero and the output says so.

### Policies that have not started

A policy with a start date after the valuation date counts in full. The insurer is bound once the
contract is agreed or the cover begins, whichever comes first (DR 17). Leave out of the policy file any
contract that is not agreed yet.

### What the best estimate leaves out

- **The time value of options and guarantees.** AVK projects one path, so guarantees count only as far
  as they bite on that path. Dir 77(7), from 2027, asks the method to reflect the other paths as well.
  This matters for unit-linked guarantees, universal life and participating business.
- **Contract boundaries** (DR 18). The policy file is taken as it is: premiums beyond a boundary must
  be left out of the inputs.
- **The matching adjustment** and the transitional measures.

## 2. Risk margin

**Rule.** The risk margin is the cost of the capital that another insurer would need if it took the
book over and ran it off (Dir 77(5), DR 37 to 39):

```text
RM = c x sum over y = 0, 1, 2, ... of [ g(y) SCR(y) / (1 + r(y+1))^(y+1) ]
```

| | `before_2027` | `from_2027` |
|---|---|---|
| Rate `c` | 6% (DR 39) | 4.75% (Dir 77(6), DR 39) |
| Time factor `g(y)` | 1 | the larger of `0.96^y` and 0.5 (DR 37(1)) |

`y` counts years from the valuation date and `r` is the basic curve, without volatility adjustment.
The floor of 0.5 takes over from `y = 17`.

`SCR(y)` is the capital of that other insurer after `y` years (DR 38). It covers underwriting risk,
the default of reinsurers and operational risk. It never includes interest rate risk, and there is no
relief from deferred tax. AVK calculates `SCR(y)` in full at each year end of the run-off, on the
expected policies in force, and values the policies on the basic curve. It does not scale the first
year's capital down in proportion. A table of yearly amounts can be supplied instead: a CSV with the
columns `year` and `capital`, one row for each year 0, 1, 2, ..., named in `Risk_Margin_Capital`.

Two readings to know about:

- Market risk other than interest is taken as nil, because the other insurer is assumed to hold the
  assets that keep it lowest (DR 38(1)(h)). For unit-linked business this leaves out the effect of
  share prices on future charges.
- The rules do not say whether `SCR(y)` uses the volatility adjustment. AVK leaves it out, so the
  risk margin does not depend on the adjustment at all.

The margin is calculated for the whole run, as one insurer. It is then shared among the products in
proportion to the margin that each would need alone (DR 37(3) asks for a fair share and does not fix
the method).

## 3. Life underwriting risks

**Rule.** The capital for each risk is the fall in own funds after a sudden change (Dir 105(3), DR 136
to 143). AVK takes the rise in the net best estimate. The risk margin and the volatility adjustment
stay unchanged (DR 83, Dir 77d(6)). Future discretionary bonuses stay unchanged too; letting them fall
is a separate, later step (DR 206). The figures are the same in both versions.

| Risk | Sudden change | Policies that count | Article |
|---|---|---|---|
| Mortality | mortality rates x 1.15, for good | those whose gross best estimate rises | DR 137 |
| Longevity | mortality rates x 0.80, for good | those whose gross best estimate rises | DR 138 |
| Disability and morbidity | rates x 1.35 for 12 months, then x 1.25; recovery rates x 0.80 | all | DR 139 |
| Expenses | expenses x 1.10 and expense inflation + 1 percentage point | all | DR 140 |
| Revision | annuity payments x 1.03 | annuities that can be raised by law or by the health of the insured | DR 141 |
| Lapse up | lapse rates x 1.5, at most 100% | those whose gross best estimate rises | DR 142(2) |
| Lapse down | lapse rates x 0.5, reduced by at most 20 percentage points | those whose gross best estimate rises | DR 142(3) |
| Mass lapse | 40% of policies stop at once (70% for the group business of DR 142(6)(a)) | those whose surrender value exceeds the gross best estimate | DR 142(6) |
| Catastrophe | yearly mortality rate + 0.0015 for 12 months | those whose gross best estimate rises | DR 143 |

### The calculation for one risk

`n` is the expected number of policies in force, and the values below are per policy in force:

```text
loss(policy)     = N after the change - N before it
mass lapse       = share x (surrender value - N)
capital          = sum over the policies that count of [ n x loss(policy) ],  not below 0
capital, lapse   = the largest of lapse up, lapse down and mass lapse, each for the whole book
```

A policy is chosen on its gross best estimate, as the articles say ("technical provisions"). The loss
is net of reinsurance, because own funds are.

`StressCapital` differs: it takes the largest lapse risk policy by policy. It is unchanged.

### The same risks in later years

The risk margin needs each capital amount at the end of year `y` as well. The change then starts at
that date, on the policies expected to be there. AVK projects each of them again: experience is
unchanged up to month `12 y`, changed from month `12 y + 1`, and the losses are values at the end of
month `12 y`. A change for 12 months ends with month `12 y + 12`.

Where a policy in force is in one state, the same figure follows from changes that start today. For a
change that lasts for good, take the value per policy still in force at the end of year `y` and
multiply it by the unchanged number of policies. A 12-month change must start again. With `W(y)` that
value when the 12-month level applies for good, `Z(y)` when the later level applies for good, and
`q(y)` the probability, under the 12-month level, of staying in force during the next year:

```text
value(y) = W(y) - q(y) x [ v(12 y + 12) / v(12 y) ] x ( W(y+1) - Z(y+1) )
```

The first term charges the 12-month level for ever and the second takes it back after a year. For a
catastrophe, `Z` is the value without a change. AVK's tests compare the two ways.

### Putting the life risks together

```text
Life capital = square root of [ sum over i, j of corr(i, j) x capital(i) x capital(j) ]
```

The seven risks are mortality, longevity, disability, expenses, revision, lapse and catastrophe. The
coefficients are those of DR 136(3). With several products in one run, each loss is added up over all of
them first, so the capital of the run is less than the sum of the products.

### Readings that change a figure

- **Expenses.** Commission is fixed by contract and does not change. Prices grow faster from the first
  monthly increase after the change.
- **Reinsurance.** The treaty fixes the premium and the ceded amount for each policy in force. A change
  moves the number of policies that pay the premium and the number of claims that are recovered, not
  the rate or the ceded amount.
- **Prescribed rates.** The flat mortality rate of credit life is set from outside and does not move, so
  the mortality, longevity and catastrophe capital of a book on that rate is nil. Use a mortality table
  where the insurer bears the risk.
- **Participating business.** Its bonuses on this basis do not answer to experience, which is what DR 83
  asks for here. Its lapse rates after a rise stop at 99%, and after a fall they halve without the limit
  of 20 points.
- **Riders.** Accidental death, critical illness and disability riders are treated as part of the life
  contract they belong to: accidental death under mortality, the other two under disability. A rider
  sold as health insurance belongs to the health module (DR 151 to 156), which AVK does not have.
- **Lapse.** Surrender is the only way of leaving that is tested. DR 142(6) asks for the worst way.
- **Revision.** No built-in annuity can be raised by law or by health, so the capital is nil unless the
  run file names the products that can.

## Sources

- Directive 2009/138/EC, consolidated to 30 January 2027, including Directive (EU) 2025/2 of 27 November
  2024: articles 75 to 77e, 81, 101 to 108. [EUR-Lex](https://eur-lex.europa.eu/eli/dir/2009/138/2027-01-30)
- Delegated Regulation (EU) 2015/35, consolidated to 14 November 2024 and to 30 January 2027, including
  Delegated Regulation (EU) 2026/269 of 29 October 2025, which applies from 30 January 2027.
  [EUR-Lex](https://eur-lex.europa.eu/eli/reg_del/2026/269/oj/eng)
- EIOPA, risk-free interest rate term structures, published monthly.
  [EIOPA](https://www.eiopa.europa.eu/tools-and-data/risk-free-interest-rate-term-structures_en)
