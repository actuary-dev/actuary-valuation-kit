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
- [x] `2026-12-04-par-p3-supportability.md`
- [ ] `2026-12-04-par-p4-ifrs17-stress.md`

## State of the parallel work when the plans were written

- P1 (`claude/par-p1-inputs-c917fe`): no commit yet under `src/avk/products/participating`
  and no P1 plan file. Every plan therefore lists its assumptions about P1 names at the top
  and tells the worker to use P1's names where they differ, recording the mapping in its log.
- PO (`par/po-oracle` in `C:\avkwt\par-oracle`): only a self-check test file and the log
  exist; `oracle.py` is not written. The plans fix how the oracle is used (an input adapter
  and a name map in the tests) rather than the oracle's internal names.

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

Stopped at the usage limit. Write the P4 plan (design 5.16: kernel IFRS 17 columns per the workbook's IFRS17 sheet, optional measurement grid keys for net outgo, risk adjustment and CSM accretion at the fund return, grouping by cohort and profitability with a 1% of SA threshold; StressCapital sources on the be liability with the nine stresses, module aggregation and the three nested scopes). Then the final report.
