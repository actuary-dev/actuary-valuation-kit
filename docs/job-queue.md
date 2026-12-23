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

## Keep slots for a group

A capacity plan shares a lane's slots and memory between named groups, so that a
month-end close never waits behind a large batch. Without a plan the lanes work as
described above.

```json
{
  "schema": "avk.queue.capacity/1",
  "Priority_Step_Hours": 24.0,
  "Groups": {
    "close": {"Lane": "batch", "Reserved_Slots": 1, "Reserved_Memory_MiB": 3072.0, "Target_Wait_Minutes": 15.0},
    "studies": {"Lane": "batch", "Most_Slots": 2, "Most_Memory_MiB": 4096.0}
  }
}
```

```text
avk job queue limits --store jobs --interactive-memory 1024 --batch-slots 3 --batch-memory 8192
avk job queue plan plan.json --store jobs
avk job queue add close.json --store jobs --group close --priority 5 --memory 3072
avk job queue add study.json --store jobs --group studies --memory 2048
avk job queue work --store jobs --lane batch --wait
avk job queue work --store jobs --group close --wait
```

Here the batch lane has three slots. Study jobs use at most two. The third stays
free for the close, with 3072 MiB of the lane's memory, even while studies wait.

| Setting | Meaning |
|---|---|
| `Lane` | The lane whose slots the group uses. The default is batch. |
| `Reserved_Slots`, `Reserved_Memory_MiB` | Kept free for the group. The memory is kept only while a reserved slot is unused. |
| `Most_Slots`, `Most_Memory_MiB` | The most that the group's jobs use together. |
| `Target_Wait_Minutes` | A target that the report compares with. It does not change the order. |
| `Priority_Step_Hours` | A waiting job gains one priority step for each period of this length. The default is 24 hours. |

A job belongs to the group named when it is added, never to one guessed from a file
name. Jobs without a group share what the reservations leave. A plan is refused when
it reserves more than the lane has, and so is a change of the limits that would break
the plan. Each plan is kept as a numbered file in `queue/capacity`. The highest number
applies. `avk job queue plan --clear` returns to the lanes alone. A plan that drops a
group with unfinished jobs is refused.

**Order.** Jobs start by priority (0 to 9, higher first), then by the earliest start
deadline, then by age. Because waiting raises the priority without a limit, a job with
priority 0 passes new jobs with priority 9 after ten steps. A job that cannot start
holds back the later jobs in its lane, so that small jobs do not delay a large one for
ever. Two exceptions: a group at its own limit holds back only its own jobs, and a job
that fits in an unused reservation of its group may start ahead of the waiting job.

**Workers.** A reserved slot needs a worker to use it. Start as many workers as the lane
has slots, or give the group its own worker with `--group`. Such a worker runs only the
jobs of its group, and they keep their place in the order behind the jobs of the others.
So every group that has jobs needs a worker that takes them.

**Never admitted.** A job is refused, or held if the plan changed later, when it needs
more memory than its group or the reservations allow, or when its memory is unknown in
a lane with slots reserved for others.

A plan does not stop running jobs. After a change, a reserved slot becomes free when a
running job ends. Reserved memory is a share of the lane's limit. It does not hold the
computer's memory against other programs. Scheduled periods (`avk schedule`) and split
jobs run outside the queue, so a plan does not cover them.

## Report on the service

```text
avk job queue report --store jobs --since 2027-01-01 --until 2027-02-01
avk job queue report --store jobs --since 2027-01-01 --json
```

For the jobs that joined the queue in the period, the report shows per group the time
from joining to the first start, the time of each finished attempt, jobs not started,
missed start deadlines and each retry with the reason that the earlier start ended.
Times are the median, the 95th percentile and the longest. The 95th percentile is a
recorded value: with fewer than 20 jobs it equals the longest. The report also shows the
most slots in use at once and the average over the period, next to the last plan of the
period. Every figure comes from recorded times. An interrupted attempt has no recorded
end, so its slot use is left out and the number of such attempts is shown. The states
are those at the end of the period.

A retry never follows an error: a failed job is final. Only an attempt whose process
ended or stopped reporting is started again, up to the attempt limit.

## Read the states

| State | Meaning and action |
|---|---|
| `waiting` | The job is ready for a worker or is waiting for resources. Read its reason. Later jobs in the same lane wait behind the first job that cannot start, except as a capacity plan states. |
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
service. It does not coordinate workers on several computers or impose time limits
on a running job. Priorities need a capacity plan. Split jobs have their own workers.
Ordinary `avk job submit` still runs outside the queue. Behaviour with very
large books has not been measured.
