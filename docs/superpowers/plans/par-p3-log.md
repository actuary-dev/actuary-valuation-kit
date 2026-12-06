# PARTICIPATING P3 implementation log

Working in the dedicated clone on `par/p3-supportability` at `81a5a18`.
The tracked tree was clean at handoff. Changes will be left uncommitted.

The scenario library feeds supportability and TVOG. The supportability
maturity values also feed calibration and sensitivities. The public demo
uses invented paths with nonzero expense inflation on the inflation path.
The private comparison uses the live workbook formulas and zero scenario
expense inflation. VIF and MCEV deduct the undiscounted TVOG once.

Next: scenario definitions and Parquet round-trip.



## Task 1 - Scenario definitions and library

- Red: missing generator module. Green: 3 tests passed, covering path arithmetic, the recovery boundary and the supplied Parquet round-trip.
- The generator is exposed as `avk scenarios participating RUN OUTPUT`. Path definitions are a separate versioned input. The central scenario ID is stored in Parquet metadata, so a central path can have any valid ID without adding a monthly output column.
- Inflation additions in the definition file are annual effective rates. The library converts them to the monthly units the kernel already reads.
- Workbook path-size parity is part of the final private reconciliation. Next: asset conversion.


## Task 2 - Asset-class conversion

- Red: conversion function absent. Green: 6 tests passed across Tasks 1 and 2.
- The NumPy conversion takes (path, month, asset) arrays with a nil valuation month and ordered asset weights. Annualisation precedes weighting, and the expense is deducted at the annual rate.
- Next: maturity supportability formulas, oracle comparison and the seeded 10,000-policy measurement.


## Task 3 - Maturity and supportability

- Red: missing maturity and supportability columns. Green: 4 tests passed with JIT off across supportability and valuation outputs.
- The maturity diagnostic uses the contractual sum assured and the basis-specific active-policy bonus, including on an initially paid-up policy, following the live supportability calculation.
- The inverse compound rate agrees with the oracle on the 27-policy parity book. P10 uses each policy's own target and the -0.15 band.
- The three BE supportability columns append to the opening seriatim output. The 10k valuation and column-preservation check are next.


### Seeded 10,000-policy valuation on the P2b basis

P10 passed for 1,559 of 10,000 policies, representing 14.28% of maturity
payout weight. Weighted mean 2.4283. Weighted Q1 / median / Q3
1.0758 / 1.5415 / 2.2033. Weights are contractual individual maturity payouts.
Paid-up policies account for 370 records (28 within band, weighted mean 6.728).
The aggregate estate reaches INR 4.303696 billion at step 229.

In-force and revived cohorts. Each cell gives P10 count / cohort count and
the payout-weighted mean ratio.

| Contract term | Duration < 1 year | Duration 1?4 years | Duration 5?9 years | Duration 10+ years |
|---|---:|---:|---:|---:|
| 10?15 years | 28/311, 3.163 | 137/1163, 3.692 | 198/1392, 2.047 | 112/668, 1.925 |
| 16?20 years | 21/152, 2.488 | 89/621, 2.137 | 132/790, 2.148 | 203/1178, 1.686 |
| 21?25 years | 13/106, 2.067 | 51/371, 2.463 | 63/432, 2.130 | 220/1208, 3.370 |
| 26?30 years | 5/51, 2.350 | 38/189, 2.043 | 47/222, 1.942 | 174/776, 1.506 |

## Task 4 ? Scenario summary and TVOG

- Red: the supportability API was missing. Green: 2 tests passed with JIT off.
  All eight selected-path valuations agree with their separate runs. The
  oracle supplies per-path and reduced values, with P2b's prescribed ratio on
  the CRNHR comparison. The CSV is byte-identical at batch sizes 1 and 7.
- The portfolio maximum is the maximum of portfolio amounts on a single
  path. The total P11 indicator reports whether any policy meets P11.
  P10 counts are also emitted in valuation notes by path.
- Discounted TVOG uses both active and paid-up BE maturity exits and the MC
  factor at that month. The weighted hand case uses a central path whose ID
  sorts after the adverse path. Workbook TVOG alone is deducted from VIF/MCEV.

## Task 5 ? Calibration

- Red: the calibration API was missing. Green: 2 tests passed with JIT off.
  Each rate agrees with an independent oracle solve within 1e-9. The resulting
  ratios meet the target within 1e-10. The unbracketed error and mode 1 output pass.
- Brent-Dekker reprojects one prepared policy at every trial. Cross-multiplying
  the target equation preserves its sign when a trial asset share is nonpositive.
- The optional bonus table sets the selected variant's reserving, derived BE
  and MC rates. It retains declared BE and each variant's existing mode.
  When the input had no derived column, the other variants get their own
  declared rate in that column.

Next: finish the sensitivities case checks, then save the column-only
reference and examine recalibration candidates.

## Task 6 ? Sensitivities

- Red: the sensitivity entry point was missing. Green: 2 tests passed with JIT off.
  The baseline matches Valuation, and the 17-step bonus scan, 19 one-way points,
  crossing and reserve-shortfall count are verified.
- Bonus steps move the active BE input and the reserving rate. A point outside
  the rate or terminal-scale contract is reported with blank results and excluded
  from the crossing and prudence calculations.
- The named cases use the standard Sensitivities runner. The mortality and
  discontinuance moves use existing case shocks. Maintenance uses its own
  parameter. Investment and equity cases replace the fund mix and its central curve
  together. Equity cases preserve weights within the two asset groups.
- Next: save and verify the column-only stage before changing any demo inputs.

## Column-only saved-reference capture

- The baseline and column-only candidate were both generated from full
  10,000-policy valuations with seed 209. Compared float64 bit patterns and
  matched text and integer cells exactly. All 28 earlier seriatim columns and
  all 204 aggregate columns were bit-identical, including missing values.
- The saved capture now includes the 31-column PARTICIPATING opening table.
  The aggregate and its manifest entry stayed byte-identical in this first
  stage. All 184 non-PARTICIPATING saved payloads matched their HEAD hashes.

## Demo recalibration and second saved-reference capture

Single-record calibration alone left the book exposure unresolved. The
pre-change new-business anchors gave materially different rates by selected
policy. Even at zero new reversionary bonus and zero terminal scale, 3,029
policies exceeded the upper P10 band and the payout-weighted mean was 1.283.
The demo's wide premium-to-sum-assured
range and low or partly accrued asset shares, including on some paid-up
policies, limit how much changing future bonuses can bring individual ratios
into the band.

Ruling: choose the best P10 count in the tested class-level grid with a
payout-weighted median inside the band and aggregate contractual payouts
covered by aggregate claim-point asset shares. The grid tried BE rates from
0.5% to 2.5% and 25%, 50% and 75% of the previous terminal scales separately
for each variant. This targets aggregate funding and improves P10 within
the requested basis changes. A majority-P10 result remains open.
Changing the generated contract or history distribution would be a separate
decision.

| Variant | BE rate | Reserving rate | MC rate | Factor on earlier terminal scales |
|---|---:|---:|---:|---:|
| PAR_ENDOWMENT | 2.00% | 1.15% | 1.90% | 0.50 |
| PAR_ENDOWMENT_PLUS | 2.00% | 1.20% | 1.95% | 0.25 |

With the selected terminal scales, the kernel calibration of nearby
new-business policies PAR0002109 and PAR0008843 placed the BE targets near
2%. Kept the portfolio grid's 2% BE rate and rounded the anchors' reserving
and MC solves to 5 bp. Updated both the demo generator and the checked-in
bonus rates, terminal scales and estate allocation. The first permitted
opening reserve allocation (5%) gives a positive estate margin of
INR 821.080 million, at month 109.

| Policy maturity diagnostic | Before | After |
|---|---:|---:|
| P10 count | 1559 | 1904 |
| Payout-weighted share within P10 | 0.14279 | 0.20569 |
| Payout-weighted mean ratio | 2.4283 | 1.5429 |
| Payout-weighted Q1 | 1.07580 | 0.78389 |
| Payout-weighted Median | 1.54152 | 1.14782 |
| Payout-weighted Q3 | 2.20328 | 1.70991 |

There are 4,310 policies above the band and 3,786 below it after recalibration.
The ratio of total contractual payouts to total maturity asset shares is
97.14% after recalibration. The ratio applies to undiscounted policy maturity
amounts. The weighted distribution remains wide. In-force policies with
10?15 year terms still have weighted means of 1.726?2.328 across duration
bands. Paid-up policies have a weighted mean of 6.601 and 26 of 370 meet
P10. Their contractual diagnostic includes the original sum assured, as
the live workbook calculation does.

| Step-0 total, INR billion | Before | After |
|---|---:|---:|
| Held reserve | 38.837494 | 34.155856 |
| Raw GPV | 38.800503 | 34.108774 |
| Surrender value | 28.911558 | 28.911558 |
| Asset share | 27.768687 | 27.768687 |
| Best-estimate liability | 30.702916 | 23.657543 |
| Market-consistent liability | 30.723560 | 24.509012 |
| Required margin | 1.588665 | 1.413151 |
| Capital held | 2.382997 | 2.119726 |
| Traditional VIF | 2.249730 | 1.823738 |
| PVFP | 0.475554 | 0.254169 |
| Frictional cost | 0.197739 | 0.173826 |
| CRNHR | 0.951793 | 0.884957 |
| VIF before TVOG | -0.673977 | -0.804613 |
| MCEV before TVOG | 1.709020 | 1.315113 |
| Opening estate | 10.209374 | 2.207793 |
| Minimum estate | 4.303696 | 0.821080 |

Regenerated the PARTICIPATING aggregate and seriatim again after the basis
change. The manifest updates only the relevant PARTICIPATING entries.
All 184 non-PARTICIPATING payloads and their manifest entries matched HEAD.
Both new references await orchestrator review. Next: final documentation and
verification, then private reconciliation.

## Final verification

- The focused PARTICIPATING pass initially surfaced coverage catalogue
  expectations for the new maturity formulas and the optional scenario input,
  plus a P11 fixture whose guarantee ceased to bite after recalibration.
  The parity catalogue now assigns each new diagnostic an explicit comparison
  or derivation. The eight-path test uses eight policies, including CORE03,
  whose guarantee bites on the low-return path. It reconciles the nonzero
  discounted result with independent oracle costs and lives-at-maturity factors.
- 198 tests passed in the focused suite and the three failing assertions passed
  on the targeted retry (18 passed). The default and slow project suites are
  running sequentially. Test evidence is in the workspace-local verification log.

| Project check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | Passed, 109 resolved and 92 checked. |
| `uv run ruff check .` | Passed. |
| `uv run ruff format --check .` | Passed, 381 files. |
| `uv run mypy` | Passed, 181 source files. |
| `uv run lint-imports` | Passed, 14 contracts kept. |
| `uv run python scripts/generate_reference.py --check` | Passed. |
| `uv run python scripts/check_clean_install.py` | Passed. Runtime-only TERM wheel smoke valuation. |
| `uv build` | Passed. Both archives inspected for private and scratch paths. |
| `git diff --check` | Passed. |
| `uv run pytest` | Passed, 935 passed and 11 deselected in 41m 31s. |
| `uv run pytest -m slow` | Passed, 9 passed and 937 deselected in 31m 55s. |

The CLI smoke passed for scenario generation, calibration and sensitivities.
All eight demo returns matched hand values at months 1, 2, 61 and 62.
The first demo new-business policy has a calibrated BE rate of 4.4524%.
Its prescribed ?200 bp grid around the portfolio's 2% rate therefore has
no crossing. The CLI reports that outcome and still writes all 36 rows.

Final review was performed inline. Scope, input boundaries, output order,
step-zero values, case isolation and saved-table compatibility were checked.
The two distribution archives contained no private or scratch paths.
A nine-word overlap scan found no verbatim matches in the new product page
text or changelog against the private specifications and sheet extracts.

## Final private reconciliation

`uv run --with openpyxl python _private/reconcile_p3.py` exited successfully.
The 19 valid reconciliation policies were projected on all eight workbook
return paths. The high-inflation expense addition was set to zero to agree
with the live workbook. The script used the existing oracle and AVK parity
checker, with the original tolerances. Relative maxima below use nonzero
oracle values.

| Column group | Comparisons | Max absolute | Max relative |
|---|---:|---:|---:|
| Monthly path returns | 2,976 | 0 | 0 |
| BE supportability | 1,216 | 0 | 0 |
| MC supportability | 152 | 2.33146835e-15 | 2.45226608e-15 |
| Per-path maturity costs | 304 | 0 | 0 |
| Discounted path cost | 152 | 0 | 0 |
| Scenario reductions | 76 | 5.82076609e-11 | 1.60652059e-16 |
| TVOG and discounted TVOG | 38 | 5.82076609e-11 | 3.32530324e-15 |
| Portfolio totals | 22 | 1.86264515e-9 | 4.00182533e-16 |

The absolute differences against policy 1's Excel-cached calibrated rates
were 3.46944695e-17 on BE and zero on reserving and MC. All three met the
1e-9 bound. The workbook-derived inputs and reconciliation outputs are in
the clone's ignored `_private/` directory.

## Handoff

P3 delivers the scenario definitions and library, asset-class conversion,
maturity supportability and P10/P11, both TVOG measures, calibration,
sensitivities, the revised invented basis, and corresponding documentation.
All project checks and the private reconciliation passed. The two revised
PARTICIPATING tables await orchestrator review. Portfolio funding improved
on the central path and P9 passes at the lowest permitted opening estate
allocation. The majority of individual demo ratios remain outside P10.
All changes are left uncommitted on `par/p3-supportability`.
