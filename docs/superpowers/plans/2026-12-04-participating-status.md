# Participating implementation: status tracker

The single source of truth for the PARTICIPATING build. Update it after every phase
event (start, checkpoint, review, merge, stop). Design:
[participating design](../specs/2026-12-04-participating-product-design.md). Prompts:
[phase prompts](2026-12-04-participating-phase-prompts.md).

## How to resume (read first after any interruption)

1. `git fetch && git checkout feature/participating && git pull` in the main checkout
   (`C:\Users\tusha\OneDrive\Documents\Actuary_Valuation_Kit`).
2. Read the phase table below. For a phase marked *running* or *stopped*, open its
   worktree or clone, read `docs/superpowers/plans/par-<phase>-log.md` and `git status`
   / `git log` there, then restart the worker with its prompt plus: "Resume: read your log
   and the last commit on your branch, then continue."
3. Never merge a phase branch without the review checklist in the prompts file.

Reference material (outside the repository): `C:\avkwt\_ref\par\` (specifications,
workbook, `dump\` extracts). Tools: `C:\avkwt\_ref\xlsx_dumpf.py`,
`C:\avkwt\_ref\xlsx_colmap.py`. Codex: `C:\avkwt\run_codex.sh <clone> <prompt> <label>
[effort]`; clones by `C:\avkwt\setup_clone_par.sh <phase> <branch>` (cut from
`feature/participating`, `_private/` excluded). Prompts as sent: `C:\avkwt\prompts\par-*.md`.
Logs: `C:\avkwt\logs\par-*`.

Environment facts carried over from the UL build:

- Under OneDrive, `uv sync` needs `UV_LINK_MODE=copy`.
- Codex runs sandboxed (`workspace-write`) and cannot write `.git`; the orchestrator
  commits in the clone after review, then fetches the branch into the main checkout.
- Claude sessions get app-managed worktrees and commit themselves.
- The app starts nested Claude sessions only on a turn the maintainer began (or a
  side-session event turn that directly follows one). Turns begun by a Codex completion
  can only propose a card. Later phases therefore run in Codex.
- Memory: 1.2 GB of 23.6 GB was free when the build started (browser processes hold about
  5 GB). One heavy test run at a time across all workers.

## Phase table

| Phase | Status | Branch | Worktree | Worker | Last checkpoint | Notes |
|---|---|---|---|---|---|---|
| P0 design and tracking | merged | feature/participating | main checkout | orchestrator | this commit | cut from main 3c94882 |
| P1 inputs and contracts | merged | claude/par-p1-inputs-c917fe | app worktree | Claude session `local_93c70e5c-3512-4af9-a61e-e10e9f66554b` (par-p1-inputs), Opus 5.5 medium | cb24f72 (merge 5271488) | fixes 8cf3482, 58ed2c9, b344408 |
| PO workbook oracle | merged | par/po-oracle | `C:\avkwt\par-oracle` (full clone) | Codex gpt-6.2-sol high | ca50279 (merge ea4d905) | private runner `_private/reconcile.py` in the clone |
| PL engine plans | merged | claude/par-pl-plans-9c345d | app worktree | Claude session `local_dc5aabbf-da64-4202-9c6c-0c2dc59449c8` (par-pl-plans), Opus 5.5 medium | 7f6ae9c (merge 674cc70) | four plans; design amendments 191a60a |
| P2a engine core | merged | par/p2a-engine | `C:\avkwt\par-p2a` (full clone, cut at b344408) | Codex gpt-6.2-sol high, prompt `C:\avkwt\prompts\par-p2a.md` | fece648, be42b44 (merges 0e64990, 349e39c) | log `par-p2a-log.md` |
| P2b valuation | merged | par/p2b-valuation | `C:\avkwt\par-p2b` (full clone, cut at 349e39c) | Codex gpt-6.2-sol high, prompt `C:\avkwt\prompts\par-p2b.md` | 8dc470c (merge 73911e9) | log `par-p2b-log.md` |
| P3 supportability | merged | par/p3-supportability | `C:\avkwt\par-p3` (full clone, cut at 81a5a18) | Codex gpt-6.2-sol high, prompt `C:\avkwt\prompts\par-p3.md` | d3b9b31 (merge 4dbf574) | log `par-p3-log.md` |
| P3b demo book consistency | merged | par/p3b-demo-book | `C:\avkwt\par-p3b` (full clone, cut at f5fbeb9) | Codex gpt-6.2-sol high, prompt `C:\avkwt\prompts\par-p3b.md` | b39209d (merge 630748c) | log `par-p3b-log.md` |
| P4 IFRS 17 and stress | merged | par/p4-ifrs17-stress | `C:\avkwt\par-p4` (full clone, cut at 59d381c) | Codex gpt-6.2-sol high, prompt `C:\avkwt\prompts\par-p4.md` | 50fd573 (merge 2ae884a) | log `par-p4-log.md` |
| PR private reconciliation | merged | par/pr-recon (no commits) | `C:\avkwt\par-pr` (full clone at e299b1e) | Codex gpt-6.2-sol high (adversarial), prompt `C:\avkwt\prompts\par-pr.md`; orchestrator spot check | report `_private/pr/report.md` (private) | docs fix on the feature branch; findings triaged in the event log |
| P5 feature extensions | merged | par/p5-dynamic-actions | `C:\avkwt\par-p5` (full clone at the PR tracker commit) | plan: Claude session `local_b152e939-1c5d-4f1c-bc87-67576a83eeb2` (par-p5-plan); build: Codex gpt-6.2-sol high, prompt `C:\avkwt\prompts\par-p5.md` | plan eb545e0; 2ca620e, c11ed83 (merge 6d751b0) | dynamic bonus rule and dynamic lapses (design amendment 9); log `par-p5-log.md` |
| PF final review and PR | merged | par/pf-final | `C:\avkwt\par-pf` (full clone at the P5 tracker commit) | Codex gpt-6.2-sol high, prompt `C:\avkwt\prompts\par-pf.md` (stopped at its usage limit during the slow suite); orchestrator finished the checks and opens the PR | 16f8a37 (merge 0d4b7c5) | product hooks, annual actions view, integration review, performance; log `par-pf-log.md` |

Status values: not started, running, stopped (usage limit or error), in review, merged,
blocked.

## Event log

- 2026-12-04 P0: maintainer asked for the participating model to be built the way the UL
  product was, with nested sessions and Codex. Recon of the specifications and the
  workbook (35 sheets; stored results for 20 policies; full monthly grids cached for
  policy 1, scenario 1). Extracts written to `C:\avkwt\_ref\par\dump\`. Integration branch
  `feature/participating` cut from `main` at 3c94882. Design, prompts and tracker written.
- 2026-12-04 Started in parallel: P1 (Claude session par-p1-inputs), PL (Claude session
  par-pl-plans) and PO (Codex in `C:\avkwt\par-oracle`). Merge order: P1, then PO, then PL;
  P2a starts in Codex once all three are merged.
- 2026-12-04 P1 and PL stopped at the usage limit (P1 tasks 1-5 committed, PL three of four
  plans committed); both resumed by message after the reset.
- 2026-12-04 PO merged (ca50279, merge ea4d905). The oracle (`tests/participating/oracle.py`,
  scalar Python, invented defaults) replicates every projection column of the workbook.
  The workbook file had no cached formula values (it was never calculated by Excel), so
  Codex wrote a private formula evaluator and matched all 162,450 monthly cells of policy 1.
  The orchestrator then recalculated the workbook in Excel through COM (works outside the
  Codex sandbox; copies in `C:\avkwt\_ref\par\recalc\`) and re-ran the runner against
  Excel's own values: every monthly cell of policy 1 agrees (largest difference 1.5e-7 on
  IFRS 17 amounts; six t = 0 cells hold the text "0" in the workbook). Review: no text
  shared with the private material (9-gram scan), 5 self-check tests, Codex's full default
  suite 738 passed and every CLAUDE.md check passed.
  Workbook findings (for the maintainer; the live formulas are the reference):
  1. BookResults stored TVOG scales with sum assured, and the stored VIF and MCEV deduct
     the selected policy's TVOG on top of each policy's own (139 of 660 stored cells
     disagree with the live formulas: CRNHR, TVOG, VIF, MCEV, risk adjustment, recognition
     margin, CSM, loss component; IFRS17Groups follows).
  2. The stored CRNHR and IFRS 17 risk adjustments differ from the live formulas, even for
     policy 1.
  3. The high-inflation scenario changes only the fund return; live expense inflation has
     no link to the scenario selector.
  4. The estate switch (cost of guarantee borne by the estate or the shareholder) has no
     live formula dependency.
  5. The book macro stores a check token where the cost-of-guarantee figure belongs.
- 2026-12-04 PL merged (7f6ae9c, merge 674cc70): plans for P2a engine, P2b valuation,
  P3 supportability and P4 IFRS 17 and stress, each test-first with oracle parity by the
  oracle's API names. No text shared with the private material. Design amended (191a60a,
  section 11) for the six places PL found wrong or incomplete. The orchestrator's answers
  to the plans' eight maintainer questions (defaults, as with UL):
  1. PARTICIPATING saved tables are regenerated by the phase that owns them, with the
     explanation in its log.
  2. CRNHR and risk adjustment use `flat + ratio x driver(1)` now; P4 adds StressCapital
     per-policy capital as an alternative source.
  3. `estate_absorbs = 0` as P2b decision 6 defines it.
  4. TVOG: the workbook's live convention (undiscounted, one VIF deduction) plus a
     discounted path-mean as a separate output.
  5. The high-inflation path writes `expense_inflation_add`; the reconciliation sets it to 0.
  6. Coverage-unit basis 1 reads the maturity benefit (workbook).
  7. The annual analysis view is deferred to the final phase.
  8. CRNHR at the IFRS 17 cost-of-capital rate and the interest stress leaving the
     valuation rate unchanged are kept as in the workbook and documented.
- 2026-12-04 Oracle verified against Excel on every case. Excel recalculated the workbook
  for all 20 policies (scenario 1), policy 1 on scenarios 2 to 8, and policy 1 under
  stresses 1 to 9 (36 private copies, `run_recalc.ps1` beside them). The private runner
  (`_private/reconcile_case.py` in the oracle clone) compared every live cell. One oracle
  defect found and fixed (merged): for policies paid-up at the valuation date, the t = 0
  "opening" paid-up amounts read the valuation-date stock, not zero (display columns; no
  downstream figure moved). After the fix every live cell agrees in all 36 cases. The only
  differences left are blocks the workbook stores as values for policy 1 (the eight-path
  scenario table on BonusDeclaration) when another policy is selected, and six t = 0 cells
  that hold the text "0".
- 2026-12-04 P1 merged (cb24f72, merge 5271488). It adds the `ParticipatingProduct` family
  ports, the `participating` package (bindings, features, formats for `policies_par` and
  eleven PAR tables, validation of every eligibility and status rule, vectorised
  preparation, factory, a skeleton exposing the clocks and flags), the invented demo basis
  and book (`avk demo generate --product PARTICIPATING`), `docs/products/participating.md`,
  and the private reconciliation inputs in `C:\avkwt\_ref\par\recon\` (19 valid policies
  pass `avk check` and `avk run`; policy 20 fails exactly entry age and maturity age).
  Session's run: 848 passed, every CLAUDE.md check passed; existing saved tables
  untouched. Review fixes on the merge:
  - two field descriptions reworded (close to the workbook's wording);
  - PO made `tests/participating` a package, so P1's `from conftest import` lines resolved
    to the top-level conftest; they now import relatively, which also keeps the PAR and
    UL `oracle` modules apart.
  Orchestrator's run in a clean clone: ruff, format, mypy, 14 import contracts, reference
  check passed; PAR, UL demo-basis, UL oracle and documentation tests 131 passed. The full
  default suite on the merged tree is P2a's first step (baseline).
- 2026-12-04 P2a started in Codex (`C:\avkwt\par-p2a`, cut at b344408).
- 2026-12-04 P2a merged (fece648, merge 0e64990). The engine core: clocks, bonus
  roll-forward on three bases, decrements with lapse without value and paid-up conversion,
  the paid-up stock, the unit-guarantee present value and the 90:10 declaration cost,
  surrender values (GSV, SSV by switch, which binds), and the asset share on the central,
  selected and market-consistent paths, with the asset-share and guaranteed-benefit ports.
  357 columns, cold compile 15 s. Parity with the oracle on every column through one month
  past maturity: 27 invented policies (central, two supplied paths, equity stress) and the
  19 valid workbook policies (private). Largest relative differences 2.1e-14 except
  meaningless maturity-month intermediate rungs, which follow the workbook's reciprocal
  survivor spread (relative 1e-14 there too). Batch sizes 1/7/40 and threads 1/4 bitwise;
  JIT off passes. Shared changes: an optional field in keyed tables (the derived bonus rate,
  required only when a variant uses bonus mode 1) and an `interest_shift` case parameter.
  Codex: baseline 853 passed on the merged tree, final 890 passed; every check passed;
  saved tables untouched. Orchestrator re-ran static checks and the 157 PAR tests.
  Orchestrator slip: a mangled `--basetemp` path put 915 pytest output files (invented
  demo data and `C:\avkwt` paths only) into the P2a commit, which was pushed; removed in
  be42b44 (merge 349e39c). They stay in this branch's history: squash-merge the final PR
  or rewrite the branch with the maintainer's agreement.
- 2026-12-04 P2b started in Codex (`C:\avkwt\par-p2b`, cut at 349e39c).
- 2026-12-04 P2b merged (8dc470c, merge 73911e9). Cashflows and liabilities on the three
  bases, the GPV reserve rolled back with floors (zero, surrender value on the central path,
  paid-up comparator) and binding codes, the par fund and estate roll-forward with the 90:10
  transfer and the analysis of surplus, solvency margin and capital, shareholder profit with
  the tax loss account, and MCEV before TVOG (CRNHR in the agreed ratio form). Oracle parity:
  central and equity-down paths 1.63e-8, equity stress 2.51e-8, the 19 private workbook
  policies 1.02e-8 (absolute, money). New saved table
  `10000/PARTICIPATING/valuation/PARTICIPATING_Base_aggregate_output.parquet` (372 rows,
  204 columns); every other saved file byte-identical; manifest adds one entry. Shared code:
  output schema gains integer and blank-when columns (off for other products); the demo suite
  covers the PAR valuation mode. Codex: default suite 918 passed, slow 9, every check passed.
  Orchestrator: no text shared with the private material (9-gram scan), static checks and
  187 PAR tests passed in the clone.
  Calibration flag: P2b raised the invented `opening_estate_pct_reserve` from 0.05 to 0.25
  because the 10k book's aggregate estate fell to -46.9 bn at 0.05 (at 0.25 it bottoms at
  4.30 bn at step 229). At step 0 the be liability (30.70 bn) exceeds the asset share
  (27.77 bn), so the invented bonus scales look above what the demo fund supports. P3
  measures the payout ratios and recalibrates the invented basis if needed.
- 2026-12-04 P3 started in Codex (`C:\avkwt\par-p3`). Its prompt adds the discounted TVOG
  output (design amendment 3), the demo supportability check and recalibration, and a
  private check of supportability, TVOG and the calibrated rates. P4 follows P3.
- 2026-12-05 Maintainer decision: P5 adds an optional dynamic bonus rule (management action)
  and optional dynamic lapses on the best-estimate and market-consistent bases, both off by
  default so the workbook parity and saved tables stay unchanged (design amendment 9). A
  Claude session writes the P5 plan now; implementation runs in Codex after P4.
- 2026-12-05 P5 plan merged (eb545e0): `2026-12-05-par-p5-dynamic-actions.md` and its log.
  No text shared with the private material (9-gram scan). The bonus rule sets each
  anniversary's rate from the path's investment experience (closing asset share less the
  same cash movements accumulated at the central return, over the guarantee), quantised,
  with a cut limit, a rise limit, a floor and a cap; it is exactly inert on the central path.
  Dynamic lapses multiply the discontinuance and paid-up surrender rates by a bounded
  function of the cut in the declared rate. Orchestrator's answers to its seven questions
  (all defaults): 1 best-estimate basis only (the market-consistent path is one
  certainty-equivalent path; actions reach MCEV through TVOG); 2 no terminal-bonus rule in
  P5; 3 the bonus-cut lapse driver (a market-yield driver can follow); 4 no new output
  columns in P5 (diagnostics for the annual view in PF); 5 no saved table for the dynamic
  demo; 6 declared-rate step 0.001; 7 declaration cost on expected (static) decrements.
  P5 runs in Codex after P4.
- 2026-12-05 P3 merged (d3b9b31, merge 4dbf574). Eight-path scenario library (public format
  `par_scenario_paths`, `avk scenarios` PAR generator, deterministic measure in supplied
  files with the central path recorded), asset-class conversion, maturity supportability
  (payout ratio, cost of guarantee and smoothing, P10 counts), the scenario summary, TVOG in
  the workbook's convention and the discounted TVOG, the calibration run and the
  sensitivity grid. Private reconciliation (19 policies, eight workbook paths): paths and
  supportability exact, TVOG 5.8e-11, portfolio totals 1.9e-9, the three calibrated rates
  3.5e-17 against Excel. Codex: default 935 passed, slow 9, every check passed. Orchestrator:
  no copied text, static checks and 201 PAR tests passed; only PAR saved files changed (the
  aggregate, and a new 10k seriatim opening table with the supportability columns).
  Demo finding: the invented book is not economically consistent (the generator draws the
  sum assured as 5 to 25 times the premium regardless of term), so only 20.6% of payout
  weight meets P10 even after P3 cut the best-estimate rate to 2%. P3b re-prices the
  invented book and recalibrates before P4 builds its saved tables on it.
  PF cleanup noted: P3 branches on the PAR code in `runs/valuation.py`, `runs/cases.py` and
  `esg/supplied.py`; replace with factory hooks in the final review.
- 2026-12-05 P3b started in Codex (`C:/avkwt/par-p3b`).
- 2026-12-06 P3b merged (b39209d, merge 630748c). The generator now solves each random
  sum assured from premiums, commissions, expenses, demo mortality and bonus benefits at
  5% net pricing interest (seeded +/-3% dispersion); opening asset shares carry the net
  death cost at a 6% historical return; full terminal scales restored; the five-pay
  archetype re-priced. Demo rates 2.55/3.75/3.40% (PAR_ENDOWMENT) and 2.30/3.75/3.05%
  (PLUS), reserving/BE/MC. Seed-209 central: premium-paying P10 payout weight 93.77%
  (was 23.11%), median 1.0002, minimum estate 1.778 bn at step 0 (6.96% of reserve).
  Reduced paid-up diagnostic stays wide (median 1.69) because it uses the original sum
  assured for workbook parity; documented. Review: 0 copy-scan hits; only the two PAR
  saved tables changed (manifest and 184 other payloads identical); static checks and
  204 par tests pass (Codex: 938 default, 9 slow). The new 10k regression asserts the
  P10 share and median.
- 2026-12-06 P4 started in Codex (`C:/avkwt/par-p4`), prompt updated to read the P3b log.
- 2026-12-06 P4 merged (50fd573, merge 2ae884a). Live IFRS 17 VFA (FCF on the risk-free
  forwards, cost-of-capital RA on the non-financial subset, coverage bases 0 and 1, CSM
  and loss accreting at the BE fund return, grouping by cohort and profitability with the
  1% `nsp_threshold`), StressCapital (nine stresses, five modules, three scopes, policy
  aggregation, demo correlation 0.25) and the two-stage capital feed
  (`stress_capital_source` 0 default / 1 per-policy table; `avk run --write-policy-capital`
  and `run(write_policy_capital=True)`). Oracle parity: monthly IFRS 17 3.3e-9, stressed
  liabilities 1.2e-10, modules and scopes 1.2e-10, groups 4.7e-10, eight-path TVOG/VIF/MCEV
  4.4e-9 (public and private books; absolute RA and CRNHR with per-policy capital).
  Codex: 956 default, 9 slow, 3 JIT-disabled tests; batch/thread invariance bit for bit.
  Saved: eight new PAR references (capital, measurement); the valuation seriatim gains six
  IFRS 17 columns with the earlier 31 bit-identical; all other payloads identical.
  Review finding, fixed on the branch: in-force contracts are first recognised at the
  valuation date (workbook), so the demo's in-force groups show about INR 22 bn of loss
  component and only the 2025 issues a CSM. Not a defect against the workbook; the run now
  adds a transition-simplification note, the product page explains it, and transition
  balances are listed as not modelled. Orchestrator run: static checks and 260 focused
  tests pass; copy scan clean (one stock phrase already on main).
- 2026-12-06 PR started: orchestrator end-to-end reconciliation of `avk run` on the private
  inputs against Excel's recalculated copies.
- 2026-12-06 PR done (private report `C:/avkwt/par-pr/_private/pr/report.md`). Codex,
  adversarially and through the CLI only, compared 4,816,823 policy-month cells directly
  with Excel's recalculated copies (19 policies on scenario 1, policy 1 on scenarios 2-8
  and under the nine stresses) plus 123,462 cells that depend on values the workbook
  stores for policy 1 only, against the live oracle (0 breaches). Book-level IFRS 17,
  capital, supportability, VIF, MCEV, CRNHR, TVOG: within tolerance. Batch 1 vs default,
  1 vs 4 threads, JIT off: bit-identical. Orchestrator's own spot check (Summary cells vs
  the CLI seriatim, 19 policies): reserve, GPV, BEL, payout ratio, guarantee and smoothing
  costs within 2.3e-9 absolute. The 390 Excel breaches fall in four groups, triaged:
  1. `lives_serviced` at step 0 is 0 in AVK and 1 in the workbook (E7 on the three
     cashflow sheets). Display only: every other t = 0 cashflow cell in the workbook is a
     literal 0, and AVK's zero keeps step-0 expenses and coverage units nil. Accepted,
     no change (changing it would touch three consumers for one display cell).
  2. Surplus analysis at month 360 (one policy maturing exactly then): the workbook gates
     the surplus columns with `t >= 360` (its fixed 360-month grid), dropping that
     policy's maturity-month surplus; AVK's longer grid reports it. Workbook grid-edge
     artefact; BEL and reserve agree. Accepted, documented here.
  3. Mortality catastrophe at step 0 (display q only, stress runs): the workbook shows
     the catastrophe addition in the t = 0 row; AVK applies it from month 1. Stressed
     BEL and capital agree. Accepted.
  4. MC monthly forward at two late steps: 1.1e-12 relative against the 1e-12 rate rule
     (absolute 6e-15). The discount factors agree within 1 ulp; the difference comes from
     Excel's power function, amplified by D(t-1)/D(t)-1. Spot interpolation is
     bit-identical (unit term steps). Tolerances unchanged; noted as a reference
     arithmetic limit (kernel vs oracle passes).
  Fixes: the product page still said only Valuation is supported (fixed on the feature
  branch). The private recon basis had `opening_estate_pct_reserve` 0.08; the workbook
  estate is the flat amount only, so `C:/avkwt/_ref/par/recon/basis/product_parameters.csv`
  now has 0.0 and the P2b inputs `nh_capital_flat` 0 and `nh_capital_ratio` 0.05 (backup
  `.pre-pr.csv.bak` beside it). IFRS 17 roll-forward is not in the workbook (no prior
  snapshot); covered by P4's tests only.
- 2026-12-06 P5 started in Codex (`C:/avkwt/par-p5`), prompt `par-p5.md` (plan answers 1-7 as recorded; stop if `mc` decrements can differ from `be` under a P4 stress; private check on a copy of the corrected recon basis).
- 2026-12-06 P5 merged (2ca620e, c11ed83; merge 6d751b0). Best-estimate dynamic bonus
  rule and dynamic lapses, both off by default. Reserving and MC keep static bonus and
  decrement sources (MC decrements equal the static BE decrements by construction; the
  preflight found no basis-specific decrement input under any P4 stress); declaration cost
  and unit guarantee prices use expected static decrements, so no future path information
  enters a declaration. Off state: all 7,524 P4 kernel column hashes on 12 economies
  unchanged; 195 saved files SHA-identical; private 19-policy CLI outputs byte-identical to
  the P4 merge. On state against the extended oracle (re-projects each observed prefix):
  held rates and lapse multipliers exact, valuation 3.4e-8, IFRS 17 2.1e-9 absolute; the
  private central and crash paths within tolerance. Demo controls tuned (20 bp cut, 10 bp
  rise, 3.85% cap, 10 bp step) after the plan's wider bounds raised the crash guarantee
  cost; TVOG 9.278m off, 0.242m bonus only, 0.347m both. Interest stresses move discount
  rates, not the path return, so the rule takes no action under them. Codex: default 1,012
  passed plus 2 stale expectations fixed (8 passed on retry), slow 9, JIT-off 15, every
  check passed. Orchestrator review: rounding could exceed a limit that is not a whole
  number of steps, so validation now requires whole multiples (two cases, docs line);
  Linux CI failed the two tests that compared stored Windows hashes (last-bit libm
  differences), so the fingerprint test runs on Windows only and the central-inertness
  test compares two in-run projections; CI green on both systems (run 47588256069).
  Private recon basis: the 12 P5 fields added with both switches 0 (backups
  `.pre-p5.csv.bak`). The CI branch `par/p5-dynamic-actions` remains on GitHub.
- 2026-12-06 PF started in Codex (`C:/avkwt/par-pf`), prompt `par-pf.md`: product hooks
  replacing the PAR-code branches, the annual actions file (written only when a variant
  enables the bonus rule), integration review with a PAR clean-install check, performance
  figures, full and slow suites. The orchestrator opens the pull request to `main`.
- 2026-12-06 PF merged (16f8a37; merge 0d4b7c5). Shared valuation, cases and scenario I/O
  now use factory hooks (case-impact metrics and step, extra valuation slices,
  supplemental tables and notes, an optional grid report) and an import-linter contract
  forbids them from importing either product family; the supplied-scenario loader reads
  the central-path metadata for any product. Multi-path valuations with the bonus rule on
  write `PARTICIPATING_actions.csv` (path, year, lives, base and held rate, contracts below
  and above base, anniversary experience, lapse multiplier, vested bonus). IFRS 17 and
  StressCapital reject several scenario paths with a clear message. Docs, changelog and
  the clean-install check cover the product. Codex stopped at its usage limit during the
  slow suite. Orchestrator review: the actions report buffered 1,024 policies per path and
  year and the grid batch ignored the number of paths (about 46 GB per batch at 1,000
  paths); it now adds policies sequentially within each block and caps the grid batch at
  256 MiB, with batch-split and budget tests. Checks: static all passed; default 1,021
  (Codex, before the fix); `tests/participating` 287; slow 9; clean install and build
  passed; CI green on Linux and Windows (run 47601855023). Performance (warm cache,
  4 threads): 10k central 3.7 s, eight paths on 1k 2.7 s, StressCapital 1k 2.9 s,
  IFRS 17 1k 1.9 s, 10k UNIT_LINKED 16.1 s; cold compile 30 s. Open points for the PR are
  in `par-pf-log.md`. The CI branch `par/pf-final` remains on GitHub.
