# PARTICIPATING P3b demo book log

## Baseline and issue pricing

- Started clean at `f5fbeb9` on `par/p3b-demo-book`. The seed 209 policy
  inputs were generated from HEAD into `.tmp` before edits. The P3 saved
  aggregate and opening policy tables provide the before figures.
- Locked dependency sync passed (109 resolved, 92 checked).
- Red: the scalar issue EPV test found benefits of 67.50% of loaded premiums
  on the first sampled random contract. Green: the issue pricing and demo
  validation tests passed (2 passed, 13 deselected).
- The first trial used monthly continuance pricing at 6% net interest, with modal
  commissions, acquisition, maintenance and death claim expenses, and the
  demo BE mortality basis. Start from 3.75% compound bonus and the maturity
  terminal scale. Use the death floors in the benefit price. They govern
  death payments and do not change the contractual maturity sum assured.
- Solve the piecewise linear benefit EPV by identifying which months bind
  on the death floor. Price vector batches of up to 2,048 policies to bound
  memory. Reuse the original RNG draw for uniform +/-3% issue dispersion,
  preserving the other draws. Round sum assured to INR 10,000 and apply
  the variant minimum.
## Retrospective history

- Red: the first-renewal asset share differed from an independent monthly
  roll-forward (INR 138,890.00 versus INR 139,168.26). Green: pricing, history,
  demo validation and invalid-input checks passed (6 passed, 10 deselected).
- Replace the flat 0.2% charge on original sum assured with the expected net
  death cost after releasing exiting lives' asset shares. After cessation,
  use the reduced death cover, frozen vested bonus and paid-up terminal
  scale. Apply the existing scaling draws after accumulation. Net historical
  accumulation is 6% after an allowance for tax and fund costs. Keep the
  declared bonus series, archetype inputs and reduced sum assured rule.
## Bonus calibration and terminal scales

- Restore the full pre-P3 terminal schedules. At 6% pricing interest with a
  3.75% BE bonus, the first 10k trial had 55.40% premium-paying P10 weight,
  a 1.1405 median and a negative INR 13.75 billion minimum estate. The
  continuance price needs more headroom against the central projected cash
  flows, which include discontinuances and fund costs.
- At 5% pricing interest, the premium-paying median was 1.0002 and the
  estate stayed positive through run-off at the same BE rate and scales.
  The 5% rate is an invented net rate, below the 6% historical accumulation
  and the 7.65% prospective central fund return before tax and balance costs.
- The P3 calibrator used three regular annual-pay anchors per variant,
  including a new issue and policies near 6.5 and 11.5 years since issue.
  Among non-smokers with standard ratings and unscaled asset shares,
  selection was by proximity to the target duration, 20-year term, age 35
  and INR 200,000 annual premium. Each row below solved to a ratio of 1.

| Variant | Policy | Duration in months | BE solve | Reserving solve | MC solve |
|---|---|---:|---:|---:|---:|
| PAR_ENDOWMENT | PAR0001044 | 0 | 3.4616% | 2.5415% | 3.2893% |
| PAR_ENDOWMENT | PAR0006208 | 77 | 3.6178% | 2.5157% | 3.4121% |
| PAR_ENDOWMENT | PAR0006499 | 129 | 3.9326% | 2.7519% | 3.7114% |
| PAR_ENDOWMENT_PLUS | PAR0008090 | 0 | 3.1662% | 2.2907% | 2.9399% |
| PAR_ENDOWMENT_PLUS | PAR0005589 | 77 | 3.7738% | 2.6981% | 3.5726% |
| PAR_ENDOWMENT_PLUS | PAR0002777 | 145 | 3.2891% | 2.0366% | 3.0402% |

- Keep the 3.75% issue and BE bonus rate for both variants. The book supports
  it on the central path even though an individual new issue can support a
  different rate. Use the median reserving and MC anchor rates rounded to
  5 bp. The final rates are 2.55% / 3.75% / 3.40% for PAR_ENDOWMENT and
  2.30% / 3.75% / 3.05% for PAR_ENDOWMENT_PLUS in reserving / BE / MC order.
- Reprice the quarterly five-pay archetype PAR0000018 from INR 2.50 million
  to INR 1.29 million. Its original benefits had an issue EPV of 193% of net
  premiums and its projected diagnostic was 2.15. The replacement uses the
  same contract shape and rounds the unsmoothed issue price of INR 1,285,263.
  The first twenty rows continue to illustrate their named mechanisms.
  Red and green covered the five-pay issue EPV. The focused pricing, history,
  demo validation and invalid-input selection finished with 7 passed.

## Seed 209 central valuation

The P10 band is 0.85 to 1.15. Use contractual maturity payouts as weights,
with no survival or discount weighting. Premium-paying includes revived
contracts still within their payment term and excludes reduced paid-up and
fully paid limited-pay contracts. The reduced paid-up diagnostic uses original
sum assured for workbook parity and is a separate cohort.

| Cohort | P10 count before / after | P10 payout share before / after | Weighted mean before / after | Q1 before / after | Median before / after | Q3 before / after |
|---|---:|---:|---:|---:|---:|---:|
| Premium-paying (8,367) | 1,713 / 7,905 | 23.11% / 93.77% | 1.22661 / 1.00822 | 0.74283 / 0.97152 | 1.05941 / 1.00017 | 1.48424 / 1.04155 |
| In-force and revived (9,630) | 1,878 / 9,031 | 20.93% / 93.43% | 1.40317 / 1.00137 | 0.77627 / 0.96434 | 1.13788 / 0.99641 | 1.66991 / 1.03742 |
| Fully paid limited-pay (1,263) | 165 / 1,126 | 8.89% / 89.62% | 2.37652 / 0.92441 | 1.34922 / 0.89950 | 1.94768 / 0.92771 | 2.90158 / 0.95598 |
| Reduced paid-up (370) | 26 / 34 | 7.64% / 10.44% | 6.60137 / 2.24857 | 1.55868 / 1.36870 | 2.57961 / 1.69425 | 5.47829 / 2.68113 |
| All policies (10,000) | 1,904 / 9,065 | 20.57% / 91.63% | 1.54293 / 1.02837 | 0.78389 / 0.96478 | 1.14782 / 0.99749 | 1.70991 / 1.04091 |

Of the 462 premium-paying policies outside the band, 197 are above and 265
below. Total contractual payouts are 100.27% of total maturity asset shares
for this cohort and 100.43% for the whole book. The central P10 regression
failed on the P3 results at 23.11% and passed on the candidate at 93.77%.
The premium-paying variant medians are 0.9931 and 1.0339, with P10 payout
shares of 93.11% and 96.42%, respectively.

In-force and revived policies by term and duration, using P3's bands.
Each cell shows the before and after P10 counts out of the cohort size,
followed by the before and after payout-weighted mean ratios.

| Contract term | Duration under 1 year | Duration 1–4 years | Duration 5–9 years | Duration 10+ years |
|---|---|---|---|---|
| 10–15 years | 47 → 310 / 311, 2.328 → 1.065 | 191 → 1,119 / 1,163, 1.999 → 1.048 | 238 → 1,310 / 1,392, 1.733 → 0.988 | 110 → 618 / 668, 1.726 → 0.981 |
| 16–20 years | 34 → 151 / 152, 1.363 → 1.073 | 138 → 590 / 621, 1.369 → 1.062 | 165 → 751 / 790, 1.408 → 0.992 | 251 → 1,086 / 1,178, 1.376 → 0.982 |
| 21–25 years | 30 → 99 / 106, 1.099 → 1.085 | 101 → 357 / 371, 1.054 → 1.054 | 111 → 417 / 432, 1.267 → 0.988 | 277 → 1,125 / 1,208, 1.268 → 0.989 |
| 26–30 years | 7 → 47 / 51, 0.929 → 1.060 | 21 → 174 / 189, 0.858 → 1.057 | 24 → 204 / 222, 0.854 → 0.969 | 133 → 673 / 776, 1.007 → 0.965 |

| Step-0 total, INR billion | Before | After |
|---|---:|---:|
| Held reserve | 34.155856 | 25.561417 |
| Raw GPV | 34.108774 | 25.538210 |
| Surrender value | 28.911558 | 25.293516 |
| Asset share | 27.768687 | 25.223630 |
| Best-estimate liability | 23.657543 | 20.374167 |
| Market-consistent liability | 24.509012 | 20.499027 |
| Required margin | 1.413151 | 1.055482 |
| Capital held | 2.119726 | 1.583223 |
| Traditional VIF | 1.823738 | 1.480541 |
| PVFP | 0.254169 | 0.346510 |
| Frictional cost | 0.173826 | 0.144062 |
| CRNHR | 0.884957 | 0.706333 |
| VIF before TVOG | -0.804613 | -0.503885 |
| MCEV before TVOG | 1.315113 | 1.079338 |
| Opening estate | 2.207793 | 1.778071 |
| Minimum estate | 0.821080 | 1.778071 |
| Month of minimum | 109 | 0 |
| Minimum as share of opening held reserve | 2.4039% | 6.9561% |

## Saved results and documentation

- Captured the two valuation tables from the complete 10k run via
  `avk.testing.demo` and checked the targets before promoting them.
  The aggregate has 372 rows and 204 columns. The seriatim has 10,000
  rows and 31 columns. Both manifest entries regenerated identically
  because their dimensions and column classes are unchanged.
- Verified all 184 non-PARTICIPATING saved payloads against their HEAD Git
  blob IDs. The entire manifest remains byte-identical.
- Synced the rate, terminal scale and historical-return CSVs with the
  generated basis. Updated the product page, demo notes, saved-reference
  guidance and changelog. The generated schema reference has no diff.
  The example notebooks contain no participating figures.
- Compared the two seed-209 input books. The only changed columns are sum
  assured, paid-up sum assured, vested bonus and opening asset share.
  Retained the 605 and 604 random draws of 0.70 and 1.25 and the two archetype
  scalings. Compared all generated basis files before and after on the same
  machine. Only the three intended CSVs changed.

## Final verification

- First focused run: 202 passed and three assertions still expected P3
  demo rates or the reduced terminal scale. Updated the hand expectations
  to the new exact inputs. The targeted retry passed all 18 tests.
- Oracle comparisons and the 10k regression passed in the focused run.
- Both suites use a `.tmp` base temp. The slow suite began after the
  default suite exited.

| Project check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | Passed, 109 resolved and 92 checked |
| `uv run ruff check .` | Passed |
| `uv run ruff format --check .` | Passed, 386 files |
| `uv run mypy` | Passed, 182 source files |
| `uv run lint-imports` | Passed, 14 contracts kept |
| `uv run pytest` | Passed, 938 passed and 11 deselected in 41m 36s |
| `uv run pytest -m slow` | Passed, 9 passed and 940 deselected in 47m 09s |
| `uv run python scripts/generate_reference.py --check` | Passed |
| `uv run python scripts/check_clean_install.py` | Passed, runtime-only wheel installed and ran the TERM smoke valuation |
| `uv build --out-dir .tmp/p3b-dist` | Passed, wheel and source distribution built |
| `git diff --check` | Passed |

The builder warned that its cache was under the source directory. Inspected
all 219 entries in each archive and found no private or scratch content.
Rechecked all 184 protected saved payloads and the manifest against HEAD
after both suites. Only the two PARTICIPATING saved payloads have changed.
The projection engine, oracle and parity tolerances have no diff.

The work is uncommitted on `par/p3b-demo-book`. The two updated PARTICIPATING
references await orchestrator review.
