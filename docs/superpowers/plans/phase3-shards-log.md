# Phase 3: sharded jobs (work log)

Branch `claude/phase3-shards-f65275`, cut from `feature/phase3` at 175d8c5 and merged with
`feature/phase3` at 81da28d and again at 8f4c789 (universal life, operator, generated path
tiles). Local only: no remote storage or scheduler.

## Goal

Split one reproducible Valuation across local worker processes, recover from a lost worker
without counting anything twice, and combine the pieces into the bytes the one-process job
publishes.

## What changed

- `avk.model.executor.project`: one optional keyword, `on_block(block, partial)`, called for
  every completed logical block in ascending order with the block's partial sums (a view).
  Nothing else in the executor changed; the reduction and the kernel are untouched.
- `avk.runs.partition` (new): `ProductLayout`, `BlockProjector`, the `Partition` protocol and
  the `partitioned` context. It keeps the shard logic out of the Valuation.
- `avk.runs.valuation`: two hook points in `_execute_product`, after the path tiles are
  planned. Under an active partition it builds the product's layout (kernel identity,
  policies, paths, months, aggregate labels including ratio numerators and denominators,
  slice labels, path IDs, and why the request cannot be sharded, if it cannot) and a
  block-range projector that lowers policies in the chunks the one-process route uses
  (whole in-memory book, or `Batch_Size` chunks of a streamed Parquet book); a generated
  (deferred) scenario set generates only the shard's paths, as for a path tile. A planner or
  worker ends the product there; a combiner supplies each path tile's projection to the
  unchanged writers.
- `avk.runs.jobs.store`: `Claimable` base class holding the attempt protocol (attempts,
  claim, abandonment) so a shard reuses it; `Claim.shard_id` (optional).
- `avk.runs.jobs.records`: `Environment`, `ShardSummary` (new optional `Manifest.shards`),
  `ShardPlan`, `ShardProduct`, `ShardRange`, `Ratio`, `Slice`, `Contribution`,
  `ShardOutcome`, `Conflict`, `Qualification`.
- `avk.runs.jobs.shards` (new): split, work, status, combine, plan checks, environment
  records, the planner, worker and combiner.
- `avk.runs.jobs.service`: a job attempt runs inside `combining(job)` (a no-op for a job that
  was not split) and adds the shard summary to its manifest; `work` refuses to claim the
  attempt of a split job whose shards cannot all be combined (JobError, job stays queued);
  `publish` re-checks the result folder when the staging folder has gone (a race fix).
- CLI `avk job split|work|shards|combine`; API `split_job`, `work_job`, `job_shards`,
  `combine_job`, types `JobShards`, `ShardStatus`.
- Docs: `docs/sharded-jobs.md`, `docs/tutorials/sharded_job.md` with its script (run by
  `test_tutorials.py`), reference pages, README, `docs/jobs.md`, CHANGELOG.
- `scripts/measure_shards.py`: the measurement harness below.

## Design

- **Shard identity.** A product, a range of global path indices `[start, stop)` (with the
  first and last path ID and a digest of every path ID in order) and a range of whole logical
  blocks `[first, stop)` of 1,024 policies. The plan holds every input's digest by logical
  name (from the run's own audit, as the job manifest does), the run file digest and each
  product's layout. IDs `s0001...` in canonical order (product, path range, block range).
- **Why block partials.** Each block's per-path partial is the sum the one-process route
  computes before adding blocks together; adding a shard's blocks into one subtotal would
  reassociate the sum and change bits. The combine adds every path's partials in ascending
  global block order starting from zero, exactly as `OrderedReduction` does. Elementwise
  addition per path, so splitting paths across shards changes nothing.
- **Ratios.** Book ratios (`*_pp`) are computed by the unchanged writer code from the summed
  numerator and denominator columns, which are part of every partial.
- **Worker.** One ordinary `run()` under a worker partition: one input gate, one compile,
  then shards of each product claimed one at a time. Each shard attempt uses the job attempt
  protocol (exclusive `claim.json`, heartbeat, abandonment, own staging). The worker checks
  the run against the plan (layout and every input digest) before claiming anything.
- **Single outcome.** `shards/<id>/outcome.json` is created exclusively and holds the
  committed contribution record; publication renames the winner's staging folder.
- **Duplicates.** A later attempt that finds the outcome taken compares its file digests with
  the committed ones. Identical: recorded as a verified duplicate (attempt `superseded`), and
  used to restore a deleted result under the committed record. Different: `conflict.json`,
  which blocks the combine.
- **Combine.** The job's own attempt, so typing, verification, manifest, single outcome and
  publication are the job layer's. It reads the contributions by explicit offsets (no memory
  maps held open) and counts the bytes it reads.
- **Environment.** Engine, Python, Numba, llvmlite and LLVM, NumPy, OS, machine, CPU target and
  features, backend, float64, fastmath off. Fingerprint = SHA-256 of the sorted JSON. Kernel
  identity is checked per product separately (it must always match). Workers and the
  combining process must share one fingerprint unless a qualification record lists every
  fingerprint present.

## Status

Done: split, work (one or several local processes), shard status and combine on the job
contract; shards keyed by input digests, global path ranges and aligned block ranges;
per-worker environment records and refusal of unqualified mixed environments; stored block
partials (ratio numerators and denominators included) and slices; canonical-order combine
reproducing the one-process bytes; atomic publication, idempotent retries, verified
duplicates and conflict records; docs, tutorial, changelog, measurements.

Not done: a remote storage adapter or several machines (out of scope until the maintainer
decides), sharding of `Cases`, the per-policy-month file and grid reports, and the
qualification comparison itself.

## Decisions made (default chosen)

1. Sharding is limited to Valuation run files without `Cases`, without the per-policy-month
   file and without product grid reports (refused at split time with the reason). Those
   outputs need every policy-month grid; shards store only block sums and slices.
2. Default `--blocks-per-shard` 8 (8,192 policies, the default chunk of a streamed book);
   default paths per shard: all.
3. Contributions are NumPy `.npy` float64 files (`partials.npy` block-major
   `(blocks, paths, columns, months)`, `slices.npy` `(paths, slices, policies)`), written with
   the format's version 1 header. Block-major order lets a worker append each block as it
   completes, so a worker never holds more than the executor's window.
4. A failed shard (an exception, not a lost worker) fails the shard and the job, as a failed
   job attempt does. A lost worker's shard is retried.
5. A changed input or run file after the split stops workers and the combine with the names of
   what changed; the job stays queued (it is not failed), so restoring the input recovers it.
6. A combine before every shard can be combined raises `JobError` without claiming an attempt
   (the job stays queued). The check verifies every published file's digest; the combiner
   verifies again when it opens them (two passes over the contribution bytes).
7. The combining process's own environment counts in the fingerprint check (it compiles the
   kernel and runs the writers).
8. A qualification record is accepted once per job and kept as `shards/qualification.json`; a
   different record later is refused. AVK does not perform the qualification comparison.
9. `Manifest.shards` is a new optional field: every job manifest now carries `"shards": null`
   unless combined from shards. No saved table holds a manifest.
10. Worker run records go to `jobs/<id>/workers/`; the planning run's to `shards/split/`.
    Nothing is deleted automatically.
11. `work --processes N` sets `NUMBA_NUM_THREADS` to `cpu_count // N` for its worker
    processes unless the variable is already set, so the workers share the CPUs.

## Decisions left for the maintainer

1. **Storage and retention.** Contributions stay in the job store indefinitely, beside each
   attempt's staging folder. Decide pruning (after a verified combine?), and access control:
   contributions hold per-policy slices.
2. **Remote storage and runtime dependencies.** No remote storage adapter, scheduler or
   network transfer was built; `bytes_read` stands for what a remote combine would transfer.
   Any cloud pilot, its dependencies and its infrastructure spend are open.
3. **Qualification procedure.** The record format exists; who qualifies a mixed environment,
   against which reference, with which tolerances and tail checks, is not automated.
4. **File formats.** `avk.shard-plan/1`, `avk.shard-contribution/1`,
   `avk.shard-qualification/1` and the `.npy` layouts (see `docs/reference/job-files.md`);
   confirm before the public API freeze.
5. **Scope.** Whether to extend sharding to `Cases` (shard per case) and to the
   per-policy-month file (ordered per-shard fragments) later.

## Saved results

No file under `tests/saved/` changed. The one-process route is untouched: the executor's new
keyword defaults to None and the Valuation hooks are skipped without an active partition.

## Checks

- `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy` (227 files),
  `uv run lint-imports` (15 kept), `uv run python scripts/generate_reference.py --check`:
  pass (after the merge of `feature/phase3` 81da28d).
- Copy scan `python C:/avkwt/p3scan.py <worktree> feature/phase3`: clean.
- New tests `tests/jobs/test_job_shards.py` (17) pass: split ranges and waiting combine,
  shuffled completion (one worker run per shard in shuffled order) byte-identical to the
  one-process job (3 paths x 2,100 policies, path and block ranges both cut), a streamed
  Parquet book cut into 6 shards, deleted and changed results (restored only from identical
  bytes), a conflicting duplicate, misplaced and foreign contributions, plans with a gap, an
  overlap, unaligned policies and a range outside the product, unqualified and partially
  qualified mixed environments, a worker process killed before its commit, two worker
  processes taking three shards each, unsupported requests refused before a job exists,
  inputs changed after the split, a cancelled split job, the command line, and writer path
  tiles cutting across shard path ranges in an aggregate-only run (no slices stored), and a
  generated Hull-White set (in-memory and streamed book) whose shards generate only their
  own paths.
- After the race fixes: `tests/jobs` 37 passed; the two-process test 8 of 8 repeats.
- Targeted existing tests: `tests/jobs` (all), `tests/runs/test_ordered_reduction.py`,
  `tests/runs/test_path_tiles.py` (61 passed), `tests/regression/test_tutorials.py -k
  "sharded_job or job_replay"`, `tests/regression/test_documentation.py`,
  `tests/regression/test_rejected_values.py`: pass.
- After the merge at 8f4c789: static checks pass (246 files, 15 contracts), reference pages
  current, copy scan clean; `tests/jobs`, `tests/runs/test_ordered_reduction.py`,
  `tests/runs/test_path_tiles.py`, `tests/runs/test_generated_tiles.py`,
  `tests/regression/test_documentation.py`, `tests/regression/test_rejected_values.py`
  (75 passed), `tests/operations` (32 passed), tutorials `sharded_job` and `job_replay`
  (2 passed).
- Full `pytest` not run here (the orchestrator runs the combined suite).

## Measurements

Host: the shared Windows 11 laptop (16 logical CPUs, about 4 GB free while other workers
ran), Python 3.14 from `uv`, warm kernel cache, generated TERM book (seed 209, 372 months,
77 aggregate columns, 7 slices, default `Batch_Size`), supplied Parquet paths with small
fixed-seed rate shifts. Each case submits the one-process job, then splits, works the
shards with `--processes N` and combines, all through `bash C:/avkwt/heavy.sh shards ...`:

```sh
M="uv run python scripts/measure_shards.py --work <folder>"
$M --policies 10000 --paths 1 20 100 --blocks-per-shard 2 --processes 2
$M --policies 10000 --paths 100 --blocks-per-shard 5 --paths-per-shard 50 --processes 2
$M --policies 100000 --paths 1 --blocks-per-shard 25 --processes 2   # and --processes 4
```

Every case published byte-identical CSV and Parquet results (all digests equal).

First series: every worker process started one Numba thread per logical CPU (16).

| Policies x paths | Shards (procs) | One job s | Split s | Work s | Combine s | Shard compute s (sum) | Combine reduce s | Stored (spill) bytes | Read by combine | Result bytes |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10,000 x 1 | 5 (2) | 5.11 | 0.68 | 4.93 | 0.85 | 1.35 | 0.012 | 2,852,800 | 2,851,520 | 2,000,365 |
| 10,000 x 20 | 5 (2) | 9.29 | 0.56 | 8.65 | 1.20 | 8.54 | 0.073 | 57,031,680 | 57,030,400 | 36,547,417 |
| 10,000 x 100 | 5 (2) | 40.24 | 0.56 | 43.94 | 2.45 | 72.95 | 0.327 | 285,153,280 | 285,152,000 | 181,671,873 |
| 10,000 x 100, 50 paths/shard | 4 (2) | 39.89 | 0.56 | 43.63 | 2.38 | 78.96 | 0.326 | 285,153,024 | 285,152,000 | 181,671,873 |
| 100,000 x 1 | 4 (2) | 5.40 | 0.71 | 6.69 | 1.14 | 5.34 | 0.032 | 28,057,920 | 28,056,896 | 13,307,936 |
| 100,000 x 1 | 4 (4) | 5.33 | 0.66 | 7.59 | 1.11 | 10.41 | 0.037 | 28,057,920 | 28,056,896 | 13,307,936 |

Reading the numbers:

- "Read by combine" is the bytes a distributed combine would have to transfer: the stored
  contributions less their `.npy` headers. They are 1.5 to 2.1 times the published result
  bytes (all 77 aggregate columns per block and path, against the written columns per path).
- The reduction itself is cheap (0.3 s for 285 MB). A combine costs about 1 s of fixed run
  overhead (input check, kernel load, writers) plus two digest passes over the contributions.
- On one machine, sharding does not speed the run up: the one-process kernel already uses
  every CPU, and in this series each worker process started its own 16 threads, so two or four
  workers oversubscribed the CPUs (summed shard compute 73 s against 40 s in one process).
  The value on one machine is recovery; speed needs several machines or shared threads.
- Each worker process carries about 2 to 3 s of fixed cost (start, input check, kernel load).

After this series, `work --processes N` gives each worker `cpu_count // N` Numba threads
unless `NUMBA_NUM_THREADS` is set (threads never change a bit). Second series (8 threads
per worker at 2 processes, 4 at 4; the lock was free but other workers' sessions were
active):

| Policies x paths | Shards (procs) | One job s | Split s | Work s | Combine s | Shard compute s (sum) | Combine reduce s | Stored (spill) bytes | Read by combine | Result bytes |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10,000 x 100, 50 paths/shard | 4 (2) | 39.48 | 0.55 | 45.01 | 2.25 | 76.36 | 0.308 | 285,153,024 | 285,152,000 | 181,671,873 |
| 100,000 x 1 | 4 (2) | 6.01 | 0.79 | 6.47 | 1.11 | 4.87 | 0.039 | 28,057,920 | 28,056,896 | 13,307,936 |
| 100,000 x 1 | 4 (4) | 5.32 | 0.64 | 6.65 | 0.96 | 8.71 | 0.031 | 28,057,920 | 28,056,896 | 13,307,936 |

Sharing the threads trims the four-process case (work 7.59 to 6.65 s) and leaves the others
within noise. On one machine the split run takes about as long as the one-process job plus
the fixed costs (split about 0.6 s, each worker 2 to 3 s, combine about 1 to 2 s): the CPU
work is the same and the one-process kernel already uses every CPU. Speed would have to come
from several machines; that was not tested.

## Races found and fixed

The two-process test failed about one run in two at first. The job log showed a second
worker starting attempt `a002` of a shard that had just succeeded; the duplicate was verified
as byte-identical (so nothing was published twice) but the worker spent its shard budget and
one shard stayed pending. Three causes, all fixed (8 of 8 repeats pass, no duplicate attempt):

1. A claim took "the next attempt number" from a fresh listing, so a worker acting on a stale
   status started a further attempt. Claims now name the exact attempt after the last one the
   worker saw (`claim_next(pid, after=n)`), which fails if anyone claimed since.
2. A shard's outcome is created before its attempt's own outcome; a reader between the two
   writes saw "no outcome, attempt succeeded" and took the shard as pending. The status reads
   the outcome again when an attempt has already ended.
3. Publication checked "is the result there?" and then "is the staging folder gone?"; another
   reader's rename between the two made the shard look lost. The destination is checked again
   once the source is gone. `avk.runs.jobs.service.publish` had the same order (a job could
   report its results missing while another reader published them) and got the same fix.

Observed once per few runs on Windows: two readers racing to publish the same shard both had
`os.rename` report success about 1 ms apart. The result folder was single and verified; only
the "result published" log line repeats.

The job layer's `work` still claims "the next attempt" for a whole job, so two concurrent
`resume` calls on an interrupted job can start two attempts (one then records `superseded`).
That is harmless and left as it was; passing `after=` there would make the second fail fast.

## Open problems

- Each worker process repeats the input check and kernel load (about 2 s for small books),
  so many small shards cost more than they save; shards should be large.
- The combine reads every contribution twice for digests and once for values.
- Contributions are `paths x aggregate columns x months x 8` bytes per block plus
  `paths x slices x policies x 8` bytes of slices. TERM has 77 aggregate columns (outputs plus
  ratio numerators and denominators) and 7 slices, so a 100,000-policy x 1,000-path x
  372-month run would store about 22.5 GB of partials and 5.6 GB of slices (decimal). An
  aggregate-only request stores no slices yet still stores every column's partials; storing
  only the columns the writers read would help large stochastic runs.
