# Participating build: worker prompts and review checklist

Each worker gets the common preamble plus its phase prompt. A resumed worker also gets:
"Resume: read `docs/superpowers/plans/par-<phase>-log.md` and `git log` on your branch,
then continue from the first unchecked step of your plan."

## Common preamble (every worker)

You are implementing one phase of the PARTICIPATING product in Actuary Valuation Kit
(AVK), a Python actuarial projection engine. Work only in your git worktree or clone and
on your branch.

1. Read, in order: `CLAUDE.md` (invariants and project checks), the design
   `docs/superpowers/specs/2026-12-04-participating-product-design.md`, your phase plan,
   then the code your plan names. The unit-linked product (`src/avk/products/unit_linked`,
   `tests/unit_linked`, `docs/products/unit-linked.md`) is the house pattern for a new
   product family: follow it. The maintainer's source material is in `C:\avkwt\_ref\par\`
   (read-only): the two specifications, the workbook, and extracts of every sheet in
   `dump\<Sheet>.txt` (cells with formulas) and `dump\colmap_<Sheet>.txt` (one line per
   projection column: header, name tag, formula at t = 1, formula at t = 0). Never copy
   these files, or text from them, into the repository: it is public. Use your own words
   and your own identifiers.
2. Implement your plan task by task, test first. Where the plan leaves a choice, choose,
   and record the choice in `docs/superpowers/plans/par-<phase>-log.md`.
3. After every green task update the log (done, decisions, next step). Claude sessions
   commit locally on their branch with a conventional message. Codex leaves its changes
   uncommitted (its sandbox cannot write `.git`); the orchestrator commits after review.
   Never push. Never commit to `main` or `feature/participating`.
4. Keep every existing product's saved results byte-identical; never relax a tolerance;
   never edit `tests/saved` except where your plan says so.
5. Do not use Claude subagents (the Agent tool). Work inline. Run one test suite at a time
   and wait for it; stop any background run you no longer need. The machine has little
   free memory: prefer focused test selections while working, and run the full default
   suite once, at the end.
6. Before declaring the phase done, run every check in `CLAUDE.md` (the full default
   suite once; the slow suite only if your plan says so) and paste the pass/fail summary
   into the log. If something cannot pass, stop and write why in the log instead of
   weakening the check.
7. Finish with a short report: what is done, test counts, decisions, open points.

Codex environment: `run_codex.sh` sets `UV_LINK_MODE=copy`, `UV_CACHE_DIR`,
`UV_PYTHON_INSTALL_DIR`, `AVK_CACHE_DIR` and `TMP` inside the clone; use `uv run` for every
command. Folders `.uvpython`, `.uvcache`, `.avk-cache`, `.tmp` and `_private` are excluded
from git. Anything derived from the maintainer's workbook goes in `_private/` only.

## P1 inputs and contracts (Claude session, Opus 5.5)

Branch from `feature/participating`. Log: `par-p1-log.md`. First write your plan as
`docs/superpowers/plans/2026-12-04-par-p1-inputs.md` (template:
`2026-11-26-ul-p1-inputs.md`), commit it, then implement it.

Goal: the PARTICIPATING input contract and a skeleton product that runs.

- `ParticipatingProduct` family with the ports of design 5.1 in `avk.model.lang`.
- `src/avk/products/participating/`: bindings, features (variant and regime fields with
  meanings and allowed values), formats for `policies_par` and every table of design 5.2,
  registered as public formats (CSV and Parquet) as UL does.
- Validation of every rule of design 5.2 and the product specification's eligibility
  section, with exact messages; one test per rule; a record failing eligibility is
  rejected with an error naming the policy and rule.
- Preparation (vectorised): derived duration, instalment, gap, modal factor, instalments
  payable, status codes, variant and regime fields joined onto the model point, the
  minimum death benefit multiple by age band.
- Factory: assumption spec declaring every table and scenario variable of design 5.2 to
  5.4 (bindings that later phases read are declared now, as UL and Term do), adapter,
  validator, output schema for the skeleton.
- A skeleton composition that compiles and runs a Valuation on the demo, exposing the
  two clocks and flags of design 5.5 as its only columns.
- `avk demo generate`: an invented PARTICIPATING basis (never the workbook's tables) and
  a book generator covering every mechanism listed in design 5.18, with opening vested
  bonus and asset share derived consistently from the declared rates and a historic
  return. Existing demo outputs stay byte-identical.
- `docs/products/participating.md`: inputs, tables, fields, validation rules, status
  codes, regimes.
- Last task, outside the repository: write `C:\avkwt\_ref\par\recon\build_inputs.py`, which
  reads the workbook extracts and writes the workbook's 20 policies and its basis in your
  formats to `C:\avkwt\_ref\par\recon\basis\` and `...\recon\policies_par.csv` (the
  private reconciliation inputs of design 6.3). Never commit these.

Checks: every CLAUDE.md check; existing saved tables byte-identical.

## PO workbook replica oracle (Codex gpt-6.2-sol, high)

Clone `C:\avkwt\par-oracle`, branch `par/po-oracle`. Log: `par-po-log.md`.

Goal: an independent, scalar Python replica of the workbook's arithmetic for one policy,
proven equal to the workbook, to serve as the oracle the kernel is tested against.

1. `tests/participating/oracle.py` (in the repository; your own identifiers; no text from
   the workbook): plain dataclasses for the policy, the basis (every assumption the
   workbook reads) and the run options (scenario fund-return path, expense inflation
   addition path, stress, switches of design 5.13), and a function that projects one
   policy monthly from t = 0 to the end of its term and returns every quantity of the
   workbook's projection sheets (BonusRollForward, Decrements, AssetShare, PaidUp,
   BonusCost, SurrenderValues, CashflowsR, Reserve, CashflowsBE, CashflowsMC, ParFund,
   Solvency, MCEV, IFRS17) as named arrays, and the headline results of BookResults,
   BonusDeclaration (including the supportable rate and the eight-path table), the
   RiskCapital stressed liabilities, the MCEV components, the IFRS 17 groups' inputs and
   the Summary figures. Scalar Python (numpy only for convenience); no AVK imports beyond
   the standard library and numpy, so the oracle stays independent of the kernel.
2. Private, in `_private/` (excluded from git): `workbook_basis.json` extracted from
   `C:\avkwt\_ref\par\dump\` (every input on Control, Regulatory, Product, Assumptions,
   FundAssumptions, RateTables, YieldCurves spot inputs, Scenarios definitions, the 20
   PolicyData records), `names.json` mapping your oracle names to the workbook's column
   tags, and `reconcile.py`, which runs the oracle and compares it with the workbook's
   cached values: every column of every projection sheet for the selected policy (policy 1,
   scenario 1, no stress) at every month, and every BookResults figure for all 20 policies,
   plus every other stored block (RiskCapital stressed liabilities, Sensitivities,
   BonusDeclaration scenario table, MCEV TVOG, IFRS17Groups). Tolerance: the CLAUDE.md
   money rule (1e-6 relative plus 1e-8 x scale, absolute floor 1e-5); decrements 1e-9
   relative. Report every column's largest difference. Where a stored block was produced
   on settings you cannot infer, say so in the log rather than fitting to it.
3. `tests/participating/test_oracle_selfcheck.py` (repository): the oracle's own
   identities on an invented policy (decrement exhaustiveness, closed-form bonus, ladder
   reconciliation, recursion equals summation, one-ninth, capital identity, two MCEV
   builds), so the repository holds evidence without the workbook.

Read `C:\avkwt\_ref\par\PAR_Model_Specification.md` and the Cover sheet register
(`dump\Cover.txt`) first: they state the conventions. The workbook governs the arithmetic.
Do not change anything under `src/`. Report: reconciliation table (sheet, columns,
largest difference), any workbook inconsistency you found, open points.

## PL detailed plans for the engine phases (Claude session, Opus 5.5)

Branch from `feature/participating`. Documentation only; no source changes. Log:
`par-pl-log.md`.

Write four implementation plans, each a sequence of test-first tasks a Codex worker can
follow without further design work:

- `2026-12-04-par-p2a-engine.md`: design 5.5 to 5.10.
- `2026-12-04-par-p2b-valuation.md`: design 5.11 to 5.14 and 5.17, saved results at 10k,
  documentation, every check of design section 6 that these sheets own.
- `2026-12-04-par-p3-supportability.md`: design 5.4 (scenario library and conversion),
  5.15, sensitivities, TVOG, the calibration run.
- `2026-12-04-par-p4-ifrs17-stress.md`: design 5.16, using the UL VFA and StressCapital
  machinery.

For every workbook column a phase owns, the plan names the AVK column, its basis scope,
its formula in the AVK formula language (written out, with the order of operations and
the t = 0 convention), and the test that pins it (oracle parity, a check, or a
hand-computed case). Read the workbook column maps (`dump\colmap_<Sheet>.txt`) and the
UL modules that each phase will imitate. The P1 field contract is being written in
parallel on the P1 session's branch (`git log --all --oneline -- src/avk/products/participating`
finds it); use its names where they exist and the design's names otherwise, and list the
assumptions you made about P1 at the top of each plan. Include, per plan: files touched,
outputs added, saved-table effect, the memory and runtime cautions of the preamble, and
questions for the maintainer with the default the orchestrator should take. Commit each
plan when written.

## Later phases (prompts written by the orchestrator when the phase starts)

- **P2a engine core (Codex).** Plan `2026-12-04-par-p2a-engine.md`. Kernel-versus-oracle
  parity on the demo for every column the phase owns.
- **P2b valuation (Codex).** Plan `2026-12-04-par-p2b-valuation.md`. Saved results at 10k
  with a written explanation.
- **P3 supportability (Codex).** Plan `2026-12-04-par-p3-supportability.md`.
- **P4 IFRS 17 and stress capital (Codex).** Plan `2026-12-04-par-p4-ifrs17-stress.md`.
- **PR private reconciliation (orchestrator with Codex).** Run the kernel on
  `C:\avkwt\_ref\par\recon\` inputs and compare with the workbook per policy.

## Orchestrator review checklist (before every merge)

1. `git diff feature/participating...<branch> --stat`; read every source file in the diff.
2. Scan for text shared with the private material (9-gram scan against
   `C:\avkwt\_ref\par\*.md` and `dump\Cover.txt`); nothing from `_private/` committed.
3. Re-run ruff, format, mypy, lint-imports, the reference check and the focused tests; the
   full default suite on the merged tree before pushing.
4. Existing saved tables byte-identical (`git diff --stat -- tests/saved` shows only
   PARTICIPATING files, and only in the phase that owns them).
5. Kernel-versus-oracle parity for every column the phase owns; the oracle-versus-workbook
   reconciliation unchanged.
6. Tracker updated; merge with `--no-ff`; push `feature/participating`.
