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
| P1 inputs and contracts | running | claude/par-p1-inputs-* | app worktree | Claude session `local_93c70e5c-3512-4af9-a61e-e10e9f66554b` (par-p1-inputs), Opus 5.5 medium | | |
| PO workbook oracle | running | par/po-oracle | `C:\avkwt\par-oracle` (full clone) | Codex gpt-6.2-sol high, prompt `C:\avkwt\prompts\par-po.md` | | log `C:\avkwt\logs\par-po-*` |
| PL engine plans | running | claude/par-pl-plans-* | app worktree | Claude session `local_dc5aabbf-da64-4202-9c6c-0c2dc59449c8` (par-pl-plans), Opus 5.5 medium | | docs only |
| P2a engine core | not started | | | Codex | | after P1, PO, PL |
| P2b valuation | not started | | | Codex | | after P2a |
| P3 supportability | not started | | | Codex | | after P2b |
| P4 IFRS 17 and stress | not started | | | Codex | | after P2b; may run beside P3 |
| PR private reconciliation | not started | | | orchestrator | | after P2b, again after P4 |
| P5 feature extensions | not started | | | | | decided when reached |
| PF final review and PR | not started | | | orchestrator | | |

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
