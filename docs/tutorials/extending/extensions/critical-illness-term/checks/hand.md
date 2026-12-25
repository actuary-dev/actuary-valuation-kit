# Term with critical illness cover: the figures by hand

Policy `HAND`: started 1 January 2022, age 45, five years, sum assured 100,000, annual premium 900.
At the valuation date, 31 December 2025, 48 months have run. Step 1 is month 49, at age 49.

## Illness benefits in step 1, best estimate

1. Annual rate of a first covered illness at age 49: 0.00206537. Monthly: 1 - (1 - 0.00206537)^(1/12)
   = 0.0001722773.
2. Annual death rate: 0.001120178. Monthly: 0.0000933961.
3. Whoever survives the month may be diagnosed: (1 - 0.0000933961) x 0.0001722773 x 100,000 = **17.2261**.

## Reserve at step 11, one month before the end

Only month 60 is left. No premium falls due in it.

1. Prudent death rate: 0.001120178 x 1.12 = 0.001254599; monthly 0.0001046101.
2. Prudent illness rate: 0.00206537 x 1.15 = 0.002375175; monthly 0.0001981471.
3. Either event: 0.0001046101 + (1 - 0.0001046101) x 0.0001981471 = 0.0003027365.
4. Claims at the end of the month, with a claim cost of 0.0075 %:
   100,000 x 0.0003027365 x 1.000075 = 30.275917.
5. At 3.2 % a year, one month back: 30.275917 / 1.032^(1/12) = 30.196551.
6. Expense at the start of the month: (24 + 1.5 % x 900) / 12 = 3.125, with 11 months of
   inflation at 2.5 % (1.022893) and a margin of 10 %: 3.516195.
7. Reserve: 30.196551 + 3.516195 = **33.7127**.

At step 12 the term is over and the reserve is **0**.
