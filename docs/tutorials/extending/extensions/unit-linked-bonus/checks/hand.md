# Unit-linked plan with maturity bonus: the figures by hand

Policy `HAND`: started 1 February 2014, age 48, twelve years, seven premiums, all paid. It holds
20,000 units of one fund at 29.81. At the valuation date, 31 December 2025, 143 months have run.
Step 1 is month 144, the last one.

## Bonus in step 1, best estimate

1. Fund at the start: 20,000 x 29.81 = 596,200.
2. Withdrawals: 0.006 a year is 0.0005013803 a month: 298.9229.
3. Administration charge: 250 x 1.03^11 = 346.0585.
4. Cover above the fund: 945,000 - (596,200 - 298.9229 - 346.0585) = 349444.9814. The mortality
   charge at age 59 is 3.210635439 per thousand a year: 349444.9814 x 3.210635439 / 12,000 = 93.4950.
5. Fund after charges: 595461.5236.
6. Return of the month: the fund's shares times the monthly returns of its assets,
   0.3 x 0.00881029 + 0.1 x 0.00948879 + 0.3 x 0.00581066
   + 0.25 x 0.00627858 + 0.05 x 0.00486755, and 1.002^(1/12) - 1 for its own skill: 0.0073147016.
7. Management charge: 1 - (1 - 1.2 %)^(1/12) = 0.0010055425. Fund at the end:
   595461.5236 x (1 + 0.0073147016) x (1 - 0.0010055425) = 599214.0053.
8. Annual death rate at age 59: 0.001834649 x 0.8; monthly 0.0001223923. Survivors take
   (1 - 0.0001223923) x 599214.0053 = **599140.6661** from the units.
9. Bonus: 3 % of that = **17974.2200**.
