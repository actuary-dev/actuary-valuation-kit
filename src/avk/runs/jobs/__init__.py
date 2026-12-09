"""Local jobs: submit a run, follow it to one terminal state and read its typed results.

See `docs/jobs.md` for the store layout, the attempt protocol and the manifest.
"""

from avk.runs.jobs.records import Manifest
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

__all__ = [
    "AttemptStatus",
    "JobCancelled",
    "JobError",
    "JobReplay",
    "JobResult",
    "JobShards",
    "JobStatus",
    "JobVerification",
    "Manifest",
    "ShardStatus",
    "cancel",
    "combine",
    "list_jobs",
    "manifest",
    "replay",
    "result",
    "resume",
    "shards_status",
    "split",
    "status",
    "submit",
    "verify",
    "wait",
    "work",
]
