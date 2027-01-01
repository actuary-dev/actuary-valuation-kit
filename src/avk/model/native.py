"""Compile, save, load and run lane kernels (`avk.model.emit.lanes`) through LLVM directly.

The module's text goes through llvmlite's optimizer to one object file, saved beside the
generated scalar module and loaded by later processes. `LaneRows` has the arguments of the
scalar driver `run_rows` (see `avk.model.emit.numba_cpu`) and the same results, bit for bit.
Work items run on Python threads: the compiled code releases the interpreter lock.

A kernel has two forms: `one` for a run with a single path, and `many`, which computes what
no path changes once for all paths. Each is compiled when first needed.
"""

import contextlib
import ctypes
import functools
import hashlib
import itertools
import json
import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

import llvmlite.binding as llvm  # type: ignore[import-untyped]
import numpy as np
import numpy.typing as npt
from numba import _helperlib, get_num_threads
from numba.core.intrinsics import INTR_MATH

from avk.model.emit import lanes as lanes_module
from avk.model.emit.common import BLOCK, Layout
from avk.model.emit.lanes import SEEN, SUMS, Key, LaneEmitter, LanePlan, StagePlan
from avk.model.ir import ProductIR

PIECE = 128  # policies of a work item that adds nothing up
Array = npt.NDArray[np.float64]
Ints = npt.NDArray[np.int64]
_POOL: dict[int, ThreadPoolExecutor] = {}
if hasattr(os, "register_at_fork"):  # a forked process inherits the pool but not its threads
    os.register_at_fork(after_in_child=_POOL.clear)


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


@functools.cache
def _origin() -> str:
    """What saved machine code depends on besides the formulas: this code, LLVM, the processor."""
    parts = (
        *(
            Path(str(file)).read_text(encoding="utf-8")
            for file in (lanes_module.__file__, __file__)
        ),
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
        # The scalar kernel's own `pow`, `exp` and `log`. Left to itself, LLVM takes the first
        # one it finds in the process, and C libraries differ in the last bit.
        for name in INTR_MATH:
            llvm.add_symbol(name, _helperlib.c_helpers[name])  # type: ignore[attr-defined]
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


def _write(path: Path, plan: LanePlan, code: bytes) -> None:
    """Save a driver as one line of JSON and its machine code; readers never see a part."""
    head = {"sha256": hashlib.sha256(code).hexdigest(), "plan": asdict(plan)}
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        temporary.write_bytes(json.dumps(head).encode() + b"\n" + code)
        os.replace(temporary, path)
    except PermissionError:  # another process holds the same driver open; it stays valid
        if not path.is_file():
            raise
    finally:
        with contextlib.suppress(OSError):
            temporary.unlink(missing_ok=True)


def _read(path: Path) -> tuple[LanePlan, bytes] | None:
    """A saved driver, or None when it is absent, unreadable or damaged."""
    try:
        head, _, code = path.read_bytes().partition(b"\n")
        found = json.loads(head)
        if found["sha256"] != hashlib.sha256(code).hexdigest():
            return None
        plan = found["plan"]
        stages = tuple(
            StagePlan(
                **{
                    **stage,
                    "members": tuple(tuple(key) for key in stage["members"]),
                    "groups": tuple(tuple(tuple(key) for key in g) for g in stage["groups"]),
                }
            )
            for stage in plan["stages"]
        )
        keys = {name: tuple(tuple(key) for key in plan[name]) for name in ("kept", "common")}
        rest = {name: tuple(plan[name]) for name in ("sites", "words")}
        return LanePlan(**{**plan, "stages": stages, **keys, **rest}), code
    except (OSError, ValueError, KeyError, TypeError):
        return None


class LaneRows:
    """The lane driver of one kernel, called like the scalar driver."""

    one_nan = True  # the grids it writes hold no NaN but `numpy.nan`

    def __init__(self, ir: ProductIR, layout: Layout, folder: Path) -> None:
        self.ir, self.layout, self.folder = ir, layout, folder
        self._forms: dict[frozenset[Key] | None, _Form] = {}
        self._lock = threading.Lock()

    def _file(self, wanted: frozenset[Key] | None) -> Path:
        # A saved plan places the columns by name. The kernel's identity does not hold the names:
        # a product with two of them exchanged has the same source.
        held = [self.layout.keys]
        if wanted is not None:
            held.append(tuple(key for key in self.layout.keys if key in wanted))
        names = hashlib.sha256(repr(held).encode()).hexdigest()[:8]
        return self.folder / f"lanes-{'one' if wanted is None else 'many'}-{_origin()}-{names}.bin"

    def saved(self) -> bool:
        """Whether `build` would load the driver for one path rather than compile it."""
        return None in self._forms or _read(self._file(None)) is not None

    def build(self, wanted: frozenset[Key] | None = None) -> bool:
        """Load or compile the form for one path or, with `wanted`, the form for many paths
        that gives those columns; True when it was not compiled now."""
        with self._lock:
            if wanted in self._forms:
                return True
            path = self._file(wanted)
            found = _read(path)
            if found is None:
                text, plan = LaneEmitter(self.ir, single=wanted is None, wanted=wanted).module()
                code = compile_object(text)
                _write(path, plan, code)
                self._forms[wanted] = _Form(self.layout, plan, Loaded(code))
                return False
            self._forms[wanted] = _Form(self.layout, found[0], Loaded(found[1]))
            return True

    def __call__(self, lo: int, hi: int, *arguments: Any) -> None:
        first = 5 + len(self.layout.tables) + len(self.layout.curves)
        out_idx, partial, grid_idx, _, sel_idx = arguments[first + 2 : first + 7]
        wanted = None
        if partial.shape[0] > 1:  # many paths repay a kernel that computes only what is asked
            asked = (int(k) for index in (out_idx, grid_idx, sel_idx) for k in index)
            wanted = frozenset(self.layout.keys[k] for k in asked)
        self.build(wanted)
        self._forms[wanted].run(lo, hi, *arguments)


class _Form:
    """One compiled form: packs a call's arguments into words and runs its work items."""

    def __init__(self, layout: Layout, plan: LanePlan, loaded: Loaded) -> None:
        self.layout, self.plan, self.loaded = layout, plan, loaded
        self.word = {name: k for k, name in enumerate(plan.words)}
        place: dict[Any, tuple[str, int, int]] = {}  # (class, group, slot)
        self.groups = [group for stage in plan.stages for group in stage.groups]
        for index, group in enumerate(self.groups):
            place |= {key: ("own", index, slot) for slot, key in enumerate(group)}
        for slot, key in enumerate(plan.common):
            path = slot >= plan.common_shared
            place[key] = ("common", int(path), slot - plan.common_shared * path)
        dependent = {key: stage.dependent for stage in plan.stages for key in stage.members}
        # A column the form leaves out is never asked for.
        self.place = [place.get(key, ("", 0, 0)) for key in layout.keys]
        self.dependent = [dependent.get(key, False) for key in layout.keys]

    def _records(
        self, columns: Ints, record: Callable[[int], tuple[int, ...]]
    ) -> tuple[list[list[tuple[int, ...]]], list[list[tuple[int, ...]]]]:
        own: list[list[tuple[int, ...]]] = [[] for _ in self.groups]
        common: list[list[tuple[int, ...]]] = [[], []]
        for k, column in enumerate(columns.tolist()):
            kind, group, slot = self.place[column]
            if kind == "own":
                own[group].append((slot * self.plan.lanes, *record(k)))
            else:
                common[group].append((slot, *record(k)))
        return own, common

    def run(self, lo: int, hi: int, *arguments: Any) -> None:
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
            if name == "sums":
                sums = 0
                for group in own:
                    # Whole fours: a repeated column's total has no row to go to.
                    group += [(last[0], -1) for last in group[-1:]] * (-len(group) % SUMS)
                    width = len(group)
                    group[:] = [(*r, sums * M + k, width) for k, r in enumerate(group)]
                    sums += width
                put("sum count", sums)
            for prefix, groups in (("", own), ("common ", common)):
                flat, starts = _ranges(groups)
                put(prefix + name, flat)
                put(f"{prefix}{name} ranges", starts)
        mirrors = [k * M for k, column in enumerate(out_idx) if not self.dependent[column]]
        put("mirrors", np.array(mirrors or [0], dtype=np.int64))
        put("mirror count", len(mirrors))

        sizes = {
            "frame": 2 * plan.frame * lanes,
            "brief": plan.brief * lanes,
            "month sums 0": min(st, S) * M * sums,
            "kept": (M + 2) * len(plan.kept) * lanes,
            "common": (M + 2) * plan.common_shared,
            "common_path 0": (M + 2) * (len(plan.common) - plan.common_shared) * min(st, S),
            "fields": len(layout.fields) * lanes,
            "keys": len(layout.keymaps) * lanes,
            "lane mask": lanes,
            "sites": len(plan.sites),
            "seen 0": min(st, S) * M * SEEN * plan.seen,
        }
        # Totals add one policy after another, so a thread takes a whole block. Without totals
        # any policies may be computed apart, and small pieces keep every thread busy.
        step = BLOCK if nout else PIECE
        pieces = range(lo // step * step, hi, step)
        items = itertools.product(range(0, S, st), pieces)
        lock = threading.Lock()

        def worker() -> None:
            mine = words.copy()
            scratch = {name: _aligned(size) for name, size in sizes.items()}
            scratch["sites"][: len(plan.sites)] = plan.sites
            scratch["seen 0"].fill(0.0)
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
                s0, at = item
                start = max(lo, at)
                place("paths", min(st, S - s0))
                place("first", start)
                place("last", min(hi, at + step))
                place("path 0", scn.ctypes.data + s0 * M * 8)
                place(
                    "partial 0",
                    part.ctypes.data + (s0 * part.shape[1] + at // BLOCK) * nout * M * 8,
                )
                row = s0 * grid_out.shape[1] * rows + (start - lo) * M
                place("grid 0", grid_out.ctypes.data + row * 8)
                place("pick 0", sel_out.ctypes.data + s0 * sel_out.shape[1] * sel_out.shape[2] * 8)
                self.loaded.item(mine.ctypes.data)

        most = len(pieces) * -(-S // st)
        threads = min(int(get_num_threads()), most)  # type: ignore[no-untyped-call]
        if threads <= 1:
            worker()
            return
        for done in [_pool(threads).submit(worker) for _ in range(threads)]:
            done.result()
