"""Estimate a valuation before lowering any product.

The gate retains unique prepared frames, assumptions and supplied paths. A mapped
book occupies temporary disk already reserved by validation, plus a working batch.
Projection adds lowered fields, thread scratch, block partials, totals, slices,
grids and retained scores. Writing adds a formatted frame and a typed row group
where applicable. Outputs accumulate across products and cases. Sequential working
sets peak independently. Declared scratch budgets cover new temporary files.
Workers hold a shard and write block contributions. Concurrent workers replicate
the gate and working arrays. A combine holds one tile of totals, its read buffer
and either resident slices or one scratch mapping. File counts include a fixed
allowance for standard streams, logs and runtime handles.

These are planning figures. The baseline allows for Python and compilation. Allocator
overhead, page residency, compression, identifier lengths, validation transients,
audit files and product-specific supplemental tables are not measured here.
"""

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace

from avk.model.emit.common import BLOCK
from avk.model.executor import PARTIAL_BYTES, TILE_BYTES
from avk.runtime.errors import ConfigError

MIB = 2**20
# The per-tile working set used when no memory budget is declared.
DEFAULT_TILE_BYTES = 1024 * MIB
# The interpreter, compiled kernel and assumption tables: a conservative allowance (a warm
# TERM valuation measured 170 to 190 MiB; larger products need more).
BASELINE_BYTES = 512 * MIB
# Formatted CSV bytes per value of a per-policy-month row (shortest float text and comma).
CSV_BYTES_PER_VALUE = 24
# A combine reads stored contributions through one buffer of this size, and moves a tile's
# per-policy slices to a scratch file above this many bytes.
READ_BYTES = 16 * MIB
SLICE_MEMORY = 64 * MIB


@dataclass(frozen=True)
class ValuationShape:
    """The sizes that drive a valuation's memory and temporary disk."""

    paths: int
    policies: int
    months: int
    aggregate: int  # kernel columns summed over policies
    retained: int  # aggregate outputs kept for every path (scenario summary), else 0
    slices: int  # one-value-per-policy slices
    grids: int  # per-policy-month grid columns
    detail_columns: int  # columns of the per-policy-month file, 0 when it is not written
    batch: int  # policies per output batch
    chunk: int  # policies lowered at once (the whole book unless it is streamed)
    fields: int
    scenario_variables: int
    streamed: bool  # policy slices of a streamed book go to a temporary file
    single_tile: bool  # a product report needs every path at once
    generated: bool = False  # the scenario set is generated tile by tile
    product: str = "Valuation"
    case: str = "Base"
    book: int = 0
    tables: int = 0
    staged: int = 0
    validation_batch: int = 0
    aggregate_columns: int = 0
    seriatim_columns: int = 0
    statistics: int = 0
    typed: bool = False
    threads: int = 1
    independent: int = 0
    dependent: int = 0
    impact_columns: int = 0


@dataclass(frozen=True)
class ResourcePlan:
    path_tile: int
    tiles: int
    memory: int  # estimated peak bytes, including `retained` and `BASELINE_BYTES`
    disk: int  # estimated temporary bytes at the high-water mark
    retained: int  # bytes of path scores kept for the scenario summary
    chunk: int = 0


def _tile_memory(shape: ValuationShape, size: int, *, chunked: bool = False) -> int:
    months, values = shape.months, 8
    per_block = size * shape.aggregate * months * values
    if chunked:
        blocks = -(-min(shape.policies, shape.chunk) // BLOCK)
        # A monotone upper bound on the window and one carried block.
        partials = min(blocks * per_block, max(PARTIAL_BYTES, per_block)) + per_block
    else:
        blocks = max(1, min(-(-shape.policies // BLOCK), PARTIAL_BYTES // max(1, per_block)))
        partials = (blocks + 1) * per_block
    totals = per_block
    slices = 0 if shape.streamed else size * shape.slices * shape.policies * values
    batch = min(shape.batch, max(shape.policies, 1))
    # The batch's grids, the copy a detail file formats from them, and the next batch's grids.
    grids = 3 * size * shape.grids * batch * months * values
    # A generated tile, its kernel inputs and the executor's copy; else the executor's slice.
    scenario = (3 if shape.generated else 1) * shape.scenario_variables * size * months * values
    return partials + totals + slices + grids + scenario


def _tile_disk(shape: ValuationShape, size: int) -> int:
    slices = size * shape.slices * shape.policies * 8 if shape.streamed else 0
    # Rows of the tile's later paths wait as fragments until the tile's first path is done.
    rows = (size - 1) * shape.policies * shape.months
    return slices + rows * shape.detail_columns * (CSV_BYTES_PER_VALUE + 8 * shape.typed)


def _fixed_memory(shape: ValuationShape, *, copies: int = 3) -> int:
    values = 8
    # The scenario set, the kernel inputs' copy and the executor's packed copy, unless the
    # set is generated tile by tile. A whole-run plan counts the set itself with the tables.
    paths = 0 if shape.generated else shape.paths
    scenarios = copies * shape.scenario_variables * paths * shape.months * values
    fields = 2 * shape.fields * min(shape.chunk, max(shape.policies, 1)) * values
    return BASELINE_BYTES + scenarios + fields


def plan_resources(
    shape: ValuationShape,
    *,
    memory_budget: int | None = None,
    disk_budget: int | None = None,
) -> ResourcePlan:
    """The largest path tile that fits, and the estimate for it; raises `ConfigError` when a
    declared budget cannot hold the request."""
    retained = shape.paths * shape.retained * shape.months * 8
    fixed = _fixed_memory(shape) + retained
    if shape.single_tile:
        size = shape.paths
    else:
        room = memory_budget - fixed if memory_budget is not None else DEFAULT_TILE_BYTES
        size = shape.paths
        if _tile_memory(shape, size) > room:
            low, high = 1, shape.paths  # the largest size in [1, paths] that fits, or 1
            while low < high:
                middle = (low + high + 1) // 2
                if _tile_memory(shape, middle) <= room:
                    low = middle
                else:
                    high = middle - 1
            size = low
        if disk_budget is not None:
            while size > 1 and _tile_disk(shape, size) > disk_budget:
                size = max(1, size // 2)
    plan = ResourcePlan(
        size,
        -(-shape.paths // size),
        fixed + _tile_memory(shape, size),
        _tile_disk(shape, size),
        retained,
    )
    if memory_budget is not None and plan.memory > memory_budget:
        raise ConfigError(
            f"Output_Request: the valuation needs about {plan.memory / MIB:,.0f} MiB of memory "
            f"({plan.retained / MIB:,.0f} MiB of retained path scores, path tiles of "
            f"{plan.path_tile}) but Memory_Budget_MiB is {memory_budget / MIB:,.0f}; request "
            "fewer outputs (Aggregate_Only), fewer paths or policies, or a larger budget"
        )
    if disk_budget is not None and plan.disk > disk_budget:
        raise ConfigError(
            f"Output_Request: the valuation needs about {plan.disk / MIB:,.0f} MiB of temporary "
            f"disk but Disk_Budget_MiB is {disk_budget / MIB:,.0f}; request fewer outputs "
            "(Aggregate_Only or Output_seriatim_cf_flag 0) or a larger budget"
        )
    return plan


@dataclass(frozen=True)
class Machine:
    total_memory: int | None = None
    available_memory: int | None = None
    open_file_limit: int | None = None
    output_free: int | None = None
    temporary_free: int | None = None
    shared_drive: bool | None = None


@dataclass(frozen=True)
class StageEstimate:
    name: str
    product: str
    case: str
    memory: int
    disk: int
    output: int
    open_files: int


@dataclass(frozen=True)
class RunPlan:
    stages: tuple[StageEstimate, ...]
    products: tuple[ResourcePlan, ...]
    limits: Machine
    memory_budget: int | None
    disk_budget: int | None
    warnings: tuple[str, ...]
    workers: tuple[ResourcePlan, ...] = ()

    @property
    def memory(self) -> int:
        return max(stage.memory for stage in self.stages)

    @property
    def output(self) -> int:
        return max(stage.output for stage in self.stages)


def csv_bytes(rows: int, columns: int) -> int:
    """Allow 18 bytes per formatted value and 24 per header."""
    return (18 * rows + 24) * columns


def _frames(s: ValuationShape, size: int) -> tuple[int, int, int]:
    """Largest live frame in values, total output bytes and a low disk estimate."""
    batch = min(s.batch, s.policies)
    tables = (
        (s.paths * s.months, size * s.months, s.aggregate_columns or s.aggregate + 1),
        (s.paths * s.policies, batch if s.streamed else s.policies, s.seriatim_columns),
        (s.paths * s.policies * s.months, batch * s.months, s.detail_columns),
        (s.retained * s.months, s.retained * s.months, s.statistics + 2),
        (1, 1, s.impact_columns),
    )
    frame = output = low = 0
    for rows, live, columns in tables:
        if rows and columns:
            frame = max(frame, live * columns)
            output += csv_bytes(rows, columns)
            if s.typed:
                output += columns * (8 * rows + 256 * (-(-rows // live)))
            low += rows * columns * 4
    if s.impact_columns:
        # Cases read back the aggregate to select the valuation-date metrics.
        frame = max(frame, s.paths * s.months * s.aggregate_columns)
    return frame, output, low


def _projection(s: ValuationShape, size: int) -> int:
    """Executor working set in addition to its tile and fixed arrays."""
    blocks = -(-min(s.policies, s.chunk) // BLOCK)
    workers = min(blocks, s.threads)
    per_path = (s.dependent + s.aggregate) * s.months * 8
    inner = min(size, max(1, TILE_BYTES // max(per_path, 1)))
    scratch = workers * (s.independent * s.months * 8 + inner * per_path)
    selected = size * s.slices * 8 * (s.chunk if s.streamed else 0)
    # Pending grids may keep the previous physical chunk alive across a batch boundary.
    extra = max(0, s.chunk - s.batch) if s.streamed else 0
    grids = 2 * size * s.grids * extra * s.months * 8
    return scratch + selected + grids + _tile_memory(s, size, chunked=True)


def _reason(
    stage: StageEstimate,
    limits: Machine,
    memory_budget: int | None,
    disk_budget: int | None,
    scratch: int,
    low_disk: int,
    low_output: int,
) -> str | None:
    memory = limits.total_memory if memory_budget is None else memory_budget
    if memory is not None and stage.memory > memory:
        source = "total memory" if memory_budget is None else "Memory_Budget_MiB"
        return (
            f"needs about {stage.memory / MIB:,.1f} MiB of memory but {source} is "
            f"{memory / MIB:,.0f} MiB. Request fewer paths or policies, Aggregate_Only "
            "or a larger budget"
        )
    if disk_budget is not None and scratch > disk_budget:
        return (
            f"needs about {scratch / MIB:,.3f} MiB of temporary disk but "
            f"Disk_Budget_MiB is {disk_budget / MIB:,.0f}. Request Aggregate_Only "
            "or a larger budget"
        )
    if limits.shared_drive:
        low_disk = low_output = low_output + low_disk
    for needed, free, location in (
        (low_output, limits.output_free, "output"),
        (low_disk, limits.temporary_free, "temporary"),
    ):
        if free is not None and needed > free:
            return (
                f"needs at least {needed / MIB:,.3f} MiB of {location} space but free disk "
                f"is {free / MIB:,.3f} MiB. Free space or request fewer outputs"
            )
    if limits.open_file_limit is not None and stage.open_files > limits.open_file_limit:
        return (
            f"needs {stage.open_files} open files but the limit is "
            f"{limits.open_file_limit}. Raise the file limit or request fewer outputs"
        )
    return None


@dataclass(frozen=True)
class Sharding:
    blocks: int
    paths: int | None = None
    processes: int = 1
    split: bool = False


SHARDING: ContextVar[Sharding | None] = ContextVar("avk_sharding", default=None)


@contextmanager
def planning_shards(settings: Sharding) -> Iterator[None]:
    token = SHARDING.set(settings)
    try:
        yield
    finally:
        SHARDING.reset(token)


def _largest(first: int, last: int, check: Callable[[int], object]) -> int:
    """Largest feasible size on a monotone interval, or its lower bound for diagnosis."""
    while first < last:
        middle = (first + last + 1) // 2
        try:
            check(middle)
        except ConfigError:
            last = middle - 1
        else:
            first = middle
    return first


def _shard(s: ValuationShape, settings: Sharding) -> ValuationShape:
    # Every range except the last has the same width. The first is the largest.
    policies = min(s.policies, settings.blocks * BLOCK)
    return replace(
        s,
        policies=policies,
        paths=min(s.paths, settings.paths or s.paths),
        threads=max(1, s.threads // settings.processes),
        chunk=min(s.chunk, policies),
        grids=0,
        retained=0,
        detail_columns=0,
        single_tile=False,
    )


def _contributions(s: ValuationShape) -> int:
    blocks = -(-s.policies // BLOCK)
    return s.paths * (blocks * s.aggregate * s.months + s.slices * s.policies) * 8


def _choose(
    shape: ValuationShape, estimate: Callable[[int, ValuationShape], object], maximum: int
) -> tuple[int, ValuationShape]:
    """Maximise paths first and then use the remaining room for parallel blocks."""
    smallest = replace(shape, chunk=min(BLOCK, shape.chunk)) if shape.streamed else shape
    size = maximum if shape.single_tile else _largest(1, maximum, lambda n: estimate(n, smallest))
    if shape.chunk > smallest.chunk:
        blocks = _largest(
            1, shape.chunk // BLOCK, lambda n: estimate(size, replace(shape, chunk=n * BLOCK))
        )
        shape = replace(shape, chunk=blocks * BLOCK)
    return size, shape


def _combine_tile(shape: ValuationShape, threshold: int, estimate: Callable[[int], object]) -> int:
    """Search the memory and scratch intervals separately since a spill releases RAM."""
    if shape.single_tile:
        return shape.paths
    width = shape.slices * shape.policies * 8
    last = min(shape.paths, threshold // width) if width else shape.paths
    if last < shape.paths:
        try:
            estimate(last + 1)
        except ConfigError:
            pass
        else:
            return _largest(last + 1, shape.paths, estimate)
    return _largest(1, max(1, last), estimate)


def plan_run(
    shapes: Sequence[ValuationShape],
    limits: Machine,
    *,
    memory_budget: int | None = None,
    disk_budget: int | None = None,
    sharding: Sharding | None = None,
    combine: bool = False,
    read_bytes: int = READ_BYTES,
    slice_memory: int = SLICE_MEMORY,
) -> RunPlan:
    """Choose feasible tiles for all products before any output is opened."""
    combine = combine or (sharding is not None and sharding.split)
    held = sum(s.book + s.tables for s in shapes)
    staged = sum(s.staged for s in shapes)
    # Standard streams, logs, audit replacements and runtime handles.
    handles = 8 + sum(bool(s.staged) for s in shapes)
    largest = max(shapes, key=lambda s: s.validation_batch + s.book + s.tables)
    validation = StageEstimate(
        "validation",
        largest.product,
        largest.case,
        BASELINE_BYTES + held + max(s.validation_batch for s in shapes),
        staged,
        0,
        handles + 1,
    )
    stages = [validation]
    plans: list[ResourcePlan] = []
    output = low_output = 0

    def check(stage: StageEstimate, scratch: int, low_disk: int, low: int) -> None:
        reason = _reason(stage, limits, memory_budget, disk_budget, scratch, low_disk, low)
        if reason:
            raise ConfigError(f"Output_Request: {stage.product} {stage.case} {stage.name} {reason}")

    check(validation, 0, 0, 0)
    workers: list[ResourcePlan] = []

    def worker_plan(original: ValuationShape, settings: Sharding, prior: int) -> StageEstimate:
        def worker(size: int, s: ValuationShape) -> StageEstimate:
            # A supplied path set is lowered whole, whichever paths the shard projects. The
            # projector holds the returned slices alongside the executor's copy.
            fixed = _fixed_memory(replace(s, paths=original.paths), copies=2)
            memory = held + fixed + _projection(s, size) + size * s.slices * s.policies * 8
            stage = StageEstimate(
                "worker", s.product, s.case, memory, staged, prior + _contributions(s), handles + 3
            )
            check(stage, 0, 0, stage.output)
            return stage

        shard = _shard(original, settings)
        size, shard = _choose(shard, worker, shard.paths)
        one = worker(size, shard)
        stages.append(one)
        workers.append(ResourcePlan(size, -(-shard.paths // size), one.memory, 0, 0, shard.chunk))
        return one

    if sharding is not None:
        for original in shapes:
            one = worker_plan(original, sharding, output)
            count = sharding.processes
            if count > 1:
                together = replace(
                    one,
                    name="workers",
                    memory=one.memory * count,
                    disk=staged * count,
                    output=one.output * count,
                )
                check(together, 0, staged * (count - 1), together.output)
                stages.append(together)
            if sharding.split:
                output += _contributions(original)
                low_output = output
                check(replace(one, output=output), 0, 0, output)

    def product_plan(shape: ValuationShape, prior: int, prior_low: int) -> tuple[int, int]:
        if combine:
            shape = replace(shape, typed=True)
        retained = shape.paths * shape.retained * shape.months * 8

        def estimate(size: int, s: ValuationShape = shape) -> tuple[StageEstimate, StageEstimate]:
            fixed = held + retained + (BASELINE_BYTES if combine else _fixed_memory(s, copies=2))
            slices = size * s.slices * s.policies * 8
            if combine:
                disk = slices if slices > slice_memory else 0
                memory = fixed + read_bytes + size * s.aggregate * s.months * 8 + slices - disk
                minimum = disk
                files = handles + 1 + bool(disk)
            else:
                memory = fixed + _projection(s, size)
                disk = _tile_disk(s, size)
                spill = slices if s.streamed else 0
                minimum = spill + (disk - spill) // 6
                fragments = int(size > 1 and bool(s.detail_columns))
                files = handles + fragments + bool(spill)
            frame, written, low = _frames(s, size)
            streams = 1 + bool(s.detail_columns) + bool(s.seriatim_columns) + bool(s.retained)
            projecting = StageEstimate(
                "combine" if combine else "projection",
                s.product,
                s.case,
                memory,
                staged + disk,
                prior,
                files,
            )
            writing = replace(
                projecting,
                name="writing",
                memory=memory + frame * (16 + 8 * s.typed),
                output=prior + written,
                open_files=files + streams * (1 + s.typed),
            )
            check(projecting, disk, minimum, prior_low)
            check(writing, disk, minimum, prior_low + low)
            return projecting, writing

        if combine:
            size = _combine_tile(shape, slice_memory, estimate)
        else:
            maximum = plan_resources(shape).path_tile if memory_budget is None else shape.paths
            size, shape = _choose(shape, estimate, maximum)
        projecting, writing = estimate(size, shape)
        stages.extend((projecting, writing))
        plans.append(
            ResourcePlan(
                size,
                -(-shape.paths // size),
                writing.memory,
                writing.disk - staged,
                retained,
                0 if combine else shape.chunk,
            )
        )
        return writing.output, prior_low + _frames(shape, size)[2]

    if sharding is None or sharding.split:
        for shape in shapes:
            output, low_output = product_plan(shape, output, low_output)
    peak = max(stage.memory for stage in stages)
    warnings: tuple[str, ...] = ()
    if limits.available_memory is not None and peak > limits.available_memory:
        warnings = (
            f"Estimated peak {peak / MIB:,.1f} MiB exceeds available memory "
            f"of {limits.available_memory / MIB:,.1f} MiB",
        )
    return RunPlan(
        tuple(stages), tuple(plans), limits, memory_budget, disk_budget, warnings, tuple(workers)
    )
