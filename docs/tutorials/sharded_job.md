# Split a valuation and recombine it

Start in the project root after the [Linux](../LINUX.md) or
[Windows](../WINDOWS.md) installation. This tutorial runs an invented valuation as an
ordinary job, then as a [sharded job](../sharded-jobs.md) computed by two local worker
processes, loses one shard on purpose and recomputes it, and shows that the combined results
are the one-process job's bytes. The complete script is [sharded_job.py](sharded_job.py):

```sh
uv run python docs/tutorials/sharded_job.py work
```

## 1. The one-process reference

```sh
uv run avk demo generate --product TERM --count 3000 --seed 209 work/book
uv run avk job submit work/book/valuation.json --store work/jobs
```

## 2. Split the run

```sh
uv run avk job split work/book/valuation.json --store work/jobs --blocks-per-shard 1
```

```text
job j20261209-001838-991901 queued; 3 shard(s): 3 pending
  s0001 TERM paths 0-0 blocks 0-0 pending
  s0002 TERM paths 0-0 blocks 1-1 pending
  s0003 TERM paths 0-0 blocks 2-2 pending
compute them with: avk job work j20261209-001838-991901; then: avk job combine
```

The 3,000 policies make three logical blocks of 1,024 policies (the last one partial); with
one block per shard there are three shards. The split checks the inputs as `avk run` does and
records their digests, but projects nothing.

## 3. Two worker processes

```sh
uv run avk job work <job_id> --store work/jobs --processes 2
```

Each process claims shards one at a time through the job store and stores each block's
partial sums. `avk job shards <job_id> --store work/jobs` shows which process holds what.

## 4. Lose a shard

Delete `work/jobs/jobs/<job_id>/shards/s0002/result`. The combine now refuses and the job
stays queued:

```text
avk: JobError: Job j20261209-001838-991901 cannot be combined: shard s0002: its result is missing
```

`avk job shards` shows `s0002 lost`. Run `avk job work` again: only `s0002` is computed, its
new files are compared with the digests recorded when it first succeeded, and because they
are identical the result is restored.

## 5. Combine

```sh
uv run avk job combine <job_id> --store work/jobs
uv run avk job result <job_id> --store work/jobs
```

The combine adds every path's block partials in ascending global block order, as the
one-process run does, and then writes the results with the ordinary writers. The script
compares the digests of every CSV and Parquet result with the one-process job's and prints
`identical=True` for each, then the bytes stored and read:

```text
  TERM_Base_aggregate_output: identical=True
  TERM_Base_seriatim_output: identical=True
3 shards, 856,224 bytes of block contributions, 855,456 bytes read by the combine
PASS
```
