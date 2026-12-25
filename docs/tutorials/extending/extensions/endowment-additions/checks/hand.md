# Endowment with guaranteed additions: the figures by hand

Policy `HAND`: started 1 January 2018, age 40, ten years, annual premium 5,000 for the whole term,
60,000 on death and at the end. At the valuation date, 31 December 2025, 96 months have run.

## Additions in step 1

Step 1 is month 97, in year 9. Eight years are complete: 8 x 6 % x 5,000 = **2,400**.

## Reserve at step 23, one month before the end

Only month 120 is left. No premium falls due in it.

1. A death in the month pays 60,000 + 9 x 300 = 62,700. That is more than 105 % of the premiums
   paid, 52,500.
2. A survivor is paid 60,000 + 10 x 300 = 63,000.
3. Annual death rate at age 49: 0.001120178 x 1.12 (prudence margin) = 0.001254599.
4. Monthly rate: 1 - (1 - 0.001254599)^(1/12) = 0.0001046101.
5. Expected payments: 0.0001046101 x 62,700 + 0.9998953899 x 63,000 = 62999.9686.
6. With a claim cost of 0.2 %, one month back at 3.2 % a year:
   62999.9686 x 1.002 / 1.032^(1/12) = 62960.4872.
7. Expense at the start of the month: (36 + 1 % x 5,000) / 12 = 7.1667, with 23 months of
   inflation at 2.5 % (1.048465) and a margin of 10 %: 8.2654.
8. Reserve: 62960.4872 + 8.2654 = **62968.753**.

At step 24 the policy has ended and the reserve is **0**.
