"""Kernels: a product definition compiled for one basis set and device, cached on disk.

`compile_product` builds the IR, emits one module and hashes it. The identity is the sha256 of
the generated scalar source plus the emitter version, the Numba version, the driver and the
target, so docstrings and labels, which are never emitted, cannot change it. The scalar module
is written once per identity to `<cache>/kernels/<code>-<identity16>/kernel.py` (never
rewritten, so that source stamps and caches stay valid).

The default driver, `lanes`, runs the same formulas as vector code (`avk.model.emit.lanes`),
compiled through LLVM in seconds and saved beside the module. The `reference` driver is the
scalar module compiled by Numba, with its own disk cache: the test oracle. With
`NUMBA_DISABLE_JIT=1` nothing is compiled and the scalar module runs as pure Python.

Within a process a loaded kernel is reused by identity: compiling is idempotent, and nothing
about a run is kept.
"""

import contextlib
import hashlib
import importlib.util
import os
import pickle
import platform
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numba
from numba import types
from numba.core.errors import NumbaError

from avk.model.cache import cache_root, numba_cache_dir
from avk.model.compiler import build_ir, restrict
from avk.model.emit import numba_cpu
from avk.model.emit.common import Layout
from avk.model.ir import ProductIR
from avk.model.lang import Product
from avk.model.manifest import Manifest
from avk.model.native import LaneRows

EMITTER = "avk-emitter-4"
DEVICES = ("cpu",)
DRIVERS = ("lanes", "reference")
_LOADED: dict[str, Callable[..., None]] = {}


class KernelBuildError(RuntimeError):
    """Generated code that the device compiler rejects (the run layer reports `KernelError`)."""


@dataclass(frozen=True)
class Kernel:
    """Compiled functions and metadata only; nothing in it changes after compilation."""

    identity: str
    columns: tuple[str, ...]  # scratch rows: `name` or `name@basis` (see `Layout.columns`)
    manifest: Mapping[str, Manifest]  # reached requirements per basis
    ir: ProductIR
    layout: Layout
    source: str
    compile_seconds: float  # compiling, or loading from the cache
    run_rows: Callable[..., None]  # the driver, called as `numba_cpu` writes it
    cache_hit: bool = False  # the driver was loaded, not compiled
    path: Path | None = None  # the generated module


@dataclass(frozen=True)
class Emitted:
    """A definition's generated kernel source and identity, before any compilation."""

    ir: ProductIR
    source: str
    layout: Layout
    identity: str
    driver: str = "lanes"


def target(device: str) -> str:
    return f"{device}-{platform.machine()}"


def emit_product(
    definition: type[Product],
    *,
    bases: tuple[str, ...],
    device: str = "cpu",
    outputs: Iterable[tuple[str, str | None]] | None = None,
    driver: str = "lanes",
) -> Emitted:
    """Check, schedule and emit `definition`, and hash the source into its identity.

    `outputs` restricts the kernel to those column keys and what they read (see
    `avk.model.compiler.restrict`); a restricted kernel has its own source and identity.
    `driver` is one of `DRIVERS`; the `reference` driver is the test oracle for the default.
    """
    if driver not in DRIVERS:
        raise ValueError(f"unknown driver {driver!r}; expected one of {DRIVERS}")
    if device not in DEVICES:
        raise ValueError(f"device {device!r} is not available in this release")
    ir = build_ir(definition, bases=bases)
    if outputs is not None:
        ir = restrict(ir, outputs)
    source, layout = numba_cpu.emit(ir)
    identity = hashlib.sha256(
        "\n".join((source, EMITTER, numba.__version__, driver, target(device))).encode()
    ).hexdigest()
    return Emitted(ir, source, layout, identity, driver)


def _signature(tables: tuple[int, ...]) -> Any:
    """The driver's Numba signature: C-contiguous arrays, one per table (or curve) of its
    dimension."""
    numba_array: Any = types.Array

    def array(dtype: Any, ndim: int) -> Any:
        return numba_array(dtype, ndim, "C")

    args = (
        array(types.float64, 2),
        array(types.int64, 2),
        array(types.int64, 1),
        array(types.float64, 1),
        array(types.float64, 3),
        *(array(types.float64, ndim) for ndim in tables),
        types.int64,  # M
        types.int64,  # st, the scenario tile
    )
    accumulate = (array(types.int64, 1), array(types.float64, 4))
    rows = (
        array(types.int64, 1),
        array(types.float64, 4),
        array(types.int64, 1),
        array(types.int64, 1),
        array(types.float64, 3),
    )
    head = (types.int64, types.int64)
    return types.void(*head, *args, *accumulate, *rows)


def _module_path(code: str, identity: str) -> Path:
    return cache_root() / "kernels" / f"{code}-{identity[:16]}" / "kernel.py"


def _module_file(code: str, identity: str, source: str) -> Path:
    """The generated module's file, written once; an existing file must hold this source."""
    path = _module_path(code, identity)
    folder = path.parent
    if not path.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        temporary = folder / f".kernel.{os.getpid()}.tmp"
        temporary.write_text(source, encoding="utf-8")
        try:
            os.link(temporary, path)  # never replaces a file another process wrote
        except FileExistsError:
            pass
        except OSError:  # no hard links on this file system
            if not path.is_file():
                os.replace(temporary, path)
        finally:
            with contextlib.suppress(FileNotFoundError):
                temporary.unlink()
    if path.read_text(encoding="utf-8") != source:
        raise KernelBuildError(f"{path} holds another kernel's source; remove its folder")
    return path


def _load(identity: str, path: Path) -> Any:
    name = f"avk_kernel_{identity[:16]}"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _hits(function: Any) -> bool:
    return bool(sum(function.stats.cache_hits.values()) > 0)


def _tables(layout: Layout) -> tuple[int, ...]:
    """Dimensions of the driver's table arguments: one array per table, then one vector per
    curve."""
    return tuple(len(axes) for _, axes in layout.tables) + (1,) * len(layout.curves)


def _lanes(emitted: Emitted, folder: Path) -> LaneRows | None:
    """The lane driver, or None where nothing is compiled (`NUMBA_DISABLE_JIT=1`)."""
    config: Any = numba.config
    if emitted.driver != "lanes" or config.DISABLE_JIT:
        return None
    return LaneRows(emitted.ir, emitted.layout, folder)


def _use_cache() -> None:
    config: Any = numba.config
    if not config.CACHE_DIR:  # Numba was imported before Actuary Valuation Kit set its default
        config.CACHE_DIR = str(numba_cache_dir())


def is_compiled(emitted: Emitted) -> bool:
    """Whether `compile_product` would load this kernel's driver rather than compile it.

    True only if this process holds the driver, or the generated module is on disk with this
    source beside a complete driver for this processor. For the `reference` driver, Numba's
    index names it. A module left by an interrupted build, a removed or damaged driver file, a
    rewritten module and a cache copied from another processor all give False. Nothing is
    compiled.
    """
    if emitted.identity in _LOADED:
        return True
    path = _module_path(emitted.ir.code, emitted.identity)
    if not path.is_file() or path.read_text(encoding="utf-8") != emitted.source:
        return False
    lanes = _lanes(emitted, path.parent)
    if lanes is not None:
        return lanes.saved()
    _use_cache()
    rows = _load(emitted.identity, path).run_rows
    if not hasattr(rows, "compile"):  # NUMBA_DISABLE_JIT=1: there is nothing to compile
        return True
    # The lookup Numba makes before it compiles, without loading the driver.
    cache = rows._cache
    key = cache._index_key(_signature(_tables(emitted.layout)), rows.targetctx.codegen())
    try:
        name = cache._cache_file._load_index().get(key)
        if name is None:
            return False
        with Path(cache._cache_file._data_path(name)).open("rb"):
            return True
    except (OSError, EOFError, pickle.UnpicklingError):
        return False


def compile_product(
    definition: type[Product],
    *,
    bases: tuple[str, ...],
    device: str = "cpu",
    outputs: Iterable[tuple[str, str | None]] | None = None,
    driver: str = "lanes",
) -> Kernel:
    """Check, schedule, emit and compile `definition` on `bases` for `device`, through the
    disk cache; `outputs` restricts it to those columns and their dependencies, and `driver`
    selects the driver (see `emit_product`)."""
    emitted = emit_product(definition, bases=bases, device=device, outputs=outputs, driver=driver)
    ir, layout, identity = emitted.ir, emitted.layout, emitted.identity
    started = time.perf_counter()
    path = _module_file(ir.code, identity, emitted.source)
    hit = identity in _LOADED
    if not hit:
        lanes = _lanes(emitted, path.parent)
        try:
            if lanes is not None:
                hit = lanes.build()
                _LOADED[identity] = lanes
            else:
                _use_cache()
                rows = _load(identity, path).run_rows
                if hasattr(rows, "compile"):  # absent under NUMBA_DISABLE_JIT=1
                    rows.compile(_signature(_tables(layout)))
                    hit = _hits(rows)
                _LOADED[identity] = rows
        except (NumbaError, RuntimeError) as exc:
            raise KernelBuildError(f"{ir.code}: the kernel does not compile: {exc}") from exc
    rows = _LOADED[identity]
    return Kernel(
        identity,
        layout.columns,
        ir.manifest,
        ir,
        layout,
        emitted.source,
        time.perf_counter() - started,
        rows,
        hit,
        path,
    )


def is_loaded(identity: str) -> bool:
    """Whether this process holds the kernel's driver."""
    return identity in _LOADED
