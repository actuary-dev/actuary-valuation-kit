# Phase 3 operator: work log

Branch `claude/phase3-operator-12a96a`, cut from `feature/phase3` 175d8c5. Not pushed.

## Plan and what was built

Goal: a second actuary values a book, follows it, compares two outcomes and reproduces one
displayed amount without reading Python; assumption sets are approved as versioned
decisions and governed runs respect them.

| Part | Where | Status |
|---|---|---|
| Output dictionary (units, sign, basis, step, aggregation, numerator/denominator, owner) | `src/avk/runs/operator/dictionary.py`, `docs/reference/output-dictionary.md` (generated), `avk outputs dictionary`, `api.output_dictionary` | done |
| Base/shock comparison with links to product, formula owner, assumption digests and job IDs | `runs/operator/compare.py`, `avk compare`, `api.compare_jobs` | done |
| Trace and policy/month drilldown with visibility | `runs/operator/compare.py`, `avk trace`, `api.trace_amount` | done |
| Assumption sets, approvals register, revocation, supersession, as-at status | `runs/operator/assumptions.py`, `runs/operator/governance.py`, `avk approvals ...`, API functions | done |
| Governed and research jobs; governance label in the job manifest; governed replay | `runs/jobs/records.py` (`Governance`), `service.submit(governance=)`, `avk job submit --governed/--research`, `avk job replay --register` | done |
| Redacted run record and job progress | `runs/operator/report.py`, `avk report`, `api.run_record`, `api.job_progress` | done |
| Streamlit operator app (only `avk.api`) | `src/avk/ui/app.py`, `logic.py`, `__main__.py` (`python -m avk.ui`) | done |
| Docs | `docs/operator.md`, `docs/jobs.md` section, README links, CHANGELOG | done |

Tests: `tests/operations/` (the package cannot be named `operator`: it would shadow the
standard library module).

## Decisions made (defaults in force)

- **Assumption set** = every table the run file declares (`Tables`, `Inputs.Replace`) minus
  policy data (every registered product's policy and companion tables, `opening_balances`
  and a roll-forward's `Opening_Balances` table). Digest = SHA-256 of the sorted
  (logical name, format, content SHA-256) triples. Declared but unused tables are members,
  so editing one needs a new approval (conservative). SQL and generator inputs cannot be
  members (no digest before the run): a set holds files only.
- **Versions** are numbered per set name at registration (`term-basis v1`, `v2`); the digest
  is the identity. Registering one digest under a second name is refused.
- **Approval scope** = products (the run's products must be a subset), bases (the basis the
  governed run declares, checked against the products' `BASES`) and an interval of
  valuation dates. A governed run must name its basis (`--basis`).
- **Revocation** takes effect at its recording time or a later `--effective`; it cannot be
  backdated before the approval. **Supersession** ends the earlier approval when the new one
  is recorded. When both apply, the status reports the revocation.
- **As-at answers** use only decisions recorded by that time, so a past run's decision never
  changes; replays are never refused and show the decision then beside the status now.
- **Refusal happens before any job exists** (no job record for a refused governed run).
  After a governed or research job succeeds, the inputs it read are checked against the
  set's members (`problems`, exit 1 from the CLI if any).
- **Governance label** is an optional typed `governance` field on `JobFile` and the
  shareable `Manifest` (null for ordinary jobs). Typed result files are unchanged (no label
  in Parquet metadata), so equal results stay byte-equal.
- **Comparison step** defaults to 1 (valuation-date row); step 0 is allowed with a warning.
  Relative change = change / |base|; null for a zero base. Book ratios: where the numerator
  is an exported column, implied denominators and a numerator/denominator split of the
  change; otherwise flagged. Stale = an input changed since the job read it (warning);
  changed published results and non-succeeded jobs are errors.
- **Output kinds** are declared (keys, seriatim steps, book ratios) or read from the formula
  IR in order: structure, name, description, default. `Evidence` records which. TERM's
  columns were checked by hand against their formulas and are pinned in a test. Other
  products have more `default` rows (PARTICIPATING 30, UNIT_LINKED 25).
- **Trace tables** are the tables the formula and its dependencies look up in the IR;
  tables applied at policy preparation (expense rates) and parameters are not listed there
  (they are in the manifest's input list). Documented.
- **Visibility**: `policy` (default) shows policy number, policy month and computed values;
  never input fields. `aggregate` hides policy rows. App setting
  `AVK_OPERATOR_VISIBILITY`; an unknown value falls back to `aggregate`.
- **First comparison shown** in the app: `cashflows_be_reserves_BE` (the held reserve, per
  the output conventions) at step 1, else the first stock, value or flow that moved.
- **Register default**: `AVK_APPROVALS`, else `./avk-approvals`.
- `resume_job(detach=True)` added so the app can restart an interrupted job in the
  background.

## Decisions left for the maintainer

1. **First comparison shown** (default: held reserve `cashflows_be_reserves_BE` at step 1).
2. **Source-data visibility** (default `policy`: policy numbers and computed values, never
   input fields; `aggregate` available). Pseudonymised policy numbers are not offered.
3. **Approval storage format** (default: a folder of JSON files written once by exclusive
   creation; decisions numbered `d000001`...). The register records the approver's name as
   typed; it does not authenticate. Access control is the folder's permissions.
4. Whether declared-but-unused tables belong in the assumption set (default: yes).
5. Whether research labels should also go into the typed Parquet metadata (default: no,
   manifest only, so results stay byte-equal across jobs).
6. The output-kind inference for products other than TERM (review the `default` rows of
   the generated dictionary, especially PARTICIPATING and UNIT_LINKED).

## Checks run (2026-12-09)

- `uv run ruff check .`: pass. `uv run ruff format --check .`: pass. `uv run mypy`: pass
  (233 files). `uv run lint-imports`: 15 kept (the CLI contract now also covers
  `avk.cli_operator`). `uv run python scripts/generate_reference.py --check`: current.
- `uv run pytest tests/operations tests/regression/test_documentation.py`: 34 passed
  (includes a headless Streamlit `AppTest` run of the app).
- `uv run pytest tests/jobs`: 19 passed, 2 failed: `test_write_failure_fails_the_job` and
  `test_cancel_between_tables`. Both fail identically on the untouched base 175d8c5 (run
  with `PYTHONPATH` pointing at a base checkout): the seriatim file is now written before
  the aggregate file, which those tests do not expect. Not caused by this branch; for the
  orchestrator.
- The documented CLI walkthrough (`docs/operator.md`) was run end to end on the 8-policy
  demo book.
- Copy scan (`p3scan.py`): clean after rewording one test docstring.
- Full pytest not run (orchestrator runs the combined suite).

## Open problems

- Ratios whose numerator is not an output (for example TERM's gross and net reserve per
  policy) are compared as ratios only, with a flag; exporting their numerators would change
  saved tables, so it was not done.
- A multi-path (supplied scenario) run is compared path by path; trace refuses multi-path
  aggregates.
- The app has been exercised headless only; no observed operator walkthrough yet.
