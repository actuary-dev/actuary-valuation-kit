# PARTICIPATING P5 plan log

Planning session for design amendment 9 (dynamic bonus rule and dynamic lapses), branch
`claude/par-p5-plan-7450c2`, cut at 2a7e29e. No code changed, no test suite run (another
worker held the machine's memory). Plan:
[`2026-12-05-par-p5-dynamic-actions.md`](2026-12-05-par-p5-dynamic-actions.md).

## What I read

- `CLAUDE.md`; the design (sections 2, 5, 9, 11 and amendment 9); the tracker; the P3 and
  P4 plans (format and the names they create); the head of the P2a and P2b logs (column
  naming, pass count, compile time); the UL P6b plan (precedent for data switches with
  neutral values).
- Engine: `bonus.py`, `decrements.py`, `asset_share.py`, `surrender.py`, `guarantee.py`,
  `formulas.py`, `factory.py`, `features.py`, `bindings.py`, `output_columns.py`, and the
  cross-basis reads of `paid_up.py`, `cashflows.py`, `reserves.py`, `par_fund.py`,
  `capital.py`, `mcev.py`.
- Compiler: `build_ir`, `restrict` (no automatic pruning of unread columns), how `@on` and
  `at_basis` resolve; `run_factory` (factories are not configuration-aware; the
  `definition(extensions)` seam is never fed by the run layer).
- Oracle: `Policy`, `Basis`, `RunOptions`, `_bonuses`, `_decrements`, `_unit_values`,
  the head of `_asset_shares`, `_core` (staged, one stage per sheet, all bases at once).
- Demo basis: `par_bonus_rates.csv` (per-variant rows), `par_fund_mix.csv` (expected net
  return 0.0765), `par_fund_curves.csv` (flat 0.0765, so the deterministic `be` path equals
  the rule's reference return).

## Findings that shaped the plan

1. **Cross-basis coupling.** The reserving (central-path) asset share reads `be`
   decrements and `be` bonus amounts; the GSV reads the `be` vested bonus on every basis;
   the `mc` asset share reads `be` decrements; `mc` paid-up entries read the `be` vested
   bonus. With dynamic `be` values these reads would make the reserve and the `mc` results
   move with the selected scenario. Hence decision 3: every such read goes to a static
   source that equals today's value bit for bit when off.
2. **A graph cycle, independent of switch values.** `unit_pv` is a backward recursion over
   future exits that the asset share reads forward (bonus cost and transfer). If lapses
   depend on the declared rate and the rate on the asset share, the dependency graph has
   a forward-backward cycle. A data switch cannot remove a graph edge, so `unit_pv` on
   `be` must always read static decrements (decision 4). Likewise the `reserving` and `mc`
   gating must be `@on` overrides with constant bodies, not `by_basis` flags inside `if_`,
   so those bases have no rule edges.
3. **Static decrements already exist.** `mc` decrements use the same formulas, bindings and
   stresses as `be` (design 5.7 "mc reads be"). With the multiplier gated off `mc`, they
   are the static best-estimate decrements, so no 20-column shadow chain is needed. Only
   the bonus needs a 9-column static shadow on `be`, because `mc` has its own rate. Risk:
   if P4 decouples `mc` stresses from `be`, fall back to an explicit chain.
4. **Measure for the rule.** `AS / (SA + RB)` drifts with duration (premium-paying
   policies build the asset share over the term while the guarantee is a maturity amount),
   so a fixed target misfires. `AS` against the reserving-basis asset share (the static
   central plan) is neutralised by every P4 stress, because that ladder carries the same
   stresses. A trailing-return rule ignores the accumulated buffer. Chosen: `AS - Y`, the
   path's asset share less the same monthly cash movements accumulated at the central
   reference return, divided by the guaranteed benefit before the declaration. One forward
   column, duration-robust, no guard (the divisor is at least SA), responds to the equity
   stress and to scenario paths, not to demographic or expense stresses.
5. **Exactness on the central path.** `AS` and `Y` differ only by rounding on the central
   path. Quantising the change to the declared-rate step `q` makes it exactly zero there,
   so every column is bit-identical with the rule on. This anchors calibration (decision 9)
   and the TVOG central term.
6. **`mc` is inert either way.** With the basis's own reference return the measure is zero
   on the deterministic risk-free path; with the central reference it would cut `mc`
   bonuses systematically, double counting the lower calibrated `mc` rate. I gated both
   features to `be` and made this question 1, as it narrows the brief's "be and mc".
7. **Lapse driver.** Only `par_fund_return` and `expense_inflation_add` differ by path;
   `roi`, `vroi`, `reference_forward` are identical on every path. The bonus cut differs
   by path through the rule, needs no new variable and links behaviour to the action. A
   market-yield driver needs a new per-path variable (question 3). Surrender value against
   asset share is not observable by policyholders.
8. **Terminal-bonus rule deferred.** The cost of guarantee and TVOG exclude terminal bonus;
   the rule would change the central path and make P3's payout-ratio check circular.
9. **Outputs.** The output schema is static per factory; any new entry changes the saved
   table. No output change in P5 (question 4).
10. **Oracle algorithm.** The oracle is staged by sheet across all months. Rather than
    rewriting it month by month, the dynamic mode re-projects with per-step rate and
    multiplier schedules, anniversary by anniversary. Causality (a declaration reads only
    the month before; the multiplier reads the previous month's held rate) makes one pass
    exact. It is a different algorithm from the kernel's recurrence, so parity is
    meaningful. A self-check with sensitivity 0 and slopes 0 proves the loop reproduces
    the static pipeline exactly.

## Choices and reasons (summary)

| Choice | Reason |
|---|---|
| Switches in `par_bonus_rates` (rule and lapse switch), lapse slopes in `product_parameters` | per-variant bonus management like `bonus_mode`; behaviour parameters are experience assumptions that stresses and sensitivities move; per-row validation that lapses need the rule |
| Required fields, `if_`-gated, neutral arm is today's expression | no hidden defaults; bit identity by construction (UL P6b precedent) |
| `be` only | `mc` inert or biased (finding 6); reserving excluded by the brief |
| `unit_pv` on static decrements | removes the graph cycle; management prices a declaration on expected decrements |
| Experience measure `(AS - Y) / (SA + RB_open)` with target, max change, floor, cap, step | finding 4 and 5 |
| Bonus-cut lapse driver | finding 7 |
| No terminal-bonus rule | finding 8 |
| Calibration with switches off | the base rate is the plan; reserving and `mc` calibrations run on non-central `be` paths |
| Fingerprint of every column before any change | permanent proof of the off state beyond saved tables, across stresses and paths |

## Open points for the orchestrator

- Question 1 narrows "be and mc" to `be`; confirm or choose the central-reference variant
  on `mc` (cost: a static decrement chain and a biased `mc`).
- The private reconciliation basis (`C:\avkwt\_ref\par\recon\`) needs the new required
  fields with both switches 0 before PR re-runs.
- P3 and P4 may rename the assumed names; the builder records the mapping.
- Scheduler risk: the `be` decrements and asset share merge into one forward pass through
  `prev` links. Not verified here (no compile run); Task 3 and 4 surface it early.
- The demo values (sensitivity 0.5, cut 1%, rise 0.5%, cap 6%, step 0.1%, lapse slopes 20
  and 5, multiplier 0.8 to 2.0) are invented and untested; Task 7 may tune them so the
  TVOG direction test is meaningful, recording any change.
