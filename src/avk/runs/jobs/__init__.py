"""Local jobs: submit a run, follow it to one terminal state and read its typed results.

See `docs/jobs.md` for the store layout, the attempt protocol and the manifest.
"""

from avk.runs.jobs.queue import (
    Admission,
    LaneLimits,
    QueueEntry,
    QueueEntryStatus,
    QueueLanes,
    QueueLaneStatus,
    QueueLimits,
    QueueStatus,
    admit,
    enqueue,
    enqueue_job,
    queue_limits,
    queue_status,
    requeue,
    set_queue_limits,
    work_queue,
)
from avk.runs.jobs.records import Manifest
from avk.runs.jobs.schedule import (
    PeriodStatus,
    ScheduleStatus,
    advance,
    period_status,
    restate,
    retry,
    schedule_status,
)
from avk.runs.jobs.service import (
    JobCancelled,
    JobReplay,
    JobResult,
    JobVerification,
    cancel,
    list_jobs,
    manifest,
    replay,
    result,
    resume,
    status,
    submit,
    verify,
    wait,
)
from avk.runs.jobs.shards import JobShards, ShardStatus, combine, shards_status, split, work
from avk.runs.jobs.store import AttemptStatus, JobError, JobStatus
from avk.runs.jobs.tables import JobTable, copy_table, result_index, verify_table

advance_schedule = advance
restate_period = restate
retry_period = retry

__all__ = [
    "Admission",
    "LaneLimits",
    "QueueEntry",
    "QueueEntryStatus",
    "QueueLaneStatus",
    "QueueLanes",
    "QueueLimits",
    "QueueStatus",
    "admit",
    "enqueue",
    "enqueue_job",
    "queue_limits",
    "queue_status",
    "requeue",
    "set_queue_limits",
    "work_queue",
    "PeriodStatus",
    "ScheduleStatus",
    "advance",
    "advance_schedule",
    "period_status",
    "restate",
    "restate_period",
    "retry",
    "retry_period",
    "schedule_status",
    "AttemptStatus",
    "JobCancelled",
    "JobError",
    "JobReplay",
    "JobResult",
    "JobShards",
    "JobStatus",
    "JobTable",
    "JobVerification",
    "Manifest",
    "ShardStatus",
    "cancel",
    "combine",
    "copy_table",
    "list_jobs",
    "manifest",
    "replay",
    "result",
    "result_index",
    "resume",
    "shards_status",
    "split",
    "status",
    "submit",
    "verify",
    "verify_table",
    "wait",
    "work",
]
