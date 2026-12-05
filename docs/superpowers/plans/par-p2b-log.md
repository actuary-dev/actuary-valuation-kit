# PARTICIPATING P2b valuation log

## Baseline

- Assigned clone on `par/p2b-valuation` at `349e39c`, with a clean worktree.
- Starting from the merged P2a engine. The tracker and design amendments govern
  the estate switch, live valuation figures, CRNHR and the deferred annual view.
- P1 uses `Instalment_Premium`, `reserving_margin_expense`,
  `reserving_margin_inflation`, `opening_estate_per_policy`,
  `opening_estate_pct_reserve`, `ifrs17_coc_rate`, `investment_expense`,
  `B_estate_absorbs`, `R_solvency_factor_reserve` and
  `R_solvency_factor_sum_at_risk`. Task 5 will add the two NH capital parameters.
## Task 1 — cashflows and liabilities

- Red: four tests found missing cashflow columns. Green: **4 passed** with JIT off.
- The three bases share the P2a commission table and discount curves. The cashflow
  commission owns the name `commission`, so the existing table attribute is
  `commission_schedule`. Market-consistent expenses ignore the level stress.
- The valuation service proxy uses the best-estimate opening lives. P4 owns the full
  coverage-unit switch. The existing preparation tests cover paid-premium history
  and the P2a discount-factor test covers the spot round trip.
- Pytest parses its option environment through shell-style escaping on Windows.
  The working base temp is the absolute Windows path `C:/avkwt/par-p2b/.tmp/pytest`.
- Next: GPV floors, reserve roll-forward and sum at risk.

## Task 2 — reserve and floors

- Red: four tests found missing reserve outputs. Green: **4 passed** with JIT off.
- The backward pass takes the next held reserve, including its floors. The independent
  unfloored series comes from Task 1. A lower valuation rate increases all seven
  opening raw GPVs in the clock book and does not increase surrender-floor months.
- The high-guarantee case runs entirely on raw GPV before maturity. The paid-up
  floor case uses a zero comparator rate and a 20% valuation rate to isolate code 3.
- P5 on the 27-policy parity book: **162 policy-months** with reserve below
  best-estimate liability by more than 0.005.
- Next: fund and estate roll-forward and analysis of surplus.

## Task 3 — par fund, estate and surplus

- Red: missing fund and estate outputs. Green: **4 passed** with JIT off.
- P7 and the 90:10 distribution reconcile on the parity book. P8 largest policy
  ratio **0.0026342196**, aggregate **0.00099349933**. P9 minimum aggregate estate
  **2,419,998** on the 20-policy public demo.
- A maturity guarantee charged to the shareholder increases the estate and fund
  assets by the contribution accumulated with that month's fund return. The
  shareholder contribution is measured before fund earnings. Task 4 checks
  the equal reduction in shareholder profit.
- The bonus sensitivity increases both the reserving and BE declaration rates.
- Next: solvency margin, shareholder profit and the tax loss account.

## Task 4 — capital, profit and tax

- Red: three tests found missing capital and profit outputs. Green: **3 passed**
  with JIT off.
- Capital is held at step 0. P29 closes the tax loss account each month and the
  three-month case uses the loss over two profitable months. Tax and contingency
  appropriation are zero in the loss month.
- The shareholder guarantee contribution reduces pre-tax profit by the same cash
  amount. The traditional VIF agrees with the independent discount sum.
- Next: market-consistent value and the residual non-hedgeable capital inputs.

## Task 5 — market-consistent value

- Red: six missing MCEV or validation behaviours. Green: **6 passed** with JIT off.
- P27, P28 and the frictional-cost check pass. The flat and proportional capital
  inputs are required and nonnegative. The public demo uses flat zero and a 5%
  ratio. The projection uses P1's `ifrs17_coc_rate` and `investment_expense`.
- The market-consistent guarantee contribution is measured on the MC claim point.
  The case with the shareholder bearing the guarantee reduces the MC transfer.
- Next: aggregate and seriatim valuation output and generated reference.

## Task 6 — valuation outputs and reference

- Red: the skeleton lacked the valuation layers and opening outputs. Green:
  **16 passed** with JIT off across the output and registered-product tests.
  Reference regeneration and `--check` passed.
- Used the UL namespacing convention for the three monthly layers and held-amount
  ratios. The existing ratio writer emits an undefined value after the denominator
  runs off. Retained the policy flags in both outputs and moved the seriatim flags
  to step 0 with the other opening values.
- Extended the output schema and writer to cast designated slices as integers and
  leave VNB blank when opening policy month is nonzero.
- U3 is covered by the existing fund weight validation. Added a U5 test on the
  invented book using accumulated gross premiums from issue as an upper bound
  on the demo's unscaled, expense-adjusted share. This uses the demo's own historic
  return and allows issue-date asset shares of zero.
- Next: oracle parity for the valuation columns and step-0 book results.

## Task 7 — live oracle parity

- Red: the valuation comparison was absent. Green: **9 passed** with JIT off
  across the P2a/P2b oracle and adapter tests. The revised valuation comparisons
  also pass after adding all three layers' declaration cost outputs.
- The shared P2a harness now checks 203 valuation kernel columns and two additional
  step-0 book samples per run. Every mapped policy-month agrees under the existing
  tolerance policy, through one month beyond maturity.
- The workbook's serviced-lives cell is empty at valuation; the test projects zero
  for that step. For the optional reserve-related opening estate, the test adds its
  accumulated value to the oracle's flat opening estate and to fund assets. Private
  workbook inputs use the workbook's flat convention.
- Ruling: take CRNHR out of the VIF comparison by adding back each model's charge.
  VIF already deducts CRNHR. Use the live oracle VIF plus its single TVOG deduction
  for the three direct checks at the oracle's full non-hedgeable capital.
- Follow-up checks confirmed that the explicit, nonnegative regime reserve floor
  applies, including when it is supplied above zero. The shipped regime uses zero.
  H1 now tests the reserve component's columns by owner. Fund earnings on reserves
  depend on the selected return and belong to the fund component.

| Synthetic run | Policies | Max absolute | Max relative on nonzero references | Max absolute fund residual difference | Nil risk normalisers |
|---|---:|---:|---:|---:|---:|
| Central | 27 | 1.6298145e-8 | 251 | 8.7457011e-9 | 0 |
| Equity down | 27 | 1.6298145e-8 | 11.8 | 7.9890015e-9 | 0 |
| Equity stress | 27 | 2.5145710e-8 | 319 | 8.1199687e-9 | 0 |

The relative maxima occur on fund identity residuals close to zero. These comparisons
use the money floor already defined in `avk.testing.parity`.

## Task 8 — invariance and performance

- JIT guard: **11 passed** across the reserve and MCEV tests with
  `NUMBA_DISABLE_JIT=1`.
- Compiled PARTICIPATING suite **187 passed** in 113.19 s. The aggregate,
  seriatim and per-policy-month CSVs are byte-identical at batch sizes 1, 7 and
  40 with one and four threads.
- Cold build of the 560-column definition took **24.154 s**. The first valuation
  of **1,000 policies** at four threads took **24.360 s** end to end, including
  the first Numba execution. The runner reported **23.521 s** under projection.
- Next: capture the new 10,000-policy valuation reference and verify legacy hashes.

## Task 9 — 10,000-policy saved results

- The original 5% reserve-related opening allocation produced a minimum aggregate
  estate of **−46.920 billion INR**. The new P9 assertion in the 10k regression
  reproduced the failure. Accumulating the opening allocation at the after-tax fund
  return implies a minimum opening reserve fraction of **22.4005%** on the seeded
  book. The invented basis now uses **25%**, with the existing flat allocation.
  Revalued the same generated 10,000 policies and captured the corrected aggregate.
- The 10k valuation regression passed. The manifest adds one entry. All **184**
  other tracked saved-result files match their HEAD blob bytes, and every previous
  manifest entry agrees.
- `10000/PARTICIPATING/valuation/PARTICIPATING_Base_aggregate_output.parquet`
  has **372 monthly rows and 204 columns**. It holds the three valuation layers,
  decrements, cashflows, rolled reserves, fund and estate, solvency, profit and MCEV.
  The demo capture convention saves reporting tables. The run's seriatim CSV has
  **10,000 rows and 28 columns** and supplied the opening checks below.

| Step-0 total, INR billion | Value |
|---|---:|
| Held reserve | 38.837494 |
| Raw GPV | 38.800503 |
| Surrender value | 28.911558 |
| Asset share | 27.768687 |
| Best-estimate liability | 30.702916 |
| Market-consistent liability | 30.723560 |
| Required margin | 1.588665 |
| Capital held | 2.382997 |
| Estate | 10.209374 |
| Traditional VIF | 2.249730 |
| PVFP | 0.475554 |
| Frictional cost | 0.197739 |
| CRNHR | 0.951793 |
| VIF before TVOG | −0.673977 |
| MCEV before TVOG | 1.709020 |

- Opening binding codes are **9,327 GPV**, **640 surrender value** and **33 paid-up
  value**. The binding floors increase held reserves above the raw GPV total.
  Aggregate future benefit and expense outgo exceeds future premiums on both
  liability bases. Negative individual BELs occur where projected premium income
  exceeds projected benefits and expenses in present value.
- Capital and required margin are positive on the positive reserve and floored
  sum at risk. Shareholder transfers and capital release contribute to positive
  traditional VIF. CRNHR and friction exceed PVFP, giving negative VIF before TVOG.
  Adjusted net worth makes MCEV before TVOG positive. The opening estate is the
  positive allocation from the invented basis. Its minimum is **4.303696 billion INR**
  at step **229**.
- P5 counted **242,185 policy-months** where reserve was below BEL by more than
  0.005. P8 largest policy ratio **0.0083470428**, aggregate **0.0013858584**.
- The new reference awaits maintainer approval. Next are the product documentation,
  project checks and private reconciliation.

## Task 10 — documentation and project checks

The product page and changelog now describe the valuation, public output and
live-formula convention. Annual analysis is deferred, as agreed in the tracker.

| Project check | Result |
|---|---|
| `uv sync --locked --extra ui --extra sql --dev` | Passed, 109 packages resolved. |
| `uv run ruff check .` | Passed. |
| `uv run ruff format --check .` | Passed, 367 files. |
| `uv run mypy` | Passed, 175 source files. |
| `uv run lint-imports` | Passed, 14 contracts kept. |
| `uv run python scripts/generate_reference.py --check` | Passed. Reference pages current. |
| `uv run python scripts/check_clean_install.py` | Passed. A runtime-only wheel checked and valued the TERM demo. |
| `uv build` | Passed. Inspected both archives and found no cache, temp or private paths. |
| `git diff --check` | Passed. |
| `uv run pytest` | 918 passed, 3 headless-notebook failures, 11 deselected in 32m 57s. |
| `uv run pytest -q tests/regression/test_tutorials.py -k notebook_headless` | All three notebook cases passed in 57.27 s after the fixture fix. |
| `uv run pytest -m slow` | 9 passed, 923 deselected in 23m 26s. |

The three nested pytest processes rejected the inherited `--basetemp` because
their working directory was inside the parent pytest's base temp. The notebook
tests now supply a child base temp and cache inside their own fixture and clear
the inherited pytest options. The notebooks, invocation mode and assertions are
unchanged. All 921 default-selected tests passed across the full run and
targeted retry. The full default suite ran once.

## Final private reconciliation

- `uv run python _private/reconcile_p2b.py` passed on **19 valid policies**.
  The script uses the read-only input book and a private parameter overlay for
  the two new explicit capital inputs. The comparison retains the original
  workbook basis, including zero scenario inflation addition.
- **203 valuation kernel columns and two opening book samples** agree through
  one month after maturity. The relative maxima use nonzero oracle references.
  Values at and near zero also pass the absolute and scale checks. No policy
  had a nil oracle non-hedgeable normaliser.

| Column group | Comparisons | Max absolute | Max relative | Column with max absolute |
|---|---:|---:|---:|---|
| Cashflows | 91 | 9.3132257e-9 | 3.9054895e-14 | `asset_share_if@mc` |
| Reserve | 19 | 1.0244548e-8 | 2 | `res_raw_pp` |
| Fund and surplus | 27 | 7.9162419e-9 | 103 | `res_open_held` |
| Capital and profit | 23 | 5.5297278e-10 | 1 | `capital_proxy_gap` |
| MCEV | 41 | 3.2596290e-9 | 5.3529988e-10 | `vnb_before_tvog` |
| Opening presentation | 4 | 0 | 0 | — |

## Handoff

P2b delivers cashflows and liabilities on three bases, floored GPV, fund and
estate, solvency and profit, MCEV before TVOG, valuation outputs, and the
10,000-policy saved aggregate awaiting approval. Every selected default test
passed across the full run and the focused notebook retry. The slow suite,
private reconciliation and static checks passed.

P3 owns bonus supportability and TVOG. P4 owns IFRS 17, the coverage-unit
switch and stress capital, including the alternative per-policy capital source
for CRNHR. Annual analysis remains deferred to the final phase. All changes
are uncommitted on `par/p2b-valuation`.
