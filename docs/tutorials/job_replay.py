"""Run a job with a custodian snapshot, replay it from a new folder, then watch a one-byte
change in the snapshot stop the replay."""

import shutil
import sys
from pathlib import Path

from avk.api import JobError, job_result, replay_job, submit_job, verify_job
from avk.demo.generate import generate

work = Path(sys.argv[1]).resolve()
store, custody = work / "jobs", work / "custody"

# 1. Submit an invented 50-policy TERM valuation as a job, keeping a snapshot of its inputs.
run_file = generate(work / "book", "TERM", 50, 209)
job = submit_job(run_file, store=store, snapshot=custody)
print(f"job {job.job_id} {job.state}")
assert job.state == "succeeded", job.error
result = job_result(job.job_id, store=store)
for entry in result.manifest.results:
    print(f"  {entry.name}: {entry.rows} rows, sha256 {entry.csv.sha256[:12]}")
assert verify_job(job.job_id, store=store).ok

# 2. Hand the snapshot over: move it and remove the original book.
vault = work / "vault" / job.job_id
vault.parent.mkdir()
shutil.move(custody / job.job_id, vault)
shutil.rmtree(work / "book")
replay = replay_job(vault, store=store)
print(f"replay {replay.status.job_id} of {replay.original_job_id}: identical={replay.identical}")
assert replay.identical, replay.differences

# 3. The failing example: change one byte of the snapshot's mortality table.
mortality = vault / "inputs" / "basis" / "mortality.csv"
content = bytearray(mortality.read_bytes())
content[-2] = ord("1") if content[-2] != ord("1") else ord("2")
mortality.write_bytes(bytes(content))
try:
    replay_job(vault, store=store)
except JobError as error:
    print(f"replay refused: {error}")
    assert "input mortality differs" in str(error)
else:
    raise SystemExit("FAIL: the changed snapshot was replayed")
print("PASS: the relocated snapshot replays identically and a changed byte is refused")
