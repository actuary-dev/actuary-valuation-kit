# Replay a job from a custodian snapshot

Start in the project root after the [Linux](../LINUX.md) or
[Windows](../WINDOWS.md) installation. This tutorial submits an invented valuation as a
[local job](../jobs.md), hands its input snapshot to another folder, replays it there, and
then shows a replay that fails because one byte of an input changed. The complete script is
[job_replay.py](job_replay.py):

```sh
uv run python docs/tutorials/job_replay.py work
```

## 1. Submit a job with a snapshot

```sh
uv run avk demo generate --product TERM --count 50 --seed 209 work/book
uv run avk job submit work/book/valuation.json --store work/jobs --snapshot work/custody
```

The job runs the valuation into its own attempt folder, writes a typed Parquet file beside
each CSV, verifies the inventory and publishes it to `work/jobs/jobs/<job_id>/result`. Because
of `--snapshot`, it also copies every input it read to `work/custody/<job_id>/`, with
`run.json` rewritten to point at the copies. The snapshot holds raw policy rows, so it
belongs to whoever is allowed to hold the inputs; the job's shareable manifest names the
inputs only by logical name and digest:

```sh
uv run avk job manifest <job_id> --store work/jobs --output manifest.json
```

## 2. Replay it somewhere else

Move the snapshot folder anywhere (another drive, another machine) and remove the original
book. The replay needs nothing else:

```sh
uv run avk job replay work/vault/<job_id> --store work/jobs
```

```text
job j20261208-061329-2a238d succeeded (attempt a001)
replay of job j20261208-061326-c22f64: inputs and results identical
```

The replay is a new job whose manifest has `replay_of` set to the original job ID. It
compares every input digest and every result digest with the original manifest. On another
platform the last bit of a result can differ; compare such tables with the parity
tolerances in `avk.testing.parity`.

## 3. A failing replay

Change a single byte of the snapshot's mortality table, for example the last digit of the
last rate in `work/vault/<job_id>/inputs/basis/mortality.csv`, and replay again:

```text
avk: JobError: Cannot replay job j20261208-061326-c22f64: input mortality differs from the
copy job j20261208-061326-c22f64 read
```

The replay refuses to run. The message names the logical input (`mortality`), never its
location. A removed copy reads `input mortality is missing from the snapshot`. The same
check on the original inputs is `avk job verify <job_id>`, which also reports a removed or
changed result file.
