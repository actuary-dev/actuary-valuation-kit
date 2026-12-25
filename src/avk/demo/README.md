# Invented demo basis and books

These examples are invented teaching inputs, without experience calibration.
Their amounts are labelled USD, or INR for unit-linked and participating, so that runs
can be compared; the label has no meaning for the level of a figure. The generator uses the formulas below and reads the
packaged stress presets. The same seed and product give identical books.

Run from the project folder:
uv run python -m avk.demo.generate /tmp/demo-term --product TERM --count 10000 --seed 209

PowerShell, after the environment setup in the [README](../../../README.md):

```powershell
uv run python -m avk.demo.generate "$HOME\avk-work\demo-term" --product TERM --count 10000 --seed 209
```

Counts 10000, 100000 and 1000000 are supported for each of the five protection product codes.
Only small basis tables and source code belong in version control. Books, raw results,
run manifests and kernel caches belong outside the repository.

## Rates and expenses

Annual mortality q(x) = min(0.7, 0.00012 + 0.00035 exp(0.075(x-35))).
Female factor 0.82; third mortality field factor 0.91. Ages 0 through 120.
Reinsurance mortality uses this same invented formula. Term smoker loadings are
1.0 and 1.3; Credit Life loadings are 1.0/1.3 (male) and 0.82/1.066 (female).
The Credit Life flat-rate option is 0.0018 BE and 0.0021 reserving.

Annual morbidity at age x is min(0.4, b exp(s(x-35))) times a sex factor
(male 1, female 0.9): accidental death b=0.00028,s=0.008;
critical illness b=0.0011,s=0.045; disability b=0.00065,s=0.035.
No waiting or recovery experience is implied.

Lapse is 6.5% in year 1, 4.5% in years 2-3, 2.5% thereafter; channel 1
adds 0.5 percentage points. Commission is 10% in year 1 and 2.5% thereafter;
channel 1 adds 0.5 points. Schedules explicitly cover 32 years.

Initial expense is 85 currency units plus 4% of premium plus 0.015% of cover;
the fixed amount is 34 for riders. Knots are 0 and 500000. Annual maintenance is
24 (9.6 for riders) plus 1.5% of premium; claim expense is 0.75%.
IFRS schedules use these invented renewal values. Inflation is 2.5%.

Annual curves are flat: investment 4%, reserving 3.2%, reference 3.8%,
IFRS current 3.7%, locked-in 3.5%, IFRS reference 3.8%.
Calendar cohort curves use (1.035 ** (1/12))-1 from 2023 through 2057.
All product parameter values are explicit in PARAMETERS in generate.py and
product_parameters.csv; none are filled by readers. Prudent mortality/morbidity/
expense margins are 12%/15%/10%, lapse margin -10%; tax 20%.
Profit transfer is 1.5% of pre-tax profit to an invented contingency reserve.
Capital factors are 3.5% of reserves and 0.2% of sum at risk, target ratio 150%,
with 50% reinsurance credit floors. Retention is 60000 and proportion 75%.
IFRS initial/renewal/commission multipliers are 1; additions and stress inflation
are zero. The IFRS expense stress multiplier is 1.1 (zero would remove the
stressed costs rather than specify a neutral stress). IFRS RA ratio is 8%; held RA ratio is -5%.

Term and riders set both lapses_after_payment_term and
renewal_premium_expense_after_payment_term false. Credit Life sets both true:
loans may close early despite single premium; the premium-expense switch has no
effect for Credit Life.

## Unit-linked basis (UNIT_LINKED)

The unit-linked tables are invented teaching values, written by
`avk/demo/unit_linked.py` for every product's basis folder; only UNIT_LINKED runs
read them. Fund universe: 22 generic funds (equity, hybrid, debt, liquid,
alternatives, two guaranteed funds and the non-selectable DPF). Equity FMCs are
1.35% (index 0.50%, ESG 1.25%), hybrids 1.10-1.25%, debt 0.80-1.00%, liquid 0.60%,
alternatives 1.00-1.25%, guaranteed 1.35%, DPF 0.50%. Asset mixes sit at mandate
mid-points and sum to 1; alpha lies in [-0.5%, 1%] a year.

Six variants: ULIP_CLASSIC (Type I, loyalty on the average fund from year 10,
DPF, paid-up with a 36-month revival period, withdrawals from year 6),
ULIP_WEALTH_T2 (Type II, loyalty from year 6, boosters, mortality charges returned,
withdrawals reduce cover), ULIP_MATURITY_GUARANTEE (maturity guarantee of premiums
paid, 0.4% guarantee charge), ULIP_SINGLE, ULIP_LIMITED_PAY_ROC (allocation and
administration charges returned, annual rebalancing, 3% admin escalation) and
UL_INVESTMENT_BOND (single premium, regime UNCAPPED, no lock-in, no DPF).

ULIP_CLASSIC allocation charge is 6% in year 1, 4% in years 2-3, 3% in years 4-5,
2% in years 6-10, nil after; admin 200 a month in years 1-5, 150 in 6-10, 100 after;
loyalty 0.25% at year 10, 0.30% to 15, 0.40% to 20, 0.50% after. The other
variants use invented scales within the IRDAI_2024 caps. The discontinuance scale
of every capped variant equals the IRDAI_2024 cap scale (years 1-4, nil after).
IRDAI_2024 holds the caps as published for the 2024 regulations; re-verify them,
in particular the single-premium cover multiples, before any other use. UNCAPPED
holds explicit non-binding values (1 for rates, 1e12 for amounts, 0 for minimums).

Mortality charges per 1,000 are 1.75 times the demo mortality rate times 1,000,
times 1.35 more for smokers. Discontinuance is 8% in year 1, 7% to 5% in years 2-4,
12% in year 5, 9% to 6% in years 6-10, 4% after (channel 1 at 1.2 times). Partial
withdrawals are nil to year 5, 0.6% of the fund a year after. Commission is 7.5% in
year 1, 2.5% in years 2-5, 1.5% after (channel 1 at 0.8 times). Asset-class returns
are flat: large/mid/small/global equity 11.1/12.0/12.8/9.5%, long/short government
7.2/6.8%, corporate bonds 7.8%, money market 6.0%, gold 8.0%, real assets 9.0%.
UNIT_LINKED product parameters are listed in `PARAMETERS` of `unit_linked.py`.

## Immediate annuity basis (IMMEDIATE_ANNUITY)

Written by `avk/demo/immediate_annuity.py` into the annuity's own folder only.
Annual annuitant mortality q(x) = min(0.65, 0.0002 + 0.0078 exp(0.1085(x-65))) for
`male`, times 0.75 for `female`, ages 0 through 120 (about 0.8% at 65 and 7% at 85).
Parameters in the `IMMEDIATE_ANNUITY` column of `product_parameters.csv`: terminal age
110, expense 2.5 per payment inflated at 2.5%, reserving margins -10% on mortality
(lighter) and +10% on expenses. The annuity reads the shared flat `interest_rates`
curve: VROI 3.2% on reserving, reference forward 3.8% on best estimate.

The book has entry ages 55 to 75, `M` and `F` equally, start months from January 2006
to December 2025, guarantees of 0, 60 or 120 months (40/35/25%) and 30% paid in
advance. Single premiums are 50,000, 100,000, 200,000 or 400,000; the invented annual
payout rate 4.5% + 0.15% a year of age above 55 - 0.05% a year of guarantee gives the
monthly income, rounded to the cent. 8% of annuitants still within their guarantee are
`Deceased`. `Projection_Term` is 55 years, which reaches the terminal age from 55.
`cases.json` adds `mortality decrease` (x 0.85) and `interest down` (-1%).

## Savings endowment (NONPAR_SAVINGS)

The endowment tables are invented teaching values, written by `avk/demo/savings.py` into the
endowment's own demo folder only; other products' folders never hold them. Surrender rates are 8% in
policy year 1, 6% in year 2, 5% in year 3, 4% in years 4-5 and 3% after; channel 1 adds
0.5 points. Commission is 15% in year 1, 7.5% in year 2, 5% in year 3 and 3% after; channel 1
adds 0.5 points. Surrender value factors on premiums paid are 0 in year 1, 30% in year 2,
35% in year 3, 50% in years 4-7, then 4 points a year to 90%; premium payment terms of up
to 7 years add 5 points from year 4. Keys cover payment terms 1 to 30 and years 1 to 32.
Initial expense is 150 plus 5% of the annual premium plus 0.02% of the maturity sum assured;
renewal expense is 36 a year plus 1% of premium; claim expense is 0.2% of each death and
maturity benefit. Modal factors are 1, 0.51, 0.2575 and 0.0875 for 1, 2, 4 and 12
instalments. The death benefit floor is 1.05 times premiums paid; surrenders continue after
the payment term; margins, inflation and tax are as for Term. Capital factors are 4% of
reserves and 0.3% of sum at risk, with an 85% reserve credit floor.

The book uses nine independent streams from SeedSequence([seed, 9]). Entry ages are 20-55,
terms 10-25 years, payment terms cycle through full term, 5, 7, 10 and 12 years capped at the
term. Annual premiums are 6,000, 12,000, 24,000 or 48,000; frequencies 1, 2, 4 or 12 with
probabilities 50/10/15/25%. The maturity sum assured accumulates each annual premium at 3% a
year to maturity, rounded to 10; the death sum assured is ten annual premiums. Months in force
at 2025-12-31 are uniform from 1 to one month before maturity (at most 180); 5% are new
business issued on 2026-02-01. Premiums Paid to Date counts every instalment due to the
valuation date. IDs are SAV sequence numbers. The demo writes `valuation.json` and
`cases.json` (mortality x1.15 and surrender x1.5).

## Deferred annuity (DEFERRED_ANNUITY)

Written by `avk/demo/deferred_annuity.py` into the deferred annuity's own folder only. It
uses the immediate annuity's annuitant mortality. Surrender rates are 6% in policy year 1,
5% in year 2, 4% in years 3-5 and 3% after. Surrender charges take 5% of the account in year
1, one point less each year, and nothing from year 6. Commission is 5% of premiums in year 1
and 2% after. Channel 1 adds 0.5 points to each nonzero rate, and the tables cover years 1
to 16. Modal factors are the endowment's.

The guaranteed annuity factors cover ages at vesting 1 to 100 and guarantees of 0, 60 and
120 months. Each prices an income of 1 a month, paid monthly in arrears from the month after
vesting to age 110, with the payments inside the guarantee certain. The pricing uses 2% a
year interest and 90% of the male annuitant table, and the factor is rounded to 4 decimals
(206.9827 at age 65 without a guarantee).

Parameters in the `DEFERRED_ANNUITY` column of `product_parameters.csv`: a management
charge of 0.75% a year and a policy fee of 2 a month, an initial expense of 250, a deferral
expense of 60 a year, 2.5 per payment, inflation of 2.5% and terminal age 110. The reserving
margins are -10% on mortality, -10% on surrenders and +10% on expenses. The product reads
the shared flat `interest_rates` curve: VROI 3.2% on reserving, reference forward 3.8% on
best estimate.

The book uses thirteen independent streams from SeedSequence([seed, 110]). In every 20
policies, 14 are `Deferred`, 5 `In Payment` and 1 `Guarantee Only`. Entry ages are 50-64,
deferral periods 5-15 years, crediting rates 1%, 1.5%, 2% or 2.5%, and channels 0 or 1.
Guarantees are 0, 60 or 120 months (40/35/25%), always 120 for guarantee-only policies,
and 30% are paid in advance. 20% are single premiums of 50,000, 100,000 or 200,000 (one
annual premium). The rest pay 2,400, 6,000, 12,000 or 24,000 a year for the whole deferral
period, annually (40%) or monthly (60%). Policies in deferral are from 1 month to the vesting
month into it, and 5% of them are new business issued on 2026-02-01. Policies in payment
vested 1-180 months before the valuation date, and guarantee-only policies 1-119 months.
Premiums Paid to Date counts every instalment due. The invented account grows the premiums
paid at the crediting rate less 0.75% a year: over the whole time in force for a single
premium, and over half of it otherwise. A policy in payment has that account at vesting
divided by its factor as its income, rounded to the cent. IDs are DEF sequence numbers.
`Projection_Term` is 61 years, which reaches the terminal age from entry age 50. The demo
writes `valuation.json` and `cases.json` (mortality x0.85 and surrender x1.5).

## Book construction and dates

Eight independent NumPy random streams are derived from SeedSequence([seed,
product_index]); each property is prefix-stable across the three book sizes.
Entry ages are integers 24-56; Term/rider terms 10-30 years, loans 5-20 years; cover is 80000, 140000 or 240000;
sex is equiprobable; 20% smokers; channels 0/1 are equiprobable.
Issue dates are equiprobable: 2023-03-01, 2024-09-01, 2025-02-01,
2025-10-01 and 2026-02-01, including new business at each reporting date.
Regular-premium payment terms cycle through full-term, 5, 10 and 20 years,
capped at the contract term; shorter options visibly exercise paid-up switches.
Annual premium is cover times 0.6% Term, 0.15% accidental death, 0.4% critical
illness or 0.3% disability, multiplied by term/payment-term for limited pay. An independent 20% subset pays 12% of those rates,
providing intentionally onerous examples. IDs are neutral DEMO sequence numbers.

Credit Life has reducing cover, 6% annual loan interest, monthly amortising
payments from the standard annuity equation, no moratorium and single premium
0.3% of original loan times loan term (0.02% times term for the low-premium subset). There are no
reconstructed historical cashflows.

Opening date is 2025-12-31; closing date is 2026-06-30. Projection is 31 years (372 months),
covering the longest contract including future new business. The full seeded
book is used for opening valuation/measurement and cases/capital. Opening
roll-forward excludes future issues; closing excludes contracts already matured.
Existing group keys and IDs carry unchanged. Opening CSM is an explicit
illustrative 60000 per non-onerous group; direct loss 15000 per onerous group;
all held balances zero. These are invented balances, not saved model results.

The stress set converts the packaged presets in avk.presets/solvency_ii_life.yaml
and avk.presets/solvency_ii_riders.yaml to public CSV format without recalibration.
See avk.presets/README.md for article citations (Regulation (EU) 2015/35 as enacted).
Mortality +15%; lapse +/-50% (down capped at 20 points), mass lapse 40%;
expense +10% and inflation +1 point; catastrophe +0.15 mortality points in
months 1-12. Rider morbidity is +35% in months 1-12 and +25% thereafter.
The labelled life-module correlation submatrix is copied exactly from each
preset: mortality/lapse and morbidity/lapse are zero; other off-diagonals are
0.25 or 0.5. Cost of capital is 6%, on reference_forward. Optional operational
risk, loading and diversification floor are off. The separate Valuation capital
charge parameter remains an invented 5.5%. Article citations are retained
in stress-source.yaml alongside generated tables. This historical protection
subset is not a claim of full or current regulatory compliance.

## Output conventions

The participating endowment demo prices the random contracts from their
modal premium and benefit schedules. Its invented pricing and retrospective
asset-share assumptions are described in [Participating endowment](../../../docs/products/participating.md#demo).
The generated static and dynamic path configurations both write
`PARTICIPATING_supportability.csv`. The dynamic configuration also writes
`PARTICIPATING_actions.csv`.

Positive IFRS BEL means a liability; the valuation MCEV BEL has the opposite
cashflow sign. Capital, RA, CSM and direct loss are nonnegative. Reinsurance RA
may be negative. Blank aggregate per-policy ratios after all eligible lives
expire, and blank percentage changes against a zero base, are intentional.
Reserve amounts and cashflows run off to zero. The public regression captures
aggregates and reporting tables at 10k/100k; see docs/developer/saved-demo.md.
The 372-month horizon includes policies that start after the valuation date.

The public demo uses physical Batch_Size 8192. Deterministic logical reduction
blocks remain 1024 policies; a 100k byte check covers batches 1024/8192 and
threads 1/4. Batch size is execution layout, not an actuarial assumption.

## Reference laptop timing

On idle mains power, the seed-209 100k Term book (372 months, batch 8192,
16 threads) recorded a 3.715-second best warm elapsed time, 9.366-second cold
compile and 0.525-second warm fixed overhead. The normal guard subsequently
passed at 3.630 seconds warm. The warm limit is 4.644 seconds (125% of the
recorded baseline); compile and fixed-overhead limits remain 30 and 1 seconds.
These are measurements on the reference WSL laptop, not a hardware-independent
performance promise. See tests/perf/demo_baseline_wsl_laptop.json.

## Universal life (UNIVERSAL_LIFE)

Written by `avk/demo/universal_life.py` into the universal life's own folder only. The
cost-of-insurance rate is the demo mortality times 1.25, capped at 1. Surrender rates are 7%
in policy year 1, 5% in year 2, 4% in years 3-5 and 3% after; surrender charges take 10% of
the account in year 1, one point less each year, and nothing from year 11. Commission on
premiums paid is 30% in year 1, 5% in years 2-3 and 2% after. Channel 1 adds 0.5 points to
surrender and commission rates; the tables cover years 1 to 32. Premium patterns pay the
planned premium every year (pattern 0), for five years then nothing (1), for five years
then half (2), or in year 1 only (3). Initial expense is 150 plus 5% of the planned annual
premium plus 0.01% of the face amount; renewal expense is 48 a year plus 1% of premiums
paid; claim expense is 0.2% of each death and maturity benefit. Modal factors are the
endowment's.

Parameters in the `UNIVERSAL_LIFE` column of `product_parameters.csv`: a premium load of 5%,
a policy fee of 6 a month, a crediting spread of 1.5% a year, the floor on and a grace
period of 2 months; margins, inflation, tax and capital factors are the endowment's. With the
shared flat 4% `roi` the declared rate is 2.5% a year.

The book uses ten independent streams from SeedSequence([seed, 10]) and one more from
SeedSequence([seed, 10, 1]) for durations and new business. Entry ages are 25-60, terms 10-30
years; 80% pay planned premiums for the whole term and 20% for at most 10 years. Planned annual
premiums are 1,200, 2,400, 6,000 or 12,000, paid annually, half-yearly, quarterly or monthly
(40/10/15/35%); patterns 0-3 with probabilities 60/15/15/10%. The face amount is 15, 25 or 40
annual premiums rounded to 1,000; 70% choose the level option. Months in force at 2025-12-31
are uniform from 1 to one month before maturity (at most 240); 5% are new business issued on
2026-02-01 with no account. The minimum credited rate is 3% for policies issued before 2012, 2%
for 2012-2018 and 1% after. The invented opening account is the planned premiums the pattern
paid to date less 12%, grown at 2.5% a year for half the time in force. Every 200th policy in
force is one month into grace with an empty account on premium pattern 3 (no premium after
policy year 1). IDs are UL sequence numbers. The demo writes `valuation.json`, `cases.json`
(mortality x1.15 and surrender x1.5) and `guarantee.json` (200 risk-neutral Hull-White paths,
seed 2026, mean reversion 0.05, volatility 0.01, aggregate output only).
