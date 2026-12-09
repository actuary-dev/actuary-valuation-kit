"""Estimate what a valuation holds in memory and on temporary disk, and size its path tiles.

A multi-path valuation projects its paths in consecutive tiles and writes each tile's rows
before projecting the next, so what it holds depends on the tile, not on the scenario set.
The estimate counts the float64 arrays the run allocates for paths and policies: tile totals
and the bounded window of block partials, policy slices, batch grids and their formatted
rows, the scenario variables and policy fields, and the path scores retained for a scenario
summary (counted separately in `retained`). It adds `BASELINE_BYTES` for the interpreter,
the compiled kernel and the assumption tables. It is a planning figure, not a measurement.

When the run file declares a memory budget, the tiles are as large as the budget allows and
the run fails before projecting when even one path does not fit; a declared disk budget
bounds the temporary policy slices and detail fragments. Without a budget the run never
fails here, and a tile holds about `DEFAULT_TILE_BYTES`.
"""

from dataclasses import dataclass

from avk.model.emit.common import BLOCK
from avk.model.executor import PARTIAL_BYTES
from avk.runtime.errors import ConfigError

MIB = 2**20
# The per-tile working set used when no memory budget is declared.
DEFAULT_TILE_BYTES = 1024 * MIB
# The interpreter, compiled kernel and assumption tables: a conservative allowance (a warm
# TERM valuation measured 170 to 190 MiB; larger products need more).
BASELINE_BYTES = 512 * MIB
# Formatted CSV bytes per value of a per-policy-month row (shortest float text and comma).
CSV_BYTES_PER_VALUE = 24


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


@dataclass(frozen=True)
class ResourcePlan:
    path_tile: int
    tiles: int
    memory: int  # estimated peak bytes, including `retained` and `BASELINE_BYTES`
    disk: int  # estimated temporary bytes at the high-water mark
    retained: int  # bytes of path scores kept for the scenario summary


def _tile_memory(shape: ValuationShape, size: int) -> int:
    months, values = shape.months, 8
    per_block = size * shape.aggregate * months * values
    blocks = max(1, min(-(-shape.policies // BLOCK), PARTIAL_BYTES // max(1, per_block)))
    partials = (blocks + 1) * per_block  # the window and one carried block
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
    return slices + rows * shape.detail_columns * CSV_BYTES_PER_VALUE


def _fixed_memory(shape: ValuationShape) -> int:
    values = 8
    # The scenario set, the kernel inputs' copy and the executor's packed copy, unless the
    # set is generated tile by tile.
    paths = 0 if shape.generated else shape.paths
    scenarios = 3 * shape.scenario_variables * paths * shape.months * values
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
