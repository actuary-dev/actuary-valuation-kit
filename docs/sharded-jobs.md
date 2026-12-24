# Sharded jobs

A sharded job splits one Valuation into pieces that local worker processes compute
separately, then combines them into the same results the job writes in one process, byte
for byte. A worker that dies loses only the shard it was computing; that shard is computed
again and nothing is counted twice.

Sharding is local: the shards, their workers and the combine share one [job store](jobs.md)
folder. The [sharded job tutorial](tutorials/sharded_job.md) runs a complete example. The
file formats are in the [job file reference](reference/job-files.md).

## Split, work, combine

```sh
avk job split valuation.json --store jobs --blocks-per-shard 8   # create the job; prints its ID
avk job work <job_id> --store jobs --processes 2                 # two local worker processes
avk job shards <job_id> --store jobs                             # each shard's state
avk job combine <job_id> --store jobs                            # publish the combined results
avk job result <job_id> --store jobs
```

The same in Python:

```python
from avk.api import combine_job, job_result, split_job, work_job

split = split_job("valuation.json", store="jobs", blocks_per_shard=8)
work_job(split.job_id, store="jobs", processes=2)
status = combine_job(split.job_id, store="jobs")
aggregate = job_result(split.job_id, store="jobs").table("TERM_Base_aggregate_output")
```

`split_job`, `work_job`, `job_shards` and `combine_job` mirror the commands. A combined job
is an ordinary job: `job_status`, `job_result`, `job_manifest`, `verify_job` and `cancel_job`
work on it as on any other.

## What a shard is

`avk job split` validates the run file exactly as `avk run` does, records each product's
projection layout and the SHA-256 digest of every input, and writes the shard plan. Nothing
is projected. A shard is one product, a range of paths and a range of whole logical blocks of
1,024 policies:

- `--blocks-per-shard` (default 8, that is 8,192 policies) cuts the book. Ranges start on
  block boundaries, so a block is never split between shards.
- `--paths-per-shard` cuts the scenario paths of a supplied scenario set by their position;
  the plan records the first and last path ID of each range and a digest of every path ID
  in order. By default a shard takes every path.

Shards are numbered `s0001`, `s0002`, ... in canonical order: products in run order, then
path ranges, then block ranges.

## How workers take shards

`avk job work` is one ordinary run (one input check, one compile) that takes shards one at a
time. For each shard it uses the same protocol as a job attempt: it creates the shard
attempt's `claim.json` exclusively, keeps a heartbeat, and writes into the attempt's own
staging folder. A shard that another live worker holds is skipped; a shard whose worker
ended, or stopped beating for `--stale-after` seconds, is marked abandoned and claimed again.
With `--processes N` the command starts N such workers and waits for them, giving each
`cpu_count // N` Numba threads unless `NUMBA_NUM_THREADS` is set; you can equally start
`avk job work` in several terminals. On one machine the projection already uses every CPU,
so shards add recovery rather than speed there. `--max-shards` stops each worker after that many
shards. Running `avk job work` again on a finished job does nothing.

Before projecting, a worker checks that the run still matches the plan: every input digest,
the kernel identity, the number of policies, paths and months, the path IDs and the output
columns. Any difference stops it with the names of what changed; the job stays queued.

A worker can project a shard in smaller path tiles. It writes each block's partials and
each tile's slices at their final offsets. The tile size changes neither the plan nor the
stored bytes. The worker flushes both files to disk before it records the contribution.

Each shard stores:

- `partials.npy`: float64 `(blocks, paths, aggregate columns, months)`, the partial sum of
  every logical block for every path, exactly as the one-process route computes it before
  adding blocks together. The aggregate columns include the numerators and denominators of
  book ratios such as reserves per policy; ratios are divided only after the combine.
- `slices.npy`: float64 `(paths, slices, policies)`, the per-policy values the seriatim file
  and product supplements read.
- `contribution.json`: the plan digest, the ranges, the input digests, the kernel identity,
  the worker's environment record and its fingerprint, the files' sizes and digests, and the
  seconds the shard took.

The shard's single outcome (`shards/<shard_id>/outcome.json`) is created exclusively, as a
job's is, and only then is the staging folder renamed to `shards/<shard_id>/result`.

## How the combine reproduces the one-process bytes

Floating-point addition is not associative, so a total per shard would not reproduce the
one-process total. The combine adds, for every path, every logical block's stored partial in
ascending global block order, the order the one-process route uses whatever the batch size,
thread count or path tile. It then runs the ordinary writers, so the aggregate, seriatim and
scenario summary files, their typed Parquet copies and the result digests are the one-process
job's. Shuffled completion, retries, the number of workers and the shard sizes change no bit.

The combine hashes each published array once before claiming the job. It checks the size
and modification time again when the attempt starts and repeats the digest check if either
has changed. It reads each array header and closes the file. For each product it orders
the contributions by first block once.

For each path tile the combine opens one contribution file at a time and reads only the
paths it needs. A fixed-size buffer holds several whole blocks when they fit, or part of
one block at a time. The combine reads policy slices directly into their places in the
tile. Small tiles stay in memory. Larger tiles use a temporary memory-mapped file that
the combine reuses across tiles and closes when the attempt ends.

`avk job combine` is the job's own attempt. It starts only when every shard can be combined;
otherwise it lists every problem and the job stays queued:

| Problem | Reported as |
|---|---|
| a shard not yet computed (a missing range) | `shard s0003 (paths 0 to 9, blocks 16 to 23) has no result yet` |
| a published result deleted or changed | `shard s0002: its result is missing`, `its partials.npy has changed since publication` |
| a result copied from another job or shard | `its contribution record differs from the committed one` |
| two attempts of a shard with different bytes | `attempt a002 computed different partials.npy (conflicting contributions)` |
| a plan with a gap or overlap | `TERM: 4 path-block cell(s) missing, first path 0 block 3` |
| workers in different environments | `the shards and this combine ran in 2 different environments` |

The combined manifest's `shards` entry records the plan digest, the number of shards, the
environment fingerprints, the bytes of stored contributions, the bytes the combine read and
the seconds spent computing and combining.

## Lost, retried and duplicate shards

- If the disk fills while a worker writes a contribution, free space and run
  `avk job work` again to retry the unfinished shard.
- A worker killed during a shard leaves an attempt without an outcome. The next `avk job work`
  marks it abandoned and computes the shard in a new attempt.
- A stalled worker that wakes after its shard was claimed again stops at its next block, or,
  if it had finished, finds the outcome taken and records its attempt as `superseded`.
- If a published result is deleted (or you delete a damaged one), the shard shows as `lost`.
  `avk job work` computes it again and compares the new files with the digests in the
  committed outcome. Identical bytes restore the result; different bytes record
  `shards/<shard_id>/conflict.json`, which blocks the combine. A conflict means the
  computation was not reproducible (a changed environment or input); investigate it and split
  a new job.

## Reuse unchanged shards

A correction to a few policies, or a new table for one product, leaves most shards as they were.
Name the earlier job and its unchanged results are taken instead of projected:

```sh
avk job split valuation.json --store jobs --reuse <earlier_job_id>   # repeat --reuse for more jobs
```

In Python, pass `split_job(..., reuse=[earlier_job_id])`. Nothing is reused unless you ask.

**When a shard counts as unchanged.** Each shard records a digest of every array its kernel read:
the policies, each table, the parameters of each basis, the curves, the scenario paths and the
requested outputs. It adds the formulas, the engine source and the environment. A result is taken
only when all of them are equal, so it is the same computation. Input files, mappings and settings
have already done their work by then: any of them that changes a number the kernel reads makes the
shard new, and one that does not (a renamed policy, other percentiles) does not.

**What is checked.** The earlier job must have been split and combined. The worker copies the
result and checks the digest of the copy. A result that is missing or changed is not used, and the
shard is projected.

**What you see.** `avk job shards` shows for each shard the job it was reused from, or what had
changed:

```text
s0001 TERM paths 0-0 blocks 0-7 succeeded; reused from j20261223-024702-378f9a
s0002 TERM paths 0-0 blocks 8-15 succeeded; not reused: policies, table mortality
```

The manifest's `shards` entry holds the same: `reused` names the earlier job and shard and the job
that projected the result; `recomputed` lists what changed.

**What to expect:**

- A new valuation date changes every policy, so nothing is reused from the month before. Reuse helps
  when the same valuation is run again after a correction.
- Shards are ranges of the book in file order. Put new policies at the end: one inserted at the top
  moves every policy after it, and all those shards are projected again.
- Keep `--blocks-per-shard` and `--paths-per-shard` the same. Smaller shards reuse more.
- An update of the engine makes every earlier result unusable, even when no formula changed.
- The inputs are still read and checked in full, and the combine still reads every shard.

## Environments

Every contribution records the environment its worker ran in: the engine version, Python,
Numba, llvmlite and its LLVM, NumPy, the operating system, the machine, the CPU target and
features the kernels were compiled for, the backend, float64 precision and that fastmath is
off. The kernel identity of each product is checked separately and must always match the
plan.

Byte-identical results are promised only when every worker and the combining process share
one environment fingerprint. A combine over mixed fingerprints is refused unless a
qualification record lists all of them:

```json
{
  "schema": "avk.shard-qualification/1",
  "environments": ["<fingerprint>", "<fingerprint>"],
  "reference": "single-environment float64 run used for the qualification",
  "note": "who compared what, with which tolerances"
}
```

```sh
avk job combine <job_id> --store jobs --qualification qualification.json
```

The record is kept with the job (`shards/qualification.json`) and the manifest marks the
combine as `qualified`. Qualifying a mixed set is the maintainer's comparison of a sharded run
against a one-environment float64 reference with the parity tolerances in
`avk.testing.parity`: exact identifiers and row order, equal null and NaN masks, and the
tolerances on every value and on path-level tail statistics. AVK does not perform that
comparison for you; the record states that it was done.

## Limits

- Only Valuation run files without `Cases` can be split. The per-policy-month file
  (`Output_seriatim_cf_flag` 1) and product grid reports (some PARTICIPATING reports) need
  every policy-month grid and are refused at split time; run such files as one job.
- Shards are local: one store folder on one machine (or a shared folder). There is no remote
  storage or scheduler.
- Stored contributions take about `paths x aggregate columns x months x 8` bytes per block,
  so a large stochastic run needs disk for them; nothing is deleted automatically.
