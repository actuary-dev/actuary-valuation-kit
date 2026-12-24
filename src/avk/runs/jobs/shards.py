"""Sharded jobs: one reproducible Valuation split across local worker processes and combined
into the bytes the one-process run writes.

Store layout under `jobs/<job_id>/`, beside the ordinary job files::

    shards/plan.json                  the shard plan, written with the job
    shards/split/                     the planning pass's run record
    shards/qualification.json         an accepted set of mixed environments (optional)
    shards/<shard_id>/attempts/<a>/   claim.json, heartbeat, abandoned.json, outcome.json,
                                      staging/ (the attempt's contribution)
    shards/<shard_id>/outcome.json    the shard's single outcome (created exclusively)
    shards/<shard_id>/result/         contribution.json, partials.npy, slices.npy
    shards/<shard_id>/conflict.json   a later attempt that computed different bytes
    workers/<worker>/                 each worker run's audit files

A shard is a product, a range of global path indices and a range of whole logical blocks of
1,024 policies. A worker is one ordinary run (one input gate, one compile) that takes shards
one at a time through the job store's claim mechanism, projects each, and stores every
block's partial sums and the policies' slices. A shard's outcome is created exclusively, so
a lost worker's shard is computed again without publishing two results; a second result is
compared byte for byte with the first and is kept only as a verified duplicate.

The combine is the job's own attempt: the ordinary Valuation runs with its projection taken
from the contributions, each path's blocks added in ascending global block order, as the
one-process route adds them. Its results are typed, verified and published like any job's.
"""

import errno
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import ExitStack, contextmanager, suppress
from dataclasses import dataclass
from importlib.metadata import version as package_version
from io import BufferedReader, FileIO
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import IO, Any, Literal

import numpy as np
import numpy.typing as npt

from avk.model.emit.common import BLOCK
from avk.model.executor import PathTile, Projection
from avk.runs.build import build_identity
from avk.runs.config import load_run_config
from avk.runs.jobs import service
from avk.runs.jobs.manifest import digest, engine, input_names, logical_inputs
from avk.runs.jobs.records import (
    AttemptOutcome,
    Conflict,
    Contribution,
    Environment,
    FileDigest,
    InputEntry,
    JobFile,
    Outcome,
    Qualification,
    Ratio,
    ReusedShard,
    ShardOutcome,
    ShardPlan,
    ShardProduct,
    ShardRange,
    ShardSummary,
    Slice,
    Work,
)
from avk.runs.jobs.reuse import Earlier, copy_verified, source_of, work_record
from avk.runs.jobs.store import (
    DEFAULT_STALE_AFTER,
    Attempt,
    AttemptStatus,
    Claimable,
    Heartbeat,
    Job,
    JobError,
    JobStatus,
    create_exclusive,
    new_job_id,
    now,
    read,
    store_folder,
    write_atomic,
)
from avk.runs.partition import BlockProjector, InputDigester, ProductLayout, partitioned
from avk.runs.resources import READ_BYTES, SLICE_MEMORY, Sharding, planning_shards
from avk.runs.scratch import ScratchArray
from avk.runtime.errors import ConfigError, FormulaError, InputError, KernelError
from avk.runtime.progress import ACTIVE as AUDIT
from avk.runtime.progress import error_text

Array = npt.NDArray[np.float64]
Progress = Callable[[dict[str, Any]], None] | None

PARTIALS = "partials.npy"
SLICES = "slices.npy"
CONTRIBUTION = "contribution.json"
DEFAULT_BLOCKS_PER_SHARD = 8
OPEN_FILES = 1

Verified = dict[Path, tuple[str, int, int]]  # digest, bytes and modification time in ns
_SHARD_ID = re.compile(r"s\d{4,}")

ShardState = str  # pending, running, abandoned, succeeded, lost, conflict, failed, cancelled


# ---------------------------------------------------------------------------- the store


class Shard(Claimable):
    """One shard of a job: its attempts, its single outcome and its published result."""

    def __init__(self, job: Job, shard_id: str) -> None:
        if not _SHARD_ID.fullmatch(shard_id):
            raise JobError(f"Not a shard ID: {shard_id!r}")
        self.job = job
        self.id = shard_id
        self.job_id = job.id
        self.shard_id = shard_id
        self.folder = job.folder / "shards" / shard_id
        self.outcome_path = self.folder / "outcome.json"
        self.conflict_path = self.folder / "conflict.json"
        self.result = self.folder / "result"

    def outcome(self) -> ShardOutcome | None:
        return read(self.outcome_path, ShardOutcome)

    def conflict(self) -> Conflict | None:
        return read(self.conflict_path, Conflict)


def _plan_path(job: Job) -> Path:
    return job.folder / "shards" / "plan.json"


def _qualification_path(job: Job) -> Path:
    return job.folder / "shards" / "qualification.json"


def read_plan(job: Job) -> ShardPlan | None:
    """The job's shard plan, or None for a job that was not split."""
    return read(_plan_path(job), ShardPlan)


def _require_plan(job: Job) -> ShardPlan:
    plan = read_plan(job)
    if plan is None:
        raise JobError(f"Job {job.id} was not split into shards")
    return plan


def _rename(source: Path, destination: Path) -> bool:
    """Move a finished staging folder into place; True only if this call moved it."""
    for attempt in range(40):
        try:
            os.rename(source, destination)
            return True
        except OSError:
            if destination.is_dir() or not source.exists():
                return False  # another reader moved it, or there is nothing to move
            time.sleep(0.05 * min(attempt + 1, 10))  # a scanner may hold a new file briefly
    raise JobError(f"Cannot publish {destination.parent.name}: the folder cannot be moved")


def publish_shard(shard: Shard) -> Path | None:
    """Complete the publication of a succeeded shard (idempotent); None if its result is
    gone and must be computed again."""
    outcome = shard.outcome()
    if outcome is None or outcome.state != "succeeded":
        return None
    if shard.result.is_dir():
        return shard.result
    if _rename(shard.attempt(outcome.attempt_id).staging, shard.result):
        shard.job.log(f"shard {shard.id} attempt {outcome.attempt_id} result published")
    return shard.result if shard.result.is_dir() else None


# ---------------------------------------------------------------------------- environment


def environment(backend: str) -> Environment:
    """This process's execution environment, as far as it can change a floating-point bit."""
    import llvmlite  # type: ignore[import-untyped]
    import llvmlite.binding as llvm  # type: ignore[import-untyped]
    import numba

    return Environment(
        engine=package_version("actuary-valuation-kit"),
        python=f"{platform.python_implementation()} {platform.python_version()}",
        numba=numba.__version__,
        llvmlite=llvmlite.__version__,
        llvm=".".join(str(part) for part in llvm.llvm_version_info),
        numpy=np.__version__,
        os=f"{platform.system()} {platform.release()}",
        machine=platform.machine(),
        cpu=getattr(numba.config, "CPU_NAME", None) or llvm.get_host_cpu_name(),
        cpu_features=getattr(numba.config, "CPU_FEATURES", None)
        or llvm.get_host_cpu_features().flatten(),
        backend=backend,
    )


def fingerprint(record: Environment) -> str:
    text = json.dumps(record.model_dump(mode="json"), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


# ---------------------------------------------------------------------------- the plan


def _ids_digest(ids: Sequence[str]) -> str:
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()


def product_record(layout: ProductLayout) -> ShardProduct:
    return ShardProduct(
        kernel_identity=layout.kernel_identity,
        policies=layout.policies,
        paths=layout.paths,
        months=layout.months,
        blocks=layout.blocks,
        scenarios_sha256=_ids_digest(layout.scenarios),
        aggregate=list(layout.aggregate),
        ratios=[
            Ratio(output=output, numerator=num, denominator=den, sign=sign)
            for output, num, den, sign in layout.ratios
        ],
        slices=[Slice(column=column, step=step) for column, step in layout.slices],
    )


_LAYOUT_FIELDS = {
    "kernel_identity": "the kernel identity",
    "policies": "the number of policies",
    "paths": "the number of paths",
    "months": "the projection term",
    "blocks": "the number of blocks",
    "scenarios_sha256": "the path IDs",
    "aggregate": "the aggregate columns",
    "ratios": "the book ratios",
    "slices": "the per-policy slices",
}


def _layout_differences(code: str, planned: ShardProduct, layout: ProductLayout) -> list[str]:
    actual = product_record(layout)
    return [
        f"{code}: {label} differs from the plan"
        for name, label in _LAYOUT_FIELDS.items()
        if getattr(planned, name) != getattr(actual, name)
    ]


def _input_differences(
    planned: Mapping[str, InputEntry], read_now: Mapping[str, InputEntry]
) -> list[str]:
    found = []
    for name in sorted(set(planned) | set(read_now)):
        if name not in read_now:
            found.append(f"input {name} was not read")
        elif name not in planned:
            found.append(f"input {name} is not in the plan")
        elif planned[name].sha256 != read_now[name].sha256:
            found.append(f"input {name} has changed")
    return found


def cut(
    layouts: Mapping[str, ProductLayout], blocks_per_shard: int, paths_per_shard: int | None
) -> list[ShardRange]:
    """The shards of each product in canonical order: products in run order, then path
    ranges, then block ranges, all ascending."""
    if blocks_per_shard < 1 or (paths_per_shard is not None and paths_per_shard < 1):
        raise JobError("blocks per shard and paths per shard must be positive")
    shards: list[ShardRange] = []
    for code, layout in layouts.items():
        step = paths_per_shard or layout.paths
        for first_path in range(0, layout.paths, step):
            stop_path = min(layout.paths, first_path + step)
            for first in range(0, layout.blocks, blocks_per_shard):
                stop = min(layout.blocks, first + blocks_per_shard)
                shards.append(
                    ShardRange(
                        shard_id=f"s{len(shards) + 1:04d}",
                        product=code,
                        paths=(first_path, stop_path),
                        path_ids=(layout.scenarios[first_path], layout.scenarios[stop_path - 1]),
                        blocks=(first, stop),
                        policies=(first * BLOCK, min(layout.policies, stop * BLOCK)),
                    )
                )
    return shards


def _coverage(code: str, product: ShardProduct, ranges: list[ShardRange]) -> list[str]:
    """Count gaps and overlaps at range boundaries without a paths-by-blocks array."""
    changes: dict[int, list[tuple[int, int]]] = {0: [], product.paths: []}
    for shard in ranges:
        p0, p1 = shard.paths
        b0, b1 = shard.blocks
        changes.setdefault(p0, []).extend(((b0, 1), (b1, -1)))
        changes.setdefault(p1, []).extend(((b0, -1), (b1, 1)))

    # Between two path boundaries every path has the same block coverage.
    edges: dict[int, int] = {}
    counts = {"missing": 0, "covered more than once": 0}
    first: dict[str, tuple[int, int]] = {}
    for start, stop in pairwise(sorted(changes)):
        for block, change in changes[start]:
            edges[block] = edges.get(block, 0) + change
            if not edges[block]:
                del edges[block]
        owners = 0
        left = 0
        for right in sorted(edges.keys() | {product.blocks}):
            if owners != 1 and left < right:
                label = "missing" if owners == 0 else "covered more than once"
                counts[label] += (stop - start) * (right - left)
                first.setdefault(label, (start, left))
            owners += edges.get(right, 0)
            left = right
    return [
        f"{code}: {count} path-block cell(s) {label}, first path "
        f"{first[label][0]} block {first[label][1]}"
        for label, count in counts.items()
        if count
    ]


def check_plan(plan: ShardPlan) -> list[str]:
    """Problems with a plan's ranges: each product's paths x blocks must be covered exactly
    once by whole, aligned shards, named in canonical order."""
    problems: list[str] = []
    if plan.block_size != BLOCK:
        problems.append(f"the plan uses blocks of {plan.block_size} policies, not {BLOCK}")
    ids = [shard.shard_id for shard in plan.shards]
    if ids != [f"s{n:04d}" for n in range(1, len(ids) + 1)]:
        problems.append("shard IDs are not numbered in order")
    cover: dict[str, list[ShardRange]] = {code: [] for code in plan.products}
    for shard in plan.shards:
        product = plan.products.get(shard.product)
        if product is None:
            problems.append(f"shard {shard.shard_id}: product {shard.product} is not in the plan")
            continue
        (p0, p1), (b0, b1) = shard.paths, shard.blocks
        if not (0 <= p0 < p1 <= product.paths and 0 <= b0 < b1 <= product.blocks):
            problems.append(f"shard {shard.shard_id}: its range lies outside {shard.product}")
            continue
        if shard.policies != (b0 * BLOCK, min(product.policies, b1 * BLOCK)):
            problems.append(f"shard {shard.shard_id}: its policies are not its blocks' policies")
        cover[shard.product].append(shard)
    for code, ranges in cover.items():
        problems.extend(_coverage(code, plan.products[code], ranges))
    return problems


# ---------------------------------------------------------------------------- statuses


@dataclass(frozen=True)
class ShardStatus:
    shard_id: str
    product: str
    paths: tuple[int, int]
    blocks: tuple[int, int]
    state: ShardState
    attempts: tuple[AttemptStatus, ...] = ()
    detail: str | None = None
    bytes: int | None = None
    seconds: float | None = None
    reused_from: str | None = None  # the job whose result the shard took
    changed: tuple[str, ...] = ()  # why it did not, when reuse was asked for

    def as_dict(self) -> dict[str, Any]:
        return {
            "shard_id": self.shard_id,
            "product": self.product,
            "paths": list(self.paths),
            "blocks": list(self.blocks),
            "state": self.state,
            "detail": self.detail,
            "bytes": self.bytes,
            "seconds": self.seconds,
            "reused_from": self.reused_from,
            "changed": list(self.changed),
            "attempts": [
                {"attempt_id": a.attempt_id, "state": a.state, "pid": a.pid, "detail": a.detail}
                for a in self.attempts
            ],
        }


@dataclass(frozen=True)
class JobShards:
    """A sharded job's state and every shard's state."""

    job_id: str
    state: str
    shards: tuple[ShardStatus, ...]
    plan_sha256: str

    @property
    def complete(self) -> bool:
        return all(shard.state == "succeeded" for shard in self.shards)

    def counts(self) -> dict[str, int]:
        found: dict[str, int] = {}
        for shard in self.shards:
            found[shard.state] = found.get(shard.state, 0) + 1
        return dict(sorted(found.items()))

    def as_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "state": self.state,
            "plan_sha256": self.plan_sha256,
            "counts": self.counts(),
            "shards": [shard.as_dict() for shard in self.shards],
        }


def _result_problem(
    shard: Shard, contribution: Contribution, *, digests: bool, verified: Verified | None = None
) -> str | None:
    """Why the published result does not hold the committed contribution, if it does not."""
    if not shard.result.is_dir():
        return "its result is missing"
    try:
        recorded = Contribution.model_validate_json(
            (shard.result / CONTRIBUTION).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return "its contribution record is missing or invalid"
    if recorded != contribution:
        return "its contribution record differs from the committed one"
    expected = {item.file for item in contribution.files} | {CONTRIBUTION}
    present = {path.name for path in shard.result.iterdir()}
    if present != expected:
        return "its result holds other files than its contribution"
    for item in contribution.files:
        path = shard.result / item.file
        stat = path.stat()
        stamp = (item.sha256, stat.st_size, stat.st_mtime_ns)
        if stat.st_size != item.bytes:
            return f"its {item.file} has changed since publication"
        if digests and (verified is None or verified.get(path) != stamp):
            if digest(path) != item.sha256:
                return f"its {item.file} has changed since publication"
            if verified is not None:
                verified[path] = stamp
    return None


def shard_status(shard: Shard, planned: ShardRange, stale_after: float) -> ShardStatus:
    publish_shard(shard)
    outcome = shard.outcome()
    attempts = tuple(a.status(outcome, stale_after) for a in shard.attempts())
    if outcome is None and any(a.state in ("succeeded", "failed") for a in attempts):
        # The shard's outcome is created before its attempt's own: it was committed
        # between the two reads.
        publish_shard(shard)
        outcome = shard.outcome()
        attempts = tuple(a.status(outcome, stale_after) for a in shard.attempts())

    def status(state: ShardState, detail: str | None = None) -> ShardStatus:
        contribution = outcome.contribution if outcome is not None else None
        return ShardStatus(
            planned.shard_id,
            planned.product,
            planned.paths,
            planned.blocks,
            state,
            attempts,
            detail,
            sum(item.bytes for item in contribution.files) if contribution else None,
            contribution.seconds if contribution else None,
            contribution.reused.job_id if contribution and contribution.reused else None,
            tuple(contribution.changed or ()) if contribution else (),
        )

    conflict = shard.conflict()
    if conflict is not None:
        return status(
            "conflict",
            f"attempt {conflict.attempt_id} computed different {', '.join(conflict.files)}",
        )
    if outcome is None:
        latest = attempts[-1] if attempts else None
        if latest is None:
            return status("pending")
        if latest.state in ("running", "abandoned"):
            return status(latest.state, latest.detail)
        return status("pending", f"attempt {latest.attempt_id} {latest.state}")
    if outcome.state != "succeeded" or outcome.contribution is None:
        return status(outcome.state, outcome.error)
    problem = _result_problem(shard, outcome.contribution, digests=False)
    if problem is not None:
        running = attempts[-1] if attempts and attempts[-1].state == "running" else None
        if running is not None:
            return status("running", f"restoring: {problem}")
        return status("lost", problem)
    return status("succeeded")


def shards_status(job_id: str, *, store: str | Path | None = None) -> JobShards:
    """A sharded job's state and the state of each of its shards."""
    job = Job(store_folder(store), job_id)
    record = job.file()
    plan = _require_plan(job)
    shards = tuple(
        shard_status(Shard(job, planned.shard_id), planned, record.stale_after)
        for planned in plan.shards
    )
    return JobShards(job_id, job.status().state, shards, digest(_plan_path(job)))


# ---------------------------------------------------------------------------- partitions


def _read_inputs(record: JobFile) -> dict[str, InputEntry]:
    """The inputs the active run has read so far (all of them once the gate has passed), by
    logical name."""
    audit = AUDIT.get()
    recorded = audit.record.get("inputs", {}) if audit is not None else {}
    run_file = Path(record.run_file)
    config = service._config(run_file)
    names = input_names(config, run_file, run_file.parent, record.input_names)
    sources = logical_inputs(recorded, names, run_file.parent)
    return {
        name: InputEntry(sha256=source.sha256, role=source.role)
        for name, source in sorted(sources.items())
    }


def _unsupported(layout: ProductLayout) -> None:
    if layout.unsupported is not None:
        raise ConfigError(
            f"A sharded job cannot write {layout.unsupported}; run it as one job instead"
        )


class _Planner:
    """Records each product's layout and the inputs read; projects nothing."""

    def __init__(self, record: JobFile) -> None:
        self.record = record
        self.layouts: dict[str, ProductLayout] = {}
        self.inputs: dict[str, InputEntry] | None = None

    def product(
        self, layout: ProductLayout, projector: BlockProjector, digester: InputDigester
    ) -> bool:
        _unsupported(layout)
        if self.inputs is None:
            self.inputs = _read_inputs(self.record)
        self.layouts[layout.product] = layout
        return True

    def projection(self, layout: ProductLayout, tile: PathTile) -> Projection:
        raise AssertionError("the planning pass projects nothing")


def _header(stream: IO[bytes], shape: tuple[int, ...]) -> None:
    np.lib.format.write_array_header_1_0(
        stream,
        {
            "descr": np.lib.format.dtype_to_descr(np.dtype(np.float64)),
            "fortran_order": False,
            "shape": shape,
        },
    )


def _digest(folder: Path, name: str) -> FileDigest:
    path = folder / name
    return FileDigest(file=name, bytes=path.stat().st_size, sha256=digest(path))


def _reusable_results(store: Path, job_id: str) -> list[tuple[Contribution, Path]]:
    """The committed shard results of a job. JobError when it is not a split job that
    succeeded: only its combine checked every shard."""
    job = Job(store, job_id)
    job.file()
    plan = read_plan(job)
    if plan is None:
        raise JobError(f"Job {job_id} was not split into shards, so nothing can be reused")
    state = job.status().state
    if state != "succeeded":
        raise JobError(f"Job {job_id} is {state}: only a combined job's shards can be reused")
    found = []
    for planned in plan.shards:
        shard = Shard(job, planned.shard_id)
        outcome = shard.outcome()
        if outcome is not None and outcome.contribution is not None and shard.conflict() is None:
            found.append((outcome.contribution, shard.result))
    if not any(contribution.work is not None for contribution, _ in found):
        raise JobError(
            f"The shards of job {job_id} do not record what they read, so nothing can be "
            "reused; an older engine computed them"
        )
    return found


class _Worker:
    """Claims and computes shards inside one run, one shard at a time."""

    def __init__(
        self,
        job: Job,
        record: JobFile,
        plan: ShardPlan,
        plan_sha256: str,
        *,
        only: Sequence[str] | None,
        limit: int | None,
        emit: Callable[[dict[str, Any]], None],
    ) -> None:
        self.job, self.record, self.plan, self.plan_sha256 = job, record, plan, plan_sha256
        self.only = list(only) if only is not None else None
        self.limit = limit
        self.emit = emit
        self.computed: list[str] = []
        self.earlier: Earlier | None = None
        self.gone: list[str] = []  # why a job named for reuse can no longer be read
        self.scrub = service._scrubber(job, record, None)

    def _queue(self, product: str) -> list[ShardRange]:
        ranges = {shard.shard_id: shard for shard in self.plan.shards}
        order = self.only if self.only is not None else list(ranges)
        unknown = [shard_id for shard_id in order if shard_id not in ranges]
        if unknown:
            raise JobError(f"Job {self.job.id} has no shard {unknown[0]}")
        return [ranges[shard_id] for shard_id in order if ranges[shard_id].product == product]

    def _stopped(self) -> bool:
        return (
            self.job.outcome_path.exists()
            or self.job.cancel_requested()
            or (self.limit is not None and len(self.computed) >= self.limit)
        )

    def product(
        self, layout: ProductLayout, projector: BlockProjector, digester: InputDigester
    ) -> bool:
        _unsupported(layout)
        planned = self.plan.products.get(layout.product)
        if planned is None:
            raise JobError(f"Product {layout.product} is not in the shard plan")
        problems = _layout_differences(layout.product, planned, layout)
        inputs = _read_inputs(self.record)
        problems += _input_differences(self.plan.inputs, inputs)
        if problems:
            raise JobError("The run no longer matches the shard plan: " + "; ".join(problems))
        backend = self.record_backend()
        for planned_range in self._queue(layout.product):
            if self._stopped():
                break
            self._take(
                Shard(self.job, planned_range.shard_id),
                planned_range,
                layout,
                projector,
                digester,
                inputs,
                backend,
            )
        return True

    def record_backend(self) -> str:
        config = service._config(Path(self.record.run_file))
        return str(getattr(config, "device", "cpu"))

    def projection(self, layout: ProductLayout, tile: PathTile) -> Projection:
        raise AssertionError("a worker writes no results")

    def _take(
        self,
        shard: Shard,
        planned: ShardRange,
        layout: ProductLayout,
        projector: BlockProjector,
        digester: InputDigester,
        inputs: dict[str, InputEntry],
        backend: str,
    ) -> None:
        while True:
            current = shard_status(shard, planned, self.record.stale_after)
            if current.state not in ("pending", "abandoned", "lost"):
                return
            latest = current.attempts[-1] if current.attempts else None
            if latest is not None and latest.state == "abandoned":
                dead = shard.attempt(latest.attempt_id)
                if dead.claim_path.exists() and shard.mark_abandoned(
                    dead, latest.detail or "abandoned", os.getpid()
                ):
                    self.job.log(f"shard {shard.id} attempt {dead.id} abandoned: {latest.detail}")
            if self._stopped():
                return
            # Claim only the attempt after the last one seen: a worker that claimed or
            # finished the shard since this status was read makes the claim fail.
            seen = max((int(a.attempt_id[1:]) for a in current.attempts if a.pid), default=0)
            with ExitStack() as lease:
                attempt = shard.claim_next(os.getpid(), after=seen, lease=lease)
                if attempt is None:
                    continue  # another worker claimed it; the next pass sees its state
                self.job.log(
                    f"shard {shard.id} attempt {attempt.id} claimed by process {os.getpid()}"
                )
                self.emit({"event": "claimed", "shard_id": shard.id, "attempt_id": attempt.id})
                self.computed.append(shard.id)
                self._compute(shard, attempt, planned, layout, projector, digester, inputs, backend)
            return

    def _compute(
        self,
        shard: Shard,
        attempt: Attempt,
        planned: ShardRange,
        layout: ProductLayout,
        projector: BlockProjector,
        digester: InputDigester,
        inputs: dict[str, InputEntry],
        backend: str,
    ) -> None:
        job = self.job

        def checkpoint() -> None:
            if job.outcome_path.exists() or attempt.abandoned_path.exists():
                raise service.JobCancelled("superseded")
            if job.cancel_path.exists():
                raise service.JobCancelled("cancelled")

        begun = time.perf_counter()
        try:
            with Heartbeat(attempt.heartbeat_path, min(5.0, self.record.stale_after / 4)):
                checkpoint()
                attempt.staging.mkdir(parents=True, exist_ok=True)
                record = environment(backend)
                work = work_record(
                    digester(PathTile(0, *planned.paths), *planned.blocks),
                    kernel=layout.kernel_identity,
                    engine_source=build_identity()["source_sha256"],
                    environment=fingerprint(record),
                )
                checkpoint()
                reused, changed = self._reuse(shard, attempt, planned, work)
                if reused is None:
                    self._project(attempt.staging, planned, layout, projector, checkpoint)
                contribution = Contribution(
                    job_id=job.id,
                    shard_id=shard.id,
                    attempt_id=attempt.id,
                    plan_sha256=self.plan_sha256,
                    product=planned.product,
                    paths=planned.paths,
                    blocks=planned.blocks,
                    policies=planned.policies,
                    kernel_identity=layout.kernel_identity,
                    inputs=inputs,
                    environment=record,
                    environment_sha256=fingerprint(record),
                    files=[_digest(attempt.staging, PARTIALS), _digest(attempt.staging, SLICES)],
                    seconds=time.perf_counter() - begun,
                    work=work,
                    reused=reused,
                    changed=changed,
                )
                write_atomic(attempt.staging / CONTRIBUTION, contribution)
                checkpoint()
                self._commit(shard, attempt, contribution)
        except service.JobCancelled as stop_:
            state: Literal["superseded", "cancelled"] = (
                "superseded" if stop_.reason == "superseded" else "cancelled"
            )
            create_exclusive(attempt.outcome_path, AttemptOutcome(state=state, finished_at=now()))
            job.log(f"shard {shard.id} attempt {attempt.id} {state}")
            self.emit({"event": state, "shard_id": shard.id, "attempt_id": attempt.id})
        except KeyboardInterrupt:
            create_exclusive(
                attempt.outcome_path,
                AttemptOutcome(state="cancelled", finished_at=now(), error="interrupted"),
            )
            raise
        except OSError as exc:
            # A storage failure ends only this attempt. A later worker can claim the shard.
            reason = "not enough disk space" if exc.errno == errno.ENOSPC else "I/O error"
            error = f"Cannot write shard contribution: {reason}"
            with suppress(OSError):
                create_exclusive(
                    attempt.outcome_path,
                    AttemptOutcome(state="failed", finished_at=now(), error=error),
                )
            self.emit({"event": "failed", "shard_id": shard.id, "attempt_id": attempt.id})
            raise JobError(error) from None
        except Exception as exc:
            error = self.scrub(error_text(exc))
            failed = ShardOutcome(
                state="failed", attempt_id=attempt.id, finished_at=now(), error=error
            )
            won = create_exclusive(shard.outcome_path, failed)
            create_exclusive(
                attempt.outcome_path,
                AttemptOutcome(
                    state="failed" if won else "superseded",
                    finished_at=now(),
                    error=error if won else None,
                ),
            )
            self.emit({"event": "failed", "shard_id": shard.id, "attempt_id": attempt.id})
            if won:
                job.log(f"shard {shard.id} attempt {attempt.id} failed: {error}")
                _fail_job(job, self.record, f"shard {shard.id} failed: {error}")

    def _reuse(
        self, shard: Shard, attempt: Attempt, planned: ShardRange, work: Work
    ) -> tuple[ReusedShard | None, list[str] | None]:
        """Stage an earlier result of the same work, if one can be verified. Otherwise say
        what is different."""
        if not self.plan.reuse:
            return None, None
        if self.earlier is None:
            results = []
            for job_id in self.plan.reuse:
                try:
                    results += _reusable_results(self.job.store, job_id)
                except JobError as exc:  # it was sound when this job was split
                    self.gone.append(str(exc))
            self.earlier = Earlier(results)
        unusable = list(self.gone)
        for contribution, folder in self.earlier.matches(work):
            problem = copy_verified(folder, contribution.files, attempt.staging)
            name = f"shard {contribution.shard_id} of job {contribution.job_id}"
            if problem is None:
                self.job.log(f"shard {shard.id} attempt {attempt.id} reuses {name}")
                return source_of(contribution), None
            unusable.append(f"{name} cannot be used: {problem}")
        return None, unusable or self.earlier.changes(planned, work)

    def _project(
        self,
        staging: Path,
        planned: ShardRange,
        layout: ProductLayout,
        projector: BlockProjector,
        checkpoint: Callable[[], None],
    ) -> None:
        """Project the shard into its two staged files, and flush them to disk."""
        (first_path, stop_path), (first, stop) = planned.paths, planned.blocks
        paths = stop_path - first_path
        shape = (stop - first, paths, len(layout.aggregate), layout.months)
        width = len(layout.aggregate) * layout.months
        row = planned.policies[1] - planned.policies[0]
        step = layout.path_tile if layout.path_tile is not None else paths
        with (staging / PARTIALS).open("wb") as stream, (staging / SLICES).open("wb") as output:
            _header(stream, shape)
            origin = stream.tell()
            if step < paths:
                _header(output, (paths, len(layout.slices), row))
            slices_origin = output.tell()

            cursor: int

            def on_block(block: int, partial: Array) -> None:
                nonlocal cursor
                if block != cursor:
                    raise AssertionError(f"block {block} arrived before block {cursor}")
                offset = ((block - first) * paths + start - first_path) * width
                stream.seek(origin + offset * 8)
                stream.write(np.ascontiguousarray(partial, dtype=np.float64))
                cursor += 1
                checkpoint()

            for index, start in enumerate(range(first_path, stop_path, step)):
                cursor = first
                tile = PathTile(index, start, min(stop_path, start + step))
                slices = projector(tile, first, stop, on_block)
                if cursor != stop:
                    raise AssertionError(f"blocks {cursor} to {stop} were not projected")
                values = np.ascontiguousarray(slices, dtype=np.float64)
                if step >= paths:
                    np.save(output, values)
                else:
                    offset = (start - first_path) * len(layout.slices) * row
                    output.seek(slices_origin + offset * 8)
                    output.write(values)
                del slices, values
            for staged in (stream, output):
                staged.flush()
                os.fsync(staged.fileno())

    def _commit(self, shard: Shard, attempt: Attempt, contribution: Contribution) -> None:
        job = self.job
        outcome = ShardOutcome(
            state="succeeded",
            attempt_id=attempt.id,
            finished_at=now(),
            contribution=contribution,
        )
        if create_exclusive(shard.outcome_path, outcome):
            create_exclusive(
                attempt.outcome_path, AttemptOutcome(state="succeeded", finished_at=now())
            )
            job.log(f"shard {shard.id} attempt {attempt.id} succeeded")
            publish_shard(shard)
            self.emit({"event": "succeeded", "shard_id": shard.id, "attempt_id": attempt.id})
            return
        winner = shard.outcome()
        create_exclusive(
            attempt.outcome_path, AttemptOutcome(state="superseded", finished_at=now())
        )
        if winner is None or winner.state != "succeeded" or winner.contribution is None:
            job.log(f"shard {shard.id} attempt {attempt.id} superseded")
            return
        differing = sorted(
            item.file for item in contribution.files if item not in winner.contribution.files
        )
        if differing:
            create_exclusive(
                shard.conflict_path,
                Conflict(attempt_id=attempt.id, detected_at=now(), files=differing),
            )
            job.log(
                f"shard {shard.id} attempt {attempt.id} computed different bytes than attempt "
                f"{winner.attempt_id} ({', '.join(differing)}): conflict recorded"
            )
            self.emit({"event": "conflict", "shard_id": shard.id, "attempt_id": attempt.id})
            return
        job.log(
            f"shard {shard.id} attempt {attempt.id} is a byte-identical duplicate of attempt "
            f"{winner.attempt_id}"
        )
        if not shard.result.is_dir() and not shard.attempt(winner.attempt_id).staging.exists():
            # The published result was lost: restore it from the verified duplicate, under
            # the committed contribution record.
            write_atomic(attempt.staging / CONTRIBUTION, winner.contribution)
            if _rename(attempt.staging, shard.result):
                job.log(f"shard {shard.id} result restored from attempt {attempt.id}")
                self.emit({"event": "restored", "shard_id": shard.id, "attempt_id": attempt.id})


def _fail_job(job: Job, record: JobFile, error: str) -> None:
    manifest = service._manifest(job, record, None, "failed", error=error)
    outcome = Outcome(
        state="failed", finished_at=manifest.finished_at, error=error, manifest=manifest
    )
    if create_exclusive(job.outcome_path, outcome):
        job.log(f"job failed: {error}")


@dataclass
class _Source:
    """One verified contribution, read by explicit offsets (no memory maps left open)."""

    contribution: Contribution
    partials: Path
    partials_offset: int
    slices: Path
    slices_offset: int


def _open(path: Path) -> tuple[tuple[int, ...], int]:
    with open(path, "rb", buffering=0) as stream:
        return _read_header(stream)


def _read_header(stream: IO[bytes]) -> tuple[tuple[int, ...], int]:
    major, _minor = np.lib.format.read_magic(stream)
    if major == 1:
        shape, fortran, dtype = np.lib.format.read_array_header_1_0(stream)
    else:
        shape, fortran, dtype = np.lib.format.read_array_header_2_0(stream)
    if fortran or dtype != np.dtype(np.float64):
        raise JobError("a contribution file is not C-ordered float64")
    return tuple(int(n) for n in shape), stream.tell()


class _Combiner:
    """Supplies each path tile's projection from the verified contributions."""

    def __init__(
        self,
        job: Job,
        plan: ShardPlan,
        verified: Verified | None = None,
        checkpoint: Callable[[], None] | None = None,
    ) -> None:
        self.job, self.plan = job, plan
        self.plan_sha256 = digest(_plan_path(job))
        self.record = job.file()
        self.verified = verified
        self.checkpoint = checkpoint
        self.scratch = ScratchArray(SLICE_MEMORY)
        self.buffer = np.empty(0, dtype=np.float64)
        self.sources: dict[str, list[_Source]] = {}
        self.bytes_read = 0
        self.seconds = 0.0
        self.environments: set[str] = set()
        self.qualified = False

    def __enter__(self) -> "_Combiner":
        begun = time.perf_counter()
        contributions, environments, qualified = _gather(
            self.job, self.plan, digests=True, verified=self.verified, checkpoint=self.checkpoint
        )
        for contribution in contributions:
            if self.checkpoint is not None:
                self.checkpoint()
            folder = Shard(self.job, contribution.shard_id).result
            partials, slices = folder / PARTIALS, folder / SLICES
            shape, partials_offset = _open(partials)
            slice_shape, slices_offset = _open(slices)
            product = self.plan.products[contribution.product]
            (p0, p1), (b0, b1) = contribution.paths, contribution.blocks
            q0, q1 = contribution.policies
            if shape != (b1 - b0, p1 - p0, len(product.aggregate), product.months) or (
                slice_shape != (p1 - p0, len(product.slices), q1 - q0)
            ):
                raise JobError(
                    f"Shard {contribution.shard_id}: its arrays do not have the plan's shape"
                )
            self.sources.setdefault(contribution.product, []).append(
                _Source(contribution, partials, partials_offset, slices, slices_offset)
            )
        # cut makes whole block ranges. check_plan verifies exactly one owner of
        # each path-block pair, so ranges tied on first block have disjoint paths.
        # Visiting each range once, in this order, preserves each path's block order.
        for sources in self.sources.values():
            sources.sort(key=lambda source: source.contribution.blocks[0])
        self.environments, self.qualified = environments, qualified
        self.seconds += time.perf_counter() - begun
        return self

    def __exit__(self, *exc: object) -> None:
        self.scratch.close()

    def product(
        self, layout: ProductLayout, projector: BlockProjector, digester: InputDigester
    ) -> bool:
        _unsupported(layout)
        planned = self.plan.products.get(layout.product)
        if planned is None:
            raise JobError(f"Product {layout.product} is not in the shard plan")
        problems = _layout_differences(layout.product, planned, layout)
        problems += _input_differences(self.plan.inputs, _read_inputs(self.record))
        if problems:
            raise JobError("The run no longer matches the shard plan: " + "; ".join(problems))
        return False

    def _read(self, stream: BufferedReader | FileIO, target: Array) -> None:
        """Fill a contiguous float64 view, including on short reads."""
        data = memoryview(target).cast("B")
        while data:
            size = stream.readinto(data[:READ_BYTES])
            if not size:
                raise JobError("a contribution file ended early")
            self.bytes_read += size
            data = data[size:]

    def _reduce(self, source: _Source, start: int, total: Array) -> None:
        """Read consecutive whole blocks together, or pieces of a single block."""
        (p0, p1), (b0, b1) = source.contribution.paths, source.contribution.blocks
        width = total.shape[1] * total.shape[2]
        if not width:
            return
        stride = (p1 - p0) * width
        values = total.reshape(-1)
        capacity = READ_BYTES // 8
        batch = min(b1 - b0, capacity // stride) if values.size == stride else 0
        size = batch * stride if batch else min(capacity, values.size)
        if self.buffer.size < size:
            self.buffer = np.empty(size, dtype=np.float64)
        with open(source.partials, "rb", buffering=0) as stream:
            if batch:
                stream.seek(source.partials_offset)
                for first in range(b0, b1, batch):
                    chunk = self.buffer[: min(batch, b1 - first) * stride]
                    self._read(stream, chunk)
                    # A shard subtotal would round differently from OrderedReduction.
                    for partial in chunk.reshape(-1, stride):
                        values += partial
            else:
                for block in range(b1 - b0):
                    offset = block * stride + (start - p0) * width
                    stream.seek(source.partials_offset + offset * 8)
                    for pos in range(0, values.size, size):
                        target = values[pos : pos + size]
                        partial = self.buffer[: target.size]
                        self._read(stream, partial)
                        target += partial

    def _slices(self, source: _Source, start: int, target: Array) -> None:
        """Stream each contiguous policy row directly into its place in the tile."""
        if not target.size:
            return
        q0, q1 = source.contribution.policies
        offset = (start - source.contribution.paths[0]) * target.shape[1] * (q1 - q0)
        with open(source.slices, "rb") as stream:
            stream.seek(source.slices_offset + offset * 8)
            for path in target:
                for row in path:
                    self._read(stream, row[q0:q1])
        self.scratch.drop_pages()

    def projection(self, layout: ProductLayout, tile: PathTile) -> Projection:
        begun = time.perf_counter()
        product = self.plan.products[layout.product]
        total = np.zeros((tile.size, len(product.aggregate), product.months))
        slices = self.scratch.allocate((tile.size, len(product.slices), product.policies))
        for source in self.sources.get(layout.product, []):
            p0, p1 = source.contribution.paths
            lo, hi = max(tile.start, p0), min(tile.stop, p1)
            if lo >= hi:
                continue
            selected = slice(lo - tile.start, hi - tile.start)
            self._reduce(source, lo, total[selected])
            self._slices(source, lo, slices[selected])
            if self.checkpoint is not None:
                self.checkpoint()
        self.seconds += time.perf_counter() - begun
        return Projection(total, slices, tile=tile)

    def summary(self) -> ShardSummary:
        contributions = [
            source.contribution for sources in self.sources.values() for source in sources
        ]
        return ShardSummary(
            plan_sha256=self.plan_sha256,
            shards=len(self.plan.shards),
            environments=sorted(self.environments),
            qualified=self.qualified,
            contribution_bytes=sum(item.bytes for c in contributions for item in c.files),
            bytes_read=self.bytes_read,
            shard_seconds=sum(c.seconds for c in contributions),
            combine_seconds=self.seconds,
            reused={c.shard_id: c.reused for c in contributions if c.reused is not None}
            if self.plan.reuse
            else None,
            recomputed={c.shard_id: c.changed for c in contributions if c.changed is not None}
            if self.plan.reuse
            else None,
        )


def _gather(
    job: Job,
    plan: ShardPlan,
    *,
    digests: bool,
    verified: Verified | None = None,
    checkpoint: Callable[[], None] | None = None,
) -> tuple[list[Contribution], set[str], bool]:
    """Every shard's committed contribution, verified against the plan and its published
    files, and the environments they came from; JobError lists every problem."""
    plan_sha256 = digest(_plan_path(job))
    problems = check_plan(plan)
    contributions: list[Contribution] = []
    for planned in plan.shards:
        if checkpoint is not None:
            checkpoint()
        shard = Shard(job, planned.shard_id)
        publish_shard(shard)
        outcome = shard.outcome()
        conflict = shard.conflict()
        if conflict is not None:
            problems.append(
                f"shard {shard.id}: attempt {conflict.attempt_id} computed different "
                f"{', '.join(conflict.files)} (conflicting contributions)"
            )
            continue
        if outcome is None:
            problems.append(
                f"shard {shard.id} (paths {planned.paths[0]} to "
                f"{planned.paths[1] - 1}, blocks {planned.blocks[0]} to "
                f"{planned.blocks[1] - 1}) has no result yet"
            )
            continue
        if outcome.state != "succeeded" or outcome.contribution is None:
            detail = f": {outcome.error}" if outcome.error else ""
            problems.append(f"shard {shard.id} {outcome.state}{detail}")
            continue
        contribution = outcome.contribution
        expected = (
            job.id,
            planned.shard_id,
            plan_sha256,
            planned.product,
            planned.paths,
            planned.blocks,
            planned.policies,
        )
        actual = (
            contribution.job_id,
            contribution.shard_id,
            contribution.plan_sha256,
            contribution.product,
            contribution.paths,
            contribution.blocks,
            contribution.policies,
        )
        if actual != expected:
            problems.append(f"shard {shard.id}: its contribution belongs to another plan or range")
            continue
        if contribution.kernel_identity != plan.products[planned.product].kernel_identity:
            problems.append(f"shard {shard.id}: computed by another kernel")
            continue
        changed = _input_differences(plan.inputs, contribution.inputs)
        if changed:
            problems.append(f"shard {shard.id}: " + "; ".join(changed))
            continue
        if fingerprint(contribution.environment) != contribution.environment_sha256:
            problems.append(f"shard {shard.id}: its environment record is inconsistent")
            continue
        problem = _result_problem(shard, contribution, digests=digests, verified=verified)
        if problem is not None:
            problems.append(f"shard {shard.id}: {problem}")
            continue
        contributions.append(contribution)
    backend = str(getattr(service._config(Path(job.file().run_file)), "device", "cpu"))
    here = fingerprint(environment(backend))
    environments = {c.environment_sha256 for c in contributions} | {here}
    qualified = False
    if len(environments) > 1:
        qualification = read(_qualification_path(job), Qualification)
        if qualification is None:
            problems.append(
                f"the shards and this combine ran in {len(environments)} different "
                "environments; a mixed combine needs a qualification record (--qualification)"
            )
        else:
            missing = sorted(environments - set(qualification.environments))
            if missing:
                problems.append(
                    "environments not covered by the qualification: "
                    + ", ".join(m[:12] for m in missing)
                )
            qualified = True
    if problems:
        raise JobError(f"Job {job.id} cannot be combined: " + "; ".join(problems))
    return contributions, environments, qualified


def ready(job: Job) -> Verified:
    """For a split job, raise JobError unless every shard can be combined (every published
    file is checked against its digest), so an incomplete job stays queued."""
    plan = read_plan(job)
    verified: Verified = {}
    if plan is not None:
        _gather(job, plan, digests=True, verified=verified)
    return verified


@contextmanager
def combining(
    job: Job, verified: Verified | None = None, *, checkpoint: Callable[[], None] | None = None
) -> Iterator["_Combiner | None"]:
    """Inside a job attempt: route the run's projection through the job's shards, if it has
    any. A job that was not split runs as usual."""
    plan = read_plan(job)
    if plan is None:
        yield None
        return
    with _Combiner(job, plan, verified, checkpoint) as combiner, partitioned(combiner):
        yield combiner


# ---------------------------------------------------------------------------- the API


def split(
    config: str | Path,
    *,
    store: str | Path | None = None,
    root: str | Path | None = None,
    blocks_per_shard: int = DEFAULT_BLOCKS_PER_SHARD,
    paths_per_shard: int | None = None,
    stale_after: float | None = None,
    reuse: Sequence[str] = (),
) -> JobShards:
    """Validate a Valuation run file and create a job split into shards (nothing projected).

    Each product's book is cut into ranges of `blocks_per_shard` logical blocks of 1,024
    policies, and its paths into ranges of `paths_per_shard` (default: every path at once).
    A shard that reads exactly what a shard of a `reuse` job read takes its result.
    """
    from avk.runs.registry import run

    if blocks_per_shard < 1 or (paths_per_shard is not None and paths_per_shard < 1):
        raise JobError("blocks per shard and paths per shard must be positive")
    run_file = Path(config).resolve()
    if not run_file.is_file():
        raise JobError(f"Run file {run_file.name} does not exist")
    settings = load_run_config(run_file)
    if settings.run_type != "Valuation":
        raise JobError(f"Only Valuation run files can be split (this is {settings.run_type})")
    if settings.cases is not None:
        raise JobError("A run file with Cases cannot be split; submit it as one job")
    folder = store_folder(store)
    for job_id in reuse:
        _reusable_results(folder, job_id)
    (folder / "jobs").mkdir(parents=True, exist_ok=True)
    while True:
        job = Job(folder, new_job_id())
        partial = folder / "jobs" / f".{job.id}.partial"
        try:
            partial.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            continue
    try:
        record = JobFile(
            job_id=job.id,
            submitted_at=now(),
            engine_version=engine().version,
            run_file=str(run_file),
            run_file_sha256=digest(run_file),
            root=str(Path(root).resolve()) if root is not None else None,
            stale_after=stale_after if stale_after is not None else DEFAULT_STALE_AFTER,
        )
        write_atomic(partial / "job.json", record)
        planner = _Planner(record)
        settings_plan = Sharding(blocks_per_shard, paths_per_shard, split=True)
        with partitioned(planner), planning_shards(settings_plan):
            run(run_file, root=root, output=partial / "shards" / "split")
        plan = ShardPlan(
            job_id=job.id,
            created_at=now(),
            run_file_sha256=record.run_file_sha256,
            block_size=BLOCK,
            blocks_per_shard=blocks_per_shard,
            paths_per_shard=paths_per_shard,
            inputs=planner.inputs or {},
            products={code: product_record(layout) for code, layout in planner.layouts.items()},
            shards=cut(planner.layouts, blocks_per_shard, paths_per_shard),
            reuse=list(reuse),
        )
        problems = check_plan(plan)
        if problems:
            raise JobError("The shard plan is inconsistent: " + "; ".join(problems))
        write_atomic(partial / "shards" / "plan.json", plan)
        os.rename(partial, job.folder)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    job.log(f"job submitted and split into {len(plan.shards)} shard(s)")
    return shards_status(job.id, store=folder)


def _spawn_worker(job: Job, limit: int | None, processes: int) -> subprocess.Popen[bytes]:
    """One worker process. Unless `NUMBA_NUM_THREADS` is set, the processes share the
    machine's logical CPUs instead of each starting one thread per CPU; thread counts never
    change a bit."""
    command = [
        sys.executable,
        "-c",
        "from avk.cli import main; raise SystemExit(main())",
        "job",
        "work",
        job.id,
        "--store",
        str(job.store),
    ]
    if limit is not None:
        command += ["--max-shards", str(limit)]
    (job.folder / "workers").mkdir(parents=True, exist_ok=True)
    log = (job.folder / "workers" / f"process-{secrets.token_hex(4)}.log").open("ab")
    with log:
        variables = dict(os.environ)
        variables.setdefault("NUMBA_NUM_THREADS", str(max(1, (os.cpu_count() or 1) // processes)))
        return subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            close_fds=True,
            env=variables,
        )


def work(
    job_id: str,
    *,
    store: str | Path | None = None,
    processes: int = 1,
    shards: Sequence[str] | None = None,
    limit: int | None = None,
    progress: Progress = None,
) -> JobShards:
    """Compute the shards of a split job that nobody else is computing.

    With `processes` above one, that many local worker processes are started and awaited.
    `shards` restricts this worker to those shard IDs, taken in that order; `limit` stops it
    after that many shards. Finished, running and failed shards are left alone, so running
    `work` again is harmless.
    """
    from avk.runs.registry import run

    job = Job(store_folder(store), job_id)
    record = job.file()
    plan = _require_plan(job)
    if processes < 1 or (limit is not None and limit < 1):
        raise JobError("processes and the shard limit must be positive")
    if processes > 1 and shards is not None:
        raise JobError("choose shards for one worker process, not several")
    if job.outcome() is not None:
        return shards_status(job_id, store=store)
    run_file = Path(record.run_file)
    if not run_file.is_file() or digest(run_file) != record.run_file_sha256:
        raise JobError("The run file is missing or has changed since the job was split")
    if processes > 1:
        # Plan for several processes on this computer before starting any. The planner
        # projects nothing, and the folder only holds this check's own run record.
        with (
            suppress(InputError, FormulaError, KernelError),  # the workers record these
            TemporaryDirectory(dir=job.folder) as folder,
            partitioned(_Planner(record)),
            planning_shards(Sharding(plan.blocks_per_shard, plan.paths_per_shard, processes)),
        ):
            run(run_file, root=record.root, output=Path(folder))
        children = [_spawn_worker(job, limit, processes) for _ in range(processes)]
        for child in children:
            child.wait()
        return shards_status(job_id, store=store)

    def emit(event: dict[str, Any]) -> None:
        if callable(progress):
            progress({"job_id": job.id, **event})

    worker = _Worker(
        job,
        record,
        plan,
        digest(_plan_path(job)),
        only=shards,
        limit=limit,
        emit=emit,
    )
    output = job.folder / "workers" / f"w{now():%Y%m%d-%H%M%S}-{os.getpid()}-{secrets.token_hex(3)}"
    try:
        settings_plan = Sharding(plan.blocks_per_shard, plan.paths_per_shard)
        with partitioned(worker), planning_shards(settings_plan):
            run(run_file, root=record.root, output=output)
    except JobError:
        raise
    except Exception as exc:
        raise JobError(f"Job {job.id} worker failed: {worker.scrub(error_text(exc))}") from None
    return shards_status(job_id, store=store)


def combine(
    job_id: str,
    *,
    store: str | Path | None = None,
    qualification: str | Path | None = None,
    progress: Progress = None,
) -> JobStatus:
    """Combine a split job's shards into its published results, as the job's own attempt.

    Raises JobError, leaving the job queued, while a shard is missing, failed, lost,
    conflicting or computed in an unqualified mixed environment. `qualification` names a
    qualification record accepting mixed environments; it is kept with the job.
    """
    job = Job(store_folder(store), job_id)
    job.file()
    _require_plan(job)
    current = service.status(job_id, store=store)
    if current.terminal:
        return current
    if qualification is not None:
        record = Qualification.model_validate_json(Path(qualification).read_text(encoding="utf-8"))
        if not create_exclusive(_qualification_path(job), record):
            if read(_qualification_path(job), Qualification) != record:
                raise JobError(f"Job {job.id} already holds a different qualification record")
        job.log("qualification record accepted for a mixed-environment combine")
    return service.work(job, progress)


def describe_environment(backend: str = "cpu") -> tuple[Environment, str]:
    """This process's environment and its fingerprint, for a qualification record."""
    record = environment(backend)
    return record, fingerprint(record)
