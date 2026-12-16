"""Warm kernels and the business-hours rule for cold compiles (plan section 6.1, G-10).

Valuation and Sensitivities runs of one product use the product's full valuation kernel; its
identity is listed without compiling by `avk.api.compile([code], listing=True)`. An identity is
warm when this workspace has seen it in a completed run (`warm-kernels.json`, written by the
worker from each run record) or when the engine's kernel cache holds it compiled: its generated
module (`<AVK_CACHE_DIR>/kernels/<code>-<identity16>/kernel.py`, the layout documented in
`src/avk/model/cache.py`) and Numba's saved machine code for its driver (a
`kernel.run_rows-*.py<version>.*.nbc` file in `<NUMBA_CACHE_DIR>/<code>-<identity16>_<hash>/`,
`NUMBA_CACHE_DIR` defaulting to `<AVK_CACHE_DIR>/numba`). The engine writes the module before
Numba compiles it, so a module alone, left by an interrupted compile or a cleared Numba cache,
is not warm. StressCapital, IFRS 17 and TechnicalProvisions use other kernel
identities that `compile` does not warm; this server does not materialise those run types.

A cold UNIT_LINKED kernel costs minutes (plan section 2.4), so during business hours
(`Settings.business_hours`, Monday to Friday) a job that would compile one is refused unless
the role allows it (`RoleLimits.allow_cold_compile`). `warm_products` compiles the valuation
kernels under the engine lock, for a worker to run at start outside business hours.

The worker also logs the kernel cache state of every run it starts (`log_kernel_cache`): one
JSON line in `<home>/job-logs/kernel-cache.jsonl` with the local time, the job, the run, the
product, the identity and `hit` (the cache holds the kernel compiled), `miss` (the run compiles
cold) or `unknown` (no cache folder is configured). The evaluation counts the misses inside
business hours (plan section 11, M2).
"""

from __future__ import annotations

import json
import os
import sys
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from avk.api import compile as compile_kernels

from avk_agents.config import Settings
from avk_agents.jobs.lock import engine_lock

WARM_FILE = "warm-kernels.json"
KERNEL_LOG = "kernel-cache.jsonl"
_WRITE = threading.Lock()


@lru_cache(maxsize=64)
def valuation_identity(product: str) -> str | None:
    """The product's valuation kernel identity, listed (emitted and hashed, not compiled)."""
    infos = compile_kernels([product], listing=True)
    return infos[0].identity if infos else None


def cache_root(settings: Settings) -> Path | None:
    if settings.kernel_cache is not None:
        return settings.kernel_cache
    configured = os.environ.get("AVK_CACHE_DIR")
    return Path(configured) if configured else None


def numba_roots(settings: Settings) -> list[Path]:
    """Where Numba may keep the engine's machine code: `NUMBA_CACHE_DIR`, and the engine's default
    beside the kernel modules."""
    roots = []
    configured = os.environ.get("NUMBA_CACHE_DIR")
    if configured:
        roots.append(Path(configured))
    root = cache_root(settings)
    if root is not None and root / "numba" not in roots:
        roots.append(root / "numba")
    return roots


def kernel_compiled(settings: Settings, product: str, identity: str) -> bool:
    """Whether the cache holds the kernel's module and Numba's saved code for its driver."""
    root = cache_root(settings)
    folder = f"{product}-{identity[:16]}"
    if root is None or not (root / "kernels" / folder / "kernel.py").is_file():
        return False
    version = f"py{sys.version_info.major}{sys.version_info.minor}"
    pattern = f"{folder}_*/kernel.run_rows-*.{version}.*.nbc"
    return any(next(numba.glob(pattern), None) is not None for numba in numba_roots(settings))


def _record(settings: Settings) -> dict[str, dict[str, str]]:
    path = settings.home / WARM_FILE
    if not path.is_file():
        return {}
    data: dict[str, dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))
    return data


def is_warm(settings: Settings, product: str, identity: str) -> bool:
    if identity in _record(settings):
        return True
    return kernel_compiled(settings, product, identity)


def record_warm(settings: Settings, kernel_identities: dict[str, str]) -> None:
    """Remember identities a completed run on this machine has built or loaded."""
    with _WRITE:
        data = _record(settings)
        now = datetime.now(UTC).isoformat()
        for product, identity in kernel_identities.items():
            data.setdefault(identity, {"product": product, "seen_at": now})
        path = settings.home / WARM_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(pending, path)


def kernel_cache_state(settings: Settings, product: str) -> Literal["hit", "miss", "unknown"]:
    """Whether the engine's kernel cache holds the product's valuation kernel compiled now."""
    identity = valuation_identity(product)
    if identity is None or cache_root(settings) is None:
        return "unknown"
    return "hit" if kernel_compiled(settings, product, identity) else "miss"


def log_kernel_cache(
    settings: Settings,
    *,
    job_id: str,
    position: int,
    run_id: str,
    product: str,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Append the kernel cache state at a run's start to the workspace's job log."""
    identity = valuation_identity(product)
    entry: dict[str, Any] = {
        "at": (now or datetime.now().astimezone()).isoformat(timespec="seconds"),
        "job_id": job_id,
        "position": position,
        "run_id": run_id,
        "product": product,
        "identity": identity[:16] if identity else None,
        "cache": kernel_cache_state(settings, product),
    }
    path = settings.home / "job-logs" / KERNEL_LOG
    with _WRITE:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as log:
            log.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry


def kernel_cache_log(home: Path) -> list[dict[str, Any]]:
    """The kernel cache states logged in a workspace, oldest first."""
    path = home / "job-logs" / KERNEL_LOG
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def cold_products(settings: Settings, products: Iterable[str]) -> list[str]:
    """Products whose valuation kernel would be compiled cold."""
    cold = []
    for product in sorted(set(products)):
        identity = valuation_identity(product)
        if identity is None or not is_warm(settings, product, identity):
            cold.append(product)
    return cold


def in_business_hours(settings: Settings, now: datetime | None = None) -> bool:
    local = now or datetime.now().astimezone()
    start, end = settings.business_hours
    return local.weekday() < 5 and start <= local.hour < end


def refusal(
    settings: Settings,
    products: Iterable[str],
    *,
    allow_cold_compile: bool,
    now: datetime | None = None,
) -> str | None:
    """The G-10 refusal for these products now, or None."""
    cold = cold_products(settings, products)
    if not cold or allow_cold_compile or not in_business_hours(settings, now):
        return None
    start, end = settings.business_hours
    return (
        f"G-10: the kernel for {', '.join(cold)} is not warm, and cold compiles do not start "
        f"between {start:02d}:00 and {end:02d}:00 on working days"
    )


def warm_products(settings: Settings, products: Iterable[str]) -> dict[str, str]:
    """Compile (or load) each product's valuation kernel under the engine lock."""
    identities = {}
    with engine_lock(settings.engine_lock):
        for info in compile_kernels(sorted(set(products))):
            if info.identity is not None:
                identities[info.code] = info.identity
    record_warm(settings, identities)
    return identities
