# United States products and reserves

This page explains how AVK values United States life insurance and annuities: which rule each step follows, the
formula AVK uses, and every choice the rules leave open.

**AVK is not an approved regulatory tool.** An appointed actuary decides whether a result may be
used in a statement. Read [what is not covered](#what-is-not-covered) first.

For financial reporting on all five products, see [US GAAP](us-gaap.md).

## Sources

| Short name | Document | Version read |
|---|---|---|
| VM | [NAIC Valuation Manual](https://content.naic.org/sites/default/files/pbr_data_valuation_manual_future_edition.pdf) | 1 January 2027 edition, NAIC adoptions through 14 August 2026 |
| VM changes | [Amendments for the 2027 Valuation Manual](https://content.naic.org/sites/default/files/pbr-data-plenary-amendments-future-edition.pdf) | Adopted 14 August 2026: 2025-16 for the mix of bonds, 2025-20 for the aggregation of VM-22 section 3.F |
| Practice note | [American Academy of Actuaries, Annuity Principle-Based Reserves Under VM-22](https://actuary.org/wp-content/uploads/2026/09/Life-Practice-Annuity-Principle-Based-Reserves-Under-VM-22.pdf) | September 2026. Question 1.2: only contracts issued from 1 January 2029 have to be under VM-22 |
| SVL | [Standard Valuation Law, Model 820](https://content.naic.org/sites/default/files/model-law-820.pdf) | July 2010 text |
| SNFL | [Standard Nonforfeiture Law for Life Insurance, Model 808](https://content.naic.org/sites/default/files/model-law-808.pdf) | January 2014 text |

The rules are described here in our own words. Where this page and a source differ, the source is
right: please report it.

**Mortality tables.** The Society of Actuaries publishes the 2017 CSO tables at
[mort.soa.org](https://mort.soa.org), but its terms of use (7 April 2011) give no right to pass them
on. AVK therefore ships no official table. It reads the files you download there, and its examples
use invented rates. The two invented tables that stand for published ones have `invented_` in their file
name.

## Try it

These commands write an invented book, check it and value it. Use `US_WHOLE_LIFE` for whole life.

```sh
uv run avk demo generate "$HOME/avk-work/us-term" --product US_TERM --count 1000 --seed 209
uv run avk check "$HOME/avk-work/us-term/valuation.json"
uv run avk run "$HOME/avk-work/us-term/valuation.json"
```

`US_TERM_Base_seriatim_output.csv` has one row for each policy, at the valuation date:

| Column | Meaning |
|---|---|
| `NPR_BEFORE_FLOORS` | The reserve on the straight line between two anniversaries |
| `NPR_INSURANCE_COST_FLOOR`, `NPR_CASH_VALUE` | The two floors |
| `NPR` | The net premium reserve: the largest of the three, and never negative |
| `NPR_DEFERRED_PREMIUM` | The deferred premium asset that belongs to it |
| `OPENING_GROSS_RESERVE_RESERVING`, `OPENING_GROSS_RESERVE_BE` | The reserve from your own assumptions, with and without your margins |

`US_TERM_Base_aggregate_output.csv` has the projected lives, cashflows and both reserves of the whole
book for every month.

## Products

### Level term

The premium is level for 10, 20 or 30 policy years. After that it rises every year with the attained
age, until the policy term ends, for example at age 95. The sum assured is level and there is no cash value.

| Step | Rule in AVK |
|---|---|
| Premium in the level period | `Premium Amount` of the policy, including its policy fee |
| Premium after the level period | Rate per 1,000 at the attained age, times the sum assured, plus the policy fee. This is the guaranteed maximum, and AVK assumes that it is charged |
| Lapse during a policy year | The annual rate for the policy year, as for term assurance |
| Lapse at the end of the level period | One extra rate at the end of the last level month, before the first higher premium |
| Mortality after the level period | The table rate times a factor for the years since the level period, because healthy lives leave first |

### Whole life without dividends

Cover is for life. The premium is level and is paid for life, or for a shorter premium term. The
policy pays the sum assured on death. A person who reaches age 121 is paid the sum assured then.
A person who surrenders is paid the cash value.

AVK uses the smallest cash value the law allows. SNFL section 3.A, section 5c.A and section 7:

```text
policy years 1..N, N = 121 - issue age; premiums are paid in years 1..h
u         = 1 / (1 + j), j = nonforfeiture interest rate
A         = value at issue of the sum assured at the end of the year of death, or at age 121
a         = value at issue of 1 at the start of years 1..h
NLP       = A / a                                         nonforfeiture net level premium
AP        = (A + 0.01 SA + 1.25 min(NLP, 0.04 SA)) / a    adjusted premium
U(N)      = SA
U(k-1)    = u q(k) SA - AP [k <= h] + u (1 - q(k)) U(k)
CV(k)     = max(0, U(k))                                  cash value at the end of year k
```

There are no lapses in this calculation. Between two anniversaries AVK interpolates `CV` in a
straight line by completed months. `CV(0)` is zero. On the last anniversary `CV(N) = SA`.

The nonforfeiture rate `j` follows VM-02 section 3.A: 125% of the statutory valuation rate, rounded
to the nearest quarter of 1% (a tie goes up), and not below the floor from section 7702 of the tax
code. You supply that floor.

### Universal life with a no-lapse guarantee

The product is the built-in [universal life](products/universal-life.md) with one addition: for a number of
policy years the policy stays in force although its account is empty, as long as a second account, the
**guarantee account**, can pay its own charges. The second account is only a test. It is never paid out.

**One account, three sets of terms.** The same monthly account is used three times:

```text
Y    = opening account + deposit x (1 - load) - fee
R    = max(face - max(Y, 0), 0)           amount at risk, level option;  R = face, increasing option
left = Y - R x (cost of insurance rate of the attained age / 12)
closing account = left x (1 + yearly interest)^(1/12)
```

| Terms | Load | Fee a month | Cost of insurance | Interest |
|---|---|---|---|---|
| Current: what the holder is charged today | `premium_load` | `monthly_policy_fee` | `coi_rates` | The credited rate |
| Contract: the worst the contract allows | `maximum_premium_load` | `maximum_monthly_fee` | `maximum_coi_rates` | `Minimum Credited Rate` |
| Guarantee | `guarantee_premium_load` | `Guarantee Monthly Charge` of the policy | `guarantee_coi_rates` | `guarantee_interest_rate` |

A guarantee that only asks for a stated total of premiums is the same account with rates of zero: the
monthly charge is then the premium the contract asks for in a month.

In each month `M` of the projection:

- **The guarantee holds** when `M` is not after the guarantee term and `left` on the guarantee terms is not below
  zero. A gap of less than half a cent counts as none. The guarantee account may fall below zero and earns its
  interest there too; a later payment can bring the guarantee back.
- **While it holds**, charges that the policy's account cannot pay are waived, and the months of grace start
  again at zero.
- **When it does not hold**, the policy ends after `grace_period_months` months in a row without enough money.
- **Leaving:** the yearly rate of the policy year and channel comes from `surrender_rates`, times one plus the lapse
  margin. In a month in which the guarantee holds and the surrender value at its end is zero, it comes from
  `guarantee_lapses` instead, times one plus `prudent_margin_guarantee_lapse`. A negative margin is the careful side
  where few lapses cost money.
- **Mortality** is `us_mortality` of the policy's class, times its rating, times one plus the mortality margin.
- **Renewal expenses** start in policy year 2: a twelfth of the yearly fixed amount, raised by inflation from the valuation
  date, plus a share of the premium that is paid in the month. Both are raised by the expense margin.

Everything else is as in the built-in product: premiums, charges, credited rate, surrender charges, death
benefit, maturity, commissions and expenses.

### Minimum death benefit under section 7702

For `US_UNIVERSAL_LIFE`, add one of these settings alongside `Run_Type` for valuation, cases
or statutory reserves. [US GAAP](us-gaap.md) cannot project the higher benefit.
Leave out `US_7702` or set it to `{"Method": "none"}` for the ordinary product.

```json
"US_7702": {"Method": "corridor"}
```

```json
"US_7702": {"Method": "cash_value_test", "Interest_Rate": 0.04, "Mortality_Table": "us_valuation_mortality"}
```

Under the Internal Revenue Code a contract meets either the cash value accumulation test, or
the guideline premium limits together with the corridor (26 U.S.C. 7702(a)). Choose the method
of your contract form.

**Check the cash value test.** AVK does not check whether the interest rate or the
mortality basis qualifies.

* **Interest.** Enter the annual effective rate as a decimal above -1. There is no default. The
  law asks for the rate guaranteed at issue or its minimum rate, whichever is higher
  (7702(b)(2)). The minimum is 4% for contracts issued before 2021. Later contracts use the
  lower of 4% and the insurance interest rate of their issue year, which started at 2%
  (7702(b)(3) and (f)(11)). One rate applies to the whole run, so run each rate separately.
* **Mortality.** Omit `Mortality_Table` to use the product's CSO table. To use another table,
  give its name in the input table list. Use the same age column and four risk classes as for
  `us_valuation_mortality` in `avk_mortality_v1` format. The table must reach age 94,
  because the law sets the maturity date between ages 95 and 100 (7702(e)(1)).

#### The rule in symbols

Let `x` be age at issue plus the number of whole policy years before this policy month.
At valuation use completed years at that date. On an anniversary, step 0 and the first
projected month both use the new age.
Let `A` be the nonnegative account before surrender charges (7702(f)(2)) and `F` the face amount.

```text
B(A) = max(F, A) for level cover, F + A for increasing cover
D(A) = max(B(A), f(x) A)
R(A) = D(A) - A
```

For `none`, use `f = 1`. For `corridor`, use these points from section 7702(d)(2). The law
takes the age at the start of the contract year.

| Age | 40 or less | 45 | 50 | 55 | 60 | 65 | 70 | 75 | 90 | 95 or more |
|---|---|---|---|---|---|---|---|---|---|---|
| Percent | 250 | 215 | 185 | 150 | 130 | 120 | 115 | 105 | 105 | 100 |

Between successive ages `a,b` with percentages `p,r`, use
`f(x) = [p + (r - p) (x - a) / (b - a)] / 100`. At age 42 the factor is 2.36.

For `cash_value_test`, let `i` be your rate and `q(x)` the annual death probability for the
policy's class, without ratings, margins or shocks. Let `w` be the earlier of age 100 and the
end of the last year in the table (last age plus one). Work backwards. One unit is paid at
the end of the year of death or at age `w` on survival. There are no expenses or lapses.

```text
P(x) = 1                                          x >= w
P(x) = [q(x) + (1 - q(x)) P(x+1)] / (1 + i)       x < w
f(x) = 1 / P(x)
```

In each of the three accounts above, charge insurance on `R(max(Y, 0))` using that account's
own balance. Pay `D` on the closing policy account. The guarantee account is never paid.
For example, take level cover of 1,000 at age 42 with 600 left after the fee. The corridor
requires 1,416 of cover. Charge insurance on 816. If the closing account is 590, pay
1,392.40 on death, even if surrender would pay less than 590.
The same rule applies on each investment path. Surrender and maturity still use the account.

For the VM-20 calculation below, first find `Y` from `X` as usual. Before adding the fee,
raise `Y` to at least `X / [1 - c (f(x) - 1)]`. This reverses the extra insurance charge.
AVK needs a positive denominator. Use `q / 12` times `R(A)` for the insurance floor.
Use `D` for the contract benefit in `W`. For `U` with the switch on, follow the policy
account on contract terms with premium `G`, from zero at issue or the actual balance at
valuation. Until the guarantee ends, use `F + (D - B)` for deaths. This adds only the
extra claim caused by the minimum. If the minimum never binds, the guarantee still
uses face alone, even for increasing cover. This estimate cannot establish VM-20 compliance.

Keep `Aggregate_Only` off. In the seriatim file, filter `TAX_BENEFIT_RAISED` to 1 for policies
whose death benefit rose at valuation or in a later month with lives in force on the best
estimate basis on that path. The monthly file gives `TAX_FACTOR`
and `TAX_BENEFIT_RAISED` for each month. For `USReserves`, these files describe the base
projection. The reserve scenarios use the same rule.

This calculation leaves out guideline premium limits, the seven-pay test and changes after
issue. It cannot establish tax qualification. AVK has no older-law reserve for pre-2020 life policies.

### The projected month

Level term and whole life project each policy month by month from the valuation date, on two bases: `reserving`
with your margins, and `be` (best estimate) without them. One policy opens with one life. `M` is the
policy month (a policy that starts in the valuation month has completed one), `k` the policy year
and `s` the months between instalments. All annual rates come from your tables.

```text
start of month  premium       = annual premium x instalment factor, when (M - 1) mod s = 0 and
                                 premiums are still payable
                commission    = premium x rate of year k (put premium taxes in this rate)
                expenses      = in policy month 1 the initial expense; from policy year 2 the yearly
                                 amount (fixed + share of that year's annual premium) / 12, raised
                                 by inflation from the valuation date and by the expense margin
during          deaths        = lives x (1 - (1 - q)^(1/12))
                                 q = table rate x policy rating x factor after the level period
                                     x (1 + mortality margin), at most 1
                each death pays the sum assured and the claim expense
end of month    lapses        = survivors x w, only in the last month before an instalment date
                                 w = 1 - (1 - rate of year k x (1 + lapse margin))^(1/instalments)
                                         x (1 - extra rate at the end of a policy year)
                each lapse pays the cash value
                in the last month of the policy term there is no lapse and cover ends; whole life
                pays the sum assured and the claim expense to the lives left
```

The gross premium value is the value of benefits and expenses less premiums. The gross premium
reserve of a policy is that value, not below zero. Income and expenses at the start of a month earn
that month's interest, and claims are paid at its end. The `reserving` basis discounts at the column
`VROI` of `interest_rates`, the `be` basis at `ROI`.

The deterministic reserve may not count a profit from the years after the level period (VM-20
section 9.D.6). The `reserving` basis therefore compares, for each term policy, the outgo and the
premiums of those years, per life, with the interest of that basis:

- Outgo not below the premiums: the years count as projected.
- Premiums above the outgo: every policy leaves at the end of the level period (extra lapse 100%).
- A policy already past its level period at the valuation date with premiums above the outgo is left
  out of the lives, premiums and claims of the `reserving` basis from the first month. Its net
  premium reserve is still held.

### Input files

One row for each policy, in `policies_us_term` or `policies_us_whole_life`:

| Column | Rule |
|---|---|
| `Policy Number`, `Policy Start Date` | The start date is on or after 1 January 2020 |
| `Age at Policy Start`, `Gender`, `Smoking Status` | Whole years; `M` or `F`; `NS` or `S` |
| `Sum Assured`, `Premium Amount`, `Premium Frequency` | The premium is for a year, including the policy fee; 1, 2, 3, 4, 6 or 12 instalments |
| `Policy Term (Years)`, `Premium Payment Term` | Level term: both count every year of cover, also after the level period. Whole life: the policy term is 121 less the age at the start |
| `Level Period (Years)` | Level term only. A length that `level_end_lapses_us_term` lists, and more than five years |
| `Distribution Channel` | A channel of the lapse and commission tables |
| `Mortality Rating`, `Policy Fee` | Optional: 1 and 0 when the file has no such column. The fee applies to level term |

| Table | Holds |
|---|---|
| `us_mortality`, `us_valuation_mortality` | Death rates by attained age for `male_nonsmoker`, `female_nonsmoker`, `male_smoker` and `female_smoker`: your own, and the prescribed CSO rates |
| `us_valuation_rates` | The statutory rate `s` by year of issue, with key 10, 20 or 30 for a guarantee of up to 10 years, up to 20 years, or longer |
| `renewal_premiums_us_term` | The guaranteed premium per 1,000 after the level period, by attained age and class |
| `level_end_lapses_us_term` | The extra lapse at the end of a policy year. Year 1 is the last year of the level premium. The key is the level period |
| `level_end_mortality_us_term` | The mortality factor after the level period. Year 1 is the first year of a higher premium |
| `lapse_rates_us_term`, `surrender_rates_us_whole_life` | Yearly lapse rates by policy year and channel |
| `commissions_us_term`, `commissions_us_whole_life` | Commission and premium tax, as shares of the premium |
| `expenses_us_term`, `expenses_us_whole_life` | Expenses, as for the other products |

**Universal life** reads `policies_us_universal_life`: the columns of the built-in product, with `Smoking Status`,
the optional `Mortality Rating`, and these:

| Column | Rule |
|---|---|
| `Policy Term (Years)` | 121 less the age at the start, or shorter |
| `Guarantee Term (Years)` | More than five years, at most the policy term. The years for which the guarantee can keep the policy in force |
| `Guarantee Account` | The guarantee account on the valuation date. It may be below zero |
| `Guarantee Monthly Charge` | The fixed charge of the guarantee account in a month. Zero or more |

| Table | Holds |
|---|---|
| `coi_rates_us_universal_life`, `maximum_coi_rates_us_universal_life`, `guarantee_coi_rates_us_universal_life` | Yearly cost of insurance rates by attained age, for the four classes of `us_mortality`. A current rate may not be above the maximum |
| `surrender_rates_us_universal_life`, `guarantee_lapses_us_universal_life` | Yearly rates by policy year and channel: ordinary, and while only the guarantee keeps the policy alive |
| `surrender_charges_us_universal_life`, `premium_patterns_us_universal_life`, `commissions_us_universal_life`, `expenses_us_universal_life` | As for the built-in product |

`guarantee_lapses` is your own assumption. In the years after your own data ends it must move within five years to the
more careful of two sources: the Canadian study of Term-to-100 lapses of December 2021, or your usual industry
basis (VM-20 section 9.D.5). AVK does not check this.

A lapse case changes the yearly lapse rates. It leaves the extra lapse at the end of the level period
as it is. To test that lapse, replace its table.

## Net premium reserve (VM-20 section 3)

The net premium reserve (NPR) is a formula reserve for each policy. Its mortality, interest and
lapses are prescribed. AVK applies it to policies issued on or after 1 January 2020. From that date
VM-20 and the 2017 CSO table are both compulsory (VM section II, subsection 1.F.2; VM-20 section
3.C.1.b). Earlier policies are refused.

### Prescribed assumptions

| Assumption | Level term | Whole life | Source |
|---|---|---|---|
| Method | VM-20 formula | Commissioners reserve valuation method, basic reserve | VM-20 3.B.4; 3.B.6 with SVL section 5.A |
| Mortality | CSO rate of the attained age, times the policy's rating, at most 1 | Same | VM-20 3.C.1.b, f |
| Interest | Smaller of `s + 1.5%` and `125% of s` rounded to the nearest quarter of 1%, a tie going up | `s` | VM-20 3.C.2; SVL section 4b |
| Lapses, at the end of each year | 6% in years `1..n-1`, the rate below instead in year `n`, 10% afterwards | None | VM-20 3.C.3.b |
| Time of death | Deaths are spread evenly over the year and paid at once | Same | VM-20 3.C.4 |

`s` is the calendar year statutory valuation rate for the policy's year of issue and guarantee
duration. The guarantee duration is the longest time the policy can stay in force on guaranteed
terms, so a 10-year level term policy that can run to age 95 has a long one. You supply the published
rates, or let AVK work them out from the reference yield (SVL section 4b.B and C; VM-20 3.C.2.a):

```text
W         = 0.50 for 10 years or less, 0.45 up to 20 years, 0.35 above 20 years
R         = lower of the 12-month and 36-month averages of the published corporate bond yield,
            both ending on 30 June of the year before issue
s         = 0.03 + W (min(R, 0.09) - 0.03) + W/2 (max(R, 0.09) - 0.09)
            rounded to the nearest quarter of 1%; a tie goes down
            if it differs from last year's rate by less than half of 1%, last year's rate stays
```

Example: for policies issued in 2026 with a guarantee of more than 20 years, `s` is 3.50%. The level
term rate is then min(5.00%, 4.50%) = 4.50%.

The lapse at the end of the level period depends on the first higher premium (VM-20 3.C.3.b.vi).
AVK's level term has yearly increases after the level period, and a level period of more than five
years, so two lines of the table apply:

| First premium after the level period, compared with the last level premium | Lapse rate |
|---|---:|
| Less than 400% higher | 70% |
| 400% higher or more | 80% |

### Level term

Policy years are `k = 1..T`, where `T` is the policy term in years, and `n` is the level period.
`G(k)` is the guaranteed annual premium of year `k`, including the policy fee.

```text
v         = 1 / (1 + i)
b         = SA (1 - v) / ln(1 + i)                 value at the start of a year of SA paid at death,
                                                   for each death in that year
H(k)      = 0 for k = 1; 0.9 G(k) for k = 2..5; G(k) for k > 5         adjusted gross premium
p(1)      = 1;  p(k+1) = p(k) (1 - q(k)) (1 - w(k))                    in force at the start of year

B1, B2    = sum of v^(k-1) p(k) q(k) b over k <= n, and over k > n
H1, H2    = sum of v^(k-1) p(k) H(k)   over k <= n, and over k > n

r         = (B1 + B2 + 0.0025 SA) / (H1 + H2)
if r H2 > 1.35 B2:
    r2    = 1.35 B2 / H2
    r1    = (B1 + B2 + 0.0025 SA - r2 H2) / H1
else:
    r1    = r2 = r

P(k)      = r1 H(k) for k <= n;  r2 H(k) for k > n                     valuation net premium
V(T)      = 0
V(k-1)    = q(k) b - P(k) + v (1 - q(k)) (1 - w(k)) V(k)               terminal reserve
```

Sources: VM-20 section 3.B.4.a for the net premiums, the 2.50 per 1,000 and the 135% limit; 3.B.4.b
for the adjusted gross premium; 3.B.4.c for the guaranteed premium.

`V(k)` is held for a policy that is still in force after the lapses at the end of year `k`. A level
term with no renewal period has `T = n`: there is no end-of-level lapse, no `H2` and no limit.

### Whole life

VM-20 section 3.B.6 sends whole life to the older method for the basic reserve. Deficiency reserves
are not part of it.

```text
B         = value at issue of all benefits: sum of v^(k-1) p(k) q(k) b, plus v^N p(N+1) SA
c         = q(1) b                                 benefits of the first year
a, a'     = value at issue of 1 at the start of years 1..h, and of years 2..h
P19       = net level premium of a 19-payment whole life policy issued one year older,
            on the same mortality, interest and time of death
E         = max(0, min((B - c) / a', P19) - c)     first-year expense allowance; 0 when h = 1
P         = (B + E) / a                            modified net premium, years 1..h
V(N)      = SA
V(k-1)    = q(k) b - P [k <= h] + v (1 - q(k)) V(k)
```

Here `p(k)` allows for deaths only. Source: SVL section 5.A.

### From anniversaries to the valuation date

The rules give reserves at policy anniversaries and let a company choose how to reach the valuation
date (VM-20 section 3.B.3). AVK counts completed policy months. For `D` completed months:

```text
k         = policy year of month D;  m = D - 12 (k - 1), from 1 to 12;  f = m / 12
reserve   = (1 - f) (V(k-1) + P(k)) + f V(k)
```

The reserve therefore assumes that the whole year's net premium was paid on the anniversary. When the
policyholder pays more often, part of it has not been paid. That part is shown separately as the
**deferred premium** (VM-20 section 2.A.1.c):

```text
s         = 12 / instalments a year                months between two instalments
deferred  = P(k) * floor((12 - m) / s) / instalments a year
```

For level term it is zero in the first policy year, because `P(1)` is zero.

### Floors

The reserve is never below the larger of these two amounts (VM-20 section 3.D.1):

```text
cost of insurance = q(k) SA d / 12                 d = months to the next premium due: (-m) mod s
cash value        = (1 - f) CV(k-1) + f CV(k)      zero for level term
```

`NPR = max(reserve, cost of insurance, cash value)`. A negative reserve is never held.

### Universal life with a no-lapse guarantee

The rules value the policy twice, with the guarantee and without it (VM-20 section 3.B.5). The net premium reserve is
the larger of the two while the guarantee term runs, and the second alone afterwards. It is worked out at the
valuation date only.

The formulas below show the default. With `US_7702` on, apply [the rule in symbols](#the-rule-in-symbols)
to the money needed, both death benefits and the insurance floor.

| Assumption | With the guarantee (3.B.5.c) | Without it (3.B.5.d) |
|---|---|---|
| Interest | The level term rate above | `s`, with the policy term as the guarantee duration |
| Lapses at the end of each policy year | `L` below; 1% for everything fixed at issue | None |
| Benefits | The face amount at death, to the end of the guarantee term | Death benefit and maturity value on the contract terms, to the end of the policy term |
| Mortality, time of death | As for level term | Same |

**Present values.** `q(k)` is the CSO rate of policy year `k` times the rating, at most 1. Deaths are spread evenly over
the policy year and paid at once; lapses follow at its end. For yearly interest `i`, `v = 1/(1+i)`:

```text
deaths of month j = 1..12 of year k, valued at the start of the year, for 1 of benefit
            = q(k) (v^((j-1)/12) - v^(j/12)) / ln(1+i)
to the next anniversary, for 1 life at the start of the year:  p(k) = (1 - q(k)) (1 - lapse) v
D           = completed policy months;  T = D/12 rounded up;  m = D - 12 (T-1) when D is not a multiple of 12
from D to T = (1 - q(T)) (1 - lapse) v^((12-m)/12) / (1 - q(T) m/12)        1 when D = 12 T
a(j, u)     = value at anniversary j of 1 a year at anniversaries j, j+1, ... before u
```

A value between two anniversaries counts the later months of that year with the same division by `1 - q(T) m/12`,
and discounts them from the valuation date. On an anniversary the lapses of the year before have happened and the premium
due that day is still to come.

**Money needed.** `need(M)` is the smallest opening account in month `M` with which all charges can be paid to the
last month `Z`, given the deposits to come. It is found backwards from `need(Z+1) = 0`, with `c` = cost of
insurance rate / 12:

```text
X       = need(M+1) / (1 + yearly interest)^(1/12)
Y       = X when X >= face, otherwise (X + c face) / (1 + c)          level option
        = X + c face                                                increasing option
need(M) = max(0, Y + fee - deposit x (1 - load))
```

The **level premium** of an account is the smallest amount, paid at the start of each premium year from issue, with which
an account of zero lasts to month `Z`: the amount at which `Y + fee - deposit x (1 - load)` of month 1 is zero.

**With the guarantee.** `n` is the guarantee term, `v1` the smaller of the premium payment term and `n`, and `F` the face amount.
All accounts are on the guarantee terms and end with month `12 n`:

```text
G     = level premium
U(D)  = value of the death benefits F from D to the end of year n
ratio = U(0) / (G a(0, v1))                                          interest above, lapse 1%
full  = need(D+1) without any later deposit                           FFSG in the rules
paid  = Guarantee Account of the policy                               ASG
level = guarantee account after D months when G was paid each year    LSG
gap   = (full - paid) / (full - level), between 0 and 1
        when full is not above level: 1 if paid is below full by half a cent or more, otherwise 0
L     = 0.01 gap + 0.005 (1 - gap) r                                  r from the second value
with  = min(paid / full, 1) U(D) - E(D)                               first factor 1 when full = 0
```

`U(D)` in the last line uses the lapse `L`. `E` is what is left of the expense allowance (lapse 1%):

```text
E(T)  = ratio a(T, v1) [ (G + 0.0025 F) / a(0, v1) + 0.10 G C(T) ]     0 when T >= v1
C(T)  = sum of 1 / a(w, v1) for w = 1 to min(T - 1, 4)                0 when T = 1
E(D)  = E(T) x (from D to T)
```

**Without the guarantee.** `s1` is the premium payment term and `Z` the last month of the policy. All accounts are on
the contract terms:

```text
G2     = level premium
W(D,A) = value of the death benefits and of the maturity value from D, when the account is A at D
         and G2 is paid on each later anniversary before s1 (also on D itself when D = 12 T)
ratio2 = W(0, 0) / (G2 a(0, s1))                                     interest s, no lapse
f      = need(D+1) with the later deposits G2
A      = Account Value of the policy
r      = 1 when f = 0, otherwise min(A / f, 1)
E2(D)  = as E(D), with G2, ratio2 and s1
without = r [ W(D, max(A, f)) - ratio2 G2 a(T, s1) x (from D to T) - E2(D) ]
```

The death benefit of a month is the larger of `F` and the closing account, or their sum for the increasing option.

**Floors** (VM-20 section 3.D.2), with the policy year of month `D+1` for `q` and of month `D` for the surrender charge:

```text
cost of insurance = q / 12 x max(F - A, 0)                level option;  q / 12 x F, increasing option
cash value        = A x (1 - surrender charge rate)
```

There is no deferred premium. The reserve starts from the money that is in the two accounts, so a premium that has not
been paid is not counted (VM-20 section 2.A.2.d).

The policy file of the results shows every step, so that one policy can be followed by hand:

| Column | Step | Column | Step |
|---|---|---|---|
| `NPR_WITH_GUARANTEE` | `with` | `NPR_WITHOUT_GUARANTEE` | `without` |
| `NPR_GUARANTEE_PREMIUM` | `G` | `NPR_CONTRACT_PREMIUM` | `G2` |
| `NPR_GUARANTEE_FULL` | `full` | `NPR_CONTRACT_NEED` | `f` |
| `NPR_GUARANTEE_LEVEL` | `level` | `NPR_CONTRACT_FUNDED` | `r` |
| `NPR_GUARANTEE_FUNDED` | `min(paid / full, 1)` | `NPR_CONTRACT_RATIO` | `ratio2` |
| `NPR_FUNDING_GAP`, `NPR_LAPSE_RATE` | `gap`, `L` | `NPR_CONTRACT_BENEFITS` | `W(D, max(A, f))` |
| `NPR_GUARANTEE_RATIO` | `ratio` | `NPR_CONTRACT_NET_PREMIUMS` | `ratio2 G2 a(T, s1) x (from D to T)` |
| `NPR_GUARANTEE_BENEFITS` | `U(D)` | `NPR_CONTRACT_ALLOWANCE` | `E2(D)` |
| `NPR_GUARANTEE_ALLOWANCE` | `E(D)` | `NPR_INSURANCE_FLOOR`, `NPR_CASH_VALUE` | Both floors |
| `NPR` | The net premium reserve | `NPR_BEFORE_FLOORS` | The reserve before the floors |

## Deterministic, stochastic and minimum reserve (VM-20 sections 2 and 4 to 7)

A run with `Run_Type` `USReserves` values the policies as above and then works out the reserves of
the whole group. Each product is one group. Level term is the Term category of VM-20, universal life
the category for policies with a secondary guarantee, and whole life the All Other category.

### What goes in

| Setting in `US_Reserves` | Meaning |
|---|---|
| `Exclusion_Scenario_File` | The 16 scenarios of the exclusion test (VM-20 Appendix 1). Scenario 12 is the path of the deterministic reserve, scenario 9 the baseline |
| `Scenario_File` | Optional. The scenarios of the stochastic reserve: any number from 1 |
| `Starting_Yield` | The yearly rate the assets backing the policies earn today, after default costs and investment expenses |
| `Asset_Term_Years` | `N`, a whole number from 1 to 30: how long the assets run, and the Treasury maturity they are replaced at |
| `Reinvestment_Spread` | What new assets earn above that Treasury yield, after default costs and investment expenses |
| `Alternative_Spread` | Optional. The same for the alternative mix of section 7.E.1.g |
| `Starting_Assets` | Optional. The assets backing each product, `{"US_TERM": 1000000}` |
| `Interest_Maintenance_Reserve` | Optional. The interest maintenance reserve before tax allocated to each product, `{"US_TERM": 1000}`. Default 0 |
| `Additional_Amount` | Optional. The amount of section 5.E for each product. Default 0 |
| `Exclude_Deterministic_Reserve` | Optional. Whole life only: leave out the deterministic reserve when both tests allow it. Default false |

**Scenario files.** Both files have the layout that the NAIC's scenario provider publishes: one row
for each `Scen` and `TIME` in months from 0, rates as decimals. AVK reads the columns `Scen`, `TIME`,
`US Treasury 1 Year Yield - Coupon` and `US Treasury N Year Yield - Coupon` and ignores the others. The
published files are free of charge but may not be passed on, so AVK holds only invented examples.
Get the current ones from [the provider's page](https://naic.conning.com/scenario-files).

### Run it

The demo folder of each product holds `reserves.json` with invented scenarios:

```sh
uv run avk run us-demo/reserves.json
```

| File | Holds |
|---|---|
| `us_reserves.csv` | Each reserve and test of each product, with a short note; the last rows are the minimum reserve and what is not covered |
| `<product>_reserve_by_policy.csv` | The net premium reserve and the minimum reserve of each policy |
| `us_scenario_reserves.csv` | The reserve of each stochastic scenario |

The files of an ordinary valuation are written beside them.

### Yearly rates from the scenario

A coupon yield `c` is paid twice a year, so its yearly rate is `(1 + c/2)^2 - 1`. Write `y1(m)` and
`yN(m)` for the yearly rates of the 1-year and the `N`-year Treasury at time `m` in months.

The assets earn one portfolio rate in each month `t` = 1, 2, ... of the projection (sections 7.E.1.a
and 7.H.1 allow a simple representation). They start as `L = 12N` equal parts of which one falls due
at the start of each month from month 2, and is invested again for `N` years:

```text
new(u) = yN(u - 1) + spread                                  invested at the start of month u
e(t)   = max(0, 1 - (t-1)/L) x Starting_Yield
         + (1/L) x sum of new(u) for u from max(2, t-L+1) to t
g(t)   = (1 + e(t))^(1/12)                                    growth over month t
```

### Cashflows

The group's cashflows come from the `reserving` basis, with your margins. Those of level
term and whole life do not change with the scenario: neither has a benefit or an option that depends on
interest rates in the projection. Universal life differs, see below.

```text
S(t) = commissions + initial expenses + renewal expenses - premiums          start of month t
E(t) = death + surrender + maturity benefits + claim expenses                end of month t
```

### Universal life in this run

Universal life with a no-lapse guarantee is a category of its own in VM-20 (section 2.A.2), also after the guarantee has ended. Three
things differ:

- **Cashflows change with the scenario.** The credited rate of month `t` is `e(t)` less `crediting_spread`, not below the
  minimum of the contract. It moves the account, and with it the charges, the surrender values and the months in which only
  the guarantee keeps the policy alive. So `S(t)` and `E(t)` are projected for each scenario. The charges themselves
  stay on today's scale. With `Alternative_Spread` the assets earn the other rate and the cashflows stay as they are.
- **The deterministic reserve always counts.** A guarantee that is more than "non-material" may not leave it out
  (section 6.B.1), and AVK does not test which guarantees are. `Exclude_Deterministic_Reserve` is refused for this product.
- **The stochastic reserve** may be left out when the ratio test is passed, as for the others. The test is due each year.

### Deterministic reserve (section 4.A)

```text
D(0) = 1,   D(t) = D(t-1) / g(t)
value  = sum of D(t-1) S(t) + D(t) E(t)          over all months, on the path of one scenario
DR     = value on scenario 12 - interest maintenance reserve
```

It may be negative.

### Stochastic exclusion ratio test (section 6.A.2)

```text
a = value on scenario 9 - interest maintenance reserve
b = largest of the same over the other 15 scenarios
c = sum of D(t) x (death + surrender + maturity benefits) on scenario 9
```

The group passes when `(b - a) / c` is less than 6%. It fails when `c` is not above zero. A group
that uses a hedging programme for its benefits may not use this test.

### Stochastic reserve (section 5)

For each scenario, with starting assets `A(0)`:

```text
A(t) = (A(t-1) - S(t)) g(t) - E(t)
P(0) = 1,   P(k) = P(k-1) / (1 + 1.05 x y1(12(k-1)))          year k starts at time 12(k-1)
scenario reserve = A(0) + max over k = 0, 1, ..., K of ( -A(12k) P(k) )
```

`K` is the projection year of the group's last cashflow, whatever the `Projection_Term`: the rules
project until no obligations remain (section 7.A). The assets go on earning to the end of that year.
A shortage of assets costs the same rate that assets earn.

```text
SR = average of the worst 30% of the scenario reserves + additional amount
     - interest maintenance reserve
```

The worst 30% are the largest. When 30% of the number of scenarios is not whole, the last scenario
counts with the part that remains.

**Starting assets.** Without `Starting_Assets`, AVK uses the amount that equals the average of the
worst 30% itself. There is one such amount. It meets the range of section 7.D.3, except when a large
`Additional_Amount` moves the stochastic reserve out of reach: the run says so, and you give your own
amount. With
your own amount, the run shows whether that amount less the interest maintenance reserve is inside the
range: not below 98% of the stochastic reserve (102% when that is negative), and not above the
largest of 102% of the stochastic reserve, the net premium reserve less the deferred premium, and
zero.

**Alternative mix (section 7.E.1.g).** With `Alternative_Spread`, the deterministic and the stochastic
reserve are each worked out with both spreads, and the higher counts. The exclusion test uses
`Reinvestment_Spread`. The rule names the bonds behind the spread, and the edition in force on the
valuation date decides:

| Valuation date | Mix of the bonds |
|---|---|
| In 2026 | 50% AA, 50% A |
| From 1 January 2027 | 5% Treasury, 15% AA, 40% A, 40% BBB |

### Deterministic exclusion test (section 6.B)

Term may not use it. Whole life may use it only when it has passed the stochastic exclusion test.
It compares, over the policies in force and without lapses or deaths:

```text
net premiums   = sum of  P x (premium years - policy years started)        not below zero years
gross premiums = sum of  Premium Amount x (premium years - policy years started)     the same years
```

`P` is the modified net premium of the policy from the [net premium reserve](#whole-life). For `D`
completed months, the number of policy years started is `ceil(D / 12)`.

The group passes when the net premiums are not above the gross premiums. Before that, compare your
own mortality with the prescribed table: for each policy take the value of the later death claims, at its statutory
rate and with no lapses, once with the prescribed rates and once with your `us_mortality` rates
times the policy rating and `1 + prudent_margin_mortality` (at most 1). If the group's total is higher
with your rates, `P` is worked out with your rates instead.

```text
death claims of one policy = SA x sum over j >= 0 of p(j) q(K+j) d v^j
```

`K` is the policy year of the first month after the valuation date, `p(j)` the chance to live `j`
more years, `d` the factor for payment at the moment of death and `v` the yearly discount, as in the
net premium reserve. The sum runs to the last policy year. A policy in the middle of a year counts
from the start of that year.

### Minimum reserve (section 2.A)

```text
NPR   = sum of the net premium reserves
B     = sum of the deferred premiums
model = max(DR, SR)       DR alone when the stochastic reserve is left out
minimum reserve = NPR + max(0, model - (NPR - B))
```

- **With `Scenario_File`** the stochastic reserve counts.
- **Without it** the group must pass the stochastic exclusion test. If it fails, the run shows the test
  and no minimum reserve.
- **`Exclude_Deterministic_Reserve`**: whole life that passes both tests and has no `Scenario_File`
  holds `NPR` alone.

Each policy gets the same share of the minimum reserve as of the net premium reserve (section 2.C). When
the net premium reserve is zero for every policy, there is nothing to share by: the run gives the group's
reserve and says that there is none by policy.

## Published examples

AVK's net premiums agree with two examples that are free to read. Neither prints its whole mortality
table, so the values at issue are taken from the example and AVK works out what follows.

| Example | What AVK reproduces |
|---|---|
| [Term net premium reserve calculation](https://www.soa.org/globalassets/assets/files/static-pages/sections/small-insurance/sic-2014-03-tnpr-calc.pdf), T. Cardinal, Society of Actuaries, March 2014: 20-year level term to age 95 | The 80% lapse, the 135% limit, both ratios and the net premiums of years 2, 6, 21 and 22 |
| [Modified reserves](https://www2.imms.com/members/3rdparty/AmerCol/lifebook/chap18a.htm), a life insurance textbook: 20-year endowment and ordinary life at age 32 | The premium with the first-year allowance where the 19-payment limit applies and where it does not, and the reserve after one year |

Both examples pay deaths at the end of the year. AVK pays them at once, so its reserves for the same
policy are higher. The term example follows the 2012 text of VM-20; the steps compared are unchanged.

## Annuities

Two products: `US_FIXED_ANNUITY`, a single premium that grows at a guaranteed rate for some years, and
`US_INCOME_ANNUITY`, a monthly income that starts at once. The income annuity is AVK's
[immediate annuity](products/immediate-annuity.md) with the United States reserve added.

Which reserve applies depends on the date of issue (VM Section II, Subsection 2.C; VM-22 section 2.B):

| Issued | Reserve |
|---|---|
| Before 1 January 2026 | The annuity reserve method of the valuation law |
| 2026 to 2028 | Either. Once a block is on VM-22, it stays there |
| From 1 January 2029 | VM-22 |

**AVK has both.** A `Valuation` gives the reserve of the valuation law and refuses contracts issued from 2029. In it, a
contract issued from 2026 to 2028 belongs in the file only while your company has not moved its block to
VM-22. A run of type `USAnnuityReserves` gives [the reserve under VM-22](#reserve-under-vm-22) as well.

```sh
uv run avk demo generate "$HOME/avk-work/us-fixed-annuity" --product US_FIXED_ANNUITY --count 1000 --seed 209
uv run avk check "$HOME/avk-work/us-fixed-annuity/valuation.json"
uv run avk run "$HOME/avk-work/us-fixed-annuity/valuation.json"
```

`US_FIXED_ANNUITY_Base_seriatim_output.csv` has one row for each contract, at the valuation date. Use
`US_INCOME_ANNUITY` for the income annuity.

| Column | Meaning |
|---|---|
| `FORMULA_RESERVE` | The statutory reserve |
| `SURRENDER_VALUE` | What the holder would get today |
| `VALUATION_RATE` | The interest rate fixed at issue |
| `CASHFLOWS_RESERVE_RESERVING`, `CASHFLOWS_RESERVE_BE` | The value of all later benefits and expenses on your own assumptions, with and without your margins |

### Annuity input files

| Table | One value for each | Used by |
|---|---|---|
| `annuitant_mortality` | Age and sex: your own mortality | Both |
| `us_annuity_valuation_mortality` | Age and sex: the period table of the statutory mortality | Both |
| `us_annuity_mortality_improvement` | Age and sex: its yearly improvement, 0 for a table without one | Both |
| `surrender_rates_us_fixed_annuity`, `surrender_charges_us_fixed_annuity` | Contract year and channel | Fixed |
| `guarantee_end_surrenders_us_fixed_annuity` | Guarantee in years, in the rows of year 1 | Fixed |
| `us_fixed_annuity_valuation_rates` | Year of issue and guarantee in years | Fixed |
| `us_income_annuity_valuation_rates` | Year and quarter of issue: `rate_a` to `rate_d` | Income |

**One statutory mortality table for each run.** Which table applies depends on the year of issue and the state.
Contracts under an earlier table need a run of their own.

### Fixed annuity

`m` is the policy month, counted from 1 in the month of issue, and `k = ceil(m / 12)` the contract
year. At step `t` of the projection, `m = D + t`, where `D` is the number of months in force at the
valuation date. The guarantee lasts `G` years and the contract ends after `N` years.

```text
A(t) = A(t-1) (1 + c(t))^(1/12)                    account, from Account Value at t = 0

c(t) = Credited Rate                               while m <= 12G
     = max(Minimum Rate, y(t) - crediting_spread)  in the first month of a later contract year
     = c(t-1)                                      in the other months
```

`y(t) = (1 + roi(t))^12 - 1` is the yearly rate on new investments in month `t`. A contract that is
already past its guarantee keeps its `Credited Rate` until the next anniversary.

**Surrenders** answer to interest rates, as VM-22 section 10 asks: more people leave when new money earns
more than their contract, and fewer when a surrender charge holds them.

```text
base(k)   = clip((table rate + added) x factor, max(0, table rate - largest decrease), 1) x (1 + margin)
excess(t) = max(0, y(t) - c(t) - rate_threshold)
hold(t)   = max(0, 1 - charge_deterrent x charge(t))
s(t)      = min(surrender_rate_maximum, base(k) + rate_response x excess(t) x hold(t))
w(t)      = 1 - (1 - s(t))^(1/12)                  an ordinary month
w(t)      = 1 - (1 - s(t))^(1/12) (1 - E)          month 12G, the end of the guarantee
w(t)      = 0                                      month 12N, when the contract ends
```

`E` is the extra rate of `guarantee_end_surrenders_us_fixed_annuity` for a guarantee of `G` years.
`charge(t)` is the surrender charge of contract year `k`, and 0 from month `12G`: whoever leaves at the
end of the guarantee, or later, takes the whole account. `added`, `factor` and `largest decrease` are 0, 1 and
1 unless a case changes them.

**Cashflows of month `t`**, for `l(t-1)` contracts at its start:

```text
deaths d(t)      = l(t-1) q(t)                     pay A(t)
surrenders u(t)  = (l(t-1) - d(t)) w(t)            pay A(t) (1 - charge(t))
ends e(t)        = l(t-1) - d(t) - u(t)            in month 12N, pay A(t)
expenses         = l(t-1) (maintenance_expense x inflation(t) + account_expense x A(t-1))
                   x (1 + expense margin) / 12     at the start of the month
inflation(t)     = (1 + Inflation)^((t-1)/12)
```

**Mortality** in both products is a yearly rate by attained age and sex, times one plus the margin, with
a chosen improvement for each full year after the valuation date (VM-22 section 7.C.1.b):

```text
q year = min(1, min(1, rate(age) (1 + margin)) (1 - future_mortality_improvement)^floor((t-1)/12))
q(t)   = 1 - (1 - q year)^(1/12)                   age = Age at Policy Start + k - 1
```

### Reserve before VM-22

**Rule.** SVL section 5a.B: look at the end of every future contract year; value the guaranteed benefits
up to it, less the premiums still to come; hold the greatest of these values. Both products have no
premium to come.

**Valuation mortality** (VM-M section 1.J) projects a base table from its own year to the year in which
each contract year starts, and rounds to a millionth, half up:

```text
q*(k) = min(1, round(rate(a) (1 - scale(a))^(issue year + k - 1 - valuation_mortality_year), 6))
a     = Age at Policy Start + k - 1                q* month = 1 - (1 - q*(k))^(1/12)
```

**Valuation interest `i`** is fixed when the contract is issued.

- *Fixed annuity*: SVL section 4b, from the yearly bond average. Work out the rate for each year of issue
  and guarantee and put it in `us_fixed_annuity_valuation_rates`. A contract with a fixed surrender
  charge and no market value adjustment is plan type C.
- *Income annuity issued from 2018*: VM-V section 1. The NAIC publishes four rates, A to D, each quarter. Copy them to
  `us_income_annuity_valuation_rates`. AVK chooses the letter from the guarantee in whole years (half a
  year rounds up) and the age at issue (section 1.C.1):

| Guarantee | Letter |
|---|---|
| More than 15 years | D |
| More than 10 years | C, or D below age 70 |
| More than 5 years | B from age 80, C from 70, D below |
| 5 years or less | A from age 90, B from 80, C from 70, D below |

- *Income annuity issued before 2018*: SVL section 4b has one rate for the year. Put it in all four fields of
  each quarter of that year.

**Fixed annuity.** Every benefit is a share of the account, so AVK works with the value `R(t)` for each 1 of
account. The guaranteed rate `h` is the `Credited Rate` while `m <= 12G` and the `Minimum Rate` after.
`V(t)` is the value when `h` applies to every later month, and `v = (1 + i)^(-1/12)`:

```text
cont(t, V, r) = v (1 + r)^(1/12) (q*(t+1) + (1 - q*(t+1)) V)

V(t) = 1                                           month 12N
     = max(1 - charge(t), cont(t, V(t+1), h(t+1)))   the last month of a contract year
     = cont(t, V(t+1), h(t+1))                     other months

R(t) = V(t)                                        the last month of a contract year
     = cont(t, R(t+1), c(t+1))                     other months

reserve(t) = l(t) A(t) max(1 - charge(t), R(t))
```

Taking the larger value at each year end is the same as taking the greatest value over all year ends.
`R` differs from `V` only after the guarantee, where the rate declared for the current year is
guaranteed until the next anniversary. The reserve is never below the surrender value.

**Income annuity.** The present value of the income at `i` and `q*`. `g(t) = 1` while the payment of month
`t` is guaranteed. `C` values the guaranteed payments and `L` the later ones for a living person, for each
1 of monthly income:

```text
payment at the end of the month
C(t) = v (g(t+1) + C(t+1))
L(t) = v (1 - q*(t+1)) (1 - g(t+1) + L(t+1))

payment at the start of the month
C(t) = g(t+1) + v C(t+1)
L(t) = 1 - g(t+1) + v (1 - q*(t+1)) L(t+1)

reserve(t) = income x (alive(t) (C(t) + L(t)) + guarantee only(t) C(t))
```

The last payment for life is that of month `12 (annuity_terminal_age - Age at Policy Start)`, and `L` is 0 from its end.

### Reserve under VM-22

A run with `Run_Type` `USAnnuityReserves` holds the reserve above for contracts under the valuation law and works
out the VM-22 reserve for the others. **It leaves out the standard projection of section 6.** That amount is not
part of the reserve, but when it is higher your company has to strengthen its assumptions or justify them
(section 3.C). The first row of the results says so.

**Which contracts.** The year of issue decides, and between the years your company:

| Issued | Reserve |
|---|---|
| Before 1 January 2026 | Valuation law |
| 2026 to 2028 | VM-22 when issued on `Principle_Based_From` or later, otherwise the valuation law |
| From 1 January 2029 | VM-22. There is nothing to choose |

`Principle_Based_From` is the first issue date that your company values under VM-22. It has no default, and AVK asks
for it as soon as the file holds a contract issued from 2026 to 2028, because only your company knows which
contracts it moved. Enter 1 January 2026 when all of them moved, also when that happened at a later valuation, and
1 January 2029 when none did. Those that never move keep the valuation law after 2029 as well: only new contracts
have to be under VM-22 from then on. Contracts that have moved stay (section 2.B), so never enter a later date than at
your last valuation. Two groups of contracts with different dates need two runs. The valuation date must be
1 January 2026 or later.

| Setting in `US_Annuity_Reserves` | Meaning |
|---|---|
| `Principle_Based_From` | See above. A date from 1 January 2026 to 1 January 2029 |
| `Scenario_File` | The scenarios of the stochastic reserve. Without it AVK gives no stochastic reserve |
| `Exclusion_Scenario_File` | The 16 published scenarios. Needed for `Exclusion_Test` and `Single_Scenario_Products` |
| `Starting_Yield`, `Asset_Term_Years`, `Reinvestment_Spread`, `Alternative_Spread` | As for [life insurance](#what-goes-in) |
| `Interest_Maintenance_Reserve` | Optional. The amount before tax for each product, only for its contracts under VM-22. AVK takes it off in full. Default 0 |
| `Exclusion_Test` | Whether a product that passes keeps the reserve of the valuation law. Default false |
| `Exclusion_Limit` | Needed for both tests: 0.06, or the change that your materiality standard would report when that is smaller. No default |
| `Improvement_Change` | Needed for `Exclusion_Test`: 0.01, or your margin for mortality improvement when that is larger. No default |
| `Single_Scenario_Products` | Optional. Products whose cashflows you certify as stable. Only `US_INCOME_ANNUITY` |
| `Aggregate` | Whether both products form one group. Default false |

The behaviour rates `crediting_spread`, `rate_threshold`, `rate_response`, `charge_deterrent` and
`surrender_rate_maximum`, and `future_mortality_improvement`, are your own. They have no default, and those of the
demo are invented.

**Two editions.** The edition in force on the valuation date applies. AVK follows the 2027 edition. For a
valuation date in 2026 two things differ, and both are yours to enter:

| | Valuation date in 2026 | From 1 January 2027 |
|---|---|---|
| `Aggregate` (section 3.F.2) | Only when your company manages the risks of both categories together, and the contracts are in one portfolio or in portfolios with one asset and liability strategy | Allowed. The effect must be disclosed (VM-31 section 3.F.14.j) |
| Bonds behind `Alternative_Spread` (section 4.D.3.b) | 5% Treasury, 15% AA, 80% A | 5% Treasury, 15% AA, 40% A, 40% BBB |

**Reserve on one scenario** (section 4.B.1). `new(t)` is the yearly rate on new investments and `g(t)` the growth
of the portfolio, both [as for life insurance](#yearly-rates-from-the-scenario). `new(t)` is the `y(t)` of the
fixed annuity: it moves the credited rate and the surrenders. `X(0) = 1` and `X(t) = X(t-1) g(t)`. For the outgo of
the whole group, over the years `n` of 12 months from the valuation date, up to the year in which the last contract ends:

```text
P(0) = 0
P(n) = sum over months t <= 12n of (outgo at start(t) / X(t-1) + outgo at end(t) / X(t))
S    = max(surrender value of the group today, max over n of P(n) - interest maintenance reserve)
```

`P(n)` is the value of the outgo of the first `n` years. The rules add the greatest value of the shortage to the
starting assets. When the added assets are a slice of the same portfolio (section 4.B.3.a), the starting
assets cancel and this formula remains, so there is no amount to solve for. AVK refuses a projection that
ends before the last contract.

**Stochastic reserve** (section 3.D.2): the average of the worst 30% of the `S`, as for life insurance.

**Alternative mix.** With `Alternative_Spread`, AVK works out the stochastic reserve, and the deterministic reserve
below, with both spreads and holds the higher. When they are equal, `Reinvestment_Spread` decides. Only the growth `g(t)` changes. The credited rate and the surrenders keep `Reinvestment_Spread`,
because the holders see your real policy. Both tests use `Reinvestment_Spread`.

**Exclusion test** (section 7.C), for each product alone. AVK takes the 16 scenarios three times: with
`future_mortality_improvement` as it is, less `Improvement_Change` and plus `Improvement_Change`.

```text
ratio = (largest S of the 48 - S on scenario 9) / value of benefits on scenario 9
```

Scenario 9 is taken with your own improvement. The value of benefits is `P` over all years without expenses. A
product passes when the ratio is below `Exclusion_Limit`. Its contracts then keep the reserve of the
valuation law (section 3.G), which can be higher or lower than the stochastic reserve. The year of issue does not
matter here, so AVK refuses the test when one of those contracts has no valuation rate. A product without
benefits to divide by does not pass.

**One scenario** (section 7.E). For products in `Single_Scenario_Products` you certify that the cashflows are
stable and do not answer to interest rates. AVK takes the 16 scenarios once, with your own improvement:

```text
ratio = (largest S of the 16 - S on scenario 12) / value of benefits on scenario 12
```

Below `Exclusion_Limit` the product holds `S` on scenario 12, the deterministic reserve, with the higher of the two
mixes. Otherwise it needs the stochastic reserve. When both tests are asked for, the exclusion test comes first.

**Together** (section 3.F). `Aggregate` adds the outgo, the surrender values and the interest maintenance reserves of
both products before `S`. It is a statement of your company: see the table of editions. Gains on one product then
cover losses on the other, so the total can only fall. A product that passes one of the tests stays outside.

**Each contract** (section 13). Take the scenario whose `S` is the largest that is not above the stochastic
reserve, the one with the lowest number when several are equal, or scenario 12 for a deterministic reserve, with the spread that
decided. `APV` is the value of the
contract's outgo in all years at the growth `X` of that scenario. The least amount `MAV` is the surrender
value of a fixed annuity, and `max(APV, 0)` for an income annuity.

```text
excess  = group reserve - sum of MAV
reserve = MAV + excess x max(APV - MAV, 0) / sum of max(APV - MAV, 0)
        = MAV + excess x MAV / sum of MAV          when every APV - MAV is 0 or less
        = excess / number of contracts             when every MAV is 0 as well
```

A negative excess lowers the income annuities alone, in proportion to their `MAV`.

All amounts under VM-22 use your own assumptions with your margins, the reserving basis.

**Results.** This run does not write the files of an ordinary valuation. `us_reserves.csv` has the rows below for each product, or for `US_FIXED_ANNUITY + US_INCOME_ANNUITY`
with `Aggregate`. `us_scenario_reserves.csv` has `S` for each scenario, and `<product>_reserve_by_policy.csv` the
`Minimum_Reserve` of each contract and its `Rule`: `FORMULA_RESERVE`, `STOCHASTIC_RESERVE` or `DETERMINISTIC_RESERVE`.
When a product needs the stochastic reserve and `Scenario_File` is missing, the minimum reserve stays empty and the file
of its contracts is not written.

| `Item` | Amount | `Note` says |
|---|---|---|
| `NOT_COVERED` | None. The first row | The standard projection and the other parts left out |
| `FORMULA_RESERVE` | The reserve under the valuation law, for the contracts that hold it | How many contracts, and why: year of issue, `Principle_Based_From` or the exclusion test |
| `STOCHASTIC_RESERVE` | The average of the worst 30% | The spread that decided |
| `DETERMINISTIC_RESERVE` | `S` on scenario 12 | That your company certified the cashflows |
| `EXCLUSION_RATIO`, `SINGLE_SCENARIO_RATIO` | The ratio | The limit, passed or not, and the scenario and improvement that gave the largest `S` |
| `MINIMUM_RESERVE` | The sum of what the contracts hold | The choice that decided. With `Aggregate`, the statement it stands for on that valuation date |

## Choices that change a figure

The percentages are for the 1,000 policies of the commands above, at the valuation date.

| Choice | AVK | Effect |
|---|---|---|
| Lapses and the reserve at an anniversary | `V(k)` is held after the lapses of year `k`; the value within a year is a straight line between `V(k-1) + P(k)` and `V(k)` | Level term: 1.2% more net premium reserve on the demo book than counting policies before that day's lapses. Whole life: none, because no lapses are prescribed |
| Paid at the moment of death | Deaths are uniform over the year: `(1 - v) / ln(1 + i)` | About half a year's interest more than payment at the end of the year: 2.2% more net premium reserve on the level term demo book, 1.6% on whole life |
| Mortality table | The ultimate form, by attained age | Higher early rates than the select form, which the rules also allow and AVK does not read |
| Cost of insurance floor | Not discounted | At most one year's interest higher |
| Cash values | The legal minimum. Your contract may guarantee more | A higher cash value raises the floor and the surrender payments |
| Assets | One portfolio of equal parts, bought and sold at book value, that does not depend on the cashflows | A shortage early in the run is invested again at the portfolio rate rather than at the rate of that month |
| Level term and whole life: cashflows in the scenarios | The same in every scenario | Leaves out policyholders who react to interest rates |
| Discounting the stochastic reserve | 1.05 times the yearly rate from the 1-year coupon yield | Using the coupon yield itself would discount slightly less |
| Premium after the level period | The guaranteed maximum is charged | A company that charges less collects less than AVK projects |
| Universal life: length of the guarantee | The whole `Guarantee Term (Years)` | The rules ask for a shorter period when it gives a materially higher reserve. Value a copy of the policies with a shorter term to see it |
| Universal life: benefit while only the guarantee holds | The face amount, for both death benefit options | The account of such a policy is empty, so there is nothing to add |
| Universal life: charges that the account cannot pay | Waived for good | A contract that keeps them as a debt, or lets the account fall below zero, needs less |
| Universal life: charges in the scenarios | Today's scale | A company that would raise its charges when it earns less holds more than it needs |
| Universal life: lapses of a paid-up guarantee | 1% when the account is below what is needed, otherwise the funding of the policy itself decides | The formula of the rules divides by zero there |
| Annuity: benefits a holder can choose | A full surrender at a contract year end, or none. The contract runs to its end otherwise | A contract that guarantees rich annuity rates or free withdrawals can need more |
| Annuity: surrenders and interest rates | A straight line above a threshold, with your own slope | The rules prescribe a curve only for a disclosure that AVK does not make |
| Annuity: shortages under VM-22 | Covered by a slice of the same portfolio | Cash invested at the rates of the valuation date could earn more or less |
| Annuity: alternative mix under VM-22 | Changes what the assets earn, not what the contracts are credited | With a lower spread the reserve is higher than when the credited rate falls too |

## What is not covered

- **Life policies issued before 1 January 2020.** They keep the rules of their year of issue, which AVK
  does not have. They can be a large part of a portfolio. AVK refuses the run and gives the
  number of such policies and the first row: take them out of the file and value them elsewhere.
- Reinsurance credit in the net premium reserve (VM-20 section 8).
- Universal life: policy loans, partial withdrawals, credited rates tied to an index, several guarantees in one policy,
  guarantees of five years or less, guideline premium limits, the seven-pay test and changes after issue.
  The [minimum death benefit](#minimum-death-benefit-under-section-7702) is off by default.
- The test that lets a small guarantee skip the deterministic reserve (VM-01, non-material secondary guarantee).
- The scenario generator, prescribed spreads and default costs: you supply the rates after costs.
- Hedging, policy loans, separate accounts, and the three-year phase-in of section 2.
- The other ways to pass the stochastic exclusion test (sections 6.A.1.a and 6.A.3).
- Groups that combine several products (section 5.G).
- Riders, joint lives, group certificates, guaranteed issue, preneed and industrial policies.
- The adjustment of the CSO table for a book whose own mortality is higher (VM-20 section 3.C.1.g).
- Preferred-class tables: supply the rates for the class yourself, as a separate run.
- The select form of the CSO table, with lower rates in the first years after issue. AVK reads the
  ultimate form only.
- Annuities: variable and indexed contracts, living benefits, market value adjustments, bonuses, partial
  withdrawals, later premiums, joint lives, incomes that change or start later, incomes for a fixed term
  only, pension risk transfer, longevity reinsurance and contracts of 250 million dollars or more.
- VM-22: the standard projection amount (section 6), the demonstration and certification ways to pass the exclusion
  test (sections 7.B.2 and 7.B.3), hedging, reinsurance, and the exemption for small companies.
- The smallest surrender value that a state requires for a deferred annuity (Model 805).
- State variations of the model laws.
