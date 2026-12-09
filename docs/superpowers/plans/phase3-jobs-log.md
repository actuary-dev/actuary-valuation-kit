# Phase 3: local job contract (work log)

Branch `claude/p3-04-jobs-7ae160`. Wraps existing runs in a local job store; projection
code is untouched and saved tables are unchanged (CSV bytes come from the same writer).

## Plan (done)

1. `avk.outputs.typed`: a typed Parquet companion for every table a `CsvSink` writes while a
   job attempt is active (same frames, schema metadata), plus a CSV fallback for tables
   written outside the sink. `sinks.py` gains an optional `companion` stream and a
   checkpoint before each table (additive; the memory worker also edits this file).
2. `avk.runs.jobs` (`records`, `store`, `manifest`, `snapshot`, `service`): IDs, store layout,
   atomic claims, PID plus heartbeat liveness, cancellation, the single terminal outcome,
   verified inventory, publication, the shareable manifest, verification, custodian
   snapshots and replay.
3. `avk job` command group in its own module `avk/cli_job.py` (two lines in `cli.py`; the
   run-files worker adds a separate `config` group) and ten `avk.api` functions.
4. Tests in `tests/jobs/` (21 tests) and the replay tutorial in `test_tutorials.py`.
5. Docs: `docs/jobs.md`, generated `docs/reference/job-files.md`, `docs/tutorials/job_replay.md`
   with its script, CHANGELOG, README link.

## Decisions made (default chosen)

- **Commit point.** The job's single outcome is the exclusive creation of
  `jobs/<id>/outcome.json` (write a temporary file, then `os.link`, which fails if the name
  exists; `O_EXCL` fallback on volumes without hard links). Success, failure and a canceller
  that finds no live attempt all race on it; the loser adopts the winner's record.
- **Claim.** Attempt `aNNN` is claimed by exclusively creating its `claim.json`; a folder
  without a claim (crash before the link) is simply reused.
- **Liveness.** Abandoned = the claim's process on this host has ended (Windows:
  `OpenProcess`/`GetExitCodeProcess`; POSIX: `kill(pid, 0)`), or the heartbeat file's mtime
  is older than `stale_after` (default 300 s, `--stale-after`). Heartbeat touches every
  `min(5, stale_after/4)` s from a daemon thread. A restarting worker writes
  `abandoned.json` before claiming the next attempt.
- **Attempt state precedence.** Job outcome naming the attempt, then the attempt's own
  outcome, then an abandonment mark, then liveness. A stalled attempt that wakes after a
  restart loses the commit race and records `superseded`; if it wins, the restart stops at
  its next checkpoint and records `superseded`. Tests cover both orders.
- **Cancellation** is a request file honoured at checkpoints: before each table, after each
  batch, at run stages, and once more just before the commit. A request after that last
  check is too late (job succeeds, `cancel_requested` stays true). `JobCancelled` derives
  from `BaseException` so no run code treats it as an ordinary failure. Ctrl+C commits
  `cancelled` with error `interrupted`.
- **Cancellation points after the bounded-memory merge.** The valuation route now opens its
  aggregate and seriatim streams together, so "between tables" means at the next batch for
  those two; the job tests assert that no table opens after a request (any order) and a
  sink-level test proves the before-next-table stop for sequential tables. No change to the
  route was made.
- **Failure is final.** A failed attempt fails the job; only an abandoned attempt is retried
  (`resume`). Resubmit to retry a failure.
- **Publication** renames the winning staging folder to `jobs/<id>/result` after the commit;
  any reader completes a rename interrupted by a crash. Results stay in the store: the run
  file's `Output_path` is not used by jobs.
- **Typed results** are written from the run's own frames (bit-exact floats, NaN kept,
  identifiers as text). Labels: `schema_version`, `table`, `run_type`, `product`,
  `scenario`; no job or attempt ID, so equal results give byte-equal Parquet across jobs and
  replays. Tables written outside the sink (`cases_impact.csv` of a Valuation with cases)
  are typed by inference and labelled `typed_from: csv` rather than touching projection.
- **"Paths by scenario ID"** is read as the result files grouped by scenario (case) ID, with
  run-level tables under `run`.
- **Logical input names**: table names from the resolved locations, `Tables`, `Scenarios`,
  `run_file`, and `file:<path relative to the run file's folder>` for other referenced
  files. Locations stay in the private `sources.json`.
- **Scrubbing.** Job errors pass through `error_text` (value-free validation messages) and a
  scrubber replacing known locations by logical tokens, other absolute paths (drive, UNC,
  POSIX) by `<path>`, and URL credentials / `password=` values by `***`.
- **Rejected configuration.** The job is created and its attempt fails inside `run`, so the
  existing value-free audit is written in staging; no snapshot is made.
- **Snapshot** is taken after a successful run and before the commit; a digest mismatch
  between run and copy fails the attempt. The rewritten `run.json` names every read table
  explicitly under `Inputs.Replace`, so a table list pointing outside the copied layout
  still resolves. The snapshot index embeds the original manifest, so replay needs no store.
- **Replay** compares digests (inputs except `run_file`; results' CSV). Cross-platform
  last-bit differences should be compared with the parity tolerances; the replay report
  says "differs" rather than applying tolerances, because `avk.runs` may not import
  `avk.testing`.
- **Store location** defaults to `AVK_JOB_STORE`, else `./avk-jobs`.
- `submit_job` returns a status for failed or cancelled jobs (no exception); `job_result`
  raises `JobError`.
- Jobs do not offer `--diagnostics` or `--write-policy-capital`.

## Decisions left for the maintainer

1. **Job file format**: JSON records under `jobs/<id>/` with schema tags `avk.job/1`,
   `avk.job-manifest/1`, `avk.job-snapshot/1` (see `docs/reference/job-files.md`); job ID
   format `j<UTC date>-<UTC time>-<6 hex>`; attempt IDs `a001...` unique within a job.
   Confirm before the public API freeze.
2. **Data retention**: nothing is deleted automatically (failed, abandoned and superseded
   staging folders, snapshots). Decide on pruning and on snapshot access control.
3. **Default `stale_after` of 300 s**: long numba compiles hold the GIL, so a shorter default
   risks false abandonment on other hosts; on the same host the process check decides.
4. **Results location**: published results live only in the store; copying to the run
   file's `Output_path` (or an export command) is not offered.
5. **Replay comparison** uses digests; whether to apply parity tolerances in the product
   (moving tolerance logic out of `avk.testing`) is open.

## Checks

- `ruff check .`, `ruff format --check .`, `mypy` (195 files), `lint-imports` (15 kept),
  `generate_reference.py --check`: pass.
- `tests/jobs/` 21 passed; `test_tutorials.py -k job_replay`, `test_documentation.py`,
  `test_rejected_values.py`: pass.
- Full `pytest` through the heavy lock (2026-12-08, before the merge of other branches): 1127 passed, 11 deselected, 0 failed (25 min).
- `scripts/check_clean_install.py` and `uv build`: not run here; the orchestrator runs them on the merged `feature/phase3`.

## Follow-up after the bounded-memory merge (2026-12-09)

- Merged `feature/phase3` (9036b0f). Two job tests assumed the old table order:
  the write-failure test now blocks the seriatim file before any table opens, and the
  cancel test asserts that no table opens after the request, in any order. A new
  sink-level test covers the stop before the next sequential table.
- The job test helpers moved from `conftest.py` to `tests/jobs/checks.py` (package with
  `__init__.py`, relative imports): `from conftest import ...` picked up another
  folder's conftest when both were collected.
- `tests/jobs` (22) and the replay tutorial: 23 passed. Static checks pass.

## Status

Done: every acceptance test in the brief, the docs and tutorial, the static checks. Waiting for the orchestrator's review and merge.

## Open problems

- For the maintainer: a cancellation request that arrives after the valuation route's last
  batch is honoured only at the checkpoint after the run returns (the remaining stream
  closes and any run-level tables still get written into staging first). That is enough
  for the contract (nothing is published), but a checkpoint between the route's last batch
  and its final writes would stop sooner; it would have to be added in the route.

- None known in the job layer. Hard links are used for exclusive creation; on a volume
  without them the fallback `O_EXCL` create writes content after creating the name, so a
  crash there could leave an empty record (reported as invalid on read).
