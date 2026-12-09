"""Split an invented 3,000-policy TERM valuation into shards, compute them in two local worker
processes, lose one shard and recompute it, then combine: the combined results are the bytes
of the same job run in one process."""

import shutil
import sys
from pathlib import Path

from avk.api import (
    JobError,
    combine_job,
    job_result,
    job_shards,
    split_job,
    submit_job,
    work_job,
)
from avk.demo.generate import generate

work = Path(sys.argv[1]).resolve()
store = work / "jobs"
run_file = generate(work / "book", "TERM", 3000, 209)

# 1. The reference: the same run as one ordinary job.
whole = submit_job(run_file, store=store)
print(f"one-process job {whole.job_id} {whole.state}")
assert whole.state == "succeeded", whole.error

# 2. Split it: three blocks of 1,024 policies, one block per shard. Nothing is projected yet.
split = split_job(run_file, store=store, blocks_per_shard=1)
for shard in split.shards:
    print(f"  {shard.shard_id}: policies of blocks {shard.blocks[0]} to {shard.blocks[1] - 1}")

# 3. Two local worker processes claim the shards through the job store.
worked = work_job(split.job_id, store=store, processes=2)
print(f"shards: {worked.counts()}")
assert worked.complete

# 4. Lose a shard's stored contribution: the combine refuses, the job stays queued.
shutil.rmtree(store / "jobs" / split.job_id / "shards" / "s0002" / "result")
try:
    combine_job(split.job_id, store=store)
except JobError as error:
    print(f"combine refused: {error}")
else:
    raise SystemExit("FAIL: a combine with a missing shard was accepted")

# 5. Work again: only the lost shard is computed, and kept because its bytes are identical.
restored = job_shards(split.job_id, store=store)
print(f"after the loss: {restored.counts()}")
assert work_job(split.job_id, store=store).complete

# 6. Combine, and compare every published file with the one-process job.
combined = combine_job(split.job_id, store=store)
print(f"combined job {combined.job_id} {combined.state}")
left, right = job_result(whole.job_id, store=store), job_result(split.job_id, store=store)
for entry in left.manifest.results:
    other = right.entry(entry.name)
    same = (entry.csv.sha256, entry.parquet.sha256) == (other.csv.sha256, other.parquet.sha256)
    print(f"  {entry.name}: identical={same}")
    assert same, entry.name
summary = right.manifest.shards
assert summary is not None
print(
    f"{summary.shards} shards, {summary.contribution_bytes:,} bytes of block contributions, "
    f"{summary.bytes_read:,} bytes read by the combine"
)
print("PASS")
