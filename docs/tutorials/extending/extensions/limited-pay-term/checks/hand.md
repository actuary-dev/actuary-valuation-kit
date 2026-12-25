# Limited-pay term with surrender value: the figures by hand

Policy `HAND`: started 1 January 2020, age 40, ten years of cover, premiums of 800 for five years,
sum assured 100,000. At the valuation date, 31 December 2025, 72 months have run and every
premium has been paid. Step 1 is month 73.

## Surrender value at step 12

1. Premiums paid: 5 x 800 = 4,000.
2. Step 12 is month 84. 36 of the 120 months are still to come: 36 / 120 = 0.3.
3. Surrender value: 50 % x 4,000 x 0.3 = **600**.

## Reserve at step 47, one month before the end

Only month 120 is left. A policy given up at its end gets nothing, as no cover is left.

1. Annual death rate at age 49: 0.001120178 x 1.12 (prudence margin) = 0.001254599.
2. Monthly rate: 1 - (1 - 0.001254599)^(1/12) = 0.0001046101.
3. Claims at the end of the month, with a claim cost of 0.0075 %:
   100,000 x 0.0001046101 x 1.000075 = 10.461795.
4. At 3.2 % a year, one month back: 10.461795 / 1.032^(1/12) = 10.434370.
5. Expense at the start of the month: 24 / 12 = 2.00, with 47 months of inflation at 2.5 %
   (1.101544) and a margin of 10 %: 2.423397. Nothing is added for premiums, as none is due.
6. Reserve: 10.434370 + 2.423397 = **12.8578**.

At step 48 the term is over and the reserve is **0**.
