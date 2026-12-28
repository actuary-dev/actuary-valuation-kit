# Decreasing term: the figures by hand

Policy `HAND`: started 1 January 2024, age 40, five years, sum assured 120,000, annual premium 480.
At the valuation date, 31 December 2025, 24 months have run. Step 1 is month 25.

## Cover in step 1

1. The cover falls by 120,000 / 5 = 24,000 at each anniversary.
2. Month 25 is in year 3, after two anniversaries: 120,000 - 2 x 24,000 = **72,000**.
3. The company keeps 60,000 of it. That leaves 72,000 - 60,000 = 12,000 above the retention.
4. The basis cedes a share of 0.75 of what is above: 12,000 x 0.75 = **9,000**. No reserve is taken
   off in step 1, because the projection starts without one.

## Reserve at step 35, one month before the end

Only month 60 is left. No premium falls due in it.

1. Cover in year 5: 120,000 - 4 x 24,000 = 24,000.
2. Annual death rate at age 44: 0.000807412 x 1.12 (prudence margin) = 0.000904301.
3. Monthly rate: 1 - (1 - 0.000904301)^(1/12) = 0.0000753897.
4. Claims at the end of the month, with a claim cost of 0.0075 %:
   24,000 x 0.0000753897 x 1.000075 = 1.809488.
5. At 3.2 % a year, one month back: 1.809488 / 1.032^(1/12) = 1.804744.
6. Expense at the start of the month: (24 + 1.5 % x 480) / 12 = 2.60, with 35 months of
   inflation at 2.5 % (1.074677) and a margin of 10 %: 3.073576.
7. Reserve: 1.804744 + 3.073576 = **4.8783**.

At step 36 the term is over and the reserve is **0**.
