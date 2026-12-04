# PAR P3: scenario library, supportability, TVOG, calibration, sensitivities — implementation plan

> **For agentic workers:** implement this plan task by task, test first, inline (no
> sub-agents). Steps use checkbox (`- [ ]`) syntax. Codex: leave changes uncommitted.

**Goal:** Design 5.4 (the eight-path scenario library and the asset-class conversion), 5.15
(bonus supportability per path, mean and worst case, checks P10 and P11), the TVOG of
design 5.14, the bonus-rate calibration run (G8) and the payout-ratio sensitivity grid, and
bonus mode 1.

**Prerequisites:** P2b merged. Cut `par/p3-supportability`. Read `par-p2a-log.md` and
`par-p2b-log.md` (names as built). Assumptions about P1 are those of the P2a and P2b plans.

**Spec:** design 5.4, 5.13, 5.14, 5.15, 6; private extracts `BonusDeclaration.txt`,
`Sensitivities.txt`, `Scenarios.txt` and the MCEV below-grid block (read; never copy).

## Decisions

1. **Path definitions are data.** A scenario-definition table (new public format
   `par_scenario_paths`, one row per path: id, name, kind, size parameters) drives the
   generator. Kinds and their monthly fund return, with `G = sum(w x r)`, equity weight
   `w_e`, expense `e`, all annual unless stated:
   - `central`: `(1 + G - e)^(1/12) - 1`.
   - `equity_shift` (size `s`, signed): `(1 + G + w_e x s - e)^(1/12) - 1`.
   - `crash` (fall `f`, recovery years `n`): step 1 is the monthly return `-f x w_e` (not
     annualised); steps 2 to `12 n + 1` are `(1 + G - e + f x w_e / n)^(1/12) - 1`; then
     central.
   - `flat` (rate `c`): `(1 + c)^(1/12) - 1`.
   - `fixed_income_shift` (size `s`, signed): `(1 + G + (1 - w_e) x s - e)^(1/12) - 1`.
   - `inflation` (return addition `a`, expense inflation addition `x`): `(1 + G + a -
     e)^(1/12) - 1`, and `expense_inflation_add = x` at every step.
   Step 0 is nil. `expense_inflation_add` is 0 on every other path. The public demo uses
   invented sizes (for example equity ±3%, crash 25% over 4 years, flat 4.5%, rates ±1%,
   inflation +0.5% return and +2% expenses); the private reconciliation file uses the
   workbook's.
2. **Library output.** `avk scenarios` gains a PARTICIPATING generator writing the supplied
   Parquet scenario format with variables `par_fund_return`, `expense_inflation_add`, and
   the variables every run needs (`roi`, `vroi`, `reference_forward` from the deterministic
   generator, identical on every path), equal weights, measure `deterministic`.
3. **Conversion from asset-class paths** (`avk.esg` or a PAR helper, pure numpy): for each
   path and month, annualise each monthly asset return `(1 + r_m)^12 - 1`, weight by
   `par_fund_mix`, subtract the expense, return to monthly. Tested on a constant path
   (reproduces `central`) and against a hand case.
4. **Values at maturity** are kernel columns (bases: be and mc; compiled per basis):
   `at_maturity(col)(t) = if_(maturity(t), col(t), nxt(at_maturity_col, 0))`, read at step 0.
   Columns: `as_claim_at_maturity`, `payout_at_maturity` (`SA + rb_vested + terminal_bonus`
   in the maturity month), `guarantee_at_maturity` (`SA + rb_vested`).
5. **Supportability columns** (step 0, per basis be and mc; workbook BonusDeclaration
   section 1 and 2):
   - `payout_ratio = if_(as_claim_at_maturity <= 0, 0, payout_at_maturity /
     max(as_claim_at_maturity, 1e-300))`.
   - `cost_of_guarantee = max(0, guarantee_at_maturity - as_claim_at_maturity)`.
   - `cost_of_smoothing = payout_at_maturity - as_claim_at_maturity - cost_of_guarantee`.
   - `cost_of_guarantee_pct = if_(as_claim_at_maturity <= 0, 0, cost_of_guarantee /
     max(as_claim_at_maturity, 1e-300))`.
   - `supportable_rate_closed_form` (diagnostic, not in the workbook): holding the asset
     share and the terminal rate at maturity, `((target x AS - SA) / (1 + tb) + SA) /
     (SA + RB0)` to the power `1 / n`, minus 1, `n` the declarations to maturity; nil when
     the base is not positive or `n = 0`. Hand test only.
   These are undiscounted maturity amounts per maturing policy (workbook convention).
6. **P10 and P11 are reported.** P10: `|payout_ratio - payout_target| <= 0.15` per policy,
   counted, never failed. P11: cost of guarantee nil on the central path and positive on at
   least one adverse path for the book's guarantee-biting policy.
7. **Scenario summary** (run level, pure function in `avk.runs.par_supportability`, like
   `ul_tvog` in `scenario_statistics.py`): from a multi-path Valuation run's seriatim step-0
   output, per policy and in total: cost of guarantee and cost of smoothing per path, mean
   (fixed-order weighted sum, `summarize`) and worst case (maximum). Writes
   `PARTICIPATING_supportability.csv`.
8. **TVOG** (workbook convention, stored value reproduced by the PO oracle): per policy,
   the weighted mean over paths of `cost_of_guarantee` (be, undiscounted, at maturity) less
   its value on the path marked central. Reported with `vif_after_tvog = vif_before_tvog
   (central path) - tvog` and `mcev_after_tvog`. The undiscounted measure is flagged in the
   product page as the workbook's simplification.
9. **Bonus mode 1** is P2a's `rb_rate_be_derived`; the calibration run writes it.
10. **Calibration run** (`avk.runs.par_calibration`, CLI `avk par calibrate`, API
    `par_calibrate`): for a named policy (default: the first new-business record) and each
    basis, solve `payout_ratio(r) = payout_target` by Brent's method on `[0, 0.2]` to
    absolute tolerance 1e-13 on `r`, projecting a one-policy book through the normal kernel
    with the be bonus rate set to `r` (bonus mode 0, declared rate `r`) and the fund return
    path flat at: be, the expected net fund return; reserving, the valuation rate; mc, the
    risk-free spot at the policy term. Each evaluation is a full kernel projection of one
    policy (no per-policy Python loop over a book). Output: the three rates and the ratio
    at each, and optionally an updated `par_bonus_rates` file. Must reproduce the
    workbook's three rates on its basis (private, PR) within 1e-9.
11. **Sensitivity grid** (`avk par sensitivities`): the reserve, the be liability and the
    payout ratio at step 0 for bonus-rate steps of 25 bp from -200 to +200, plus the
    one-way sensitivities of the workbook (terminal scale x0.5 and x1.5, investment return
    ±200 bp, equity weight 0 and 0.4, valuation rate ±100 bp, mortality ±10%,
    discontinuance ±25%, maintenance expense ±10%, discontinuance reserving margin -30% to
    +30% by 15%), each by the existing `Sensitivities` run with cases where a case shock
    exists, and by modified product parameters otherwise. Reports the first step at which
    the payout ratio reaches the target and the count of points where the reserve is below
    the be liability.

## Tasks

### Task 1: Scenario definitions and the library
**Files:** `src/avk/inputs` (format `par_scenario_paths`), `src/avk/esg` (PAR generator),
`src/avk/cli.py`, demo basis file; tests `tests/participating/test_scenario_library.py`.
- [ ] Each kind against a hand monthly value at steps 1, 2, 61 and 62; central path equals
  P1's `par_central_return`; Parquet round-trip; validation messages for unknown kinds and
  missing sizes. Implement; log.

### Task 2: Asset-class conversion
- [ ] Tests (decision 3); implement; log.

### Task 3: Values at maturity and supportability columns
**Files:** `src/avk/products/participating/supportability.py`, `output_columns.py`
(seriatim step 0: payout ratio, cost of guarantee, cost of smoothing); tests
`tests/participating/test_supportability.py`.
- [ ] Hand case through maturity; a guarantee-biting case (low return); payout ratio equals
  the be payout over the claim-point asset share in the maturity month; oracle parity on the
  parity book; P10 counted. Implement; log.

### Task 4: Scenario summary and TVOG
**Files:** `src/avk/runs/par_supportability.py`, `src/avk/api.py`; tests
`tests/participating/test_tvog.py`.
- [ ] Eight-path demo library: per-path costs equal eight single-path runs; mean and worst
  case; P11; TVOG equals mean cost of guarantee minus central; batch invariance. Oracle
  parity for every path. Implement; log.

### Task 5: Calibration run
**Files:** `src/avk/runs/par_calibration.py`, `src/avk/cli.py`, `src/avk/api.py`; tests
`tests/participating/test_calibration.py`.
- [ ] On the demo new-business policy the solved be rate gives a payout ratio equal to the
  target within 1e-10; the reserving and mc rates likewise on their paths; monotonicity of
  the ratio in `r` over the bracket; an exact error when the bracket does not change sign.
  Implement; log.

### Task 6: Sensitivity grid
- [ ] Tests: grid rows; the base row equals the Valuation run; the crossing step; the
  prudence count. Implement; log.

### Task 7: Documentation, checks
- [ ] `docs/products/participating.md` (scenario library, supportability, TVOG and its
  convention, calibration, sensitivities); `CHANGELOG.md`; every CLAUDE.md check;
  saved-table effect: PARTICIPATING valuation tables gain the three seriatim columns —
  regenerate, prove every earlier column bit-identical, stop for approval.

## Done when
All tests and checks pass; oracle parity for the supportability columns and TVOG; the
calibration run solves on the demo; regenerated saved tables await approval.

## Questions for the maintainer (default)
1. TVOG undiscounted at maturity (workbook) or discounted at risk-free? Default: workbook,
   flagged.
2. High-inflation path: wire the expense inflation addition (design) though the workbook's
   path changes only the return? Default: wire it; PR compares both.
3. Public demo path sizes: invented (decision 1). Default: as listed.
