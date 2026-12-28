# United States products and reserves

This page explains how AVK values United States life insurance: which rule each step follows, the
formula AVK uses, and every choice the rules leave open.

**AVK is not an approved regulatory tool.** An appointed actuary decides whether a result may be
used in a statement. Read [what is not covered](#what-is-not-covered) first.

## Sources

| Short name | Document | Version read |
|---|---|---|
| VM | [NAIC Valuation Manual](https://content.naic.org/sites/default/files/pbr_data_valuation_manual_future_edition.pdf) | 1 January 2027 edition, NAIC adoptions through 14 August 2026 |
| SVL | [Standard Valuation Law, Model 820](https://content.naic.org/sites/default/files/model-law-820.pdf) | July 2010 text |
| SNFL | [Standard Nonforfeiture Law for Life Insurance, Model 808](https://content.naic.org/sites/default/files/model-law-808.pdf) | January 2014 text |

The rules are described here in our own words. Where this page and a source differ, the source is
right: please report it.

**Mortality tables.** The Society of Actuaries publishes the 2017 CSO tables at
[mort.soa.org](https://mort.soa.org), but its terms of use (7 April 2011) give no right to pass them
on. AVK therefore ships no official table. It reads the files you download there, and its examples
use invented rates.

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

### The projected month

Both products project each policy month by month from the valuation date, on two bases: `reserving`
with your margins, and `be` (best estimate) without them. One policy opens with one life. `M` is the
policy month (a policy that starts in the valuation month has completed one), `k` the policy year
and `s` the months between instalments. All annual rates come from your tables.

```text
start of month  premium       = annual premium x instalment factor, when (M - 1) mod s = 0 and
                                 premiums are still payable
                commission    = premium x rate of year k (put premium taxes in this rate)
                expenses      = in policy month 1 the initial expense; from policy year 2 the yearly
                                 amount / 12, raised by inflation from the valuation date and by
                                 the expense margin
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

The gross premium reserve is the value of benefits and expenses less premiums, not below zero.
Income and expenses at the start of a month earn that month's interest, and claims are paid at its
end. The `reserving` basis discounts at the column `VROI` of `interest_rates`, the `be` basis at `ROI`.
This reserve uses your assumptions. It is not one of the reserves that VM-20 prescribes.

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

## Choices that change a figure

| Choice | AVK | Effect |
|---|---|---|
| Lapses and the reserve at an anniversary | `V(k)` is held after the lapses of year `k`; the value within a year is a straight line between `V(k-1) + P(k)` and `V(k)` | Lower than counting policies before the lapses when `V(k)` is negative or falls sharply, chiefly in the last level year |
| Paid at the moment of death | Deaths are uniform over the year: `(1 - v) / ln(1 + i)` | About half a year's interest more than payment at the end of the year |
| Mortality table | The ultimate form, by attained age | Higher early rates than the select form, which the rules also allow |
| Cost of insurance floor | Not discounted | At most one year's interest higher |
| Cash values | The legal minimum. Your contract may guarantee more | A higher cash value raises the floor and the surrender payments |
| Premium after the level period | The guaranteed maximum is charged | A company that charges less collects less than AVK projects |

## What is not covered

- Reinsurance credit in the net premium reserve (VM-20 section 8).
- Riders, joint lives, group certificates, guaranteed issue, preneed and industrial policies.
- The adjustment of the CSO table for a book whose own mortality is higher (VM-20 section 3.C.1.g).
- Preferred-class tables: supply the rates for the class yourself, as a separate run.
- State variations of the model laws, and policies issued before 2020.
