# Term with return of premium: the figures by hand

Policy `HAND`: started 1 December 2025, age 40, two years, sum assured 100,000, annual premium 2,000.
A policy that reaches the end is paid 2 x 2,000 = 4,000. At the valuation date, 31 December 2025,
one month has run, so step 11 is the end of month 12 and step 23 is the end of the term.

The net premium basis: interest 3 %, the mortality table plus 10 %, no lapses, no expenses.
Deaths are paid at the end of the month and premiums at the start of each year.

## Death rates

1. Age 40: 0.000629247 x 1.10 = 0.000692172 a year, 0.0000576993 a month.
2. Age 41: 0.000668909 x 1.10 = 0.000735800 a year, 0.0000613374 a month.

## Values at the start of each year, for one life then insured

One month's discount is 1.03^(-1/12) = 0.997539798. The month's survival times this discount is
0.997482240 in year 1 and 0.997478611 in year 2, so twelve months of discounted lives add up to
a geometric sum: 11.806098 in year 1 and 11.805863 in year 2.

1. Deaths in year 1: 100,000 x 0.0000576993 x 11.806098 = 68.1203.
2. Deaths in year 2: 100,000 x 0.0000613374 x 11.805863 = 72.4141.
3. Premiums paid back at the end of year 2: 4,000 x (1 - 0.000735800) / 1.03 = 3880.6377.
4. One life from the start of year 2, seen from the start: (1 - 0.000692172) / 1.03 = 0.970201775.

## Net premium

1. Benefits at the start: 68.1203 + 0.970201775 x (72.4141 + 3880.6377) = 3903.3781.
2. Premiums of 1 a year at the start: 1 + 0.970201775 = 1.970201775.
3. Net premium: 3903.3781 / 1.970201775 = **1981.2073** a year.

## Reserve at step 11, just before the second premium

72.4141 + 3880.6377 - 1981.2073 = **1971.8444**.

At step 23 the premiums have been paid back and the reserve is **0**.
