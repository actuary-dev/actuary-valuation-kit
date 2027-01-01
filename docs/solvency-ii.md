# Solvency II

This page is the method: what AVK calculates under Solvency II, which rule each step follows, and
where it simplifies. It is written so that a second person can recalculate a result from this page
and the inputs alone.

**AVK is not an approved regulatory tool.** It follows the standard formula as read here. An insurer
needs its own review, and its supervisor's approval where the rules ask for it. [What the run covers](solvency-ii-scope.md)
lists the products, the rules left out and the simplifications on one page.

## Which rules, and from when

| Name in the run file | Valuation dates | Law |
|---|---|---|
| `before_2027` | up to 29 January 2027 | Directive 2009/138/EC and Delegated Regulation (EU) 2015/35, as in force on 14 November 2024 |
| `from_2027` | from 30 January 2027 | The same, as amended by Directive (EU) 2025/2 and Delegated Regulation (EU) 2026/269 |

The version follows the valuation date. The run file can name the other version, for example to see
the effect of the change on today's book. Every output row carries the version used.

The run type is for every built-in product except those of the United States, which it refuses, and for
products that you make from the others.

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
    Column: EUR                                      # a currency or country of the workbook; optional
  Volatility_Adjustment: published                   # leave out for none
  Reinsurer_Default_Probability: 0.002               # needed with a reinsurance treaty, 0 for none
```

`avk check` reads the curve and every policy before anything is projected. It refuses a `Projection_Term`
that ends before the last policy does. The column `Remark` stands beside the figures of the products whose
guarantees have no time value here, and of the riders, which count with the life risks or as health business. The notes of the
run name everything else that is left out. The run writes:

| File | Contents |
|---|---|
| `solvency_ii_technical_provisions.csv` | One amount per product and item, and the total of the run |
| `solvency_ii_paths.csv` | With `Guarantees`, the discount tests and the sampling errors of capital changes |
| `solvency_ii_curve.csv` | The rates used: basic, adjusted, forward and discount factor for each year |
| `solvency_ii_capital.csv` | With a `Capital` block: each risk, the Solvency Capital Requirement and the Minimum Capital Requirement |
| `solvency_ii_risk_margin.csv` | The capital of each future year and its cost, which add up to the risk margin |
| `solvency_ii_balance_sheet.csv` | With a `Balance_Sheet` block: assets, liabilities, basic and eligible own funds, and the coverage ratios |
| `solvency_ii_own_funds_movement.csv` | With an `Opening_Run`: the movement in basic own funds between the two dates |
| `solvency_ii_policies.csv` | Each policy's part of the best estimate, when `Output_seriatim_cf_flag` is 1 |

`Curve.Path` can also name a CSV with the columns `maturity`, `rate` and, for an adjusted curve,
`rate_with_adjustment`. A `Capital` block also needs `rate_up` and `rate_down`. Rates are fractions:
`0.025` is 2.5%. Without a `Column` AVK reads the column of the run's currency. The workbook with one
column per country needs it for every currency but the euro. `Curve.Phasing_In: true` picks the phasing-in sheets of the workbook that EIOPA
publishes for the rules from 2027.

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
    Health:                                          # riders that are health business
      Products: [DISABILITY_RIDER, CRITICAL_ILLNESS_RIDER]
      Mass_Accident_Ratio: 0.002                     # your country's ratio in Annex XVI
    Assets: assets.csv                               # section 4 has the columns
    Symmetric_Adjustment: 0.02                       # EIOPA's figure for the valuation date
    Past_Years:                                      # gross of reinsurance, for operational risk
      Premiums: 1200000
      Premiums_Year_Before: 1100000
      Unit_Linked_Premiums: 0                        # the part of Premiums that is unit-linked
      Unit_Linked_Premiums_Year_Before: 0
      Unit_Linked_Expenses: 0
    Bonus_Cut: 0.5                                   # share of a with-profits loss passed on
    Tax_Rate: 0.25
    Net_Deferred_Tax_Liability: 100000               # these two limit the relief from tax
    Supported_Future_Tax_Relief: 0
    Minimum_Capital_Floor: 4000000                   # give it when the currency is not EUR
```

With this block the run projects the capital of every later year too, and the technical provisions
include the risk margin. This takes longer than the rest of the run.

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

For eight currencies EIOPA's files of November 2026 give two different first smoothing points. The curves
from 2027 follow from the second one, which is also the point in EIOPA's workbook with the old layout:

| Currency | Parameter file | Published curve |
|---|---|---|
| Australian dollar | 10 | 30 |
| Canadian dollar | 10 | 30 |
| Chinese yuan | 5 | 10 |
| Czech koruna | 10 | 15 |
| Hungarian forint | 10 | 15 |
| Japanese yen | 20 | 30 |
| Pound sterling | 30 | 50 |
| US dollar | 20 | 30 |

For the yuan the ultimate forward rate differs too: 4.05% in the parameter file and 4.2% in the curve. A run
with a volatility adjustment in one of these currencies says so. AVK stops when the point in the run file
does not rebuild the published curve.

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
comes from the run file. A run refuses a product whose basis has a reinsurance treaty when the file gives
no `PD`. A `PD` of 0 means no adjustment, and the output says so.

### Policies that have not started

A policy with a start date after the valuation date counts in full. The insurer is bound once the
contract is agreed or the cover begins, whichever comes first (DR 17). Leave out of the policy file any
contract that is not agreed yet.

### The time value of guarantees

**Rule.** The best estimate takes every guarantee and option into account (DR 32). Where its value depends on
how the future differs from the expectation, the method must reflect that (DR 34(4) and (5); from 2027 also Dir
77(7)). A market model must agree with market prices, allow no arbitrage and start from the same risk-free curve
(DR 22(3)).

One path shows a guarantee only as far as it bites on that path. With a `Guarantees` block AVK values the same
policies on many paths, and the time value is the difference:

```text
best estimate  =  weighted mean over the paths k of V(k)
time value     =  best estimate - V(central)
```

`V(central)` is the value on the one path of the curve, as above. `V(k)` is the value with the investment
returns and the discount rates of path `k`. Without the block nothing changes, and the output says that the time
value is left out.

**The paths.** Every path moves the monthly rate `i(t)` of the curve by a factor:

```text
1 + i(k, t) = ( 1 + i(t) ) x exp( Y(k, t) )
```

`Y(k, t)` is the integral over month `t` of a Hull-White short rate around the curve, with mean reversion `a`
and volatility `sigma`. Its drift contains the term that makes the mean of the discount factors equal to the
curve: `mean of v(k, t) = v(t)`. The paths come in pairs with mirrored random numbers. `sigma` and `a` are the
user's: AVK supplies no market data and says so in the notes. A file of paths can take their place. AVK then
divides each of its rates by the curve it was made for, so `exp( Y )` is known and a changed curve can use it.

**The funds of unit-linked policies.** Each asset class `c` earns the interest rate of the path times a random
factor of its own:

```text
1 + r_c(k, t) = ( 1 + i(k, t) ) x X_c(k, t)        X_c = exp( s_c z_c(k, t) - s_c^2 / 2 )        s_c = sigma_c / sqrt(12)
```

`z_c` is normal with mean 0 and variance 1, independent from month to month, and changes sign in the mirrored
path. The mean of `X_c` is 1, so a fund that is discounted along its own path keeps its value on average,
whatever its volatility. The volatilities `sigma_c` per year and the correlations are the user's. The correlation
of `z_c` with interest rates is the one with the random part of the month's change of the short rate. A class without a volatility
earns the interest rate of the path, and the notes name it. A fund's own outperformance (its alpha) does not count
on the paths, just as it does not on the central path. Dynamic lapses answer to the fund of each path if the run
has them; other lapses do not.

**The bonuses of participating policies.** On the central path every policy keeps the bonus rate `rate_mc` of its
variant. On the paths the variant's own bonus rule (`dynamic_bonus = 1`) decides at each anniversary, as the
[product page](products/participating.md#management-actions-and-dynamic-policyholder-behaviour) describes, with
three differences: it starts from `rate_mc`, the fund earns the return of the path, and the reference balance earns
the curve. The insurer so cuts bonuses only after a return below the curve, and raises them only after one above
it:

```text
1 + f(k, t)    =  ( 1 + i(k, t) ) x ( w X_c(k, t) + 1 - w )           return of the fund on path k
experience(k)  =  ( asset share at f(k, t) - asset share at i(t) ) / ( sum assured + bonuses declared so far )
target rate    =  rate_mc + rule_sensitivity x experience(k)          then the rule's limits, step, floor and cap
```

`w` is the share weight of the fund. All its shares follow the one asset class `c` that the run names, and the
rest of the fund earns the interest rate of the path. Bonuses paid on death and at maturity and terminal bonuses
follow the declarations of the path. The bonus inside a guaranteed surrender value, and the one a policy takes
along when it becomes paid-up, is the one of the central path plus the bonus declared on the path less the bonus
at `rate_mc`. Surrender values based on the asset share follow the fund of the path. On the central path the
experience is zero, so `V(central)` stays the value without the block. `rate_mc` must lie between the rule's
floor and cap.

A variant with `dynamic_bonus = 0` keeps `rate_mc` on every path. Then only its surrender values answer, and the
notes say so. Lapses do not answer to bonuses. The cost of a new bonus inside the asset share is discounted on
the curve and not on the path, and the paid-up benefit inside a special surrender value keeps its own fixed
rate. The time value can be negative: a rule that cuts faster than it raises lowers the mean of the benefits.

**The test of the paths.** For 1, 10 and 30 years, or the last year of the projection if that is earlier, the
mean of `v(k, t) / v(t)` must be 1 within four standard errors, and so must the mean of the product of the
`X_c(k, t)` up to that year for each asset class with a volatility, or with a column in the user's file. The means are plain ones, before the weights
below. Otherwise the run stops and names the maturity and the class. The standard error here is

```text
SE = standard deviation of the pair means / square root of the number of pairs
```

**The weights.** The paths of a finite sample miss the curve a little. Weights remove that miss, and with it much
of the sampling error. Let `n` be the number of pairs and `x_j(T)` the mean of `v(k, T) / v(T)` over the pair `j`,
for the years `T` of the test. The weights `w_j` of the pairs are the ones closest to `1 / n` (least sum of
squares) for which

```text
sum of w_j = 1        and        sum of w_j x_j(T) = 1  for each T
```

Every mean over the paths uses them: each path of the pair `j` weighs `w_j / 2`. This equals a regression on the
`x_j(T) - 1`, so the standard error comes from what the regression leaves. With `Z` the matrix of a column of ones
and the columns `x_j(T) - 1`, `p` its rank and `e_j` the residuals of the pair means after a least-squares fit on
`Z`:

```text
SE = sqrt( sum of e_j^2 / ( n - p ) ) x sqrt( sum of w_j^2 )
```

If a weight is not positive, or there are no more pairs than columns, all weights are `1 / n`, `Z` is the column of
ones alone, and the notes say so. The paths for capital have weights of their own.

**Capital.** Each change that starts today (every life change, interest rates up and down, and the fall of the
share funds) is valued on the same paths with the same random numbers. A changed curve replaces `i(t)` and keeps
`Y` and `X_c`. The fall of the share funds comes before the first month of each path. The loss of a policy is
the rise of its mean value, and the articles' choice of policies looks at that mean. `Paths_For_Capital` can
limit the number of pairs for this step; both sides of a difference then use the same paths. The bonus rule of
participating policies runs again after each change. It looks at investment returns only, so a life change moves
bonuses just through the size of the asset share, and a changed curve moves the fund and its reference together.
The fall of shares leaves the value of participating business as it is, like on the central path: what lower
bonuses absorb is the [relief of section 4](#relief-from-bonuses).

**Later years.** Paths inside every later year would multiply the work by the number of years. For the risk
margin the part of each loss that comes from the time value therefore runs off with a driver (DR 58(a)):

```text
loss(y) = loss on the central path(y) + [ loss on the paths(0) - loss on the central path(0) ] x U(y) / U(0)
```

The same ratio carries the time value itself into the best estimate of later years. Each product has a ratio of
its own, and the parts of several products are added up afterwards. The driver follows the guarantee policy by
policy, and is never negative:

```text
U(y) = sum over the policies p of the product of max( TV_p, 0 ) x A_p(y) / A_p(0)
```

`TV_p` is the time value of policy `p` today, before reinsurance. `A_p(y)` is the value at the end of year `y`, on
the central path, of what the guarantee still has to serve at each later month end:

| Product | `A_p` counts |
|---|---|
| Universal life | The accounts in force |
| Unit-linked | The unit funds in force |
| Participating | The sum assured and the bonuses declared so far of the policies in force, and for paid-up policies the death benefit on the averages at the start of the month |

The time value of a participating policy can be negative, so `U` takes its size, `| TV_p |`, in place of
`max( TV_p, 0 )`. The amount that runs off keeps its sign.

A policy with `A_p(0) = 0` is left out, and without any time value the ratio is 0 after today. A policy without a
guarantee so has next to no influence. For one maturity guarantee at the money the ratio falls a little more slowly
than the value of the guarantee on the central path.

**Output.** Three more items of the technical provisions, for each product and all together:
`time_value_of_guarantees`, `paths` and `standard_error_of_time_value`. The table `solvency_ii_paths` gives the
standard error of each capital change that used paths, and the mean and the standard error of the path test: item
`discount_ratio` for the curve, and the name of the asset class for a fund. The
balance sheet has no line for the time value, because the gross best estimate contains it. In the movement the
steps of the best estimate are on the central path, and one more step, `time_value_of_guarantees`, is the fall
of the net time value from the earlier date to this one.

**What it leaves out.** Lapses do not answer to the level of interest rates or of bonuses. One volatility holds for every maturity of the interest rate and one for each asset class
at all times, so prices of guarantees that are far in or out of the money can differ from the market's.

To switch it on, add this block under `Solvency_II`. These figures are invented.

```yaml
  Guarantees:
    Paths: 1000
    Seed: 7
    Interest_Volatility: 0.01
    Mean_Reversion: 0.05
    Paths_For_Capital: 200
```

`Paths` and `Paths_For_Capital` are even numbers, at least 4. Capital uses the first `Paths_For_Capital` paths,
or all of them if it is left out. Volatility and mean reversion are per year and can be zero. `avk check`
makes the test before anything is projected.

**How many paths.** Take 100 to try it and 1,000 for a figure that counts. On the invented demo books of 64
policies the standard error of the time value was about 5% of it for universal life and 15% for unit-linked
business with 100 paths, and 1% and 4% with 1,000. The time grows with policies times paths. With 10,240
policies over 31 years, a run with capital, and a fifth of the paths for it, took about 0.3 seconds for each
path of universal life and 0.5 seconds for unit-linked business on one laptop. With few paths and volatile funds
the test of the paths can also fail by chance: with 100 paths it stopped 3 of 20 runs of the unit-linked demo
book. Take more paths then, not another seed: choosing among seeds favours the ones with mild paths.

With unit-linked policies two files take the place of `Interest_Volatility`:

```yaml
  Guarantees:
    Paths: 1000
    Seed: 7
    Mean_Reversion: 0.05
    Assets: volatilities.csv          # variable,volatility
    Correlations: correlations.csv    # risk,other,value
```

They have the format of the [multi-asset model](scenarios.md#multi-asset-model). `Assets` has a row `interest_rate`
with the volatility of the short rate, and a row for each asset class of the funds, such as `ret_eq_large`.
`Correlations` has every ordered pair of those rows. A run with unit-linked policies and without `Assets` stops,
because funds without volatility would leave out most of the time value. The parameter `mc_fund_return_source` must
be 0.

With participating policies the run also needs `Assets` and `Correlations`, and the name of the asset class that the
shares of the fund follow:

```yaml
    Participating_Shares: ret_eq_large
```

To use your own paths, keep `Paths` and give `File: paths.parquet` in place of the seed, volatility and mean
reversion. The file has the [supplied format](scenarios.md#supplied-parquet-format) with equal weights and one
monthly rate, made for the best-estimate curve of this run. For unit-linked policies it also has the monthly
returns of the asset classes, in columns named as above, and for participating policies the column of
`Participating_Shares`. The two members of a pair have consecutive scenario numbers.

`time_value_of_guarantees` is before reinsurance, like the gross best estimate. The changes in
`solvency_ii_paths` are after reinsurance, for the products on paths alone, and before a gain is set to zero. A
movement between two dates needs `Guarantees` at both dates or at neither.

### What the best estimate leaves out

- **The time value of options and guarantees**, for universal life, unit-linked and participating business without
  a `Guarantees` block. AVK projects one path for them, so guarantees count only as far as
  they bite on that path. Dir 77(7), from 2027, asks the method to reflect the other paths as well.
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
the default of reinsurers and operational risk, less what lower bonuses would absorb (sections 3 and
4). It never includes interest rate risk, and there is no relief from deferred tax. AVK calculates
`SCR(y)` in full at each year end of the run-off, on the expected policies in force, and values the
policies on the basic curve. It does not scale the first year's capital down in proportion. A table
of yearly amounts can be supplied instead: a CSV with the columns `year` and `capital`, one row for
each year 0, 1, 2, ..., named in `Risk_Margin_Capital`.

Two points to know about:

- Market risk other than interest is taken as nil, because the other insurer is assumed to hold the
  assets that keep it lowest (DR 38(1)(h)). For unit-linked business this leaves out the effect of
  share prices on future charges.
- `SCR(y)` has no volatility adjustment, so the risk margin does not depend on the adjustment at all.
  EIOPA says that the other insurer applies neither this nor the other long-term guarantee measures, and
  that the capital has to be calculated again without them (Guideline 2 of its guidelines on those
  measures, EIOPA-BoS-15/111-Rev1 of 5 November 2026; question 2350).

The margin is calculated for the whole run, as one insurer. It is then shared among the products in
proportion to the margin that each would need alone (DR 37(3) asks for a fair share and does not fix
the method). For these shares each product has the premiums and expenses of its own projection: those of
the past years are given for the whole business.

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

The surrender value of credit life falls by one part for each month left in its term, and the product's
own figure starts a month after the valuation date. For the mass lapse of today AVK goes back from there:
with `n` months left, `n / (n - 1)` times next month's value, and nothing in the last month.

In later years some critical illness and disability policies have a claim in payment, the premiums waived.
A claimant cannot surrender. So a mass lapse leaves everything that existing claimants still cost as it was:
the premiums waived for them and their part of the maintenance expenses. Both are in the surrender value here,
when policies are chosen and in the loss.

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
catastrophe, `Z` is the value without a change.

The second way needs one projection for all years, so AVK uses it where the two agree:

| Change | Products |
|---|---|
| Mortality, longevity, catastrophe | Term, credit life, the three riders, savings without profits, universal life, unit-linked |
| Lapse up and down | Term, credit life, accidental death rider, savings without profits, universal life, deferred annuity |
| Expenses | All but participating, whose expenses are changed in the cashflows themselves |

Everything else is projected again for each year: lapses of unit-linked policies and of riders with
claimants, disability, the deaths of annuitants whose payments are guaranteed, participating business, and
every product that a user made. So is a policy that the change from today would already have ended by the
end of year `y`. Expenses take two projections, one with the higher level and one with the faster growth
as well: claim and initial expenses do not grow with prices, and the two tell the parts apart. AVK's tests
compare the two ways for each product and change in the table.

### Putting the life risks together

```text
Life capital = square root of [ sum over i, j of corr(i, j) x capital(i) x capital(j) ]
```

The seven risks are mortality, longevity, disability, expenses, revision, lapse and catastrophe. The
coefficients are those of DR 136(3). With several products in one run, each loss is added up over all of
them first, so the capital of the run is never more than the sum of the products, and usually less.

### Riders that are health business

**Rule.** Money paid because of illness, an accident or disability is health insurance (DR 1(3)), and it
belongs to the health module where it can be separated from the life contract (DR 55(7)). That module has a
part for business calculated like life insurance, a part for business calculated like non-life insurance, and
a part for catastrophes (DR 144). AVK projects its riders over their whole term with rates by age, as in life
insurance (DR 55(3)), so they have the first part and the third. The rules are the same in both versions.

Riders count with the life risks unless the run file names them in a `Health` block. The named ones then
leave the life module altogether.

**Like life insurance.** The six changes of DR 152 to 159 are those of the table above without the
catastrophe, for the same policies and with the same losses. Two articles differ: the mass lapse is 40% for group
business too (DR 159(6)), and revision, which would be 4%, touches annuities only (DR 158), so it is nil here. No
AVK rider has a recovery rate. The coefficients of DR 151(3) are those of the life risks without the catastrophe.

**Catastrophe.** Two events hit the riders in force, without any change of the best estimate:

```text
mass accident = r x sum over policies of [ w x n x S ]                     (DR 161)
pandemic      = 0.000075 x sum over disability riders of [ n x S ]         (DR 163)
catastrophe   = square root of [ mass accident^2 + pandemic^2 ]            (DR 160)
health        = square root of [ L^2 + catastrophe^2 + 2 x 0.25 x L x catastrophe ]      (DR 144)
```

`L` is the capital like life insurance. `r` is the share of persons that one accident hits in the country where
the insured persons live. Annex XVI lists it for each country, and the run file gives it. `n` is the
number of policies in force and `S` what the rider pays on its event less what the reinsurer then pays. Both amounts
are those of an event in the next month: the sum assured, for critical illness and disability with the value of
the premiums waived. They are the amounts `D` of `CAR` in section 4. A policy that has not started counts from
the first year end after its start. `w` is the share of those hit who suffer the event that the rider covers (Annex XVI):

| Rider | Event | `w` | Pandemic |
|---|---|---|---|
| Accidental death | death caused by an accident | 10% | no |
| Total and permanent disability | permanent disability caused by an accident | 3.5% | yes |
| Critical illness | a diagnosis: neither event of the rules | 0 | no |

For later years the changes and events happen at the end of year `y`, on the policies expected then.

**With the other risks.** Health is a fourth module beside market, default and life, with a coefficient of
0.25 to each (Dir Annex IV(1)). Section 4 has the formula. What a reinsurer saves is measured on life and
health together. Without the reinsurer, `S` is all that the rider pays.

**What this leaves out.** Business calculated like non-life insurance, such as cover repriced every year;
medical expenses; the concentration of accidents in one building, which DR 160(2)(b) asks for group income
protection; and insured persons in more than one country. A critical illness rider whose contract also pays
on disability after an accident has too little catastrophe capital here.

### Readings that change a figure

- **Expenses.** Commission is fixed by contract and does not change. Prices grow faster from the first
  monthly increase after the change.
- **Reinsurance.** The treaty fixes the premium and the ceded amount for each policy in force. A change
  moves the number of policies that pay the premium and the number of claims that are recovered, not
  the rate or the ceded amount.
- **Prescribed rates.** The flat mortality rate of credit life is set from outside and does not move, so
  the mortality, longevity and catastrophe capital of a book on that rate is nil. Use a mortality table
  where the insurer bears the risk.
- **Extra mortality.** DR 143 raises the rate that the insurer uses. So the catastrophe is added last, after
  a policy's extra mortality factor, the support factor of credit life and a rider's share of mortality.
  The stresses of other run types enter the table rate before these factors. They are unchanged.
- **Participating business.** Its bonuses on this basis do not answer to experience, which is what DR 83
  asks for here. On the paths of a `Guarantees` block they answer to investment returns alone (section 1). Its lapse rates after a rise stop at 99%, and after a fall they halve without the limit
  of 20 points.
- **Riders.** Accidental death, critical illness and disability riders are treated as part of the life
  contract they belong to: accidental death under mortality, the other two under disability. A rider
  named as health business moves to the health module, described above.
- **Lapse.** Surrender is the only way of leaving that is tested. DR 142(6) asks for the worst way.
- **Revision.** No built-in annuity can be raised by law or by health, so the capital is nil unless the
  run file names the products that can.

## 4. Market risks, default, operational risk and the total

**Rule.** The Solvency Capital Requirement is the basic requirement for the market, default, life and health
modules together, plus operational risk, less what lower bonuses and lower taxes would absorb
(Dir 103 to 108, DR 87, DR 164 to 207):

```text
BSCR = square root of [ market^2 + default^2 + life^2 + health^2
                        + 0.5 x ( market x default + market x life + default x life
                                  + health x ( market + default + life ) ) ]
SCR  = BSCR - relief from bonuses + operational risk - relief from deferred tax
```

The 0.5 is twice the correlation of 0.25 in Dir Annex IV(1). `health` is 0 unless the run file names health
business. AVK has no non-life module and no charge for intangible assets.

A loss here is a fall in own funds: the rise in the net best estimate, plus the fall in the assets that
the person supplies, less any rise in them. Units are backed by assets of the same value, so a fall in
units costs the insurer only the charges it no longer earns.

### Interest rates

```text
loss under a scenario = N(scenario curve) - N(curve) + assets(curve) - assets(scenario curve)
interest              = the larger of the losses for rates up and rates down, not below 0
```

Where future bonuses absorb a part, "larger" is decided after that part (see "Relief from bonuses").

The two scenario curves are inputs (DR 166, DR 167), and they come from the same workbook as the basic
curve:

- For the rules from 2027 EIOPA's workbook lists both curves, and AVK reads them.
- For the rules before 2027 its sheet `Shocks` lists the rise and the fall for each maturity, and AVK
  applies them to the basic curve: a rise of at least 1 percentage point, and no fall of a rate below 0.
  The stressed sheets of that workbook are formulas, and the results stored in the file can be out of date.
- A CSV gives the two curves in the columns `rate_up` and `rate_down`.

They replace the basic curve. The volatility adjustment stays: at each maturity, the adjusted rate of a
scenario is the scenario rate plus today's difference between the adjusted and the basic rate, as in
EIOPA's workbook. The products are projected again on each scenario curve, so interest credited and the
growth of funds follow it. The units held today are not changed.

### Spreads

Only assets lose here (DR 176). For a bond with modified duration `D`, at least 1:

```text
fall in value = min( a + b x ( D - start of the band ), 1 )
```

`a` and `b` depend on the credit quality step and the band of `D` (up to 5, 10, 15, 20 and above), as
DR 176(3) sets them, and DR 176(4) for a bond without a rating. Government bonds of the insurer's own
currency area do not fall (DR 180(2)).

### Shares

Type 1 shares fall by 39% and type 2 by 49%, each plus the symmetric adjustment `SA` that EIOPA publishes
(DR 169, DR 172). `SA` lies between -10% and +10% before 2027 and between -13% and +13% from 2027
(Dir 106(3)).

```text
equity = square root of [ E1^2 + 2 x 0.75 x E1 x E2 + E2^2 ]
E1     = fall of the type 1 shares held + loss on unit-linked business after a fall of its share funds
E2     = fall of the type 2 shares held
```

Every share fund of a unit-linked policy counts as type 1, and falls at the start of the first month. The
units held today and the assets behind them fall by the same amount, so both are left out. The loss is the
rise in the value of all later cashflows: the charges that the smaller funds no longer pay.

### Market risk

```text
market = square root of [ I^2 + E^2 + S^2 + 2 x ( A x I x E + B x I x S + 0.75 x E x S ) ]
```

`I`, `E` and `S` are interest, equity and spread. `A = B = 0` when rates up is the worse scenario.
Otherwise `A = 0.5`, and `B = 0.5` before 2027 and 0.25 from 2027 (DR 164(3)).

### Default of the reinsurer and of banks

These are the type 1 exposures of DR 189(2). Each counterparty has a loss given default `LGD` and a
probability of default `PD`:

```text
LGD of the reinsurer = max( 0.5 x ( A(0) + 0.5 x RM ), 0 )        (DR 192(2))
RM                   = max( U without reinsurance - U with it, 0 )                         (DR 196)
U                    = square root of [ life^2 + health^2 + 0.5 x life x health ]
LGD of a bank        = the cash held there                       (DR 192(6))

V_inter = sum over all pairs of different PD values j, k, and j = k, of
          PDj (1 - PDj) PDk (1 - PDk) / ( 1.25 (PDj + PDk) - PDj PDk ) x TLGDj x TLGDk
V_intra = sum over j of 1.5 PDj (1 - PDj) / ( 2.5 - PDj ) x sum of LGD^2 of the counterparties with PDj
sigma   = square root of ( V_inter + V_intra )
default = 3 sigma  where sigma is at most  7% of the total LGD
          5 sigma  where sigma is at most 20% of the total LGD
          the total LGD  otherwise                               (DR 200, DR 201)
```

`TLGDj` is the total `LGD` of the counterparties with probability `PDj`. In `V_inter` the pair (j, k) and
the pair (k, j) both count. A reinsurer whose `PD` is given as 0 is left out altogether. `A(0)` is the
recoverable before the adjustment of section 1. There is one reinsurer for the whole run, with the
`PD` of the run file. `U` without reinsurance uses the loss in `G` instead of `N`, for the
same policies, and chooses its lapse risk after its own relief from bonuses. The `PD` of a bank follows its credit quality step (DR 199(2)), or is 0.5% without one
(DR 199(7)).

### Operational risk

```text
operational = min( 0.3 x BSCR, max( premium part, provision part ) ) + 0.25 x X
premium part   = 0.04 x ( P - Pu ) + max( 0, 0.04 x ( P - 1.2 Q - ( Pu - 1.2 Qu ) ) )
provision part = 0.0045 x max( 0, G - Gu )                       (DR 204)
```

`P` is the premium of the last 12 months, `Q` of the 12 months before, `X` the expenses of the last 12
months for unit-linked business, `G` the gross best estimate. The suffix `u` marks unit-linked business.
These are facts about the past, so the run file gives them. Without them AVK uses the premiums and
expenses projected for the next 12 months, takes `Q = P`, and says so in the output. For the later years of
the risk margin they come from the projection; for year 1, `Q` is `P` once more. Once no policy has a cashflow left, the capital is 0.

### Relief from bonuses

With-profits policyholders share a loss when the insurer cuts future bonuses (DR 206). The run file says
which share `c` of each loss on participating business the insurer would pass on, within the management
actions it can defend (DR 23). It is 0 unless given.

```text
loss after bonuses   = loss of the run - min( c x max( loss of the participating business, 0 ), FDB )
nBSCR                = BSCR calculated from the losses after bonuses
relief from bonuses  = max( min( BSCR - nBSCR, FDB ), 0 )
```

This applies to each life risk and to interest. Falls of assets and default stay as they are. Which of
the three lapse changes and which interest scenario count is decided on the losses after bonuses, for
the BSCR too (DR 142, DR 165(2)).

`FDB` is the value of future discretionary bonuses in the best estimate: for each participating policy,
the bonuses not yet declared that are paid on death and at maturity, and the terminal bonuses.

```text
FDB(s) = sum over t > s of [ deaths(t) x ( bonus paid on death(t) - B(s) )
                             + maturities(t) x ( bonus paid at maturity(t) - B(s) ) ] v(t) / v(s)
```

`B(s)` is the bonus declared up to `s`. The deaths and maturities here are those of policies that still
pay premiums. For a policy that has become paid-up only the terminal bonus is added, so the bonuses it was
given between `s` and that date are left out. Bonuses inside surrender values are left out too. With a
`Guarantees` block `FDB(0)` is the weighted mean over the paths, each with its own bonuses and discount rates. In
later years its difference from the central path runs off with `U(y) / U(0)` of section 1, and `FDB` stays at least 0. `FDB` is
therefore a little low and gives less relief.

### Relief from deferred tax

```text
relief from tax = min( tax rate x ( BSCR - relief from bonuses + operational risk ), limit )
```

The limit is what the insurer can show: its net deferred tax liability, plus the part of future taxable
profit that DR 207(2a) to (2d) lets it count. The run file gives both amounts. They are 0 unless given.

### Minimum Capital Requirement

```text
MCR      = max( combined, absolute floor )
combined = min( max( linear, 0.25 x SCR ), 0.45 x SCR )          (Dir 129, DR 248)
linear   = 0.037 T1 - 0.052 T2 + 0.007 T3 + 0.021 T4 + 0.0007 CAR        (DR 251)
```

`T1` is the net best estimate of participating business less `FDB`, `T2` is `FDB`, `T3` the net best
estimate of unit-linked and `T4` of all other business, each not below 0 and without risk margin.
`CAR` is the sum over policies of `max( D - N, 0 )`, where `D` is what the insurer would pay today on
death or on the insured event, after reinsurance, for the policies in force. The absolute floor is
4,000,000 euro for a life insurer (Dir 129(1)(d)), and AVK refuses a lower one. In another currency the
run file gives it. Without it the requirement has no absolute floor, and the output says so.

### The assets

One CSV row for each holding:

| Column | Meaning |
|---|---|
| `asset` | A name of its own. Cash is one row for each bank, because a bank is one counterparty (DR 199(1)) |
| `class` | `cash`, `government_bond`, `bond`, `equity_type_1` or `equity_type_2` |
| `market_value` | In the currency of the run |
| `credit_quality_step` | 0 to 6, for `bond` and `cash`. Empty means not rated |
| `nominal`, `coupon`, `payments_per_year`, `maturity` | For the two bond classes: amount repaid, yearly coupon rate, 1, 2, 4 or 12 payments, and the date of repayment |

A bond is repaid `M` months after the valuation date, where a part of a month counts as a whole one. It
pays `nominal x coupon / payments_per_year` then, and every `12 / payments_per_year` months before then,
as long as that is after the valuation date. A payment in month `m` is worth its amount times `v(m)` on
the basic curve, times `exp( -z x m / 12 )`. The constant `z` makes the total equal to the market value
and stays the same on the scenario curves. The modified duration is

```text
D = sum of [ (m / 12) x payment x (1 + y)^(-m / 12) ] / market value / (1 + y)
```

with `y` the yearly yield that makes the discounted payments equal to the market value.

Without an asset file the assets have no part in any loss, and the output says so.

### What section 4 leaves out

Property, currency and concentration risk; strategic and long-term holdings of shares; infrastructure;
securitisations and derivatives; collateral of a reinsurer; type 2 exposures such as agents' debts;
ring-fenced funds; simplifications of DR 88 to 112; and the fall in unit-linked bond funds when rates or
spreads rise.

## 5. Balance sheet and own funds

**Rule.** Assets are worth what they would be exchanged for between willing parties, and liabilities what
they would be transferred for (Dir 75). Basic own funds are what is left, plus subordinated debt (Dir 88):

```text
excess           = total assets - total liabilities
basic own funds  = excess + subordinated debt - own shares - foreseeable dividends      (DR 70)
```

| Assets | Liabilities |
|---|---|
| The assets of section 4, at market value | Gross best estimate `G(0)`: participating, unit-linked and other business |
| Assets held for unit-linked policies, at the value of the units | Risk margin |
| Recoverables from the reinsurer, after the default adjustment | Net deferred tax liability |
| Net deferred tax asset | Subordinated debt |
| Other assets | Other liabilities |

AVK calculates the best estimate, the units, the recoverables and the risk margin. The rest comes from the
run file. The asset file leaves out what is held for unit-linked policies, because AVK adds that itself.
The deferred tax liability is the one that limits the relief in section 4. A company has a net deferred
tax liability or a net deferred tax asset, not both.

### Which own funds count

```text
U  = excess - own shares - foreseeable dividends - net deferred tax asset
R  = subordinated debt of Tier 1        T2 = subordinated debt of Tier 2
T3 = subordinated debt of Tier 3 + net deferred tax asset                    (DR 69, 72, 76)

Tier 1            = U + min( R, 0.25 x max( U, 0 ) )                          (DR 82(3))
Tier 2 for SCR    = min( T2, 0.5 x SCR )                                      (DR 82(1))
Tier 3 for SCR    = min( T3, 0.15 x SCR, 0.5 x SCR - Tier 2 for SCR )
Tier 2 for MCR    = min( T2, 0.2 x MCR )                                      (DR 82(2))

SCR ratio = ( Tier 1 + Tier 2 for SCR + Tier 3 for SCR ) / SCR
MCR ratio = ( Tier 1 + Tier 2 for MCR ) / MCR
```

`0.25 x U` keeps `R` within 20% of all Tier 1. The rules do not say whether the part of `R` above that
limit may count as Tier 2. AVK does not count it. A ratio is left out when its requirement is zero.

### The movement between two dates

Give the run file of an earlier date as `Opening_Run`. AVK then values both dates and explains how the own
funds moved. `s` is the number of months between the two dates. Units are left out of every step, because
the assets behind them move by the same amount: `N` below is the net best estimate without units and
before the default adjustment. With `Guarantees`, these values follow the central path and the fall
in net time value is a separate step. The steps are:

```text
expected interest     = - N0(0) x ( a - 1 )
expected cashflows    = - ( N0(s) - N0(0) x a )
change of the curve   = - ( N0'(s) - N0(s) )
new policies          = - N1(0) of the policies that the earlier run did not have
experience and basis  = - ( N1(0) of the policies it did have - N0'(s) )
```

- `N0(0)` is the value at the earlier date, on that date's policies, basis and curve.
- `N0(s)` is what the same projection expected the value to be at the later date, and
  `a = (1 + i(1)) x ... x (1 + i(s))` is the interest in between.
- `N0'(s)` is that projection once more, with the monthly rates of the later date's curve from month
  `s + 1` on. Interest credited and the growth of funds follow it.
- `N1(0)` is the value at the later date. Within a product, a policy is the same one if its policy number is.

"Experience and basis" is therefore what remains: deaths, surrenders and bonuses that differed from the
expected ones, policies no longer in the file, and every changed assumption. A plus sign is a gain.

The other steps are differences of the two balance sheets: the default adjustment, the risk margin, the
assets of the company, and everything else (tax, other assets and liabilities, debt, own shares and
dividends). Expected cashflows leave the best estimate and arrive in the assets, so read those two lines
together. The steps add up to the change in basic own funds.

The two dates must be a whole number of months apart: the same day of the month, or both the last day.
The opening projection must extend past the later date, and the later curve must cover the remaining
months of the opening projection.

### What section 5 leaves out

Ancillary own funds, surplus funds, preference shares and share capital shown separately, holdings in
banks, ring-fenced funds, and the expected profit in future premiums (DR 260(2)), which stays inside the
excess.

### Run it with a balance sheet

```yaml
Solvency_II:
  Capital:
    Assets: assets.csv
  Balance_Sheet:                       # an empty block will do: every amount is 0 if left out
    Other_Assets: 250000
    Other_Liabilities: 90000
    Subordinated_Tier_2: 400000
    Opening_Run: last_year.yaml        # optional: the Solvency II run file of the earlier date
```

`Balance_Sheet` needs `Capital`. The run writes `solvency_ii_balance_sheet`, and with an `Opening_Run` also
`solvency_ii_own_funds_movement`: the steps of the best estimate for each product, and every step for all
products together. The earlier run file needs its own `Capital` and `Balance_Sheet`, in the same currency.

## Sources

- Directive 2009/138/EC, consolidated to 30 January 2027, including Directive (EU) 2025/2 of 27 November
  2024: articles 75 to 77e, 81, 101 to 108. [EUR-Lex](https://eur-lex.europa.eu/eli/dir/2009/138/2027-01-30)
- Delegated Regulation (EU) 2015/35, consolidated to 14 November 2024 and to 30 January 2027, including
  Delegated Regulation (EU) 2026/269 of 29 October 2025, which applies from 30 January 2027.
  [EUR-Lex](https://eur-lex.europa.eu/eli/reg_del/2026/269/oj/eng)
- EIOPA, revised guidelines on the implementation of the long-term guarantee measures,
  EIOPA-BoS-15/111-Rev1, 5 November 2026, applicable from 30 January 2027.
  [EIOPA](https://www.eiopa.europa.eu/publications/revised-guidelines-implementation-long-term-guarantee-measures-solvency-ii-review_en)
- EIOPA, answer to question 2350 on the risk margin and the volatility adjustment.
  [EIOPA](https://www.eiopa.europa.eu/qa-regulation/questions-and-answers-database/2350_en)
- EIOPA, revised guidelines on the health catastrophe risk sub-module, EIOPA-BoS-14/176-Rev1,
  5 November 2026, applicable from 30 January 2027.
  [EIOPA](https://eiopa.europa.eu/document/download/0062edb0-d1d4-4a95-b340-0f65db763302_en?filename=EIOPA-BoS-14-176-Rev1_GL%20on%20Health%20Cat.pdf)
- EIOPA, risk-free interest rate term structures, published monthly.
  [EIOPA](https://www.eiopa.europa.eu/tools-and-data/risk-free-interest-rate-term-structures_en)
