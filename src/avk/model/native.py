"""Compile, load and run a lane kernel (`avk.model.emit.lanes`) through LLVM directly.

The module's text goes through llvmlite's optimizer to one object file, saved beside the
generated scalar module and loaded by later processes. `LaneRows` has the arguments of the
scalar driver `run_rows` (see `avk.model.emit.numba_cpu`) and the same results, bit for bit.
Work items run on Python threads: the compiled code releases the interpreter lock.
"""

import ctypes
import hashlib
import itertools
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any, cast

import llvmlite.binding as llvm  # type: ignore[import-untyped]
import numpy as np
import numpy.typing as npt
from numba import get_num_threads

from avk.model.emit.common import BLOCK, Layout
from avk.model.emit.lanes import LaneEmitter, LanePlan
from avk.model.ir import ProductIR

Array = npt.NDArray[np.float64]
Ints = npt.NDArray[np.int64]
_POOL: dict[int, ThreadPoolExecutor] = {}


def _machine() -> Any:
    llvm.initialize_native_target()
    llvm.initialize_native_asmprinter()
    target = llvm.Target.from_triple(llvm.get_process_triple())
    return target.create_target_machine(
        cpu=llvm.get_host_cpu_name(),
        features=llvm.get_host_cpu_features().flatten(),
        opt=2,
        jit=True,
    )


def processor() -> str:
    """What saved machine code depends on besides its source: compiler, processor, features."""
    parts = (
        ".".join(map(str, llvm.llvm_version_info)),
        llvm.get_process_triple(),
        llvm.get_host_cpu_name(),
        llvm.get_host_cpu_features().flatten(),
    )
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:16]


def compile_object(text: str) -> bytes:
    """The module's machine code for this processor."""
    machine = _machine()
    module = llvm.parse_assembly(text)
    module.triple = llvm.get_process_triple()
    module.data_layout = str(machine.target_data)
    options = llvm.create_pipeline_tuning_options(speed_level=2)
    options.loop_vectorization = False  # the text is vector code already
    options.slp_vectorization = False
    builder = llvm.create_pass_builder(machine, options)
    builder.getModulePassManager().run(module, builder)
    return cast(bytes, machine.emit_object(module))


class Loaded:
    """Machine code in this process, kept alive with its entry point."""

    def __init__(self, code: bytes) -> None:
        self._engine = llvm.create_mcjit_compiler(llvm.parse_assembly(""), _machine())
        self._engine.add_object_file(llvm.ObjectFileRef.from_data(code))
        self._engine.finalize_object()
        address = self._engine.get_function_address("item")
        self.item = ctypes.CFUNCTYPE(None, ctypes.c_void_p)(address)


def _aligned(count: int, dtype: Any = np.float64) -> npt.NDArray[Any]:
    """`count` 8-byte items starting on a cache line."""
    raw = np.empty(max(1, count) + 8, dtype=dtype)
    skip = (-raw.ctypes.data % 64) // 8
    return raw[skip : skip + max(1, count)]


def _ranges(groups: list[list[tuple[int, ...]]]) -> tuple[Ints, Ints]:
    """Records grouped by stage as one array, and where each stage's records start."""
    starts = np.array([0, *itertools.accumulate(len(g) for g in groups)], dtype=np.int64)
    flat = [number for group in groups for record in group for number in record]
    return np.array(flat or [0], dtype=np.int64), starts


def _pool(threads: int) -> ThreadPoolExecutor:
    if threads not in _POOL:
        _POOL[threads] = ThreadPoolExecutor(threads, thread_name_prefix="avk")
    return _POOL[threads]


class LaneRows:
    """The driver of a loaded lane kernel, called like the scalar driver."""

    def __init__(self, layout: Layout, plan: LanePlan, loaded: Loaded) -> None:
        self.layout, self.plan, self.loaded = layout, plan, loaded
        self.word = {name: k for k, name in enumerate(plan.words)}
        self.kind: list[tuple[str, int, int]] = []  # (class, stage or group, slot) by column
        place: dict[Any, tuple[str, int, int]] = {}
        for stage_index, stage in enumerate(plan.stages):
            for slot, key in enumerate(stage.members):
                if stage.varying:
                    place[key] = ("own", stage_index, slot)
        for slot, key in enumerate(plan.common):
            path = slot >= plan.common_shared
            place[key] = ("common", int(path), slot - plan.common_shared * path)
        self.place = [place[key] for key in layout.keys]
        self.dependent = [
            {key: s.dependent for s in plan.stages for key in s.members}[key] for key in layout.keys
        ]

    def _records(
        self, columns: Ints, record: Callable[[int], tuple[int, ...]]
    ) -> tuple[list[list[tuple[int, ...]]], list[list[tuple[int, ...]]]]:
        own: list[list[tuple[int, ...]]] = [[] for _ in self.plan.stages]
        common: list[list[tuple[int, ...]]] = [[], []]
        for k, column in enumerate(columns.tolist()):
            kind, group, slot = self.place[column]
            if kind == "own":
                own[group].append((slot * self.plan.lanes, *record(k)))
            else:
                common[group].append((slot, *record(k)))
        return own, common

    def __call__(self, lo: int, hi: int, *arguments: Any) -> None:
        layout, plan, lanes = self.layout, self.plan, self.plan.lanes
        fld, key, ist, prm, scn = arguments[:5]
        ntables = len(layout.tables)
        tables = arguments[5 : 5 + ntables]
        curves = arguments[5 + ntables : 5 + ntables + len(layout.curves)]
        M, st, out_idx, part, grid_idx, grid_out, sel_idx, sel_step, sel_out = arguments[
            5 + ntables + len(layout.curves) :
        ]
        S, _, nout, _ = part.shape
        policies = fld.shape[1] if len(layout.fields) else key.shape[1]
        words = np.zeros(len(plan.words), dtype=np.int64)
        kept: list[Any] = []  # arrays the words point to

        def put(name: str, value: Any) -> None:
            if name not in self.word:
                return
            if isinstance(value, np.ndarray):
                kept.append(value)
                value = value.ctypes.data
            words[self.word[name]] = value

        for name, value in (
            ("M", M),
            ("policies", policies),
            ("fld", fld),
            ("key", key),
            ("ist", ist),
            ("prm", prm),
            ("variable size", S * M),
            ("partial step", part.shape[1] * nout * M),
            ("grid path step", grid_out.shape[1] * grid_out.shape[2] * M),
            ("pick path step", sel_out.shape[1] * sel_out.shape[2]),
            ("common_path step", (len(plan.common) - plan.common_shared) * (M + 2)),
            ("copies", int(len(grid_idx) + len(sel_idx) > 0)),
        ):
            put(name, value)
        for k, table in enumerate(tables):
            put(f"table {k}", table)
            for axis, size in enumerate(table.shape):
                put(f"table size {k} {axis}", size)
        for k, curve in enumerate(curves):
            put(f"curve {k}", curve)
            put(f"curve size {k}", curve.shape[0])
        rows = grid_out.shape[2] * M
        steps = sel_step.tolist()
        for name, columns, record in (
            ("sums", out_idx, lambda k: (k * M,)),
            ("grids", grid_idx, lambda k: (k * rows,)),
            ("picks", sel_idx, lambda k: (k * sel_out.shape[2], steps[k])),
        ):
            own, common = self._records(columns, record)
            for prefix, groups in (("", own), ("common ", common)):
                flat, starts = _ranges(groups)
                put(prefix + name, flat)
                put(f"{prefix}{name} ranges", starts)
        mirrors = [k * M for k, column in enumerate(out_idx) if not self.dependent[column]]
        put("mirrors", np.array(mirrors or [0], dtype=np.int64))
        put("mirror count", len(mirrors))

        sizes = {
            "frame": 2 * plan.frame * lanes,
            "kept": (M + 2) * len(plan.kept) * lanes,
            "common": (M + 2) * plan.common_shared,
            "common_path 0": (M + 2) * (len(plan.common) - plan.common_shared) * min(st, S),
            "fields": len(layout.fields) * lanes,
            "keys": len(layout.keymaps) * lanes,
            "lane mask": lanes,
            "sites": len(plan.sites),
        }
        first_block = lo // BLOCK
        blocks = (hi - 1) // BLOCK - first_block + 1
        items = itertools.product(range(0, S, st), range(first_block, first_block + blocks))
        lock = threading.Lock()

        def worker() -> None:
            mine = words.copy()
            scratch = {name: _aligned(size) for name, size in sizes.items()}
            scratch["sites"][: len(plan.sites)] = plan.sites
            for name, array in scratch.items():
                if name in self.word:
                    mine[self.word[name]] = array.ctypes.data

            def place(name: str, value: int) -> None:
                if name in self.word:
                    mine[self.word[name]] = value

            while True:
                with lock:
                    item = next(items, None)
                if item is None:
                    return
                s0, block = item
                place("paths", min(st, S - s0))
                place("first", max(lo, block * BLOCK))
                place("last", min(hi, (block + 1) * BLOCK))
                place("path 0", scn.ctypes.data + s0 * M * 8)
                place("partial 0", part.ctypes.data + (s0 * part.shape[1] + block) * nout * M * 8)
                start = max(lo, block * BLOCK) - lo
                place("grid 0", grid_out.ctypes.data + (s0 * grid_out.shape[1] * rows + start * M) * 8)
                place("pick 0", sel_out.ctypes.data + s0 * sel_out.shape[1] * sel_out.shape[2] * 8)
                self.loaded.item(mine.ctypes.data)

        threads = min(int(get_num_threads()), blocks * -(-S // st))  # type: ignore[no-untyped-call]
        if threads <= 1:
            worker()
            return
        for done in [_pool(threads).submit(worker) for _ in range(threads)]:
            done.result()


def emit_lanes(ir: ProductIR, *, single: bool, lanes: int = 8) -> tuple[str, LanePlan]:
    return LaneEmitter(ir, single=single, lanes=lanes).module()
