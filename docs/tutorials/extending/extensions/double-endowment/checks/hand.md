# With-profits double endowment: the figures by hand

Policy `HAND`: started 31 January 2016, age 40, ten years, sum assured 500,000, annual premium
45,000, all paid. Vested bonus 200,000. At the valuation date, 31 December 2025, 119 months have
run. Step 1 is month 120, the last one.

## Payment at the end of the term, best estimate, step 1

1. The last bonus vests: 3.75 % x (500,000 + 200,000) = 26,250. Vested bonus: 226,250.
2. A survivor is paid 2 x 500,000 + 226,250 x 1.08 (terminal bonus 8 %) = 1,244,350.
3. Annual death rate at age 49: 0.001120178 x 0.9 = 0.001008160; monthly 0.0000840522.
4. Expected payment: (1 - 0.0000840522) x 1,244,350 = **1244245.4097**.

## Reserve at step 0

1. Bonus on the reserving basis: 2.55 % x 700,000 = 17,850. A survivor is paid
   1,000,000 + 217,850 x 1.08 = 1,235,278.
2. A death pays 500,000 + 200,000 x 1.08 + 11/12 of the bonus = 732,362.5.
3. Monthly death rate with a margin of 15 %: 1 - (1 - 0.001159384)^(1/12) = 0.0000966667.
4. Price level after one month: 1.055^(1/12) x 1.1 (margin) = 1.10491887. Settling the claim costs
   2,000 x 1.10491887 = 2209.8377; the month's upkeep 1,000 / 12 x 1.10491887 = 92.0766.
5. Paid at the end of the month: 0.0000966667 x 732,362.5 + 0.9999033333 x 1,235,278 + 2209.8377
   = 1237439.2225.
6. One month back at 5.5 % a year, with the upkeep: 1237439.2225 / 1.055^(1/12) + 92.0766
   = **1232022.4773**. That is above the surrender value, so it is the reserve.
