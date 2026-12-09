"""Experimental FP64 CUDA driver for the valuation benchmark."""

import hashlib
import time
from dataclasses import dataclass
from importlib import import_module
from typing import Any

import numpy as np

from avk.model.emit.common import BLOCK, HELPER_NAMES, HELPERS, Layout, Stage
from avk.model.emit.numba_cpu import _arguments
from avk.model.ir import BinOp, Call, Node, ProductIR
from avk.model.kernel import Kernel, KernelBuildError, _load, _module_file, emit_product
from avk.model.lang import Product

THREADS = 128


class CudaUnavailable(RuntimeError):
    """The prototype requires the optional compiler, an NVIDIA GPU and its driver."""


def cuda_runtime() -> Any:
    try:
        cuda = import_module("numba_cuda_mlir.cuda")
    except (ImportError, OSError) as exc:
        raise CudaUnavailable("CUDA compiler unavailable; install AVK's gpu extra") from exc
    try:
        if len(cuda.gpus) == 0:
            raise CudaUnavailable("No CUDA device found")
        cuda.current_context()
    except (cuda.CudaSupportError, cuda.cudadrv.driver.CudaAPIError) as exc:
        raise CudaUnavailable(f"Cannot initialise the CUDA driver or device: {exc}") from exc
    return cuda


class _DeviceStage(Stage):
    def cell(self, row: int, month: str) -> str:
        if row < self.layout.independent:
            return f"oi[{row}, {month}, i]"
        return f"od[{row - self.layout.independent}, {month}, w]"

    def expr(self, node: Node) -> str:
        # MLIR's final device compiler can fuse a plain multiply and add even
        # with fastmath=False. AVK rounds multiplication unless it asks for fma.
        if isinstance(node, BinOp) and node.op == "*":
            return f"cuda.libdevice.dmul_rn({self.expr(node.left)}, {self.expr(node.right)})"
        return super().expr(node)

    def call(self, node: Call) -> str:
        if node.fn == "fma":
            return f"cuda.libdevice.fma({', '.join(self.expr(arg) for arg in node.args)})"
        return super().call(node)


def _projection(ir: ProductIR, layout: Layout, part: str) -> str:
    dependent = part == "d"
    args = _arguments(layout)
    extra = ", s0, ns, sel_idx, sel_step, sel, grid_idx, grid" if dependent else ""
    lines = ["@_kernel", f"def project_{part}(offset, count, oi, od, {args}{extra}):"]
    lines += ["    j = cuda.grid(1)", "    i = j"]
    if dependent:
        lines += [
            "    if j >= count * ns:",
            "        return",
            "    u = j // count",
            "    i = j % count",
            "    w = u * oi.shape[2] + i",
        ]
    else:
        lines += ["    if i >= count:", "        return"]
    lines += [f"    f{j} = fld[{j}, offset + i]" for j in range(len(layout.fields))]
    lines += [f"    k{j} = key[{j}, offset + i]" for j in range(len(layout.keymaps))]
    lines += [f"    p{j} = prm[{j}]" for j in range(len(layout.params) + len(layout.run_params))]
    for stage in ir.passes:
        emitter = _DeviceStage(ir, layout, stage, part)
        if emitter.members:
            months = "range(M - 1, -1, -1)" if stage.direction == "backward" else "range(M)"
            lines += [f"    for t in {months}:", "        tf = float(t)"]
            lines += [f"        {line}" for line in emitter.body(emitter.members)]
    if dependent:
        lines += [
            "    for k in range(sel_idx.size):",
            "        r, t = sel_idx[k], sel_step[k]",
            "        sel[u, k, i] = oi[r, t, i] if r < NI else od[r - NI, t, w]",
            "    for g in range(grid_idx.size):",
            "        r = grid_idx[g]",
            "        for t in range(M):",
            "            grid[u, g, t, i] = oi[r, t, i] if r < NI else od[r - NI, t, w]",
        ]
    return "\n".join(lines)


_REDUCE = """
@_kernel
def reduce_block(oi, od, out_idx, part, block, s0, ns, count):
    j = cuda.grid(1)
    M = part.shape[3]
    nout = out_idx.size
    if j >= ns * nout * M:
        return
    t = j % M
    c = j // M % nout
    u = j // M // nout
    r = out_idx[c]
    first = u * oi.shape[2]
    total = part[s0 + u, block, c, t]
    for i in range(count):
        v = oi[r, t, i] if r < NI else od[r - NI, t, first + i]
        if v == v:
            total += v
    part[s0 + u, block, c, t] = total
"""


def _emit(ir: ProductIR, layout: Layout) -> str:
    return "\n\n".join(
        (
            "import math\nfrom numba_cuda_mlir import cuda",
            f"NI = {layout.independent}",
            "_jit = cuda.jit(device=True, fastmath=False)\n_kernel = cuda.jit(fastmath=False)",
            HELPERS,
            "\n".join(f"{name} = _jit({name})" for name in HELPER_NAMES),
            _projection(ir, layout, "i"),
            _projection(ir, layout, "d"),
            _REDUCE,
        )
    )


@dataclass
class CudaTimings:
    compile_seconds: float = 0.0
    launch_seconds: float = 0.0
    upload_seconds: float = 0.0
    download_seconds: float = 0.0
    max_launch_seconds: float = 0.0
    peak_buffer_bytes: int = 0
    min_free_bytes: int | None = None


class CudaProjector:
    """Adapts device kernels to the CPU executor's existing block and output contract."""

    def __init__(
        self, *, policy_tile: int = BLOCK, path_tile: int = 8, memory_limit: int | None = None
    ) -> None:
        if not 1 <= policy_tile <= BLOCK or path_tile < 1:
            raise ValueError(f"CUDA tiles need 1–{BLOCK} policies and a positive path count")
        self.cuda = cuda_runtime()
        self.policy_tile = policy_tile
        self.path_tile = path_tile
        self.memory_limit = memory_limit
        self.timings = CudaTimings()
        self._kernels: dict[type[Product], Kernel] = {}
        self._compiled: dict[Any, Any] = {}

    def kernel(self, definition: type[Product], *, device: str = "cpu") -> Kernel:
        if device != "cpu":
            raise ValueError("Use the benchmark's GPU selection with a CPU run file")
        if definition in self._kernels:
            return self._kernels[definition]
        started = time.perf_counter()
        emitted = emit_product(definition, bases=tuple(getattr(definition, "BASES", ())))
        source = _emit(emitted.ir, emitted.layout)
        identity = hashlib.sha256(source.encode()).hexdigest()
        path = _module_file(emitted.ir.code, identity, source)
        module = _load(identity, path)

        def run_rows(lo: int, hi: int, *args: Any) -> None:
            try:
                self._run_rows(module, emitted.layout, lo, hi, *args)
            except (MemoryError, self.cuda.cudadrv.driver.CudaAPIError) as exc:
                raise KernelBuildError(
                    f"CUDA projection failed: {exc}. Check free device memory and tile sizes."
                ) from exc

        kernel = Kernel(
            identity,
            emitted.layout.columns,
            emitted.ir.manifest,
            emitted.ir,
            emitted.layout,
            source,
            time.perf_counter() - started,
            run_rows,
            path=path,
        )
        self._kernels[definition] = kernel
        return kernel

    def _launch(self, function: Any, threads: int, *args: Any) -> None:
        if function not in self._compiled:
            started = time.perf_counter()
            self._compiled[function] = function.specialize(*args)
            self.timings.compile_seconds += time.perf_counter() - started
        started = time.perf_counter()
        self._compiled[function][-(-threads // THREADS), THREADS](*args)
        self.cuda.synchronize()
        seconds = time.perf_counter() - started
        self.timings.launch_seconds += seconds
        self.timings.max_launch_seconds = max(self.timings.max_launch_seconds, seconds)

    def _download(self, device: Any) -> Any:
        started = time.perf_counter()
        host = device.copy_to_host()
        self.timings.download_seconds += time.perf_counter() - started
        return host

    def _run_rows(self, module: Any, layout: Layout, lo: int, hi: int, *args: Any) -> None:
        *arrays, months, _cpu_tile, out_idx, part, grid_idx, grid, sel_idx, sel_step, sel = args
        paths = part.shape[0]
        depth, width = min(paths, self.path_tile), min(hi - lo, self.policy_tile)
        ni = layout.independent
        shapes = (
            (ni, months, width),
            (len(layout.columns) - ni, months, depth * width),
            (depth, len(sel_idx), width),
            (depth, len(grid_idx), months, width),
        )
        upload = (*arrays, out_idx, part, grid_idx, sel_idx, sel_step)
        needed = sum(a.nbytes for a in upload) + sum(int(np.prod(shape)) * 8 for shape in shapes)
        context = self.cuda.current_context()
        free = context.get_memory_info().free
        budget = free if self.memory_limit is None else min(free, self.memory_limit)
        if needed > budget:
            raise KernelBuildError(
                f"CUDA tile requires {needed:,} device bytes, {budget:,} available; "
                "reduce policy/path tiles or free device memory"
            )
        self.timings.peak_buffer_bytes = max(self.timings.peak_buffer_bytes, needed)
        started = time.perf_counter()
        *packed, d_out, d_part, d_grid_idx, d_sel_idx, d_step = (
            self.cuda.to_device(a) for a in upload
        )
        self.timings.upload_seconds += time.perf_counter() - started
        oi, od, d_sel, d_grid = (self.cuda.device_array(shape, np.float64) for shape in shapes)
        free = context.get_memory_info().free
        if self.timings.min_free_bytes is None or free < self.timings.min_free_bytes:
            self.timings.min_free_bytes = free
        start = lo
        while start < hi:
            block = start // BLOCK
            stop = min(hi, start + width, (block + 1) * BLOCK)
            count = stop - start
            base = (start, count, oi, od, *packed, months)
            self._launch(module.project_i, count, *base)
            for s0 in range(0, paths, depth):
                ns = min(depth, paths - s0)
                self._launch(
                    module.project_d,
                    count * ns,
                    *base,
                    s0,
                    ns,
                    d_sel_idx,
                    d_step,
                    d_sel,
                    d_grid_idx,
                    d_grid,
                )
                if len(out_idx):
                    self._launch(
                        module.reduce_block,
                        ns * len(out_idx) * months,
                        oi,
                        od,
                        d_out,
                        d_part,
                        block,
                        s0,
                        ns,
                        count,
                    )
                if len(sel_idx):
                    sel[s0 : s0 + ns, :, start:stop] = self._download(d_sel)[:ns, :, :count]
                if len(grid_idx):
                    grid[s0 : s0 + ns, :, start - lo : stop - lo] = self._download(d_grid)[
                        :ns, :, :, :count
                    ].transpose(0, 1, 3, 2)
            start = stop
        part[:] = self._download(d_part)
