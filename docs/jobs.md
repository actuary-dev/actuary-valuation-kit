# Local jobs

A job wraps one run so that you can submit it, follow it to a single terminal state, and
read the same typed results again after a restart. The run itself is the ordinary `avk run`:
the same projection, the same CSV files, byte for byte. A job adds:

- a job ID per submission and an attempt ID per attempt, each attempt in its own staging
  folder;
- one terminal outcome (`succeeded`, `failed` or `cancelled`), even when cancellation races
  completion or a restarted attempt runs beside a stalled one;
- a typed Parquet copy beside every CSV result, labelled with schema metadata;
- a shareable manifest without local paths, credentials or policy rows;
- verification of the published results and of the inputs the job read;
- an optional custodian snapshot of the inputs, for replay on another folder or machine.

To split one run across local worker processes and combine it byte-identically, see
[sharded jobs](sharded-jobs.md).

The [replay tutorial](tutorials/job_replay.md) walks through a job, its snapshot and a
failing replay. The file formats are in the [job file reference](reference/job-files.md).

## Commands

```sh
avk job submit valuation.json --store jobs            # run here, print the final state
avk job submit valuation.json --store jobs --detach   # run in a background process
avk job status <job_id> --store jobs --wait           # follow it to a terminal state
avk job status --store jobs                           # every job and its state
avk job cancel <job_id> --store jobs --wait 60
avk job result <job_id> --store jobs                  # the published result folder
avk job manifest <job_id> --store jobs --output manifest.json
avk job verify <job_id> --store jobs                  # results and inputs unchanged?
avk job resume <job_id> --store jobs                  # next attempt after a crash
avk job submit valuation.json --store jobs --snapshot custody
avk job replay custody/<job_id> --store jobs
```

The store defaults to `AVK_JOB_STORE`, else `./avk-jobs`. `submit`, `resume`, `result`,
`verify` and `replay` exit with 1 when the job did not succeed, verification found a problem
or a replay differs. Failures are printed on standard error without local paths.

The same operations in Python:

```python
from avk.api import job_result, submit_job, verify_job

status = submit_job("valuation.json", store="jobs")
print(status.state, [(a.attempt_id, a.state) for a in status.attempts])
result = job_result(status.job_id, store="jobs")
aggregate = result.table("TERM_Base_aggregate_output")  # a typed polars frame
assert verify_job(status.job_id, store="jobs").ok
```

`submit_job`, `resume_job`, `job_status`, `list_jobs`, `wait_job`, `cancel_job`,
`job_result`, `job_manifest`, `verify_job` and `replay_job` mirror the commands. A failed
or cancelled job is a returned state; `job_result` raises `JobError` for it. The optional
`progress` callback receives `claimed`, `stage` and `table` events.

Jobs run Valuation, Sensitivities, StressCapital and IFRS17 run files. The run-only options
`--diagnostics` and `--write-policy-capital` are not offered for jobs.

## States

| Job state | Meaning |
|---|---|
| `queued` | submitted; no attempt has started |
| `running` | the latest attempt holds a local lease or passes the process and heartbeat checks |
| `interrupted` | the latest attempt's process ended without an outcome; `resume` it |
| `succeeded` | an attempt published a verified inventory |
| `failed` | an attempt failed; `error` says why, without paths |
| `cancelled` | cancelled before or during an attempt; nothing was published |

Every attempt ends in exactly one of `succeeded`, `failed`, `cancelled`, `superseded`
(another party ended the job first; its work is not published) or `abandoned` (its process
ended or stopped beating; a later worker marked it).

## How an attempt runs

Store layout:

```text
<store>/jobs/<job_id>/job.json            the submission (private: local paths)
<store>/jobs/<job_id>/job.log             events, without paths or setting values
<store>/jobs/<job_id>/cancel.json         a cancellation request
<store>/jobs/<job_id>/outcome.json        the single terminal outcome
<store>/jobs/<job_id>/result/             the published results and manifest.json
<store>/jobs/<job_id>/attempts/a001/      claim.json, heartbeat, abandoned.json,
                                          outcome.json, sources.json, staging/
```

1. **Claim.** A worker takes the next attempt number by creating `claim.json` (process ID,
   host, time, token) exclusively. The worker links the complete record into place, or
   renames it under a lock where the volume has no hard links. Of two workers, one claims and the other
   reports that the job is running.
2. **Liveness.** A local attempt holding its lease stays running even after sleep.
   Otherwise an attempt is abandoned when its local process ends or its heartbeat is older than
   `--stale-after` seconds (default 300, covering other hosts and reused process IDs). A
   restarted worker marks it with `abandoned.json` before claiming the next attempt.
3. **Run.** The run writes into the attempt's `staging` folder. Before every table, after
   every batch and at every run stage, the worker checks for a cancellation request, a
   terminal outcome or an abandonment mark of its own attempt, and stops there. A valuation
   opens its projection tables together and writes them batch by batch, so a request during
   projection stops at the next batch, and tables already open are not reopened; tables
   written one after another stop before the next one is created. Either way nothing from a
   cancelled attempt is published.
4. **Verify.** Every result the run reported must exist in staging with its typed copy and
   row count. Any other file, except the run's audit files, fails the attempt. The job counts
   bytes and computes SHA-256 while writing the CSV and Parquet. Inventory reuses those
   digests when the recorded sizes match and reads the file to hash it otherwise.
5. **Commit.** After a last check for a cancellation request the worker creates
   `outcome.json` exclusively. Whoever creates it first (this worker, another attempt, or a
   canceller that found no live attempt) decides the job; every other party reads and adopts
   it. A request that arrives after the last check is too late: the job succeeds and keeps
   `cancel_requested`.
6. **Publish.** Only the attempt named in a succeeded outcome renames its staging folder to
   `result`. A crash between commit and rename is completed by the next reader. A killed
   attempt's verified staging folder is never published.

## Typed results

Each CSV result has a Parquet file of the same name. In copies written from the run's
frames, policy identifiers are text (including leading zeros), integer keys are int64, and
float64 values retain their bits. The CSV writes both NaN (an undefined numeric value) and
null (an inapplicable or missing value) as blanks. The Parquet copy preserves the
distinction, and the manifest records the `nans` and `nulls` counts in each column. Treat
NaN and null as missing to compare the typed copy with a CSV read with blanks as missing
and identifiers as text. The run fails if a typed copy and its CSV hold different numbers of
rows.

The Parquet schema metadata key `avk` records `schema_version`, `table`, `run_type`,
`product` and `scenario`. It holds no job ID, so equal results give byte-equal files. A
table written outside the sink, such as `cases_impact.csv`, is labelled
`"typed_from": "csv"`. Two bounded passes over the CSV settle its column types and write
Parquet row groups. Blank fields read as null because the CSV has already lost the
distinction between null and NaN.

`JobResult.tables()` returns table descriptors from the manifest. Use
`verify_table(table)` to check a descriptor against the Parquet's size, SHA-256, row count,
schema and labels. Then `result.open_table(table.name, columns=[...], batch_rows=65536)`
streams the requested columns as Polars frames. A catalogue can use
`copy_table(table, destination)` to create a file with the same Parquet bytes and check the
SHA-256 in a single copy pass. `result_index(store)` lists the published tables across jobs
and reports unreadable job records in its `problem` column. The `finished_at` column holds
ISO 8601 timestamps in UTC.

## The shareable manifest

`result/manifest.json` (and `avk job manifest`) records the job and attempt IDs, the engine
and library versions, a digest of the engine's source, each product's kernel identity, a run
summary (run type, valuation date, projection term, products, scenario IDs), each logical
input's SHA-256, the result files by scenario ID, each result's sizes, digests, rows and
column types, and the timings.

Inputs are named logically: tables by their table name, the table list as `Tables`, the
scenario index as `Scenarios`, the run file as `run_file`, and other referenced files as
`file:<path relative to the run file's folder>`. Local locations stay in the private
`sources.json` of the attempt. Errors in the manifest, the outcome, the job log and command
output replace known locations with their logical names (`<input:mortality>`,
`<attempt>`, `<run file>`), other absolute paths with `<path>`, and credentials in URLs or
`password=` text with `***`. A rejected setting is named by its field, never its value.

## Verification and replay

`avk job verify` re-hashes the published results and the inputs at their private locations.
Each problem names the result file or the logical input:

```text
result TERM_Base_seriatim_output.parquet is missing
input policies_term has changed since job j20261207-101500-3f9a1c read it
```

`--snapshot <custodian folder>` copies every input the job read into
`<custodian folder>/<job_id>/` after a successful run, with a rewritten `run.json` whose input
paths are relative to the snapshot. The copy holds raw policy rows: it is private to the
custodian and never part of the manifest. The folder can be moved whole. `avk job replay`
checks every copy against its recorded digest, runs it as a new job (`replay_of` names the
original) and compares input and result digests with the original manifest. Results computed
on another platform can differ in the last bit; compare those tables with the parity
tolerances in `avk.testing.parity` rather than by digest.

If a job stops after publishing its snapshot, the retry can reuse it after validating
the copied inputs and portable run file against the retry's inputs.

## Governed and research jobs

`avk job submit run.json --governed --basis be --register approvals` checks the run file's
assumption set against the approval register first and refuses an unapproved, revoked or
superseded set before any job exists; `--research` runs any set. Either way the manifest
holds a `governance` label: the mode, the set's digest and version, its status and the
approval in force at submission. `avk job replay <snapshot> --register approvals` prints
the original decision beside the set's approval now. See the
[operator guide](operator.md#assumption-sets-and-approvals).

## Retention

Nothing is deleted automatically: abandoned, superseded and failed attempts keep their
staging folders for diagnosis, and snapshots stay with their custodian. Remove a job by
deleting `jobs/<job_id>` once no worker runs it. The retention policy is not yet decided.

For monthly deliveries and restatements, see [scheduled runs](scheduled-runs.md).

For admission and local workers, see the [job queue](job-queue.md).
