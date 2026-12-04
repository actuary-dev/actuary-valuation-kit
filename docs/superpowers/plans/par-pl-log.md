# PARTICIPATING PL phase log (detailed plans for P2a, P2b, P3, P4)

Branch `claude/par-pl-plans-9c345d`, cut from `feature/participating` at e6f1d09.
Documentation only; no source changes.

## Status

- [x] Read the preamble, the PL prompt, the design, the UL P5 and P6b plans.
- [x] Read every workbook column map and the non-grid extracts named in the prompt.
- [x] Read the formula language, the compiler scheduler and basis instantiation, the UL
      modules, `products/common`, the run layer and the UL oracle tests.
- [x] `2026-12-04-par-p2a-engine.md` (1ed54e9)
- [x] `2026-12-04-par-p2b-valuation.md` (60efeda)
- [x] `2026-12-04-par-p3-supportability.md` (c6c1cfa)
- [x] `2026-12-04-par-p4-ifrs17-stress.md` (8f8be99)
- [x] Oracle sections of P2a, P2b, P3 rewritten on the PO oracle's API (1abc31b, 20eec86,
      a06ff84); workbook findings of the PO log noted where each plan touches them.

## State of the parallel work when the plans were written

- P1 (`claude/par-p1-inputs-c917fe`): no commit yet under `src/avk/products/participating`
  and no P1 plan file. Every plan therefore lists its assumptions about P1 names at the top
  and tells the worker to use P1's names where they differ, recording the mapping in its log.
- PO (`par/po-oracle` in `C:\avkwt\par-oracle`): at first only a log; on resumption the
  oracle was complete (not merged) and matched the workbook on every monthly column for
  policy 1. The plans now call it by its names: `project(Policy, Basis, RunOptions) ->
  Result`, `scenario_options`, `group_inputs`, `Result.monthly[sheet][column]` and the
  headline blocks `book`, `bonus`, `scenarios`, `risk_capital`, `mcev`, `ifrs17`.

## Decisions taken in the plans (summary; each plan states them in full)

1. One asset-share ladder formula, three bases: reserving = central path, be = selected
   path, mc = risk-free path. Inputs that the workbook takes from best estimate on every
   path are read with `at_basis("be", ...)`; the reserving basis overrides death benefit,
   guarantee and shareholder transfer with `@on` to read be. The central and
   market-consistent blocks of the workbook are collapsed forms of the same arithmetic; the
   kernel uses the best-estimate rung order on all three and parity holds within the
   CLAUDE.md money tolerance.
2. mc reads be for decrements by identical bindings, and for the paid-up stock through one
   `@on("mc")` override of the converting policy's vested bonus.
3. Reserving-only, best-estimate-only and mc-only columns read their inputs with
   `at_basis(...)` so the compiler instantiates them once.
4. Backward recursions are written as `x(t) = f(t, nxt(x))` columns; the floored reserve
   recursion rolls back the floored value (one strongly connected component, `nxt` only).
5. Quantities read at the maturity month only are carried back to step 0 by a backward
   "value at maturity" column (`if_(maturity(t), v(t), nxt(col, 0))`).
6. Non-hedgeable and non-financial capital at t = 1 for CRNHR and the risk adjustment:
   `flat + ratio x driver(1)` from product parameters (workbook: flat amount; demo: ratio);
   the stress-based per-policy figures come from StressCapital in P4 as a separate output.
7. The IFRS 17 run reads kernel-computed fulfilment cashflows, risk adjustment and CSM
   accretion through optional measurement grid keys (P4), because the workbook's timing
   (start-of-month items carried at the best-estimate rate, then discounted risk-free) and
   its cost-of-capital risk adjustment are not the run's generic measures.

## Findings about the design and the workbook (for the orchestrator)

See the report at the end of this log.

## Next step

None for PL. The orchestrator takes the questions below to the maintainer.

## Final report

### The four plans

| Plan | Scope | Commit |
|---|---|---|
| `2026-12-04-par-p2a-engine.md` | time, bonus, decrements, paid-up, guarantee units, surrender values, the asset-share ladder on three bases; oracle adapter and name map | 1ed54e9, 1abc31b |
| `2026-12-04-par-p2b-valuation.md` | cashflows and liabilities, reserve and floors, par fund and estate, surplus, capital, tax with loss carry-forward, MCEV before TVOG; 10k valuation tables | 60efeda, 20eec86 |
| `2026-12-04-par-p3-supportability.md` | eight-path library, supportability, TVOG, calibration, sensitivities | c6c1cfa, a06ff84 |
| `2026-12-04-par-p4-ifrs17-stress.md` | kernel IFRS 17 columns, VFA through optional grid keys, grouping, StressCapital with modules and scopes | 8f8be99 |

### Open questions (recommended default)

1. Saved tables: P2b valuation, P3 extra columns, P4 capital and measurement at 10k need
   approval (default: approve after the explanation in each phase log).
2. CRNHR and RA capital at step 1: flat plus ratio parameters now; two-stage feed from
   StressCapital later (default: later).
3. `estate_absorbs = 0`: the workbook switch has no live effect; P2b decision 6 defines it
   (default: as decided, hand-tested only).
4. TVOG undiscounted at maturity, one deduction from VIF (default: workbook live convention,
   flagged).
5. High-inflation path: keep the design's expense inflation variable; reconciliation sets it
   to 0 because the workbook's live expense formulas ignore it (default: wire it).
6. Coverage-unit basis 1 reads the maturity benefit only (default: implement the workbook,
   warn).
7. Annual analysis output (design 5.17): no annual aggregation exists in the run layer
   (default: defer; monthly aggregate carries every figure).
8. CRNHR charged at the IFRS 17 cost-of-capital rate; interest stress leaves the valuation
   rate unchanged (default: keep both, document).

### Where the design is wrong or incomplete

1. 5.17: "existing calendar or policy-year output keys" do not exist in the run layer.
2. 5.13: the estate switch is not wired in the workbook; the design must define switch 0
   (P2b decision 6 does).
3. 5.4: the high-inflation path's expense addition is not live in the workbook.
4. 5.16: coverage-unit basis 1 is described as including terminal bonus; the workbook uses
   the maturity benefit only. The RA and CRNHR use one imported capital snapshot run off on
   a driver, not per-policy stress capital; the design should say which.
5. 5.14: TVOG is an undiscounted mean of maturity guarantee cost less central, not a
   discounted market-consistent value.
6. Check P19 in section 6 is a timing split, not a bonus-cost reconciliation.
7. Expenses: mc cashflows ignore the expense stresses while the mc ladder reads be expenses
   with stresses (recorded in P2b; parity follows the workbook).

### Workbook findings from the PO log, and where the plans note them

| Finding | Live reference | Noted in |
|---|---|---|
| Stored TVOG scales with SA; stored VIF deducts TVOG twice | `mcev["tvog"]`, `mcev["vif"]` (one deduction) | P2b decision 8 and Task 7; P3 decision 8, oracle section, question 3 |
| Stored CRNHR differs from live | live formula, ratio-form parity | P2b decision 7 and Task 7 |
| Stored IFRS 17 RA differs from live (group differences downstream) | live formula | P4 oracle section, question 3 |
| High-inflation path leaves live expense inflation unchanged | return-only path for reconciliation | P2a question 1; P3 decision 1, oracle section, question 2 |
| Estate switch has no live dependency | switch 1 for parity | P2b decision 6 and Task 7 |
