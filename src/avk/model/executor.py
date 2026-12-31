"""The explicit-input executor: arrays in, projections out.

`project(kernel, inputs, request)` reads only its arguments. It packs the named inputs in the
kernel's layout order and runs the driver over work items: a scenario tile and a logical
block of `BLOCK` policies in input order. Every logical block has a fixed identity, its
global block number (`LogicalBlock`), and consecutive paths projected together form a
`PathTile`. The driver adds each block's policies, in input order, into one partial per path
and block; `OrderedReduction` then adds each path's partials in ascending block order. Only
a bounded window of blocks is held at once, so the partials never scale with the book. Every
month of every policy is computed. Threads, batch sizes, windows and tiles never change a
bit.

`reference_project` is the earlier route, which holds the partials of every block of the
book at once. It stays as the test oracle for `project`.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import cast

import numpy as np
import numpy.typing as npt

from avk.model.data import Table
from avk.model.emit.common import BLOCK
from avk.model.kernel import Kernel

Array = npt.NDArray[np.float64]
# The aggregate buffer of one work item, which sizes the default scenario tile: small enough
# to stay in a core's cache.
TILE_BYTES = 2 * 1024 * 1024
# The earlier default (scenario-dependent columns only), kept by `reference_project`.
REFERENCE_TILE_BYTES = 4 * 1024 * 1024
# Most bytes of block partials `project` holds by default (always at least one block).
PARTIAL_BYTES = 64 * 2**20


@dataclass(frozen=True)
class LogicalBlock:
    """Policies `[start, stop)` of a book: its `index`-th logical block of `BLOCK` policies."""

    index: int
    start: int
    stop: int


def logical_blocks(policies: int, *, offset: int = 0) -> tuple[LogicalBlock, ...]:
    """The logical blocks of the policies `[offset, offset + policies)`; `offset` lies on a
    block boundary, so a chunk of a larger book keeps the book's block identities."""
    if policies < 0 or offset < 0 or offset % BLOCK:
        raise ValueError("logical blocks need policies >= 0 and an offset on a block boundary")
    stop = offset + policies
    return tuple(
        LogicalBlock(start // BLOCK, start, min(stop, start + BLOCK))
        for start in range(offset, stop, BLOCK)
    )


@dataclass(frozen=True)
class PathTile:
    """Paths `[start, stop)` in scenario order, projected together: the `index`-th tile."""

    index: int
    start: int
    stop: int

    @property
    def size(self) -> int:
        return self.stop - self.start


def path_tiles(paths: int, size: int | None = None) -> tuple[PathTile, ...]:
    """Consecutive tiles of `size` paths (default: one tile); only the last may be smaller."""
    if paths < 1 or (size is not None and size < 1):
        raise ValueError("path tiles need paths >= 1 and a positive size")
    step = size or paths
    return tuple(
        PathTile(index, start, min(paths, start + step))
        for index, start in enumerate(range(0, paths, step))
    )


class OrderedReduction:
    """Adds per-block partials `(paths, outputs, months)` into `total` in ascending block order,
    whatever order the blocks complete in.

    `total` is updated in place, starting with block `first`. A block that completes before
    an earlier one waits, copied, until the gap is filled; every waiting block lies within
    `window` blocks of the next one to add, so the memory held is bounded. Adding each path's
    blocks in this one order keeps a total bitwise equal however the work was scheduled.
    """

    def __init__(
        self, total: Array, *, first: int = 0, window: int = 1, shared: bool = False
    ) -> None:
        if window < 1:
            raise ValueError("the reduction window holds at least one block")
        self.total = total
        self._shape = total[:1].shape if shared else total.shape
        self.next = first
        self.window = window
        self._waiting: dict[int, Array] = {}

    @property
    def waiting(self) -> tuple[int, ...]:
        """The completed blocks held until an earlier block arrives."""
        return tuple(sorted(self._waiting))

    def add(self, block: int, partial: Array) -> None:
        if block < self.next or block in self._waiting:
            raise ValueError(f"block {block} was already added")
        if block >= self.next + self.window:
            raise ValueError(
                f"block {block} completed outside the window of {self.window} blocks "
                f"starting at block {self.next}"
            )
        if partial.shape != self._shape:
            raise ValueError(f"a block partial has shape {partial.shape}, not {self._shape}")
        if block != self.next:
            self._waiting[block] = partial.copy()
            return
        self.total += partial
        self.next += 1
        while self.next in self._waiting:
            self.total += self._waiting.pop(self.next)
            self.next += 1


def _floats(value: npt.ArrayLike) -> Array:
    array = np.array(value, dtype=np.float64, order="C", copy=True)
    array.flags.writeable = False
    return array


def _indices(value: npt.ArrayLike) -> npt.NDArray[np.int64]:
    array = np.array(value, dtype=np.int64, order="C", copy=True)
    array.flags.writeable = False
    return array


@dataclass(frozen=True)
class KernelInputs:
    """Everything a kernel reads, as read-only arrays named by the kernel's layout.

    `fields` are per-policy float64 vectors; `keys` the dense keymap indices per
    `(table, axis)`; `tables` the loaded tables; `params` one float64 vector per basis, in the
    layout's order for that basis; `scenarios` the reached `(S, M)` scenario variables;
    `run_params` the run type's parameters by name (the kernel reads those its layout lists);
    `curves` the monthly schedules by name, each a nonempty float64 vector.
    """

    fields: Mapping[str, Array]
    keys: Mapping[tuple[str, int], npt.NDArray[np.int64]]
    tables: Mapping[str, Table]
    params: Mapping[str, Array]
    scenarios: Mapping[str, Array]
    policies: int
    paths: int
    months: int
    run_params: Mapping[str, float] = field(default_factory=dict)
    curves: Mapping[str, Array] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.policies < 0 or self.paths < 1 or self.months < 1:
            raise ValueError("KernelInputs need policies >= 0, paths >= 1 and months >= 1")
        fields = {name: _floats(value) for name, value in self.fields.items()}
        keys = {name: _indices(value) for name, value in self.keys.items()}
        shapes = [(name, value.shape) for name, value in fields.items()]
        shapes += [(f"{table}/{axis}", value.shape) for (table, axis), value in keys.items()]
        for label, shape in shapes:
            if shape != (self.policies,):
                raise ValueError(f"{label}: expected one value per policy")
        scenarios = {name: _floats(value) for name, value in self.scenarios.items()}
        for name, value in scenarios.items():
            if value.shape != (self.paths, self.months):
                raise ValueError(f"{name}: expected shape {(self.paths, self.months)}")
        params = {name: _floats(value) for name, value in self.params.items()}
        curves = {name: _floats(value) for name, value in self.curves.items()}
        for name, value in curves.items():
            if value.ndim != 1 or not value.size:
                raise ValueError(f"{name}: a curve is a nonempty vector")
        object.__setattr__(self, "curves", MappingProxyType(curves))
        object.__setattr__(self, "fields", MappingProxyType(fields))
        object.__setattr__(self, "keys", MappingProxyType(keys))
        object.__setattr__(self, "tables", MappingProxyType(dict(self.tables)))
        object.__setattr__(self, "params", MappingProxyType(params))
        object.__setattr__(self, "scenarios", MappingProxyType(scenarios))
        run_params = {name: float(value) for name, value in self.run_params.items()}
        object.__setattr__(self, "run_params", MappingProxyType(run_params))


@dataclass(frozen=True)
class OutputRequest:
    """What a projection returns: aggregates by column label, one-value-per-policy slices at
    `(label, step)`, per-policy-month grids by label (every column when `diagnostics`), and
    the policies per `on_batch` call (None: one batch; it never changes a number)."""

    aggregate: tuple[str, ...] = ()
    slices: tuple[tuple[str, int], ...] = ()
    grids: tuple[str, ...] = ()
    diagnostics: bool = False
    batch_size: int | None = None


@dataclass(frozen=True)
class Batch:
    """One batch's per-policy-month grids `(S, len(columns), stop - start, M)`; `S` counts the
    paths of `tile` when the projection was restricted to one."""

    start: int
    stop: int
    columns: tuple[str, ...]
    grids: Array
    tile: PathTile | None = None


@dataclass(frozen=True)
class Projection:
    aggregate: Array  # (S, len(request.aggregate), M)
    slices: Array  # (S, len(request.slices), P)
    grid_columns: tuple[str, ...] = ()
    grids: Array | None = field(default=None)  # (S, ngrid, P, M) when no on_batch is given
    tile: PathTile | None = None  # the paths projected, when restricted to a tile


def _one_nan(*results: Array) -> None:
    """Give every NaN the same bits. IEEE arithmetic leaves the sign and payload of a NaN
    open, so two compilations of one formula may differ in them; no other value is touched."""
    for values in results:
        np.copyto(values, np.nan, where=np.isnan(values))


def _grid_columns(kernel: Kernel, request: OutputRequest) -> tuple[str, ...]:
    if not request.diagnostics:
        return request.grids
    return request.grids + tuple(c for c in kernel.columns if c not in request.grids)


def _rows(kernel: Kernel, labels: tuple[str, ...], what: str) -> npt.NDArray[np.int64]:
    unknown = [label for label in labels if label not in kernel.columns]
    if unknown:
        raise ValueError(f"{what}: unknown kernel columns {unknown}")
    return np.array([kernel.columns.index(label) for label in labels], dtype=np.int64)


def _pack(
    kernel: Kernel,
    inputs: KernelInputs,
    paths: PathTile | None = None,
    *,
    totals_only: bool = False,
) -> tuple[object, ...]:
    layout, n = kernel.layout, inputs.policies
    missing = [name for name in layout.fields if name not in inputs.fields]
    missing += [name for name, _ in layout.tables if name not in inputs.tables]
    missing += [name for name in layout.scen_vars if name not in inputs.scenarios]
    missing += [f"{t}/{a}" for t, a in layout.keymaps if (t, a) not in inputs.keys]
    missing += [basis for basis in layout.bases if basis not in inputs.params]
    missing += [name for name in layout.run_params if name not in inputs.run_params]
    missing += [name for name, _ in layout.curves if name not in inputs.curves]
    if missing:
        raise ValueError(f"inputs lack {missing}")
    for name in layout.monthly_params:
        values = inputs.curves[name]
        if values.shape != (inputs.months,) or not np.isfinite(values).all():
            raise ValueError(f"{name}: monthly run parameter needs {inputs.months} finite values")
    fld = np.empty((len(layout.fields), n))
    for j, name in enumerate(layout.fields):
        fld[j] = inputs.fields[name]
    key = np.empty((len(layout.keymaps), n), dtype=np.int64)
    for j, keymap in enumerate(layout.keymaps):
        key[j] = inputs.keys[keymap]
    ist = np.array(
        [inputs.tables[name].axes[axis].start for name, axis in layout.starts], dtype=np.int64
    )
    prm = np.concatenate(
        [np.empty(0), *(inputs.params[basis] for basis in layout.bases)], dtype=np.float64
    )
    if prm.shape != (len(layout.params),):
        raise ValueError(f"expected {len(layout.params)} parameters, got {prm.shape[0]}")
    run = np.array([inputs.run_params[name] for name in layout.run_params], dtype=np.float64)
    prm = np.concatenate([prm, run])
    count = inputs.paths if paths is None else paths.size
    rows = slice(None) if paths is None else slice(paths.start, paths.stop)
    variables = [inputs.scenarios[name][rows] for name in layout.scen_vars]
    # Identical paths can share a block partial. Compare bytes so even the sign of zero counts.
    if (
        totals_only
        and count > 1
        and all(memoryview(v[1:]).cast("B") == memoryview(v[:-1]).cast("B") for v in variables)
    ):
        count = 1
    scn = np.empty((len(variables), count, inputs.months))
    for j, values in enumerate(variables):
        scn[j] = values[:count]
    tables = tuple(np.array(inputs.tables[name].values, order="C") for name, _ in layout.tables)
    # Writable copies, like the tables: `KernelInputs` freezes its arrays, and Numba types a
    # read-only array apart from the writable one the kernel was compiled for, so passing
    # the frozen curves made every first run compile the whole kernel a second time.
    curves = tuple(np.array(inputs.curves[name], order="C") for name, _ in layout.curves)
    return (fld, key, ist, prm, scn, *tables, *curves, inputs.months)


def default_scenario_tile(kernel: Kernel, paths: int, outputs: int, months: int) -> int:
    """Scenarios per tile when `project` is given none: as many as `TILE_BYTES` of aggregate
    buffer hold, at least one, at most `paths`.

    Every scenario of a tile shares one computation of the scenario-independent columns, so a
    larger tile repeats less work, but each lane of policies adds to the buffer of every
    scenario of its tile, so past the cache it waits on memory. The tile never changes a
    number.
    """
    return min(paths, max(1, TILE_BYTES // max(1, outputs * months * 8)))


def _check_aggregate(aggregate: Array | None, shape: tuple[int, int, int]) -> None:
    if aggregate is not None and (
        aggregate.shape != shape or aggregate.dtype != np.float64 or not aggregate.flags.writeable
    ):
        raise ValueError("aggregate must be writable float64 with shape (S, outputs, M)")


def project(
    kernel: Kernel,
    inputs: KernelInputs,
    request: OutputRequest,
    *,
    tile: int | None = None,
    on_batch: Callable[[Batch], None] | None = None,
    scenario_tile: int | None = None,
    aggregate: Array | None = None,
    paths: PathTile | None = None,
    window: int | None = None,
    completion: Callable[[tuple[int, ...]], Sequence[int]] | None = None,
    on_block: Callable[[int, Array], None] | None = None,
) -> Projection:
    """Project every policy of the paths of `paths` (default: every path); aggregates are
    summed in logical blocks, each path's blocks added in ascending block order.

    On the CPU one physical tile is one policy per thread; `tile` is reserved for the GPU
    driver and must be None or positive. Scenario-dependent columns are computed for
    `scenario_tile` scenarios at a time (default: `default_scenario_tile`). The driver
    runs over at most `window` logical blocks at a time (default: as many as
    `PARTIAL_BYTES` of partials hold, at least one), so the partials held never
    scale with the book. `completion`, given the block numbers each driver call completes,
    returns the order in which they reach the reduction (a permutation; default ascending).
    No tile, window or completion order changes a number. `on_batch` receives each batch's
    grids as new arrays; without it the grids of the whole book are returned.
    An optional writable float64 aggregate `(paths, outputs, M)` is continued in place,
    adding each logical block in order. Callers must pass consecutive input chunks starting
    on BLOCK boundaries (only the last chunk may end in a partial block).
    `on_block`, when given, receives every completed block's number (counted from the
    chunk's first block) and its partial `(paths, outputs, M)` in ascending block order, as
    a view valid only during the call: a sharded run stores block contributions with it.
    """
    if tile is not None and tile < 1:
        raise ValueError("tile must be None or a positive number of policies")
    if scenario_tile is not None and scenario_tile < 1:
        raise ValueError("scenario_tile must be None or a positive number of scenarios")
    if window is not None and window < 1:
        raise ValueError("window must be None or a positive number of logical blocks")
    if request.batch_size is not None and request.batch_size < 1:
        raise ValueError("batch_size must be None or positive")
    if paths is not None and not 0 <= paths.start < paths.stop <= inputs.paths:
        raise ValueError(f"paths {paths.start} to {paths.stop} lie outside the scenario set")
    out_idx = _rows(kernel, request.aggregate, "aggregate")
    grid_columns = _grid_columns(kernel, request)
    grid_idx = _rows(kernel, grid_columns, "grids")
    sel_idx = _rows(kernel, tuple(label for label, _ in request.slices), "slices")
    sel_step = np.array([step for _, step in request.slices], dtype=np.int64)
    M, P = inputs.months, inputs.policies
    S = paths.size if paths is not None else inputs.paths
    if ((sel_step < 0) | (sel_step >= M)).any():
        raise ValueError("slice steps must lie inside the projection")
    nout, ngrid, nsel = len(out_idx), len(grid_idx), len(sel_idx)
    _check_aggregate(aggregate, (S, nout, M))
    totals_only = nout > 0 and not ngrid and not nsel and on_block is None
    packed = _pack(kernel, inputs, paths, totals_only=totals_only)
    fld, key, scn = (
        cast(Array, packed[0]),
        cast(npt.NDArray[np.int64], packed[1]),
        cast(Array, packed[4]),
    )
    ist, prm, rest = packed[2], packed[3], packed[5:]
    work_paths = scn.shape[1]
    st = min(work_paths, scenario_tile or default_scenario_tile(kernel, work_paths, nout, M))
    nblocks = -(-P // BLOCK)
    blocks = max(1, min(nblocks, window or PARTIAL_BYTES // max(1, work_paths * nout * M * 8)))
    total = aggregate if aggregate is not None else np.zeros((S, nout, M))
    # Equal openings need just one sum. Different openings need each addition in order,
    # but even then only one copy of a waiting block is needed.
    shared = work_paths != S
    expand = shared and (
        aggregate is None
        or all(np.array_equal(row.view(np.uint64), total[0].view(np.uint64)) for row in total[1:])
    )
    reduction = OrderedReduction(total[:1] if expand else total, window=blocks, shared=shared)
    # Each driver call views a contiguous prefix as (work_paths, count, nout, M).
    buffer = np.zeros(work_paths * blocks * nout * M)
    carry: Array | None = None  # the partial of a block a batch boundary splits
    sel_out = np.full((S, nsel, P), np.nan)
    # Batches bound the grids handed over; without a grid the threads share the whole book.
    size = (request.batch_size if ngrid else None) or max(P, 1)
    whole = None if on_batch is not None or not ngrid else np.empty((S, ngrid, P, M))
    for lo in range(0, P, size):
        hi = min(P, lo + size)
        # Aggregate-only requests pass no grid or slice rows (empty arrays) to the one driver.
        grid_out = np.empty((S, ngrid, hi - lo, M))
        start = lo
        while start < hi:
            first = start // BLOCK
            stop = min(hi, (first + blocks) * BLOCK)
            count = (stop - 1) // BLOCK - first + 1
            base = first * BLOCK
            part = buffer[: work_paths * count * nout * M].reshape(work_paths, count, nout, M)
            part.fill(0.0)
            if carry is not None:
                part[:, 0] = carry
                carry = None
            whole_batch = start == lo and stop == hi
            grids = grid_out if whole_batch else np.empty((S, ngrid, stop - start, M))
            sel = np.full((S, nsel, stop - base), np.nan)
            kernel.run_rows(
                start - base,
                stop - base,
                np.ascontiguousarray(fld[:, base:stop]),
                np.ascontiguousarray(key[:, base:stop]),
                ist,
                prm,
                scn,
                *rest,
                st,
                out_idx,
                part,
                grid_idx,
                grids,
                sel_idx,
                sel_step,
                sel,
            )
            sel_out[:, :, start:stop] = sel[:, :, start - base :]
            if not whole_batch:
                grid_out[:, :, start - lo : stop - lo] = grids
            done = tuple(b for b in range(first, first + count) if min(P, (b + 1) * BLOCK) <= stop)
            if len(done) < count:
                carry = part[:, count - 1].copy()
            order = tuple(completion(done)) if completion is not None else done
            if sorted(order) != list(done):
                raise ValueError("completion must return a permutation of the completed blocks")
            for b in order:
                reduction.add(b, part[:, b - first])
            if on_block is not None:
                for b in done:
                    on_block(b, part[:, b - first])
            start = stop
        if not getattr(kernel.run_rows, "one_nan", False):
            _one_nan(grid_out)
        if whole is not None:
            whole[:, :, lo:hi] = grid_out
        if on_batch is not None and ngrid:
            on_batch(Batch(lo, hi, grid_columns, grid_out, paths))
    if reduction.next != nblocks or carry is not None:
        raise AssertionError("every logical block is reduced exactly once")
    _one_nan(reduction.total, sel_out)
    if expand:
        total[1:] = total[0]
    return Projection(total, sel_out, grid_columns, whole, paths)


def reference_project(
    kernel: Kernel,
    inputs: KernelInputs,
    request: OutputRequest,
    *,
    tile: int | None = None,
    on_batch: Callable[[Batch], None] | None = None,
    scenario_tile: int | None = None,
    aggregate: Array | None = None,
) -> Projection:
    """The earlier route, kept as the test oracle for `project`: every path at once, with the
    partials of every logical block of the book held until the end.

    Arguments as for `project`.
    """
    if tile is not None and tile < 1:
        raise ValueError("tile must be None or a positive number of policies")
    if scenario_tile is not None and scenario_tile < 1:
        raise ValueError("scenario_tile must be None or a positive number of scenarios")
    if request.batch_size is not None and request.batch_size < 1:
        raise ValueError("batch_size must be None or positive")
    out_idx = _rows(kernel, request.aggregate, "aggregate")
    grid_columns = _grid_columns(kernel, request)
    grid_idx = _rows(kernel, grid_columns, "grids")
    sel_idx = _rows(kernel, tuple(label for label, _ in request.slices), "slices")
    sel_step = np.array([step for _, step in request.slices], dtype=np.int64)
    S, M, P = inputs.paths, inputs.months, inputs.policies
    if ((sel_step < 0) | (sel_step >= M)).any():
        raise ValueError("slice steps must lie inside the projection")
    if aggregate is not None and (
        aggregate.shape != (S, len(out_idx), M)
        or aggregate.dtype != np.float64
        or not aggregate.flags.writeable
    ):
        raise ValueError("aggregate must be writable float64 with shape (S, outputs, M)")
    args = _pack(kernel, inputs)
    dependent = len(kernel.columns) - kernel.layout.independent
    st = min(S, scenario_tile or max(1, REFERENCE_TILE_BYTES // max(1, dependent * M * 8)))
    part = np.zeros((S, -(-P // BLOCK), len(out_idx), M))
    sel_out = np.full((S, len(sel_idx), P), np.nan)
    size = request.batch_size or max(P, 1)
    whole = (
        None if on_batch is not None or not len(grid_idx) else np.empty((S, len(grid_idx), P, M))
    )
    for lo in range(0, P, size):
        hi = min(P, lo + size)
        # Aggregate-only requests pass no grid or slice rows (empty arrays) to the one driver.
        grid_out = np.empty((S, len(grid_idx), hi - lo, M))
        kernel.run_rows(
            lo, hi, *args, st, out_idx, part, grid_idx, grid_out, sel_idx, sel_step, sel_out
        )
        _one_nan(grid_out)
        if whole is not None:
            whole[:, :, lo:hi] = grid_out
        if on_batch is not None and len(grid_idx):
            on_batch(Batch(lo, hi, grid_columns, grid_out))
    if aggregate is None:
        aggregate = np.zeros((S, len(out_idx), M))
    for block in range(part.shape[1]):  # blocks in order: the fixed summation order
        aggregate += part[:, block]
    _one_nan(aggregate, sel_out)
    return Projection(aggregate, sel_out, grid_columns, whole)
