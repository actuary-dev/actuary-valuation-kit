"""Consistency checks shared by the job tests."""

import json
from pathlib import Path

from avk.runs.jobs.manifest import check_results
from avk.runs.jobs.records import Outcome
from avk.runs.jobs.store import Job, read, store_folder

TERMINAL_ATTEMPTS = {"succeeded", "failed", "cancelled", "superseded", "abandoned"}


def scan(folder: Path, marker: str) -> list[str]:
    """Files under `folder` whose bytes contain `marker`."""
    return [
        str(path)
        for path in folder.rglob("*")
        if path.is_file() and marker.encode() in path.read_bytes()
    ]


def consistent(job_id: str, store: Path) -> Outcome:
    """Exactly one terminal outcome, one consistent state per attempt, and a published,
    complete inventory only for a success."""
    job = Job(store_folder(store), job_id)
    outcome = read(job.outcome_path, Outcome)
    assert outcome is not None, "the job has no terminal outcome"
    status = job.status()
    assert status.state == outcome.state
    states = {attempt.attempt_id: attempt.state for attempt in status.attempts}
    assert set(states.values()) <= TERMINAL_ATTEMPTS, states
    succeeded = [a for a, s in states.items() if s == "succeeded"]
    if outcome.state == "succeeded":
        assert succeeded == [outcome.attempt_id]
        assert job.result.is_dir()
        assert check_results(job.result, outcome.manifest) == []
        published = json.loads((job.result / "manifest.json").read_text(encoding="utf-8"))
        assert published["attempt_id"] == outcome.attempt_id
    else:
        assert succeeded == []
        assert not job.result.exists()
    return outcome
