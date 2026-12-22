# Local job queue

Use the interactive lane for small runs that need a short turnaround. Use the
batch lane for large books. Each lane has its own slots and memory allowance.
Both lanes share the computer's free memory and the free space on the store's
disk. Run all workers for a store on one computer.

## Set limits

Without a limits file, each lane has one slot. Interactive gets a quarter of
total memory and batch gets half. If total memory is unknown, set both memory
limits explicitly.

```text
avk job queue limits --store jobs
avk job queue limits --store jobs --interactive-slots 2 --interactive-memory 1024 --batch-slots 1 --batch-memory 4096
```

The command writes `queue/limits.json` under the store. The two memory limits
must fit in total memory. Set limits that leave room for the operating system
and other programs.

## Add jobs and run workers

```text
avk job queue add valuation.json --store jobs --lane interactive --memory 512 --disk 1024
avk job queue add close.json --store jobs --memory 3072 --start-by 2027-01-31T23:00:00Z
avk job queue status --store jobs
avk job queue status --store jobs --json --finished
avk job queue work --store jobs --lane interactive --wait
avk job queue work --store jobs --lane batch
```

For memory and disk, the queue takes the larger of the declaration and the
corresponding run-file budget. When neither is given, that need is unknown.
Interactive jobs must declare memory or have a run-file memory budget. A batch
job with unknown memory must have the batch lane to itself. A job whose memory
need exceeds its lane limit is refused.

A declared need is a promise. The queue checks it at admission and does not
enforce memory use during a run. A run-file `Memory_Budget_MiB` makes the run
check its estimate and size its tiles within that budget.

Each worker runs one child process at a time. Start more workers to use more
slots. Use `--wait` to poll when no job can start. Without it a worker exits when
no job can start. The command exits with 1 if a job it ran has not succeeded by then.
An interrupted attempt can be retried up to the attempt limit, which defaults to
two. Failed jobs are final. Use the usual `avk job cancel` command to cancel.

## Read the states

| State | Meaning and action |
|---|---|
| `waiting` | The job is ready for a worker or is waiting for resources. Read its reason. Later jobs in the same lane wait behind the first job that cannot start. |
| `running` | A worker reserved the job or its child is running. Use `avk job status` to follow an attempt. |
| `held` | The memory need exceeds the current lane limit or the job has used its allowed attempts. Raise the lane limit or use `avk job queue requeue JOB_ID --store jobs` to allow one more attempt. |
| `expired` | The start deadline passed before the job began. A worker cancels the job. The deadline does not apply to a retry. Add a new job with a new deadline if it is still needed. |
| `finished` | The job succeeded, failed or was cancelled. Use `--finished` to show these entries. Use `avk job status` for the outcome. |

Use an ISO deadline with a UTC offset. A deadline with no offset uses local
time. When a submission leaves a job without a queue entry, use the Python
`enqueue_job(job_id, store=...)` API to add it with the intended declarations.
Admission and a manual attempt claim are serialized, so an existing manual
attempt counts toward the queue limit. Workers skip damaged queue records so
other jobs in either lane can continue.

## Run from a scheduler

For Windows Task Scheduler, set a recurring trigger and run this action with
the environment's `avk.exe`. Set the executable location and `AVK_JOB_STORE`
for the scheduled task.

```text
avk.exe job queue work --lane batch
```

A cron entry can run a worker every five minutes. Set `PATH` so cron can find
the installed `avk`. Set `AVK_JOB_STORE` to the store's absolute path.

```cron
*/5 * * * * avk job queue work --lane batch
```

The queue uses local files and worker processes. It has no daemon or network
service. It does not coordinate workers on several computers, assign priorities
or impose time limits on a running job. Split jobs have their own workers.
Ordinary `avk job submit` still runs outside the queue. Behaviour with very
large books has not been measured.
